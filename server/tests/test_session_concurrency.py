import asyncio
import math
import struct

import httpx
import pytest

from voicetranslate.audio import pcm16_to_wav
from voicetranslate.clients import Transcription
from voicetranslate.protocol import StartMessage
from voicetranslate.session import AudioFrame, StreamingSession
from voicetranslate.settings import Settings

TOKEN = "test-access-token-that-is-long-enough"


class FakeWebSocket:
    def __init__(self) -> None:
        self.incoming: asyncio.Queue[dict] = asyncio.Queue()
        self.outgoing: list[dict] = []
        self.receive_count = 0
        self.closed = False

    async def receive(self) -> dict:
        message = await self.incoming.get()
        self.receive_count += 1
        return message

    async def send_json(self, payload: dict) -> None:
        self.outgoing.append(payload)

    async def close(self, code: int, reason: str | None = None) -> None:
        self.closed = True


class SlowWhisper:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = 0

    async def transcribe(self, pcm: bytes, language: str | None) -> Transcription:
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            await self.release.wait()
        return Transcription(text="continuous speech", language="en")


class FakeTranslator:
    def __init__(self) -> None:
        self.calls = 0

    async def translate(
        self, text: str, source_language: str | None, target_language: str
    ) -> str:
        self.calls += 1
        return "連続した発話"


class FailingTranslator:
    def __init__(self) -> None:
        self.calls = 0

    async def translate(
        self, text: str, source_language: str | None, target_language: str
    ) -> str:
        self.calls += 1
        raise ValueError("translator failed")


class HangingTranslator:
    async def translate(
        self, text: str, source_language: str | None, target_language: str
    ) -> str:
        await asyncio.Future()
        raise AssertionError("unreachable")


class ImmediateWhisper:
    async def transcribe(self, pcm: bytes, language: str | None) -> Transcription:
        return Transcription(text="continuous speech", language="en")


class FakeVoicevox:
    def __init__(self) -> None:
        self.speakers: list[int] = []

    async def synthesize(self, text: str, speaker: int) -> bytes:
        self.speakers.append(speaker)
        return pcm16_to_wav(struct.pack("<1600h", *([1000] * 1600)))


class HangingVoicevox:
    async def synthesize(self, text: str, speaker: int) -> bytes:
        await asyncio.Future()
        raise AssertionError("unreachable")


class FailingHttpVoicevox:
    async def synthesize(self, text: str, speaker: int) -> bytes:
        request = httpx.Request(
            "POST",
            "http://voicevox:50021/audio_query",
            params={"text": "secret-translated-caption", "speaker": speaker},
        )
        response = httpx.Response(500, request=request)
        raise httpx.HTTPStatusError(
            "request failed",
            request=request,
            response=response,
        )


def voiced_frame(duration_seconds: float = 0.12) -> bytes:
    sample_count = int(16_000 * duration_seconds)
    return struct.pack(f"<{sample_count}h", *([12_000] * sample_count))


def pitched_frame(frequency: float, duration_seconds: float = 1.0) -> bytes:
    sample_count = int(16_000 * duration_seconds)
    samples = [
        round(12_000 * math.sin(2 * math.pi * frequency * index / 16_000))
        for index in range(sample_count)
    ]
    return struct.pack(f"<{sample_count}h", *samples)


def settings() -> Settings:
    return Settings(
        inference_interval_seconds=0.11,
        silence_seconds=0.2,
        min_inference_seconds=0.1,
        pre_roll_seconds=0,
        max_utterance_seconds=2,
        audio_queue_max_frames=16,
        partial_translation_timeout_seconds=0.05,
        final_translation_timeout_seconds=0.1,
    )


@pytest.mark.asyncio
async def test_partial_hypotheses_are_translated() -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start", source_language="auto", target_language="ja", access_token=TOKEN
        ),
        settings(),
        ImmediateWhisper(),
        FakeTranslator(),
    )
    session._accept_audio(voiced_frame(), now=0)

    await session._process_due_work(now=0.12)

    partials = [event for event in websocket.outgoing if event["type"] == "partial"]
    assert partials == [
        {
            "type": "partial",
            "text": "continuous speech",
            "translation": "連続した発話",
            "stable_text": "",
            "unstable_text": "continuous speech",
            "source_language": "en",
            "target_language": "ja",
        }
    ]


@pytest.mark.asyncio
async def test_partial_translation_is_cached_for_the_same_final_text() -> None:
    websocket = FakeWebSocket()
    translator = FakeTranslator()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start", source_language="auto", target_language="ja", access_token=TOKEN
        ),
        settings(),
        ImmediateWhisper(),
        translator,
    )
    session._accept_audio(voiced_frame(), now=0)

    await session._process_due_work(now=0.12)
    await session._finalize()

    assert translator.calls == 1
    assert websocket.outgoing[-1]["type"] == "final"
    assert websocket.outgoing[-1]["translation"] == "連続した発話"


