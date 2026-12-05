"""Tests for the migration runner: order, idempotency, unknown migrations, and parallel first runs."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from notifier.errors import JournalSchemaError
from notifier.journal import Journal
from notifier.migration_runner import load_known_migrations, split_sql_statements


def read_ledger(journal_file: Path) -> list[tuple[int, str]]:
    """Read (version, name) rows from the migrations ledger."""
    connection = sqlite3.connect(journal_file)
    try:
        return connection.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall()
    finally:
        connection.close()


def test_known_migrations_are_numbered_from_one_without_gaps() -> None:
    known_versions = [migration.version for migration in load_known_migrations()]
    assert known_versions == list(range(1, len(known_versions) + 1))


def test_fresh_database_gets_every_migration(journal_file: Path) -> None:
    with Journal.open(journal_file):
        pass
    known_ledger = [(migration.version, migration.name) for migration in load_known_migrations()]
    assert read_ledger(journal_file) == known_ledger


def test_second_open_applies_nothing(journal_file: Path) -> None:
    with Journal.open(journal_file):
        pass
    ledger_after_first_open = read_ledger(journal_file)
    with Journal.open(journal_file):
        pass
    assert read_ledger(journal_file) == ledger_after_first_open


def test_unknown_migration_stops_and_does_not_change_the_database(journal_file: Path) -> None:
    with Journal.open(journal_file):
        pass
    connection = sqlite3.connect(journal_file)
    connection.execute(
        "INSERT INTO schema_migrations (version, name, applied_at) VALUES (9999, 'from_the_future', 'x')"
    )
    connection.commit()
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.close()
    database_bytes_before = journal_file.read_bytes()

    with pytest.raises(JournalSchemaError, match="9999_from_the_future"):
        Journal.open(journal_file)

    assert journal_file.read_bytes() == database_bytes_before


def test_known_version_with_another_name_is_rejected(journal_file: Path) -> None:
    with Journal.open(journal_file):
        pass
    connection = sqlite3.connect(journal_file)
    connection.execute("UPDATE schema_migrations SET name = 'renamed' WHERE version = 1")
    connection.commit()
    connection.close()

    with pytest.raises(JournalSchemaError, match="0001_renamed"):
        Journal.open(journal_file)


def test_parallel_first_runs_apply_each_migration_once(journal_file: Path) -> None:
    worker_count = 8
    start_together = threading.Barrier(worker_count)

    def open_journal_at_the_same_time(worker_index: int) -> None:
        start_together.wait()
        with Journal.open(journal_file):
            pass

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        for worker_result in executor.map(open_journal_at_the_same_time, range(worker_count)):
            assert worker_result is None

    known_ledger = [(migration.version, migration.name) for migration in load_known_migrations()]
    assert read_ledger(journal_file) == known_ledger


def test_split_sql_statements_keeps_semicolons_in_comments_and_strings() -> None:
    sql_text = (
        "-- first table; with a semicolon in a comment\n"
        "CREATE TABLE a (x TEXT DEFAULT 'semi;colon');\n"
        "\n"
        "CREATE INDEX idx_a ON a (x);\n"
        "-- trailing comment\n"
    )
    sql_statements = split_sql_statements(sql_text)
    assert sql_statements == [
        "-- first table; with a semicolon in a comment\nCREATE TABLE a (x TEXT DEFAULT 'semi;colon');",
        "CREATE INDEX idx_a ON a (x);",
    ]


def test_split_sql_statements_rejects_an_incomplete_statement() -> None:
    with pytest.raises(ValueError, match="Incomplete SQL statement"):
        split_sql_statements("CREATE TABLE a (x TEXT)\n")
