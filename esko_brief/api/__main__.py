"""Run the web app: `python -m esko_brief.api [--port 8000] [--host 127.0.0.1]`, then open the printed address.

Live with GEMINI_API_KEY in .env; without a key it runs offline from the cache (the samples work).
"""

from __future__ import annotations

import argparse
import os

from dotenv import load_dotenv

from esko_brief.config import REPO_ROOT


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m esko_brief.api")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args()
    load_dotenv(REPO_ROOT / ".env", override=False)
    os.environ.setdefault("LLM_PROVIDER", "gemini")
    os.environ.setdefault("OFFLINE", "0" if os.environ.get("GEMINI_API_KEY", "").strip() else "1")
    import uvicorn

    print(
        f"Revision brief: open http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}"
    )
    uvicorn.run("esko_brief.api.app:app", host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
