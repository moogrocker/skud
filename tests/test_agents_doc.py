"""AGENTS.md describes the app to coding agents: it must not fall behind the code."""
import dataclasses
import re
import sys
from pathlib import Path

import pytest

from skud import cli, db
from skud.config import Config
from skud.tui.screens import MainScreen

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def subcommands(monkeypatch, capsys) -> list[str]:
    monkeypatch.setattr(sys, "argv", ["skud", "--help"])
    with pytest.raises(SystemExit):
        cli.main()
    usage = capsys.readouterr().out
    return re.search(r"\{([a-z\-,]+)\}", usage).group(1).split(",")


def test_every_command_is_described(monkeypatch, capsys):
    """Each command name must appear in a code span: `skud name ...` or `name ...`."""
    def described(name: str) -> bool:
        return re.search(rf"`(skud )?{re.escape(name)}(?![\w-])", DOC) is not None
    missing = [name for name in subcommands(monkeypatch, capsys) if not described(name)]
    assert not missing, f"commands missing from AGENTS.md: {missing}"


def test_every_setting_is_described():
    missing = [f.name for f in dataclasses.fields(Config) if f"`{f.name}`" not in DOC]
    assert not missing, f"settings missing from AGENTS.md: {missing}"


def test_every_source_file_is_in_the_map():
    files = [p.relative_to(ROOT).as_posix() for p in (ROOT / "skud").rglob("*.py")
             if p.name != "__init__.py" and "__pycache__" not in p.parts]
    missing = [f for f in files if Path(f).name not in DOC and f not in DOC]
    assert not missing, f"files missing from the map in AGENTS.md: {missing}"


def test_every_main_screen_key_is_in_the_key_table():
    table = DOC[DOC.index("Main screen keys"):]
    table = table[:table.index("## Tests")]
    keys = {b.key for b in MainScreen.BINDINGS}
    names = {"question_mark": "?", "slash": "/"}
    missing = [k for k in keys
               if not re.search(rf"^\|[^|\n]*`{re.escape(names.get(k, k))}`[^|\n]*\|", table, re.M)]
    assert not missing, f"keys missing from the key table in AGENTS.md: {missing}"


def test_the_schema_version_is_current():
    assert f"schema version {len(db._MIGRATIONS)}" in DOC.replace("**", "")


def test_claude_md_points_to_it():
    assert "@AGENTS.md" in (ROOT / "CLAUDE.md").read_text(encoding="utf-8")


def test_it_holds_no_personal_data():
    """No home folder of a real user, and no e-mail address other than GitHub's no-reply ones."""
    assert not re.search(r"/Users/[A-Za-z0-9._-]+/", DOC) and not re.search(r"/home/[A-Za-z0-9._-]+/", DOC)
    addresses = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", DOC)
    assert all(a.endswith("users.noreply.github.com") or a.endswith("example.com") for a in addresses), addresses
