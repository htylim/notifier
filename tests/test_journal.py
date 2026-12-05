"""Tests for journal writes when many writers run at the same time."""

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from notifier.journal import Journal
from notifier.status import NotificationStatus


def test_parallel_writers_wait_instead_of_failing(journal_file: Path) -> None:
    worker_count = 8
    notifications_per_worker = 25
    start_together = threading.Barrier(worker_count)

    def write_notifications(worker_index: int) -> None:
        start_together.wait()
        with Journal.open(journal_file) as journal:
            for notification_index in range(notifications_per_worker):
                notification_id = journal.record_sending(
                    channel_name="slack",
                    channel_type="slack_workflow_webhook",
                    source=f"worker-{worker_index}",
                    title=f"title {notification_index}",
                    message="message",
                )
                journal.record_result(notification_id, NotificationStatus.ACCEPTED, {})

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        for worker_result in executor.map(write_notifications, range(worker_count)):
            assert worker_result is None

    with Journal.open(journal_file) as journal:
        notification_records = journal.list_recent(limit=1000)
    assert len(notification_records) == worker_count * notifications_per_worker
    notification_ids = {notification_record.notification_id for notification_record in notification_records}
    assert len(notification_ids) == worker_count * notifications_per_worker
    for notification_record in notification_records:
        assert notification_record.status == NotificationStatus.ACCEPTED
