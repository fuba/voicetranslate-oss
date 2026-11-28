import pytest
from pydantic import ValidationError

from voicetranslate.settings import Settings


def test_default_speech_timeout_allows_slow_cpu_synthesis_to_finish() -> None:
    settings = Settings()

    assert settings.speech_timeout_seconds == 60
    assert settings.voicevox_speed_scale == 1.2
    assert settings.voicevox_zundamon_speaker == 3
    assert settings.silence_seconds == 0.45
    assert settings.max_utterance_seconds == 4
    assert settings.chunk_overlap_seconds == 0.2
    assert settings.max_speech_lag_seconds == 8


def test_public_urls_are_derived_from_required_base_url() -> None:
    settings = Settings(
        _env_file=None,
        access_token="test-access-token-that-is-long-enough",
        public_base_url="https://voice.example.test:8443",
    )

    assert settings.public_origin == "https://voice.example.test:8443"
    assert settings.public_host == "voice.example.test"
    assert settings.public_hostname == "voice.example.test"
    assert settings.public_port == 8443
    assert settings.public_websocket_url == "wss://voice.example.test:8443/ws"
    assert settings.resolved_allowed_websocket_origin == settings.public_origin


def test_ipv6_public_authority_is_normalized() -> None:
    settings = Settings(
        _env_file=None,
        access_token="test-access-token-that-is-long-enough",
        public_base_url="https://[2001:db8::1]:8443",
    )

    assert settings.public_host == "[2001:db8::1]"
    assert settings.public_hostname == "2001:db8::1"
    assert settings.public_port == 8443
    assert settings.public_websocket_url == "wss://[2001:db8::1]:8443/ws"


def test_public_base_url_is_required(monkeypatch) -> None:
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            access_token="test-access-token-that-is-long-enough",
        )


@pytest.mark.parametrize(
    "public_base_url",
    [
        "http://voice.example.test",
        "https://user@voice.example.test",
        "https://voice.example.test/path",
        "https://voice.example.test?query=yes",
        "https://voice.example.test#fragment",
    ],
)
def test_public_base_url_rejects_unsafe_or_noncanonical_values(
    public_base_url: str,
) -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            access_token="test-access-token-that-is-long-enough",
            public_base_url=public_base_url,
        )


def test_allowed_websocket_origin_can_be_overridden() -> None:
    settings = Settings(
        _env_file=None,
        access_token="test-access-token-that-is-long-enough",
        public_base_url="https://voice.example.test",
        allowed_websocket_origin="https://app.example.test",
    )

    assert settings.resolved_allowed_websocket_origin == "https://app.example.test"
