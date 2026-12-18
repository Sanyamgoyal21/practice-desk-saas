"""Application settings. Everything is driven by environment variables (see .env.example)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # Root .env (shared with docker compose) first, then backend/.env overrides; real env vars win over both.
    model_config = SettingsConfigDict(env_file=(str(_ROOT_ENV), ".env"), env_file_encoding="utf-8", extra="ignore")

    # --- core ---
    app_name: str = "Practice Desk"
    environment: str = "development"  # development | test | production
    database_url: str = "sqlite:///./data/practice_desk.db"
    # Optional separate URL for migrations (e.g. Supabase session pooler :5432); defaults to database_url.
    direct_url: str = ""
    db_pool_size: int = 5
    db_max_overflow: int = 5
    data_dir: Path = Path("./data")
    cors_origins: str = "http://localhost:5173"
    frontend_dist: Path | None = None  # when set, the API also serves the built SPA

    # --- auth ---
    jwt_secret: str = "change-me-in-env"  # MUST be overridden outside development
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    cookie_secure: bool = False

    # --- upload limits ---
    max_upload_mb: int = 20
    max_pdf_pages: int = 100
    max_pdfs_per_client: int = 50
    max_files_per_batch: int = 20
    max_image_pixels: int = 40_000_000

    # --- processing ---
    ocr_provider: str = "rapidocr"  # rapidocr | none
    ocr_dpi: int = 150
    ocr_low_confidence: float = 0.80
    native_text_min_chars: int = 25
    worker_poll_seconds: float = 1.0
    job_lease_seconds: int = 300
    job_max_attempts: int = 3
    job_backoff_base_seconds: float = 2.0
    max_running_jobs_per_firm: int = 2
    worker_concurrency: int = 1
    enable_fault_injection: bool = True  # lets admins simulate a transient failure (demo/eval)
    run_worker_in_api: bool = False  # single-container free-tier mode

    # --- retrieval ---
    embedding_provider: str = "fastembed"  # fastembed | hash
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_provider: str = "cross_encoder"  # cross_encoder | lexical | none
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    retrieval_top_k: int = 8
    cache_ttl_seconds: int = 3600
    cache_max_entries_per_client: int = 200
    model_cache_dir: Path | None = None

    # --- answer generation ---
    llm_provider: str = "extractive"  # extractive | sarvam | anthropic
    llm_model: str = ""
    sarvam_api_key: str = ""
    anthropic_api_key: str = ""
    llm_timeout_seconds: float = 30.0

    # --- demo seed ---
    seed_demo: bool = False
    demo_password: str = ""  # only used by the seed script; never committed

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def pages_dir(self) -> Path:
        return self.data_dir / "pages"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.files_dir.mkdir(parents=True, exist_ok=True)
    s.pages_dir.mkdir(parents=True, exist_ok=True)
    if s.environment == "production" and (s.jwt_secret == "change-me-in-env" or len(s.jwt_secret) < 32):
        raise RuntimeError("JWT_SECRET must be set to a random value of at least 32 characters in production")
    return s
