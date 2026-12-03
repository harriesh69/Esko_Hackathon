"""Project settings loaded from the environment / .env.

API keys are kept as SecretStr so they never appear in repr(), logs or error messages.
Use has_api_key() to check for a key; never print the key itself.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, SecretStr

REPO_ROOT = Path(__file__).resolve().parent.parent

_TRUTHY = {"1", "true", "yes", "on"}

# Default model per provider and task, used when LLM_MODEL_<TASK> is not set.
DEFAULT_MODELS = {
    "anthropic": {
        "classify": "claude-sonnet-5-5",
        "vision": "claude-sonnet-5-5",
        "reason": "claude-opus-5-5",
    },
    "gemini": {
        "classify": "gemini-3.8-flash",
        "vision": "gemini-3.8-flash",
        "reason": "gemini-3.8-flash",
    },
    "openai": {},
}


def parse_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUTHY


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    llm_provider: Literal["anthropic", "openai", "gemini"] = "anthropic"
    llm_model_classify: str | None = None
    llm_model_vision: str | None = None
    llm_model_reason: str | None = None
    llm_budget_usd: float = 1.0
    offline: bool = False
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    data_dir: Path = REPO_ROOT / "data"
    out_dir: Path = REPO_ROOT / "data" / "out"
    cache_dir: Path = REPO_ROOT / "cache" / "llm"
    rules_dir: Path = REPO_ROOT / "rules"

    def model_for(self, task: str) -> str | None:
        """Model for 'classify' | 'vision' | 'reason': the env override, else the provider default."""
        return getattr(self, f"llm_model_{task}") or DEFAULT_MODELS[self.llm_provider].get(task)

    def api_key(self) -> SecretStr | None:
        return getattr(self, f"{self.llm_provider}_api_key")

    def has_api_key(self) -> bool:
        key = self.api_key()
        return key is not None and bool(key.get_secret_value())


def _secret(name: str) -> SecretStr | None:
    value = os.environ.get(name, "").strip()
    return SecretStr(value) if value else None


def settings_from_env(env_file: Path | None = REPO_ROOT / ".env") -> Settings:
    """Build Settings from os.environ, after loading env_file (real env vars win)."""
    if env_file is not None and env_file.exists():
        load_dotenv(env_file, override=False)
    return Settings(
        llm_provider=(os.environ.get("LLM_PROVIDER") or "anthropic").strip().lower(),
        **{
            key: os.environ[env].strip()
            for key, env in (
                ("llm_model_classify", "LLM_MODEL_CLASSIFY"),
                ("llm_model_vision", "LLM_MODEL_VISION"),
                ("llm_model_reason", "LLM_MODEL_REASON"),
            )
            if os.environ.get(env, "").strip()
        },
        llm_budget_usd=float(os.environ.get("LLM_BUDGET_USD") or 1.0),
        offline=parse_bool(os.environ.get("OFFLINE")),
        anthropic_api_key=_secret("ANTHROPIC_API_KEY"),
        openai_api_key=_secret("OPENAI_API_KEY"),
        gemini_api_key=_secret("GEMINI_API_KEY") or _secret("GOOGLE_API_KEY"),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return settings_from_env()