@pytest.mark.asyncio
async def test_failed_partial_translation_is_not_retried_until_final() -> None:
    websocket = FakeWebSocket()
    translator = FailingTranslator()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start", source_language="auto", target_language="ja", access_token=TOKEN
        ),
        settings(),
        ImmediateWhisper(),
        translator,
    )
    session._accept_audio(voiced_frame(), now=0)

    await session._process_due_work(now=0.12)
    session._accept_audio(voiced_frame(), now=0.13)
    session.last_inference_at = 0.12
    await session._process_due_work(now=0.24)

    assert translator.calls == 1
    errors = [event for event in websocket.outgoing if event["type"] == "error"]
    assert len(errors) == 1


@pytest.mark.asyncio
async def test_hanging_partial_translation_has_a_short_timeout() -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start", source_language="auto", target_language="ja", access_token=TOKEN
        ),
        settings(),
        ImmediateWhisper(),
        HangingTranslator(),
    )
    session._accept_audio(voiced_frame(), now=0)

    await asyncio.wait_for(session._process_due_work(now=0.12), timeout=0.2)

    partial = next(event for event in websocket.outgoing if event["type"] == "partial")
    assert partial["translation"] is None


@pytest.mark.asyncio
async def test_hanging_final_translation_has_a_short_timeout() -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start", source_language="auto", target_language="ja", access_token=TOKEN
        ),
        settings(),
        ImmediateWhisper(),
        HangingTranslator(),
    )
    session.last_hypothesis = "continuous speech"
    session.detected_language = "en"

    await asyncio.wait_for(session._finalize(), timeout=0.2)

    final = next(event for event in websocket.outgoing if event["type"] == "final")
    assert final["translation"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("pitch", [110, 220])
async def test_final_translation_is_synthesized_with_zundamon_regardless_of_pitch(
    pitch: int,
) -> None:
    websocket = FakeWebSocket()
    voicevox = FakeVoicevox()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start",
            source_language="auto",
            target_language="ja",
            access_token=TOKEN,
            speech_enabled=True,
        ),
        settings(),
        ImmediateWhisper(),
        FakeTranslator(),
        voicevox,
    )
    session.audio.append(pitched_frame(pitch))
    session.active = True

    await session._finalize()

    queued = session._speech_queue.get_nowait()
    assert [event["type"] for event in websocket.outgoing] == ["final"]
    final = websocket.outgoing[0]
    assert isinstance(final["caption_id"], str)
    assert final["caption_id"]
    assert queued.caption_id == final["caption_id"]
    await session._send_speech(queued.text, caption_id=queued.caption_id)

    assert voicevox.speakers == [3]
    assert [event["type"] for event in websocket.outgoing] == ["final", "speech"]
    speech = websocket.outgoing[-1]
    assert speech["caption_id"] == final["caption_id"]
    assert speech["speaker"] == "ずんだもん"
    assert "voice_gender" not in speech
    assert speech["mime_type"] == "audio/wav"
    assert speech["duration_seconds"] == pytest.approx(0.1)


@pytest.mark.asyncio
async def test_speech_can_be_disabled_per_session() -> None:
    websocket = FakeWebSocket()
    voicevox = FakeVoicevox()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start",
            source_language="auto",
            target_language="ja",
            access_token=TOKEN,
            speech_enabled=False,
        ),
        settings(),
        ImmediateWhisper(),
        FakeTranslator(),
        voicevox,
    )
    session.audio.append(pitched_frame(110))
    session.active = True

    await session._finalize()

    assert voicevox.speakers == []
    assert [event["type"] for event in websocket.outgoing] == ["final"]


@pytest.mark.asyncio
async def test_hanging_speech_does_not_block_finalization() -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start",
            source_language="auto",
            target_language="ja",
            access_token=TOKEN,
            speech_enabled=True,
        ),
        settings(),
        ImmediateWhisper(),
        FakeTranslator(),
        HangingVoicevox(),
    )
    session.audio.append(pitched_frame(110))
    session.active = True

    await asyncio.wait_for(session._finalize(), timeout=0.2)

    assert [event["type"] for event in websocket.outgoing] == ["final"]
    assert session._speech_queue.qsize() == 1
    assert session.active is False


