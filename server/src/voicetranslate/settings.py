from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    whisper_url: str = "http://whisper:8080/inference"
    translation_base_url: str = "http://translator:8080/v1"
    translation_model: str = "local-translation"
    translation_api_key: str | None = None
    voicevox_url: str = "http://voicevox:50021"
    voicevox_zundamon_speaker: int = Field(default=3, ge=0, le=10_000)
    voicevox_speed_scale: float = Field(default=1.2, ge=0.5, le=2)
    speech_timeout_seconds: float = Field(default=60, ge=1, le=300)
    max_speech_audio_bytes: int = Field(
        default=4 * 1024 * 1024, ge=1024, le=4 * 1024 * 1024
    )
    access_token: SecretStr | None = None
    access_token_file: Path | None = None
    public_base_url: AnyHttpUrl
    allowed_websocket_origin: AnyHttpUrl | None = None
    start_timeout_seconds: float = Field(default=5, ge=1, le=30)
    max_sessions: int = Field(default=1, ge=1, le=8)
    max_connections: int = Field(default=8, ge=1, le=64)
    max_audio_frame_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)
    audio_rate_burst_seconds: float = Field(default=10, ge=1, le=30)
    audio_rate_multiplier: float = Field(default=2, ge=1, le=10)
    inference_interval_seconds: float = Field(default=0.8, gt=0.1, le=10)
    silence_seconds: float = Field(default=0.45, gt=0.1, le=10)
    vad_rms_threshold: float = Field(default=0.012, gt=0, lt=1)
    max_utterance_seconds: float = Field(default=4, ge=2, le=300)
    chunk_overlap_seconds: float = Field(default=0.2, ge=0, le=1)
    pre_roll_seconds: float = Field(default=0.4, ge=0, le=2)
    min_inference_seconds: float = Field(default=0.5, ge=0.1, le=5)
    upstream_timeout_seconds: float = Field(default=60, ge=1, le=300)
    partial_translation_timeout_seconds: float = Field(default=1.5, ge=0.05, le=10)
    final_translation_timeout_seconds: float = Field(default=8, ge=0.1, le=30)
    max_speech_lag_seconds: float = Field(default=8, ge=2, le=60)
    audio_queue_max_frames: int = Field(default=512, ge=4, le=4096)
    extension_source_dir: Path = Path("/extension")

    @field_validator("public_base_url", "allowed_websocket_origin")
    @classmethod
    def validate_public_origin(
        cls, value: AnyHttpUrl | None
    ) -> AnyHttpUrl | None:
        if value is None:
            return None
        if (
            value.scheme != "https"
            or value.username is not None
            or value.password is not None
            or value.path not in {"", "/"}
            or value.query is not None
            or value.fragment is not None
        ):
            raise ValueError("public URLs must be canonical HTTPS origins")
        return value

    @property
    def public_origin(self) -> str:
        return str(self.public_base_url).rstrip("/")

    @property
    def public_host(self) -> str:
        if self.public_base_url.host is None:
            raise ValueError("PUBLIC_BASE_URL must include a host")
        return self.public_base_url.host

    @property
    def public_hostname(self) -> str:
        return self.public_host.removeprefix("[").removesuffix("]").lower()

    @property
    def public_port(self) -> int:
        return self.public_base_url.port or 443

    @property
    def public_websocket_url(self) -> str:
        return f"wss://{self.public_base_url.host}{self._public_port_suffix}/ws"

    @property
    def resolved_allowed_websocket_origin(self) -> str:
        if self.allowed_websocket_origin is None:
            return self.public_origin
        return str(self.allowed_websocket_origin).rstrip("/")

    @property
    def _public_port_suffix(self) -> str:
        if self.public_base_url.port in {None, 443}:
            return ""
        return f":{self.public_base_url.port}"

    def resolved_access_token(self) -> str:
        if self.access_token is not None:
            return self.access_token.get_secret_value()
        if self.access_token_file is not None:
            token = self.access_token_file.read_text(encoding="utf-8").strip()
            if len(token) >= 32:
                return token
        raise ValueError("ACCESS_TOKEN or a valid ACCESS_TOKEN_FILE is required")


@lru_cache
def get_settings() -> Settings:
    return Settings()
