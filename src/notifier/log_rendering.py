"""Show journal records as text for people (`notifier log` without --json)."""

from datetime import datetime

from notifier.journal import NotificationRecord

LOG_TABLE_HEADERS = ("#", "CREATED (local)", "STATUS", "CHANNEL", "SOURCE", "TITLE")


def render_log_table(notification_records: list[NotificationRecord]) -> str:
    """Show records as a table with one line for each notification.

    Args:
        notification_records: The records, in the order to show.

    Returns:
        The table text, or a short note when there are no records.
    """
    if not notification_records:
        return "No notifications found."
    table_rows = [LOG_TABLE_HEADERS]
    for notification_record in notification_records:
        table_rows.append(
            (
                str(notification_record.notification_id),
                format_local_time(notification_record.created_at),
                str(notification_record.status),
                notification_record.channel_name,
                notification_record.source or "-",
                notification_record.title,
            )
        )
    column_widths = []
    for column_index in range(len(LOG_TABLE_HEADERS)):
        column_cells = [table_row[column_index] for table_row in table_rows]
        column_widths.append(max(len(cell_text) for cell_text in column_cells))
    table_lines = []
    for table_row in table_rows:
        padded_cells = [table_row[0].rjust(column_widths[0])]
        for column_index in range(1, len(table_row)):
            padded_cells.append(table_row[column_index].ljust(column_widths[column_index]))
        table_lines.append("  ".join(padded_cells).rstrip())
    return "\n".join(table_lines)


def render_log_detail(notification_record: NotificationRecord) -> str:
    """Show every field of one notification.

    Args:
        notification_record: The record to show.

    Returns:
        A multi-line text block.
    """
    delivery_details = notification_record.delivery_details
    channel_type = delivery_details.get("channel_type", "?")
    message_lines = notification_record.message.splitlines() or [""]
    detail_lines = [
        f"Notification #{notification_record.notification_id}",
        f"  Status:        {notification_record.status}",
        f"  Channel:       {notification_record.channel_name} ({channel_type})",
        f"  Source:        {notification_record.source or '-'}",
        f"  Created:       {format_local_time(notification_record.created_at)} (local)",
        f"  Updated:       {format_local_time(notification_record.updated_at)} (local)",
        f"  HTTP status:   {delivery_details.get('http_status', '-')}",
        f"  Response body: {delivery_details.get('response_body', '-')}",
        f"  Error:         {delivery_details.get('error', '-')}",
        f"  Title:         {notification_record.title}",
        "  Message:",
    ]
    for message_line in message_lines:
        detail_lines.append(f"    {message_line}")
    return "\n".join(detail_lines)


def format_local_time(utc_timestamp_text: str) -> str:
    """Convert a stored UTC timestamp to local time for people.

    Args:
        utc_timestamp_text: ISO 8601 UTC text, for example "2026-12-05T18:30:12.345Z".

    Returns:
        Local time as "YYYY-MM-DD HH:MM:SS".
    """
    return datetime.fromisoformat(utc_timestamp_text).astimezone().strftime("%Y-%m-%d %H:%M:%S")
