"""Rekordbox support is part of every install: one command, no optional extra to remember."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyrekordbox_is_a_regular_dependency():
    dependencies = PYPROJECT["project"]["dependencies"]
    assert any(d.replace(" ", "").startswith("pyrekordbox") for d in dependencies)


def test_the_old_extra_still_installs():
    """`pip install "skud[rekordbox]"` from older instructions must not fail or warn."""
    assert PYPROJECT["project"]["optional-dependencies"]["rekordbox"] == []


def test_the_docs_give_one_install_command():
    for name in ("README.md", "AGENTS.md", "CONTRIBUTING.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "skud[rekordbox]" not in text, f"{name} still mentions the extra"
        assert "--extra rekordbox" not in text, f"{name} still mentions the extra"
