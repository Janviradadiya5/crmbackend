from typing import List, Union
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator


class Settings(BaseSettings):
    PROJECT_NAME: str = "CRM SaaS"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"  # development | production

    # ── Security ──────────────────────────────────────────────────────────────
    SECRET_KEY: str = "super_secret_key_change_in_production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 8   # 8 hours
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30           # 30 days

    # ── CORS ──────────────────────────────────────────────────────────────────
    BACKEND_CORS_ORIGINS: List[str] = ["*"]  # Allow all origins for development

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> Union[List[str], str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    # ── PostgreSQL ─────────────────────────────────────────────────────────────
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_USER: str = "crm_user"
    POSTGRES_PASSWORD: str = "crm_password"
    POSTGRES_DB: str = "crm_db"
    POSTGRES_PORT: str = "5432"

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # ── Redis ─────────────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://localhost:6379/0"

    # Redis DB indexes — keep different concerns on separate DBs
    REDIS_DB_TASKIQ: int = 0       # TaskIQ message queue
    REDIS_DB_TOKEN_BLACKLIST: int = 1  # Revoked JWT jti values
    REDIS_DB_RATE_LIMIT: int = 2   # SlowAPI counters

    @property
    def REDIS_BLACKLIST_URL(self) -> str:
        base = self.REDIS_URL.rsplit("/", 1)[0]
        return f"{base}/{self.REDIS_DB_TOKEN_BLACKLIST}"

    @property
    def REDIS_RATE_LIMIT_URL(self) -> str:
        base = self.REDIS_URL.rsplit("/", 1)[0]
        return f"{base}/{self.REDIS_DB_RATE_LIMIT}"

    # ── MinIO (File Storage) ───────────────────────────────────────────────────
    MINIO_ENDPOINT: str = "minio:9000"  # Docker service name for internal container communication
    MINIO_PUBLIC_ENDPOINT: str = "http://host.docker.internal:9000"  # Host-accessible URL (works from both container and browser)
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_SECURE: bool = False
    
    # File upload limits
    MAX_FILE_SIZE_MB: int = 50  # Maximum file size in MB (imports can be large)
    ALLOWED_MIME_TYPES: List[str] = [
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "application/pdf",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "text/plain",
        "text/csv",
        "application/zip",
    ]

    # ── Gotenberg (PDF Generation) ─────────────────────────────────────────────
    GOTENBERG_URL: str = "http://localhost:3000"

    # ── SMTP (Email) ───────────────────────────────────────────────────────────
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "noreply@crm.local"
    SMTP_TLS: bool = True
    FRONTEND_URL: str = "http://localhost:5173"

    # ── OAuth2 (Google & Microsoft) ────────────────────────────────────────────
    GOOGLE_OAUTH_CLIENT_ID: str = ""
    GOOGLE_OAUTH_CLIENT_SECRET: str = ""
    MICROSOFT_OAUTH_CLIENT_ID: str = ""
    MICROSOFT_OAUTH_CLIENT_SECRET: str = ""

    # ── Sentry ────────────────────────────────────────────────────────────────
    SENTRY_DSN: str | None = None

    # ── OpenTelemetry ─────────────────────────────────────────────────────────
    OTEL_ENABLED: bool = False
    # OTLP gRPC collector endpoint (e.g. http://otel-collector:4317)
    OTEL_EXPORTER_OTLP_ENDPOINT: str = "http://localhost:4317"
    OTEL_SERVICE_NAME: str = "crm-backend"

    # ── Per-Endpoint Rate Limits (requests / window) ──────────────────────────
    RATE_LIMIT_LOGIN: str = "10/minute"        # Brute-force protection on login
    RATE_LIMIT_REGISTER: str = "5/minute"      # Prevent tenant spam
    RATE_LIMIT_FORGOT_PASSWORD: str = "5/minute"
    RATE_LIMIT_DEFAULT: str = "200/minute"     # General API endpoints
    RATE_LIMIT_EXPORT: str = "10/minute"       # CSV export — heavy queries
    RATE_LIMIT_WEBHOOK: str = "30/minute"      # Public webhook — API-key auth

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True)


settings = Settings()
