"""Tests for where notifier finds its config and journal."""

from pathlib import Path

import pytest

from notifier.paths import resolve_notifier_paths


def test_notifier_home_holds_both_files(notifier_home: Path) -> None:
    notifier_paths = resolve_notifier_paths()
    assert notifier_paths.config_file == notifier_home / "config.toml"
    assert notifier_paths.journal_file == notifier_home / "journal.db"


def test_default_paths_follow_xdg_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTIFIER_HOME")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    notifier_paths = resolve_notifier_paths()

    assert notifier_paths.config_file == tmp_path / ".config/notifier/config.toml"
    assert notifier_paths.journal_file == tmp_path / ".local/state/notifier/journal.db"


def test_xdg_variables_move_the_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTIFIER_HOME")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    notifier_paths = resolve_notifier_paths()

    assert notifier_paths.config_file == tmp_path / "config/notifier/config.toml"
    assert notifier_paths.journal_file == tmp_path / "state/notifier/journal.db"
