"""CLAUDE.md rule 4: nothing sample-specific may appear in esko_brief/.

The banned list lives in tests/fixtures/banned_terms.txt (one term per line, # comments allowed).
Matching is case-insensitive substring matching on every line of every esko_brief/**/*.py file.
"""

from pathlib import Path

BANNED_FILE = Path(__file__).parent / "fixtures" / "banned_terms.txt"


def load_banned_terms() -> list[str]:
    terms = []
    for line in BANNED_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            terms.append(line.lower())
    return terms


def find_violations(pkg_dir: Path, terms: list[str]) -> list[str]:
    hits = []
    for path in sorted(pkg_dir.rglob("*.py")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            low = line.lower()
            for term in terms:
                if term in low:
                    hits.append(f"{path.relative_to(pkg_dir.parent)}:{lineno}: '{term}' -> {line.strip()}")
    return hits


def test_banned_list_is_not_empty():
    assert len(load_banned_terms()) >= 5


def test_detector_catches_a_violation(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "bad.py").write_text('NET = "480g"\n', encoding="utf-8")
    assert find_violations(pkg, ["480"])


def test_package_has_no_sample_specific_values(repo_root):
    hits = find_violations(repo_root / "esko_brief", load_banned_terms())
    assert not hits, "Sample-specific values found in esko_brief/:\n" + "\n".join(hits)
