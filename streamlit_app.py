"""Entry point for hosting (Streamlit Community Cloud, Hugging Face Spaces): `streamlit run streamlit_app.py`.

The host's secrets (Settings -> Secrets) become environment variables before the app reads its settings:

    GEMINI_API_KEY = "..."      # live mode: any email or marked-up PDF works
    LLM_PROVIDER = "gemini"
    LLM_BUDGET_USD = "2.00"     # hard cap on model spend for the hosted copy

Without a key the app runs offline from the committed cache: the samples work, new requests do not.
The key is never shown in the page or logs (see esko_brief/config.py).
"""

from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

SECRETS = ("GEMINI_API_KEY", "LLM_PROVIDER", "LLM_BUDGET_USD", "LLM_MODEL_CLASSIFY", "LLM_MODEL_VISION",
           "LLM_MODEL_REASON")  # fmt: skip


def _secrets_to_env() -> None:
    import streamlit as st
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env", override=False)  # a local .env counts too: real env vars and secrets win

    try:
        secrets = dict(st.secrets)
    except Exception:  # noqa: BLE001 - no secrets file: offline from the cache
        secrets = {}
    for name in SECRETS:
        if name in secrets and name not in os.environ:
            os.environ[name] = str(secrets[name])
    has_key = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    os.environ.setdefault("LLM_PROVIDER", "gemini")
    os.environ.setdefault("OFFLINE", "0" if has_key else "1")


_secrets_to_env()
runpy.run_path(str(ROOT / "esko_brief" / "ui" / "app.py"), run_name="__main__")
