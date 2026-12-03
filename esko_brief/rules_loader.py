"""Load YAML rule files from rules/ (cached)."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import yaml

from esko_brief.config import REPO_ROOT

RULES_DIR = REPO_ROOT / "rules"


@cache
def load_rules(name: str, rules_dir: Path = RULES_DIR) -> dict[str, Any]:
    path = rules_dir / name
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)
