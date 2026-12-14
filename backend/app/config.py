from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings parsed from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str
    GEMINI_API_KEY: str
    STRIPE_SECRET_KEY: str
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_CONNECT_WEBHOOK_SECRET: str = ""
    STRIPE_CONNECT_CLIENT_ID: str = ""
    STRIPE_CONNECT_REDIRECT_URI: str = ""
    STRIPE_PLATFORM_PRICE_ID: str = ""
    FRONTEND_APP_URL: str = "http://localhost:3000"
    SESSION_SECRET: str
    SIGNING_SECRET_ENCRYPTION_KEY: str = ""
    CUSTOMER_SIGNATURE_MAX_TTL_SECONDS: int = 3600
    ENVIRONMENT: str = "development"
    RATE_LIMIT_ENABLED: bool = True
    SESSION_RATE_LIMIT: str = "30/minute"
    WORKSPACE_RATE_LIMIT: str = "10/minute"
    CLERK_JWT_KEY: str = ""
    CLERK_JWKS_URL: str = ""
    CLERK_ISSUER: str = ""
    CLERK_AUTHORIZED_PARTIES: str = ""
    CORS_ALLOWED_ORIGINS: str = (
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:5500,http://127.0.0.1:5500,"
        "http://localhost:8000,http://127.0.0.1:8000"
    )

    @property
    def parsed_cors_origins(self) -> list[str]:
        """Split the comma-separated CORS origins string into a list."""
        return [origin.strip() for origin in self.CORS_ALLOWED_ORIGINS.split(",") if origin.strip()]

    @property
    def parsed_clerk_authorized_parties(self) -> list[str]:
        """Split optional comma-separated Clerk authorized party (azp) origins."""
        return [
            party.strip()
            for party in self.CLERK_AUTHORIZED_PARTIES.split(",")
            if party.strip()
        ]


settings = Settings()  # type: ignore[call-arg]
