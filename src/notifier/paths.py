"""Find where notifier keeps its config file and its journal database."""

import os
from dataclasses import dataclass
from pathlib import Path

NOTIFIER_HOME_ENV_VAR = "NOTIFIER_HOME"
CONFIG_FILE_NAME = "config.toml"
JOURNAL_FILE_NAME = "journal.db"


@dataclass(frozen=True)
class NotifierPaths:
    """Locations of the files that notifier reads and writes.

    Attributes:
        config_file: The TOML config file. The user edits it by hand.
        journal_file: The SQLite journal database.
    """

    config_file: Path
    journal_file: Path


def resolve_notifier_paths() -> NotifierPaths:
    """Return the config and journal locations for this process.

    If NOTIFIER_HOME is set, both files go in that directory. Tests use it,
    so that they never touch the real files. Otherwise the XDG base
    directories apply: ~/.config/notifier/config.toml and
    ~/.local/state/notifier/journal.db.

    Returns:
        The resolved paths. This function does not create directories.
    """
    notifier_home = os.environ.get(NOTIFIER_HOME_ENV_VAR)
    if notifier_home:
        notifier_home_dir = Path(notifier_home).expanduser()
        return NotifierPaths(
            config_file=notifier_home_dir / CONFIG_FILE_NAME,
            journal_file=notifier_home_dir / JOURNAL_FILE_NAME,
        )
    config_dir = _xdg_base_dir("XDG_CONFIG_HOME", ".config") / "notifier"
    state_dir = _xdg_base_dir("XDG_STATE_HOME", ".local/state") / "notifier"
    return NotifierPaths(
        config_file=config_dir / CONFIG_FILE_NAME,
        journal_file=state_dir / JOURNAL_FILE_NAME,
    )


def _xdg_base_dir(env_var_name: str, default_dir_in_home: str) -> Path:
    """Return an XDG base directory.

    Args:
        env_var_name: The XDG variable, for example "XDG_CONFIG_HOME".
        default_dir_in_home: The directory to use when the variable is not set,
            relative to the home directory.

    Returns:
        The directory from the variable, or the default in the home directory.
    """
    configured_dir = os.environ.get(env_var_name)
    if configured_dir:
        return Path(configured_dir)
    return Path.home() / default_dir_in_home
