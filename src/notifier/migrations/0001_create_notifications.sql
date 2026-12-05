-- One row for each notification.
-- Real columns only for fields that "notifier log" filters or sorts on.
-- All other fields are JSON text, so that they can change without a migration.
CREATE TABLE notifications (
    -- The notification number. AUTOINCREMENT makes sure that a number is never reused.
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- ISO 8601 UTC timestamps with milliseconds, for example 2026-12-05T18:30:12.345Z
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    channel_name TEXT NOT NULL,
    -- The project or thread that sent the notification. It can be NULL.
    source TEXT,
    -- sending, accepted, failed, or unknown. There is no CHECK constraint on purpose:
    -- SQLite cannot change a CHECK without a table rebuild, and we will add statuses.
    status TEXT NOT NULL,
    -- What was sent: {"title": ..., "message": ...}
    content_json TEXT NOT NULL,
    -- What happened: {"channel_type", "http_status", "response_body", "error"}
    delivery_json TEXT NOT NULL
);

CREATE INDEX idx_notifications_status ON notifications (status, notification_id);

CREATE INDEX idx_notifications_source ON notifications (source, notification_id);
