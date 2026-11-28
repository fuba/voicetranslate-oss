import math
import struct
import wave
from collections import deque
from io import BytesIO


PCM_SAMPLE_WIDTH = 2
PCM_SAMPLE_RATE = 16_000


def pcm16_rms(data: bytes) -> float:
    """Return normalized RMS for signed little-endian PCM16 audio."""
    if len(data) % PCM_SAMPLE_WIDTH:
        raise ValueError("PCM data must contain whole 16-bit samples")
    if not data:
        return 0.0
    samples = struct.iter_unpack("<h", data)
    sum_squares = sum(sample[0] * sample[0] for sample in samples)
    sample_count = len(data) // PCM_SAMPLE_WIDTH
    return math.sqrt(sum_squares / sample_count) / 32_768.0


def pcm16_to_wav(data: bytes, sample_rate: int = PCM_SAMPLE_RATE) -> bytes:
    """Wrap PCM16 bytes in an in-memory WAV container."""
    if len(data) % PCM_SAMPLE_WIDTH:
        raise ValueError("PCM data must contain whole 16-bit samples")
    output = BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(PCM_SAMPLE_WIDTH)
        wav.setframerate(sample_rate)
        wav.writeframes(data)
    return output.getvalue()


def wav_duration_seconds(data: bytes) -> float:
    """Read the duration of an in-memory PCM WAV file."""
    try:
        with wave.open(BytesIO(data), "rb") as wav:
            if wav.getframerate() <= 0:
                raise ValueError("WAV sample rate must be positive")
            return wav.getnframes() / wav.getframerate()
    except (EOFError, wave.Error) as exc:
        raise ValueError("VOICEVOX returned an invalid WAV file") from exc


class PcmRingBuffer:
    """A byte-bounded FIFO that only retains complete PCM16 samples."""

    def __init__(self, max_bytes: int) -> None:
        if max_bytes <= 0 or max_bytes % PCM_SAMPLE_WIDTH:
            raise ValueError("max_bytes must be a positive multiple of two")
        self.max_bytes = max_bytes
        self._chunks: deque[bytes] = deque()
        self._size = 0

    def append(self, data: bytes) -> None:
        if len(data) % PCM_SAMPLE_WIDTH:
            raise ValueError("PCM data must contain whole 16-bit samples")
        if not data:
            return
        if len(data) >= self.max_bytes:
            self._chunks.clear()
            self._chunks.append(data[-self.max_bytes :])
            self._size = self.max_bytes
            return
        self._chunks.append(data)
        self._size += len(data)
        overflow = self._size - self.max_bytes
        while overflow > 0:
            oldest = self._chunks.popleft()
            if len(oldest) <= overflow:
                self._size -= len(oldest)
                overflow -= len(oldest)
            else:
                self._chunks.appendleft(oldest[overflow:])
                self._size -= overflow
                overflow = 0

    def bytes(self) -> bytes:
        return b"".join(self._chunks)

    def clear(self) -> None:
        self._chunks.clear()
        self._size = 0

    def __len__(self) -> int:
        return self._size
