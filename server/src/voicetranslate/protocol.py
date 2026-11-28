import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z]{2,8})?$")


class StartMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["start"]
    source_language: str = "auto"
    target_language: str
    speech_enabled: bool = False
    access_token: SecretStr = Field(min_length=32, max_length=256)

    @field_validator("source_language")
    @classmethod
    def validate_source_language(cls, value: str) -> str:
        if value == "auto":
            return value
        if not LANGUAGE_RE.fullmatch(value):
            raise ValueError("source_language must be 'auto' or a language code")
        return value

    @field_validator("target_language")
    @classmethod
    def validate_target_language(cls, value: str) -> str:
        if value == "auto" or not LANGUAGE_RE.fullmatch(value):
            raise ValueError("target_language must be a concrete language code")
        return value
