"""The journal: a SQLite record of every notification and its outcome."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from notifier.database import connect_to_database, write_transaction
from notifier.migration_runner import apply_pending_migrations
from notifier.status import NotificationStatus

NOTIFICATION_COLUMNS_SQL = (
    "notification_id, created_at, updated_at, channel_name, source, status, content_json, delivery_json"
)


@dataclass(frozen=True)
class NotificationRecord:
    """One notification as the journal stores it.

    Attributes:
        notification_id: The notification number.
        created_at: ISO 8601 UTC time when the row was created.
        updated_at: ISO 8601 UTC time of the last status change.
        channel_name: The configured channel name, for example "slack".
        source: The project or thread that sent it, or None.
        status: The current status.
        title: The title that was sent.
        message: The message that was sent.
        delivery_details: What happened: channel_type, http_status,
            response_body, error. Keys are present only when known.
    """

    notification_id: int
    created_at: str
    updated_at: str
    channel_name: str
    source: str | None
    status: NotificationStatus
    title: str
    message: str
    delivery_details: dict[str, Any]

    def to_json_dict(self) -> dict[str, Any]:
        """Return the record as a JSON-ready dict, for `notifier log --json`."""
        return {
            "notification_id": self.notification_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "channel_name": self.channel_name,
            "source": self.source,
            "status": str(self.status),
            "title": self.title,
            "message": self.message,
            "delivery": self.delivery_details,
        }


class Journal:
    """Read and write notification records.

    Use it as a context manager, so the connection closes:

        with Journal.open(journal_file) as journal:
            journal.list_recent(limit=10)
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Wrap an open connection with an up-to-date schema.

        Args:
            connection: A connection from connect_to_database(), after migrations.
        """
        self._connection = connection

    @classmethod
    def open(cls, journal_file: Path) -> Self:
        """Open the journal database and apply pending migrations.

        Args:
            journal_file: Path to the SQLite file. It is created if needed.

        Returns:
            The open journal.

        Raises:
            JournalSchemaError: The database has an unknown migration.
            sqlite3.Error: The database cannot be opened or migrated.
        """
        connection = connect_to_database(journal_file)
        try:
            apply_pending_migrations(connection)
        except BaseException:
            connection.close()
            raise
        return cls(connection)

    def __enter__(self) -> Self:
        """Return the journal itself."""
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the connection."""
        self._connection.close()

    def record_sending(
        self,
        channel_name: str,
        channel_type: str,
        source: str | None,
        title: str,
        message: str,
    ) -> int:
        """Insert a new notification with status SENDING, and commit.

        Args:
            channel_name: The configured channel name.
            channel_type: The channel type, kept in delivery_json.
            source: The project or thread that sends it, or None.
            title: The title to send.
            message: The message to send.

        Returns:
            The new notification number.
        """
        now = _utc_now_text()
        with write_transaction(self._connection):
            cursor = self._connection.execute(
                "INSERT INTO notifications "
                "(created_at, updated_at, channel_name, source, status, content_json, delivery_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    now,
                    now,
                    channel_name,
                    source,
                    str(NotificationStatus.SENDING),
                    json.dumps({"title": title, "message": message}),
                    json.dumps({"channel_type": channel_type}),
                ),
            )
        return cursor.lastrowid

    def record_result(
        self,
        notification_id: int,
        status: NotificationStatus,
        delivery_details: dict[str, Any],
    ) -> None:
        """Set the final status and delivery details of a notification, and commit.

        Args:
            notification_id: The notification number from record_sending().
            status: The final status.
            delivery_details: The full delivery details. They replace the old ones.
        """
        with write_transaction(self._connection):
            self._connection.execute(
                "UPDATE notifications SET status = ?, updated_at = ?, delivery_json = ? "
                "WHERE notification_id = ?",
                (str(status), _utc_now_text(), json.dumps(delivery_details), notification_id),
            )

    def get(self, notification_id: int) -> NotificationRecord | None:
        """Read one notification.

        Args:
            notification_id: The notification number.

        Returns:
            The record, or None when the number does not exist.
        """
        notification_row = self._connection.execute(
            f"SELECT {NOTIFICATION_COLUMNS_SQL} FROM notifications WHERE notification_id = ?",
            (notification_id,),
        ).fetchone()
        if notification_row is None:
            return None
        return _record_from_row(notification_row)

    def list_recent(
        self,
        limit: int,
        status: NotificationStatus | None = None,
        source: str | None = None,
    ) -> list[NotificationRecord]:
        """Read the newest notifications, newest first.

        Args:
            limit: The maximum number of records.
            status: Return only records with this status, when given.
            source: Return only records with exactly this source, when given.

        Returns:
            The matching records.
        """
        where_conditions = []
        query_parameters: list[Any] = []
        if status is not None:
            where_conditions.append("status = ?")
            query_parameters.append(str(status))
        if source is not None:
            where_conditions.append("source = ?")
            query_parameters.append(source)
        where_sql = ""
        if where_conditions:
            where_sql = "WHERE " + " AND ".join(where_conditions)
        query_parameters.append(limit)
        notification_rows = self._connection.execute(
            f"SELECT {NOTIFICATION_COLUMNS_SQL} FROM notifications {where_sql} "
            "ORDER BY notification_id DESC LIMIT ?",
            query_parameters,
        ).fetchall()
        return [_record_from_row(notification_row) for notification_row in notification_rows]


def _record_from_row(notification_row: sqlite3.Row) -> NotificationRecord:
    """Build a record from a notifications row, and unpack the JSON columns.

    Args:
        notification_row: A row with the NOTIFICATION_COLUMNS_SQL columns.

    Returns:
        The record.
    """
    content = json.loads(notification_row["content_json"])
    return NotificationRecord(
        notification_id=notification_row["notification_id"],
        created_at=notification_row["created_at"],
        updated_at=notification_row["updated_at"],
        channel_name=notification_row["channel_name"],
        source=notification_row["source"],
        status=NotificationStatus(notification_row["status"]),
        title=content["title"],
        message=content["message"],
        delivery_details=json.loads(notification_row["delivery_json"]),
    )


def _utc_now_text() -> str:
    """Return the current UTC time as ISO 8601 text with milliseconds, for example 2026-12-05T18:30:12.345Z."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
