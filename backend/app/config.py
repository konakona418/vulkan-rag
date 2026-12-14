from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")

    database_url: str = "postgresql+psycopg://vulkan:vulkan@localhost:5432/vulkan"
    generation_base_url: str = ""
    generation_api_key: SecretStr = SecretStr("")
    generation_model: str = ""
    embedding_base_url: str = ""
    embedding_api_key: SecretStr = SecretStr("")
    embedding_model: str = ""
    embedding_dimensions: int = Field(default=1536, ge=1, le=16000)
    embedding_send_dimensions: bool = False
    embedding_price_per_million_tokens: float | None = Field(default=None, ge=0)
    generation_token_field: Literal["max_completion_tokens", "max_tokens"] = "max_completion_tokens"
    generation_include_usage: bool = True
    generation_thinking: Literal["omit", "disabled", "enabled"] = "omit"
    max_output_tokens: int = Field(default=2048, ge=128, le=32768)
    api_timeout_seconds: float = Field(default=60, ge=1, le=600)
    api_retries: int = Field(default=2, ge=0, le=5)
    retrieval_limit: int = Field(default=8, ge=1, le=20)
    context_char_limit: int = Field(default=28000, ge=4000, le=100000)
    history_char_limit: int = Field(default=12000, ge=1000, le=50000)

    @field_validator("embedding_price_per_million_tokens", mode="before")
    @classmethod
    def empty_price_is_unknown(cls, value):
        return None if value == "" else value

    @field_validator("generation_base_url", "embedding_base_url")
    @classmethod
    def validate_base_url(cls, value):
        from urllib.parse import urlsplit

        if not value:
            return value
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "API base URL must be HTTP(S), without embedded credentials, query or fragment"
            )
        return value.rstrip("/")

    def configured(self, kind: str) -> bool:
        return bool(
            getattr(self, f"{kind}_base_url")
            and getattr(self, f"{kind}_api_key").get_secret_value()
            and getattr(self, f"{kind}_model")
        )


@lru_cache
def settings() -> Settings:
    return Settings()
