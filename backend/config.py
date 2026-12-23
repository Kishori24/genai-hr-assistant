from typing import List

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "sqlite:///./genai_hr.db"
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "genai_user"
    DB_PASSWORD: str = "change_me"
    DB_NAME: str = "genai_hr_db"

    # LLM Configuration
    ORG_SETUP_DIGEST: str = ""
    ORG_SETUP_EXPIRES: int = 0
    GROQ_API_KEY: str = ""
    LLM_PROVIDER: str = "openai"
    LLM_MODEL: str = "gpt-4o-mini"
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    ENTERPRISE_AI_URL: str = ""
    ENTERPRISE_AI_KEY: str = ""
    LOCAL_AI_TOKEN: str = ""

    # JWT Configuration
    JWT_SECRET_KEY: str = "local-development-secret-change-before-sharing"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_HOURS: int = 24

    # Server Configuration
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    API_BASE_URL: str = "http://localhost:8000"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    # CORS Configuration
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "https://genai-hr-assistant-web.vercel.app",
    ]
    CORS_ALLOW_CREDENTIALS: bool = True
    CORS_ALLOW_METHODS: List[str] = ["*"]
    CORS_ALLOW_HEADERS: List[str] = ["*"]

    # Interview Configuration
    MAX_INTERVIEW_DURATION_MINUTES: int = 60
    MAX_QUESTIONS_PER_SESSION: int = 10
    MIN_QUESTION_LENGTH: int = 10
    MAX_QUESTION_LENGTH: int = 500

    # File Upload Configuration
    MAX_UPLOAD_SIZE_MB: int = 10
    ALLOWED_FILE_TYPES: List[str] = ["pdf", "doc", "docx", "txt"]
    UPLOAD_DIRECTORY: str = "./uploads"

    # Logging Configuration
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = "./logs/app.log"

    # Redis Configuration
    REDIS_URL: str = "redis://localhost:6379/0"

    # Email & Password Reset Configuration
    FRONTEND_URL: str = "https://genai-hr-assistant-web.vercel.app"
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 30
    EMAIL_PROVIDER: str = ""
    EMAIL_FROM: str = ""
    SMTP_SERVER: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True
    RESEND_API_KEY: str = ""
    ADMIN_EMAIL: str = "admin@genai-hr.com"

    # External Calendar & Video Meeting Integrations (official OAuth APIs)
    MEETING_TOKEN_ENCRYPTION_KEY: str = ""
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""
    MICROSOFT_CLIENT_ID: str = ""
    MICROSOFT_CLIENT_SECRET: str = ""
    MICROSOFT_TENANT_ID: str = "common"
    MICROSOFT_REDIRECT_URI: str = ""
    ZOOM_CLIENT_ID: str = ""
    ZOOM_CLIENT_SECRET: str = ""
    ZOOM_REDIRECT_URI: str = ""

    model_config = SettingsConfigDict(
        env_file=".env", case_sensitive=True, extra="ignore"
    )

    @model_validator(mode="after")
    def validate_production_settings(self):
        from urllib.parse import urlparse

        provider = self.LLM_PROVIDER.lower()
        if provider not in {
            "openai",
            "anthropic",
            "gemini",
            "enterprise",
            "local",
            "groq",
        }:
            raise ValueError("Unsupported LLM_PROVIDER")
        if provider == "local" and (
            self.ENVIRONMENT.lower() != "development" or len(self.LOCAL_AI_TOKEN) < 32
        ):
            raise ValueError("Local inference requires the development launcher")
        if provider == "enterprise":
            url = urlparse(self.ENTERPRISE_AI_URL)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.query
                or url.fragment
                or url.hostname in {"localhost", "127.0.0.1", "::1"}
            ):
                raise ValueError(
                    "Configure an approved enterprise HTTPS inference endpoint"
                )
        if self.EMAIL_PROVIDER.strip().lower() not in {"", "auto", "smtp", "resend"}:
            raise ValueError("EMAIL_PROVIDER must be empty, auto, smtp, or resend")
        if not (5 <= self.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES <= 120):
            raise ValueError(
                "PASSWORD_RESET_TOKEN_EXPIRE_MINUTES must be between 5 and 120"
            )

        frontend = self.FRONTEND_URL.strip().rstrip("/")
        parsed = urlparse(frontend)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "FRONTEND_URL must be an origin URL such as https://genai-hr-assistant-web.vercel.app"
            )
        self.FRONTEND_URL = frontend

        if self.ENVIRONMENT.lower() == "production":
            if self.DATABASE_URL.startswith("sqlite"):
                raise ValueError(
                    "DATABASE_URL must use a persistent database in production"
                )
            if (
                self.JWT_SECRET_KEY == "local-development-secret-change-before-sharing"
                or len(self.JWT_SECRET_KEY) < 32
            ):
                raise ValueError(
                    "JWT_SECRET_KEY must be a unique secret of at least 32 characters in production"
                )
            if self.DEBUG:
                raise ValueError("DEBUG must be false in production")
            if not self.CORS_ORIGINS or any(
                "localhost" in origin or "127.0.0.1" in origin
                for origin in self.CORS_ORIGINS
            ):
                raise ValueError(
                    "Production CORS_ORIGINS must contain only public frontend origins"
                )
            if parsed.scheme != "https" or parsed.hostname in {
                "localhost",
                "127.0.0.1",
            }:
                raise ValueError(
                    "Production FRONTEND_URL must be a public https:// origin"
                )
            if not self.SMTP_USE_TLS:
                raise ValueError("SMTP_USE_TLS must be true in production")
        return self


def _load_settings():
    import os

    # The demo runs with an allowlisted environment and a disposable database.
    if os.environ.get("LLM_PROVIDER", "").lower() == "local":
        return Settings(_env_file=None)
    return Settings()


settings = _load_settings()


def sqlalchemy_database_url(url: str) -> str:
    """Use the PostgreSQL DBAPI installed by this project."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url
