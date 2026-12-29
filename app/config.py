"""Environment configuration for Milestone 2 invoice extraction."""

from __future__ import annotations
from decimal import Decimal

from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or ``.env``."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.8-flash", validation_alias="GEMINI_MODEL")
    max_input_chars: int = Field(default=500_000, gt=0, validation_alias="MAX_INPUT_CHARS")
    validation_tolerance: Decimal = Field(default=Decimal("0.01"), validation_alias="VALIDATION_TOLERANCE")
    database_url: SecretStr = Field(
        default=SecretStr("postgresql+psycopg://app_user:password@localhost:5432/business_intelligence"),
        validation_alias="DATABASE_URL",
    )
    storage_root: Path = Field(default=Path("./data/uploads"), validation_alias="STORAGE_ROOT")
    max_upload_bytes: int = Field(default=20_971_520, gt=0, validation_alias="MAX_UPLOAD_BYTES")

    @field_validator("validation_tolerance")
    @classmethod
    def tolerance_must_be_finite_nonnegative(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0:
            raise ValueError("VALIDATION_TOLERANCE must be a finite non-negative decimal")
        return value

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
