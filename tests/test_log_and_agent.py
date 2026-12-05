"""Tests for `notifier log` and `notifier agent`."""

import json
from pathlib import Path

import pytest

from notifier.cli import main
from notifier.journal import Journal
from notifier.status import NotificationStatus


def add_notification(journal_file: Path, title: str, source: str | None, status: NotificationStatus) -> int:
    """Insert a notification with a final status, without the network."""
    with Journal.open(journal_file) as journal:
        notification_id = journal.record_sending(
            channel_name="slack",
            channel_type="slack_workflow_webhook",
            source=source,
            title=title,
            message=f"{title} message",
        )
        if status != NotificationStatus.SENDING:
            journal.record_result(notification_id, status, {"channel_type": "slack_workflow_webhook"})
    return notification_id


@pytest.fixture
def journal_with_notifications(journal_file: Path) -> Path:
    """Add four notifications with different sources and statuses.

    Returns:
        The journal file.
    """
    add_notification(journal_file, "first", "project-a", NotificationStatus.ACCEPTED)
    add_notification(journal_file, "second", "project-b", NotificationStatus.FAILED)
    add_notification(journal_file, "third", "project-a", NotificationStatus.UNKNOWN)
    add_notification(journal_file, "fourth", None, NotificationStatus.SENDING)
    return journal_file


def read_json_titles(capsys: pytest.CaptureFixture[str]) -> list[str]:
    """Parse the JSON list that `notifier log --json` printed and return the titles."""
    return [json_record["title"] for json_record in json.loads(capsys.readouterr().out)]


@pytest.mark.usefixtures("journal_with_notifications")
@pytest.mark.parametrize(
    ("log_options", "expected_titles"),
    [
        ([], ["fourth", "third", "second", "first"]),
        (["--limit", "2"], ["fourth", "third"]),
        (["--status", "failed"], ["second"]),
        (["--status", "sending"], ["fourth"]),
        (["--source", "project-a"], ["third", "first"]),
        (["--source", "project-a", "--status", "accepted"], ["first"]),
        (["--source", "nobody"], []),
    ],
    ids=["all", "limit", "status", "status-sending", "source", "source-and-status", "no-match"],
)
def test_log_filters(capsys: pytest.CaptureFixture[str], log_options: list[str], expected_titles: list[str]) -> None:
    assert main(["log", "--json", *log_options]) == 0
    assert read_json_titles(capsys) == expected_titles


@pytest.mark.usefixtures("journal_with_notifications")
def test_log_json_record_shape(capsys: pytest.CaptureFixture[str]) -> None:
    main(["log", "2", "--json"])

    json_record = json.loads(capsys.readouterr().out)
    assert set(json_record) == {
        "notification_id",
        "created_at",
        "updated_at",
        "channel_name",
        "source",
        "status",
        "title",
        "message",
        "delivery",
    }
    assert json_record["notification_id"] == 2
    assert json_record["status"] == "failed"
    assert json_record["created_at"].endswith("Z")
    assert json_record["delivery"] == {"channel_type": "slack_workflow_webhook"}


@pytest.mark.usefixtures("journal_with_notifications")
def test_log_table_for_people(capsys: pytest.CaptureFixture[str]) -> None:
    main(["log"])

    table_lines = capsys.readouterr().out.splitlines()
    assert table_lines[0].split() == ["#", "CREATED", "(local)", "STATUS", "CHANNEL", "SOURCE", "TITLE"]
    assert len(table_lines) == 5
    assert "failed" in table_lines[3]
    assert "project-b" in table_lines[3]


@pytest.mark.usefixtures("journal_with_notifications")
def test_log_detail_for_people(capsys: pytest.CaptureFixture[str]) -> None:
    main(["log", "1"])

    detail_text = capsys.readouterr().out
    assert detail_text.startswith("Notification #1\n")
    assert "Status:        accepted" in detail_text
    assert "    first message" in detail_text


def test_log_on_an_empty_journal(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["log"]) == 0
    assert capsys.readouterr().out.strip() == "No notifications found."


@pytest.mark.usefixtures("journal_with_notifications")
def test_log_unknown_number_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["log", "99"]) == 2
    assert "Notification #99 is not in the journal." in capsys.readouterr().err


@pytest.mark.usefixtures("journal_with_notifications")
def test_log_number_with_filters_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["log", "1", "--status", "failed"]) == 2
    assert "not both" in capsys.readouterr().err


def test_agent_prints_the_packaged_instructions(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["agent"]) == 0

    instructions_text = capsys.readouterr().out
    assert instructions_text.startswith("# notifier: instructions for agents")
    assert "notifier send" in instructions_text
    assert "--source" in instructions_text
    assert "Resend at most 2 times" in instructions_text
    assert "notifier log --json" in instructions_text


def test_help_points_agents_to_the_agent_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "run `notifier agent` first" in capsys.readouterr().out
