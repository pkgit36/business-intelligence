"""Environment configuration for Milestone 2 invoice extraction."""

from __future__ import annotations

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or ``.env``."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.8-flash", validation_alias="GEMINI_MODEL")
    max_input_chars: int = Field(default=500_000, validation_alias="MAX_INPUT_CHARS")
    validation_tolerance: str = Field(default="0.01", validation_alias="VALIDATION_TOLERANCE")

    def require_api_key(self) -> str:
        """Return the Gemini API key only when an extraction operation is requested."""

        if self.gemini_api_key is None:
            raise MissingGeminiAPIKeyError(
                "GEMINI_API_KEY is not configured. Set it in the environment or .env file."
            )
        value = self.gemini_api_key.get_secret_value()
        if not value or not value.strip() or value == "replace_me":
            raise MissingGeminiAPIKeyError(
                "GEMINI_API_KEY is not configured. Set it in the environment or .env file."
            )
        return value


class MissingGeminiAPIKeyError(RuntimeError):
    """Raised only when Gemini extraction is requested without a key."""
