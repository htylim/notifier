"""Apply the numbered SQL migrations in notifier/migrations/ to the journal database.

Each migration is a file named NNNN_name.sql, for example 0001_create_notifications.sql.
The runner applies them in number order and records each one in the
schema_migrations table. To change the schema, add a new file with the next
number. Never edit a file that was released.
"""

import importlib.resources
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from notifier.database import write_transaction
from notifier.errors import JournalSchemaError

MIGRATION_FILE_NAME_PATTERN = re.compile(r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.sql$")

CREATE_LEDGER_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class Migration:
    """One migration file from the package.

    Attributes:
        version: The number from the file name, for example 1.
        name: The rest of the file name, for example "create_notifications".
        sql_text: The SQL in the file.
    """

    version: int
    name: str
    sql_text: str

    @property
    def label(self) -> str:
        """Return the version and name as in the file name, for example "0001_create_notifications"."""
        return f"{self.version:04d}_{self.name}"


def load_known_migrations() -> list[Migration]:
    """Read every migration file in the package, sorted by version.

    Returns:
        The migrations that this notifier version knows.

    Raises:
        ValueError: Two files have the same version. This is a bug in the package.
    """
    migrations_dir = importlib.resources.files("notifier") / "migrations"
    migrations_by_version: dict[int, Migration] = {}
    for migration_file in migrations_dir.iterdir():
        file_name_match = MIGRATION_FILE_NAME_PATTERN.match(migration_file.name)
        if file_name_match is None:
            continue
        version = int(file_name_match["version"])
        if version in migrations_by_version:
            raise ValueError(f"Two migration files have version {version:04d}.")
        migrations_by_version[version] = Migration(
            version=version,
            name=file_name_match["name"],
            sql_text=migration_file.read_text(encoding="utf-8"),
        )
    return [migrations_by_version[version] for version in sorted(migrations_by_version)]


def apply_pending_migrations(connection: sqlite3.Connection) -> list[Migration]:
    """Bring the database schema up to date.

    All steps run in one BEGIN IMMEDIATE transaction. Many CLI processes can
    start at the same time on a new database. The first one takes the lock and
    applies the migrations. The others wait, then see that nothing is pending.
    The list of applied migrations is read inside the lock for this reason.
    SQLite DDL is transactional, so an error rolls back every change.

    Args:
        connection: A connection from connect_to_database().

    Returns:
        The migrations that this call applied. Empty when the schema was current.

    Raises:
        JournalSchemaError: The database has a migration that this version does
            not know. The database is not changed.
    """
    known_migrations = load_known_migrations()
    with write_transaction(connection):
        connection.execute(CREATE_LEDGER_TABLE_SQL)
        applied_names_by_version = _read_applied_migrations(connection)
        _reject_unknown_migrations(applied_names_by_version, known_migrations)
        pending_migrations = [
            migration
            for migration in known_migrations
            if migration.version not in applied_names_by_version
        ]
        for migration in pending_migrations:
            for sql_statement in split_sql_statements(migration.sql_text):
                connection.execute(sql_statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, datetime.now(UTC).isoformat()),
            )
    return pending_migrations


def split_sql_statements(sql_text: str) -> list[str]:
    """Split a SQL script into single statements.

    sqlite3 execute() runs only one statement. executescript() runs many, but it
    commits the open transaction first, and that would break the migration lock.
    sqlite3.complete_statement() uses the SQLite parser rules, so semicolons in
    strings, comments, and triggers do not end a statement.

    Args:
        sql_text: The content of one migration file.

    Returns:
        The statements, in order. Comments before a statement stay with it.

    Raises:
        ValueError: The text ends with an incomplete statement.
    """
    sql_statements = []
    lines_of_current_statement: list[str] = []
    for line in sql_text.splitlines(keepends=True):
        lines_of_current_statement.append(line)
        current_statement = "".join(lines_of_current_statement)
        if sqlite3.complete_statement(current_statement):
            sql_statements.append(current_statement.strip())
            lines_of_current_statement = []
    for leftover_line in lines_of_current_statement:
        stripped_line = leftover_line.strip()
        if stripped_line and not stripped_line.startswith("--"):
            raise ValueError(f"Incomplete SQL statement at the end of the migration: {stripped_line!r}")
    return sql_statements


def _read_applied_migrations(connection: sqlite3.Connection) -> dict[int, str]:
    """Read the migrations that the database has, from the ledger table.

    Args:
        connection: An open connection, inside the migration transaction.

    Returns:
        The migration names by version.
    """
    ledger_rows = connection.execute("SELECT version, name FROM schema_migrations").fetchall()
    return {ledger_row["version"]: ledger_row["name"] for ledger_row in ledger_rows}


def _reject_unknown_migrations(
    applied_names_by_version: dict[int, str],
    known_migrations: list[Migration],
) -> None:
    """Stop if the database has a migration that this notifier version does not know.

    This happens when a newer notifier wrote the database and an older one is
    installed now. The older code must not write to a schema it does not know.

    Args:
        applied_names_by_version: The migrations in the database.
        known_migrations: The migrations in this package.

    Raises:
        JournalSchemaError: A version is unknown, or a version has another name.
    """
    known_names_by_version = {migration.version: migration.name for migration in known_migrations}
    newest_known_label = known_migrations[-1].label if known_migrations else "none"
    for version, applied_name in sorted(applied_names_by_version.items()):
        if known_names_by_version.get(version) != applied_name:
            raise JournalSchemaError(
                f"The journal database has migration {version:04d}_{applied_name}, "
                f"which this notifier version does not know (it knows up to {newest_known_label}). "
                "Another notifier version wrote this database. "
                "Reinstall notifier from main (see the README). The database was not changed."
            )
