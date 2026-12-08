"""App settings, read from environment variables or backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_prefix="PM_", extra="ignore")

    # Where papers, figures and memory files live.
    data_dir: Path = BACKEND_DIR / "data"
    database_url: str = ""  # default: sqlite file inside data_dir

    # Demo-grade sessions (see PLAN.md §6.0).
    session_secret: str = "dev-only-change-me"
    session_max_age_days: int = 30

    # Skip the login page while developing: PM_DEV_AUTO_LOGIN=demo
    dev_auto_login: str | None = None
    # Enables /api/dev/* routes.
    dev_mode: bool = False
    study_feedback: bool = False

    # Third-party keys keep their usual names (no PM_ prefix).
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    deepseek_api_key: str | None = Field(default=None, validation_alias="DEEPSEEK_API_KEY")
    gemini_api_key: str | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    anthropic_api_key: str | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    s2_api_key: str | None = Field(default=None, validation_alias="S2_API_KEY")

    # Local Chromium fallback for complex SVGs (no external service).
    chromium_svg_max_panels: int = Field(default=100, ge=0, le=500)

    # Use a canned fake LLM (tests / offline demos): PM_LLM_FAKE=1
    llm_fake: bool = False

    # Which PDF parser to use: "docling" (better) or "pymupdf" (fast fallback).
    parser: str = "docling"
    # Which ways of adding a paper are enabled: arxiv | doi | pdf_url | upload.
    # Only arXiv for now (PLAN.md §12.7); the others are implemented but not yet tested enough.
    allowed_sources: list[str] = ["arxiv"]

    # Seconds before a stalled Docling parse is abandoned for the fast parser.
    parse_timeout: float = 300

    # Origins allowed to call the API directly (the Vite dev server proxies /api, so this is a fallback).
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.data_dir / 'papermaxxing.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
