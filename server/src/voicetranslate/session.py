import asyncio
import base64
import logging
from dataclasses import dataclass

import httpx
from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from .audio import (
    PCM_SAMPLE_RATE,
    PCM_SAMPLE_WIDTH,
    PcmRingBuffer,
    pcm16_rms,
    wav_duration_seconds,
)
from .clients import TranslationClient, Transcription, VoicevoxClient, WhisperClient
from .protocol import StartMessage
from .settings import Settings
from .stabilizer import TranscriptStabilizer, remove_repeated_boundary


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AudioFrame:
    data: bytes
    received_at: float


@dataclass(frozen=True)
class ReceiveFailure:
    stage: str
    message: str
    close_code: int


@dataclass(frozen=True)
class SpeechRequest:
    text: str
    caption_id: str
    created_at: float


class StreamingSession:
    """Process one browser audio stream without persisting its contents."""

    def __init__(
        self,
        websocket: WebSocket,
        start: StartMessage,
        settings: Settings,
        whisper: WhisperClient,
        translator: TranslationClient,
        voicevox: VoicevoxClient | None = None,
    ) -> None:
        self.websocket = websocket
        self.start = start
        self.settings = settings
        self.whisper = whisper
        self.translator = translator
        self.voicevox = voicevox
        self._send_lock = asyncio.Lock()
        self._speech_queue: asyncio.Queue[SpeechRequest] = asyncio.Queue(maxsize=1)
        max_bytes = int(
            (
                settings.max_utterance_seconds
                + settings.chunk_overlap_seconds
                + settings.max_audio_frame_bytes / (PCM_SAMPLE_RATE * PCM_SAMPLE_WIDTH)
            )
            * PCM_SAMPLE_RATE
            * PCM_SAMPLE_WIDTH
        )
        pre_roll_bytes = max(
            PCM_SAMPLE_WIDTH,
            int(
                max(settings.pre_roll_seconds, settings.chunk_overlap_seconds)
                * PCM_SAMPLE_RATE
                * PCM_SAMPLE_WIDTH
            )
            // 2
            * 2,
        )
        self.audio = PcmRingBuffer(max_bytes=max_bytes)
        self.pre_roll = PcmRingBuffer(max_bytes=pre_roll_bytes)
        self.stabilizer = TranscriptStabilizer()
        self.active = False
        self.started_at = 0.0
        self.last_voice_at = 0.0
        self.last_inference_at = 0.0
        self.last_hypothesis = ""
        self.last_translation_text = ""
        self.last_translation: str | None = None
        self.translation_error_reported = False
        self.partial_translation_blocked = False
        self.detected_language: str | None = None
        self.previous_chunk_text = ""
        self._next_caption_id = 1

    async def run(self) -> None:
        await self._send_json(
            {
                "type": "ready",
                "sample_rate": PCM_SAMPLE_RATE,
                "channels": 1,
                "format": "pcm_s16le",
            }
        )
        queue: asyncio.Queue[AudioFrame] = asyncio.Queue(
            maxsize=self.settings.audio_queue_max_frames
        )
        receiver = asyncio.create_task(self._receive_audio(queue), name="websocket-audio-receiver")
        processor = asyncio.create_task(self._process_audio(queue), name="audio-processor")
        speech_worker = asyncio.create_task(
            self._process_speech_queue(), name="speech-synthesis-worker"
        )
        try:
            done, pending = await asyncio.wait(
                {receiver, processor}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

            if receiver in done:
                failure = receiver.result()
                if failure:
                    await self._send_error(failure.stage, failure.message)
                    await self.websocket.close(code=failure.close_code)
            else:
                processor.result()
        finally:
            speech_worker.cancel()
            await asyncio.gather(speech_worker, return_exceptions=True)

    async def _receive_audio(
        self, queue: asyncio.Queue[AudioFrame]
    ) -> ReceiveFailure | None:
        loop = asyncio.get_running_loop()
        connected_at = loop.time()
        received_bytes = 0
        while True:
            try:
                message = await self.websocket.receive()
            except WebSocketDisconnect:
                return None
            if message["type"] == "websocket.disconnect":
                return None
            data = message.get("bytes")
            if data is None:
                return ReceiveFailure(
                    "protocol", "Only binary PCM frames are accepted after start", 1003
                )
            if len(data) > self.settings.max_audio_frame_bytes:
                return ReceiveFailure(
                    "audio", "PCM frame exceeded the maximum size", 1009
                )
            received_bytes += len(data)
            elapsed = max(0.0, loop.time() - connected_at)
            allowed_bytes = PCM_SAMPLE_RATE * PCM_SAMPLE_WIDTH * (
                self.settings.audio_rate_burst_seconds
                + elapsed * self.settings.audio_rate_multiplier
            )
            if received_bytes > allowed_bytes:
                return ReceiveFailure(
                    "audio", "PCM stream exceeded the real-time rate limit", 1008
                )
            if len(data) % PCM_SAMPLE_WIDTH:
                return ReceiveFailure(
                    "audio", "PCM frame ended with a partial 16-bit sample", 1003
                )
            await queue.put(AudioFrame(data=data, received_at=loop.time()))

    async def _process_audio(self, queue: asyncio.Queue[AudioFrame]) -> None:
        loop = asyncio.get_running_loop()
        poll_seconds = min(
            0.05,
            self.settings.inference_interval_seconds / 2,
            self.settings.silence_seconds / 2,
        )
        while True:
            await self._drain_audio_queue(queue)
            await self._process_due_work(loop.time())
            try:
                frame = await asyncio.wait_for(queue.get(), timeout=poll_seconds)
            except TimeoutError:
                continue
            await self._accept_queued_frame(frame)

    async def _drain_audio_queue(self, queue: asyncio.Queue[AudioFrame]) -> None:
        """Apply all received frames before making endpoint decisions."""
        while True:
            try:
                frame = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            await self._accept_queued_frame(frame)

    async def _accept_queued_frame(self, frame: AudioFrame) -> None:
        if self.active:
            frame_is_voice = (
                pcm16_rms(frame.data) >= self.settings.vad_rms_threshold
            )
            reached_endpoint = (
                not frame_is_voice
                and frame.received_at - self.last_voice_at
                >= self.settings.silence_seconds
            )
            reached_limit = (
                frame.received_at - self.started_at
                >= self.settings.max_utterance_seconds
            )
            if reached_endpoint or reached_limit:
                await self._finalize(preserve_overlap=reached_limit and not reached_endpoint)
        self._accept_audio(frame.data, frame.received_at)

    def _accept_audio(self, data: bytes, now: float) -> None:
        if not data:
            return
        voice = pcm16_rms(data) >= self.settings.vad_rms_threshold
        if not self.active:
            if not voice:
                self.pre_roll.append(data)
                return
            self.active = True
            self.started_at = now
            self.last_voice_at = now
            self.last_inference_at = now
            self.audio.append(self.pre_roll.bytes())
            self.audio.append(data)
            self.pre_roll.clear()
            return
        self.audio.append(data)
        if voice:
            self.last_voice_at = now

    async def _process_due_work(self, now: float) -> None:
        if not self.active:
            return
        reached_endpoint = now - self.last_voice_at >= self.settings.silence_seconds
        reached_limit = now - self.started_at >= self.settings.max_utterance_seconds
        if reached_endpoint or reached_limit:
            await self._finalize(preserve_overlap=reached_limit and not reached_endpoint)
            return
        enough_audio = len(self.audio) >= int(
            self.settings.min_inference_seconds * PCM_SAMPLE_RATE * PCM_SAMPLE_WIDTH
        )
        inference_due = now - self.last_inference_at >= self.settings.inference_interval_seconds
        if enough_audio and inference_due:
            self.last_inference_at = now
            result = await self._transcribe()
            if result and result.text:
                self._remember_language(result)
                self.last_hypothesis = result.text
                stabilized = self.stabilizer.update(result.text)
            translation = await self._translate(result.text, final=False)
            if translation is not None:
                translation = self._normalize_text_for_output(translation)
            await self._send_json(
                {
                    "type": "partial",
                    "text": result.text,
                    "translation": translation,
                    "stable_text": stabilized.stable,
                        "unstable_text": stabilized.unstable,
                        "source_language": self.detected_language,
                        "target_language": self.start.target_language,
                    }
                )

    async def _finalize(self, *, preserve_overlap: bool = False) -> None:
        utterance_pcm = self.audio.bytes()
        result = await self._transcribe()
        if result and result.text:
            self._remember_language(result)
            text = self.stabilizer.finalize(result.text)
        else:
            text = self.stabilizer.finalize(self.last_hypothesis)
        text = remove_repeated_boundary(self.previous_chunk_text, text)
        text = self._normalize_text_for_output(text)
        if text:
            translation = await self._translate(text, final=True)
            if translation is not None:
                translation = self._normalize_text_for_output(translation)
            speech_requested = bool(
                translation
                and self.start.speech_enabled
                and self.start.target_language == "ja"
                and self.voicevox is not None
            )
            caption_id = None
            if speech_requested:
                caption_id = f"caption-{self._next_caption_id}"
                self._next_caption_id += 1
            await self._send_json(
                {
                    "type": "final",
                    "caption_id": caption_id,
                    "text": text,
                    "translation": translation,
                    "source_language": self.detected_language,
                    "target_language": self.start.target_language,
                }
            )
            if speech_requested:
                self._queue_speech(translation, caption_id=caption_id)
        self._reset_utterance()
        if preserve_overlap:
            overlap_bytes = (
                int(
                    self.settings.chunk_overlap_seconds
                    * PCM_SAMPLE_RATE
                    * PCM_SAMPLE_WIDTH
                )
                // PCM_SAMPLE_WIDTH
                * PCM_SAMPLE_WIDTH
            )
            if overlap_bytes:
                self.pre_roll.append(utterance_pcm[-overlap_bytes:])
            self.previous_chunk_text = text
        else:
            self.previous_chunk_text = ""

    def _queue_speech(self, text: str, *, caption_id: str) -> None:
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._speech_queue.full():
            dropped = self._speech_queue.get_nowait()
            asyncio.create_task(
                self._send_speech_cancelled(dropped.caption_id),
                name="speech-cancellation-notice",
            )
        self._speech_queue.put_nowait(
            SpeechRequest(text=text, caption_id=caption_id, created_at=now)
        )

    async def _process_speech_queue(self) -> None:
        while True:
            request = await self._speech_queue.get()
            if (
                asyncio.get_running_loop().time() - request.created_at
                >= self.settings.max_speech_lag_seconds
            ):
                await self._send_speech_cancelled(request.caption_id)
                continue
            await self._send_speech(
                request.text,
                caption_id=request.caption_id,
                created_at=request.created_at,
            )

    async def _send_speech(
        self,
        text: str,
        *,
        caption_id: str,
        created_at: float | None = None,
    ) -> None:
        if created_at is None:
            created_at = asyncio.get_running_loop().time()
        try:
            audio = await asyncio.wait_for(
                self.voicevox.synthesize(
                    text, self.settings.voicevox_zundamon_speaker
                ),
                timeout=self.settings.speech_timeout_seconds,
            )
            duration = wav_duration_seconds(audio)
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            response = getattr(exc, "response", None)
            logger.warning(
                "Speech synthesis failed: error=%s status=%s",
                type(exc).__name__,
                getattr(response, "status_code", None),
            )
            await self._send_error("speech", "VOICEVOX speech synthesis is unavailable")
            await self._send_speech_cancelled(caption_id)
            return
        if (
            asyncio.get_running_loop().time() - created_at
            >= self.settings.max_speech_lag_seconds
        ):
            await self._send_speech_cancelled(caption_id)
            return
        await self._send_json(
            {
                "type": "speech",
                "caption_id": caption_id,
                "audio_base64": base64.b64encode(audio).decode("ascii"),
                "mime_type": "audio/wav",
                "speaker": "ずんだもん",
                "duration_seconds": round(duration, 3),
            }
        )

    async def _send_speech_cancelled(self, caption_id: str) -> None:
        await self._send_json(
            {"type": "speech_cancelled", "caption_id": caption_id}
        )

    async def _translate(self, text: str, *, final: bool) -> str | None:
        if text == self.last_translation_text and self.last_translation is not None:
            return self.last_translation
        if self.partial_translation_blocked and not final:
            return None
        try:
            request = self.translator.translate(
                text,
                self.detected_language or self._fixed_source_language(),
                self.start.target_language,
            )
            translation = (
                await asyncio.wait_for(
                    request,
                    timeout=self.settings.final_translation_timeout_seconds,
                )
                if final
                else await asyncio.wait_for(
                    request,
                    timeout=self.settings.partial_translation_timeout_seconds,
                )
            )
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("Translation failed: %s", exc)
            if not final:
                self.partial_translation_blocked = True
            if not self.translation_error_reported:
                await self._send_error(
                    "translation", "Translation service is unavailable"
                )
                self.translation_error_reported = True
            return None
        self.last_translation_text = text
        self.last_translation = translation
        self.translation_error_reported = False
        self.partial_translation_blocked = False
        return translation

    async def _transcribe(self) -> Transcription | None:
        try:
            return await self.whisper.transcribe(self.audio.bytes(), self._fixed_source_language())
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Transcription failed: %s", exc)
            await self._send_error("transcription", "Speech recognition service is unavailable")
            return None

    def _fixed_source_language(self) -> str | None:
        return None if self.start.source_language == "auto" else self.start.source_language

    def _remember_language(self, transcription: Transcription) -> None:
        self.detected_language = transcription.language or self._fixed_source_language()

    def _reset_utterance(self) -> None:
        self.audio.clear()
        self.stabilizer.reset()
        self.active = False
        self.started_at = 0.0
        self.last_voice_at = 0.0
        self.last_inference_at = 0.0
        self.last_hypothesis = ""
        self.last_translation_text = ""
        self.last_translation = None
        self.translation_error_reported = False
        self.partial_translation_blocked = False

    async def _send_error(self, stage: str, message: str) -> None:
        await self._send_json({"type": "error", "stage": stage, "message": message})

    def _normalize_text_for_output(self, text: str) -> str:
        return text.replace("\\r\\n", "\n").replace("\\n", "\n")

    async def _send_json(self, payload: dict) -> None:
        async with self._send_lock:
            await self.websocket.send_json(payload)
