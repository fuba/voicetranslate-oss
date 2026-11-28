import struct
import wave
from io import BytesIO

import pytest

from voicetranslate.audio import (
    PcmRingBuffer,
    pcm16_rms,
    pcm16_to_wav,
)


def pcm(*samples: int) -> bytes:
    return struct.pack(f"<{len(samples)}h", *samples)


def test_pcm16_rms_reports_normalized_level() -> None:
    samples = pcm(16_384, -16_384, 16_384, -16_384)

    assert pcm16_rms(samples) == pytest.approx(0.5, rel=1e-4)


def test_pcm16_rms_rejects_partial_sample() -> None:
    with pytest.raises(ValueError, match="whole 16-bit samples"):
        pcm16_rms(b"\x00")


def test_ring_buffer_discards_oldest_audio() -> None:
    ring = PcmRingBuffer(max_bytes=8)
    ring.append(pcm(1, 2, 3))
    ring.append(pcm(4, 5, 6))

    assert ring.bytes() == pcm(3, 4, 5, 6)


def test_pcm16_to_wav_builds_mono_16khz_wave() -> None:
    raw = pcm(1, -1, 2, -2)

    with wave.open(BytesIO(pcm16_to_wav(raw)), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getframerate() == 16_000
        assert wav.readframes(wav.getnframes()) == raw
