"""Environment-driven settings. Nothing here is settable from the browser."""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .schemas import RunConfig

REPO_ROOT = Path(__file__).resolve().parents[2]


def is_loopback(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class Settings:
    ollama_base_url: str
    small_model: str
    strong_model: str
    data_dir: Path
    benchmarks_dir: Path
    hourly_rate_usd: float | None
    frontend_origins: tuple[str, ...]

    def default_config(self) -> RunConfig:
        return RunConfig(
            small_model=self.small_model,
            strong_model=self.strong_model,
            hourly_rate_usd=self.hourly_rate_usd,
        )


def load_settings() -> Settings:
    env = os.environ
    url = env.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    if urlparse(url).scheme not in {"http", "https"}:
        raise ValueError("OLLAMA_BASE_URL must be an http(s) URL")
    if not is_loopback(url) and env.get("AGENTROI_ALLOW_REMOTE_OLLAMA") != "1":
        raise ValueError(
            "OLLAMA_BASE_URL is not a loopback address. Prompts would leave this machine. "
            "Set AGENTROI_ALLOW_REMOTE_OLLAMA=1 only if that is what you want."
        )
    rate = env.get("AGENTROI_HOURLY_RATE_USD") or None
    port = env.get("FRONTEND_PORT", "3000")
    return Settings(
        ollama_base_url=url,
        small_model=env.get("AGENTROI_SMALL_MODEL", "qwen3:4b-instruct"),
        strong_model=env.get("AGENTROI_STRONG_MODEL", "qwen3:8b"),
        data_dir=Path(env.get("AGENTROI_DATA_DIR", str(REPO_ROOT / ".data"))),
        benchmarks_dir=Path(env.get("AGENTROI_BENCHMARKS_DIR", str(REPO_ROOT / "benchmarks"))),
        hourly_rate_usd=float(rate) if rate else None,
        frontend_origins=(f"http://localhost:{port}", f"http://127.0.0.1:{port}"),
    )
