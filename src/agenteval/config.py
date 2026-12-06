"""Settings, read from the process environment. Every variable has a local default."""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = "postgresql+psycopg://aes:aes@127.0.0.1:54329/aes"
DEFAULT_CORS_ORIGINS = "http://127.0.0.1:5173,http://localhost:5173"  # the web app in development
DEFAULT_ALLOWED_HOSTS = "127.0.0.1,localhost"  # names the API answers to; anything else is another site


@dataclass(frozen=True)
class Settings:
    database_url: str
    data_dir: Path
    repo_root: Path
    harbor_bin: Path
    worker_concurrency: int
    cors_origins: tuple[str, ...]
    allowed_hosts: tuple[str, ...]
    paid_calls_approved: bool  # off unless AES_PAID_CALLS_APPROVED=1: nothing that costs money starts
    paid_calls_cap_usd: Decimal | None  # AES_PAID_CALLS_CAP_USD: the amount that approval covers

    @property
    def task_store(self) -> Path:
        """Immutable copies of imported tasks, one folder per task digest."""
        return self.data_dir / "tasks"

    @property
    def repo_store(self) -> Path:
        """Read-only mirrors of imported repositories, one bare repository per name."""
        return self.data_dir / "repos"

    @property
    def benchmark_dir(self) -> Path:
        """The benchmark whose specs the builder page lists: specs/, tasks/ and its source repositories."""
        return self.repo_root / "demo"

    @property
    def jobs_dir(self) -> Path:
        """Harbor's output: one folder per attempt try."""
        return self.data_dir / "jobs"

    @property
    def artifact_store(self) -> Path:
        """Redacted evidence of ended attempts. The only place the API reads evidence from."""
        return self.data_dir / "artifacts"


def _amount(value: str | None) -> Decimal | None:
    """A positive amount of dollars, or None: an amount that cannot be read approves nothing."""
    try:
        amount = Decimal(value or "")
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount > 0 else None


@lru_cache
def get_settings() -> Settings:
    env = os.environ
    data_dir = Path(env.get("AES_DATA_DIR", ".data"))
    return Settings(
        database_url=env.get("AES_DATABASE_URL", DEFAULT_DATABASE_URL),
        data_dir=data_dir if data_dir.is_absolute() else REPO_ROOT / data_dir,
        repo_root=REPO_ROOT,
        harbor_bin=Path(env.get("AES_HARBOR_BIN", REPO_ROOT / ".tools/harbor/bin/harbor")),
        worker_concurrency=int(env.get("AES_WORKER_CONCURRENCY", "2")),
        cors_origins=tuple(
            o.strip() for o in env.get("AES_CORS_ORIGINS", DEFAULT_CORS_ORIGINS).split(",") if o.strip()
        ),
        allowed_hosts=tuple(
            h.strip() for h in env.get("AES_ALLOWED_HOSTS", DEFAULT_ALLOWED_HOSTS).split(",") if h.strip()
        ),
        paid_calls_approved=env.get("AES_PAID_CALLS_APPROVED") == "1",
        paid_calls_cap_usd=_amount(env.get("AES_PAID_CALLS_CAP_USD")),
    )