@pytest.mark.asyncio
async def test_speech_queue_keeps_only_latest_pending_item() -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start",
            source_language="auto",
            target_language="ja",
            access_token=TOKEN,
            speech_enabled=True,
        ),
        settings(),
        ImmediateWhisper(),
        FakeTranslator(),
        FakeVoicevox(),
    )

    for index in range(5):
        session._queue_speech(str(index), caption_id=f"caption-{index}")
    await asyncio.sleep(0)

    assert session._speech_queue.qsize() == 1
    latest = session._speech_queue.get_nowait()
    assert latest.text == "4"
    assert latest.caption_id == "caption-4"
    assert websocket.outgoing == [
        {"type": "speech_cancelled", "caption_id": f"caption-{index}"}
        for index in range(4)
    ]


@pytest.mark.asyncio
async def test_limit_boundary_carries_over_late_frame_with_audio_overlap() -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start",
            source_language="auto",
            target_language="ja",
            access_token=TOKEN,
        ),
        settings().model_copy(
            update={
                "max_utterance_seconds": 2,
                "chunk_overlap_seconds": 0.2,
                "silence_seconds": 0.5,
            }
        ),
        ImmediateWhisper(),
        FakeTranslator(),
    )
    frame = pitched_frame(110, 0.1)
    late = pitched_frame(110, 0.1)

    for index in range(20):
        await session._accept_queued_frame(AudioFrame(frame, index * 0.1))
    await session._accept_queued_frame(AudioFrame(late, 2.01))

    assert any(event["type"] == "final" for event in websocket.outgoing)
    assert session.active is True
    assert session.audio.bytes().endswith(late)
    assert len(session.audio) == int(0.2 * 16_000 * 2) + len(late)


@pytest.mark.asyncio
async def test_completed_stale_speech_is_not_sent() -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start",
            source_language="auto",
            target_language="ja",
            access_token=TOKEN,
            speech_enabled=True,
        ),
        settings(),
        ImmediateWhisper(),
        FakeTranslator(),
        FakeVoicevox(),
    )

    await session._send_speech(
        "old",
        caption_id="caption-old",
        created_at=asyncio.get_running_loop().time() - 9,
    )

    assert websocket.outgoing == [
        {"type": "speech_cancelled", "caption_id": "caption-old"}
    ]


@pytest.mark.asyncio
async def test_speech_http_error_log_does_not_include_translated_text(caplog) -> None:
    websocket = FakeWebSocket()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start",
            source_language="auto",
            target_language="ja",
            access_token=TOKEN,
            speech_enabled=True,
        ),
        settings(),
        ImmediateWhisper(),
        FakeTranslator(),
        FailingHttpVoicevox(),
    )

    await session._send_speech(
        "secret-translated-caption",
        caption_id="caption-secret",
    )

    assert websocket.outgoing[-1] == {
        "type": "speech_cancelled",
        "caption_id": "caption-secret",
    }
    assert "secret-translated-caption" not in caplog.text
    assert "HTTPStatusError" in caplog.text
    assert "status=500" in caplog.text


@pytest.mark.asyncio
async def test_receiver_continues_during_slow_asr() -> None:
    websocket = FakeWebSocket()
    whisper = SlowWhisper()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start", source_language="auto", target_language="ja", access_token=TOKEN
        ),
        settings(),
        whisper,
        FakeTranslator(),
    )
    task = asyncio.create_task(session.run())
    await websocket.incoming.put({"type": "websocket.receive", "bytes": voiced_frame()})
    await asyncio.wait_for(whisper.started.wait(), timeout=1)

    for _ in range(4):
        await websocket.incoming.put({"type": "websocket.receive", "bytes": voiced_frame(0.04)})
    await asyncio.sleep(0.05)

    assert websocket.receive_count >= 5
    whisper.release.set()
    await websocket.incoming.put({"type": "websocket.disconnect"})
    await asyncio.wait_for(task, timeout=1)


@pytest.mark.asyncio
async def test_backlogged_voice_is_processed_before_endpointing() -> None:
    websocket = FakeWebSocket()
    whisper = SlowWhisper()
    session = StreamingSession(
        websocket,
        StartMessage(
            type="start", source_language="auto", target_language="ja", access_token=TOKEN
        ),
        settings(),
        whisper,
        FakeTranslator(),
    )
    task = asyncio.create_task(session.run())
    await websocket.incoming.put({"type": "websocket.receive", "bytes": voiced_frame()})
    await asyncio.wait_for(whisper.started.wait(), timeout=1)

    await asyncio.sleep(0.22)
    await websocket.incoming.put({"type": "websocket.receive", "bytes": voiced_frame()})
    await asyncio.sleep(0.02)
    whisper.release.set()
    await asyncio.sleep(0.08)

    assert not any(event["type"] == "final" for event in websocket.outgoing), websocket.outgoing
    await websocket.incoming.put({"type": "websocket.disconnect"})
    await asyncio.wait_for(task, timeout=1)
