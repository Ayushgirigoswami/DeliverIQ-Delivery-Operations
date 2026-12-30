"""Application settings loaded from environment variables."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    def __init__(self) -> None:
        self.APP_NAME: str = os.getenv("APP_NAME", "DeliverIQ")
        self.APP_ENV: str = os.getenv("APP_ENV", "development")
        self.SECRET_KEY: str = os.getenv(
            "SECRET_KEY", "deliveriq-dev-secret-change-in-production-9f8e7d6c5b4a"
        )
        self.ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "720"))
        self.ALGORITHM: str = "HS256"

        self.DATABASE_URL: str = os.getenv(
            "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'deliveriq.db').as_posix()}"
        )

        self.WORKER_ENABLED: bool = os.getenv("WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}
        self.WORKER_INTERVAL_SECONDS: int = int(os.getenv("WORKER_INTERVAL_SECONDS", "30"))

        self.MODEL_DIR: str = os.getenv("MODEL_DIR", str(BASE_DIR / "models"))
        self.DATASET_PATH: str = os.getenv("DATASET_PATH", str(BASE_DIR / "Zomato Dataset.csv"))
        self.CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "*")

        # Rate limit for inbound webhook / integration endpoints (requests per minute per API key)
        self.WEBHOOK_RATE_LIMIT_PER_MIN: int = int(os.getenv("WEBHOOK_RATE_LIMIT_PER_MIN", "60"))

    @property
    def cors_origins_list(self) -> list[str]:
        if self.CORS_ORIGINS.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")


settings = Settings()

