"""Open SQLite connections that are safe when many CLI processes run at the same time."""

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

BUSY_TIMEOUT_SECONDS = 5.0
WAL_SWITCH_RETRY_DELAY_SECONDS = 0.01


def connect_to_database(database_file: Path) -> sqlite3.Connection:
    """Open the database file, and create it and its directory if needed.

    Settings, and why:
    - isolation_level=None: Python does not start transactions on its own.
      Every write uses write_transaction(), so we control when the lock is held.
    - timeout: when another process holds the write lock, wait up to
      BUSY_TIMEOUT_SECONDS instead of failing at once.
    - WAL journal mode: readers do not block the writer, and the writer does
      not block readers.

    Args:
        database_file: Path to the SQLite file.

    Returns:
        The open connection. Rows come back as sqlite3.Row.
    """
    database_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    connection = sqlite3.connect(
        database_file,
        timeout=BUSY_TIMEOUT_SECONDS,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    _switch_to_wal_journal_mode(connection)
    connection.execute("PRAGMA synchronous = NORMAL")
    return connection


def _switch_to_wal_journal_mode(connection: sqlite3.Connection) -> None:
    """Switch the database to WAL mode, and retry while another process does the same.

    The switch needs an exclusive lock. When two processes open a new database at
    the same time, SQLite can answer "database is locked" at once, without the busy
    timeout, because a wait could cause a deadlock. The mode is stored in the file,
    so this race happens only on the first runs. After that, the pragma changes nothing.

    Args:
        connection: A new connection, with no transaction open.

    Raises:
        sqlite3.OperationalError: The switch still fails after BUSY_TIMEOUT_SECONDS,
            or it fails for another reason.
    """
    retry_deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
    while True:
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as switch_error:
            is_busy_error = switch_error.sqlite_errorcode == sqlite3.SQLITE_BUSY
            if not is_busy_error or time.monotonic() >= retry_deadline:
                raise
            time.sleep(WAL_SWITCH_RETRY_DELAY_SECONDS)


@contextmanager
def write_transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Run the block inside BEGIN IMMEDIATE ... COMMIT, and roll back on any error.

    BEGIN IMMEDIATE takes the write lock at the start. A plain BEGIN takes it
    only at the first write, and two processes that read first can then fail
    with "database is locked" instead of waiting.

    Never call the network inside this block: other processes wait for the lock.

    Args:
        connection: A connection from connect_to_database().

    Yields:
        Nothing. Run the statements on the same connection.
    """
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")
