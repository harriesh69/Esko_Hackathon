from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return REPO_ROOT / "data"


@pytest.fixture(scope="session")
def artwork_path(data_dir: Path) -> Path:
    return data_dir / "artwork.pdf"


@pytest.fixture(scope="session")
def spec_path(data_dir: Path) -> Path:
    return data_dir / "spec.xlsx"


@pytest.fixture(scope="session")
def email_path(data_dir: Path) -> Path:
    return data_dir / "email.txt"
