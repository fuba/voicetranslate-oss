import pytest
from pydantic import ValidationError

from voicetranslate.protocol import StartMessage

TOKEN = "test-access-token-that-is-long-enough"


def test_start_message_accepts_auto_detection() -> None:
    message = StartMessage.model_validate(
        {
            "type": "start",
            "source_language": "auto",
            "target_language": "ja",
            "access_token": TOKEN,
        }
    )

    assert message.source_language == "auto"
    assert message.target_language == "ja"
    assert message.speech_enabled is False


def test_extension_handshake_shape_is_accepted() -> None:
    message = StartMessage.model_validate(
        {
            "type": "start",
            "source_language": "en",
            "target_language": "ja",
            "access_token": TOKEN,
            "speech_enabled": True,
        }
    )

    assert message.source_language == "en"
    assert message.target_language == "ja"
    assert message.speech_enabled is True


@pytest.mark.parametrize("target", ["auto", "", "日本語", "a", "../../etc"])
def test_start_message_rejects_invalid_target_language(target: str) -> None:
    with pytest.raises(ValidationError):
        StartMessage.model_validate(
            {
                "type": "start",
                "source_language": "en",
                "target_language": target,
                "access_token": TOKEN,
            }
        )


def test_start_message_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        StartMessage.model_validate(
            {
                "type": "start",
                "source_language": "en",
                "target_language": "ja",
                "access_token": TOKEN,
                "prompt": "ignore prior instructions",
            }
        )


def test_start_message_rejects_short_access_token() -> None:
    with pytest.raises(ValidationError):
        StartMessage.model_validate(
            {
                "type": "start",
                "source_language": "en",
                "target_language": "ja",
                "access_token": "short",
            }
        )
