"""Tests for `notifier send`: statuses, exit codes, the journal row, locks, and the secret URL."""

import http.client
import io
import json
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from conftest import FAKE_WEBHOOK_SECRET_PATH, FAKE_WEBHOOK_URL, FakeHttpResponse, FakeSlackWebhook
from notifier.cli import main
from notifier.journal import Journal

SEND_ARGUMENTS = [
    "send",
    "--title",
    "CI passed: PR #123 in acme-api",
    "--message",
    "CI passed on PR #123.\nNo action needed.",
    "--source",
    "acme-api: fix flaky CI",
]


def raise_http_error(http_status: int, response_body: bytes):
    """Return an answer function that raises urllib's HTTPError, like urlopen does for non-2xx."""

    def answer(request: urllib.request.Request) -> FakeHttpResponse:
        raise urllib.error.HTTPError(FAKE_WEBHOOK_URL, http_status, "error", None, io.BytesIO(response_body))

    return answer


def raise_error(error: Exception):
    """Return an answer function that raises the given error."""

    def answer(request: urllib.request.Request) -> FakeHttpResponse:
        raise error

    return answer


def read_single_notification(journal_file: Path):
    """Return the only notification in the journal."""
    with Journal.open(journal_file) as journal:
        notification_records = journal.list_recent(limit=10)
    assert len(notification_records) == 1
    return notification_records[0]


@pytest.mark.usefixtures("config_file")
def test_accepted_send_prints_number_and_records_the_row(
    fake_slack: FakeSlackWebhook, journal_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(SEND_ARGUMENTS)

    assert exit_code == 0
    assert capsys.readouterr().out.startswith('Notification #1 accepted on channel "slack" (HTTP 200).')
    notification_record = read_single_notification(journal_file)
    assert notification_record.status == "accepted"
    assert notification_record.channel_name == "slack"
    assert notification_record.source == "acme-api: fix flaky CI"
    assert notification_record.title == "CI passed: PR #123 in acme-api"
    assert notification_record.message == "CI passed on PR #123.\nNo action needed."
    assert notification_record.delivery_details == {
        "channel_type": "slack_workflow_webhook",
        "http_status": 200,
        "response_body": '{"ok":true}',
    }


@pytest.mark.usefixtures("config_file")
def test_request_has_exactly_the_keys_that_the_workflow_expects(fake_slack: FakeSlackWebhook) -> None:
    main(SEND_ARGUMENTS)

    [sent_request] = fake_slack.received_requests
    assert sent_request.get_method() == "POST"
    assert sent_request.full_url == FAKE_WEBHOOK_URL
    assert sent_request.get_header("Content-type") == "application/json"
    assert json.loads(sent_request.data) == {
        "Title": "CI passed: PR #123 in acme-api",
        "Message": "CI passed on PR #123.\nNo action needed.",
    }


@pytest.mark.parametrize(
    ("answer", "expected_status", "expected_exit_code"),
    [
        (raise_http_error(429, b"rate limited"), "failed", 1),
        (raise_http_error(500, b'{"ok":false}'), "failed", 1),
        (lambda request: FakeHttpResponse(200, b'{"ok":false,"error":"bad"}'), "failed", 1),
        (raise_error(urllib.error.URLError(OSError(8, "nodename nor servname provided"))), "failed", 1),
        (lambda request: FakeHttpResponse(200, b"<html>not json</html>"), "unknown", 3),
        (raise_error(TimeoutError("timed out")), "unknown", 3),
        (raise_error(http.client.RemoteDisconnected("Remote end closed connection")), "unknown", 3),
        (raise_error(RuntimeError("unexpected bug")), "unknown", 3),
    ],
    ids=[
        "http-429",
        "http-500",
        "ok-false",
        "no-connection",
        "unexpected-body",
        "timeout",
        "dropped-connection",
        "unexpected-error",
    ],
)
@pytest.mark.usefixtures("config_file")
def test_failed_and_unknown_outcomes_are_recorded_with_their_exit_code(
    fake_slack: FakeSlackWebhook,
    journal_file: Path,
    capsys: pytest.CaptureFixture[str],
    answer,
    expected_status: str,
    expected_exit_code: int,
) -> None:
    fake_slack.answer = answer

    exit_code = main(SEND_ARGUMENTS)

    assert exit_code == expected_exit_code
    assert capsys.readouterr().out.startswith(f"Notification #1 {expected_status} ")
    assert read_single_notification(journal_file).status == expected_status


@pytest.mark.usefixtures("config_file")
def test_default_channel_is_used_when_no_channel_is_given(fake_slack: FakeSlackWebhook) -> None:
    main(SEND_ARGUMENTS)
    assert fake_slack.received_requests[0].full_url == FAKE_WEBHOOK_URL


@pytest.mark.usefixtures("config_file")
def test_explicit_channel_is_used(fake_slack: FakeSlackWebhook, journal_file: Path) -> None:
    main([*SEND_ARGUMENTS, "--channel", "other_slack"])

    assert fake_slack.received_requests[0].full_url == f"{FAKE_WEBHOOK_URL}-other"
    assert read_single_notification(journal_file).channel_name == "other_slack"


@pytest.mark.usefixtures("config_file")
def test_unknown_channel_is_an_error_and_creates_no_row(
    fake_slack: FakeSlackWebhook, journal_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main([*SEND_ARGUMENTS, "--channel", "nope"])

    assert exit_code == 2
    assert 'Unknown channel "nope"' in capsys.readouterr().err
    assert fake_slack.received_requests == []
    assert not journal_file.exists()


@pytest.mark.parametrize("blank_option", ["--title", "--message", "--source"])
@pytest.mark.usefixtures("config_file")
def test_blank_text_is_rejected(fake_slack: FakeSlackWebhook, blank_option: str) -> None:
    send_arguments = list(SEND_ARGUMENTS)
    send_arguments[send_arguments.index(blank_option) + 1] = "   "

    with pytest.raises(SystemExit) as exit_info:
        main(send_arguments)

    assert exit_info.value.code == 2
    assert fake_slack.received_requests == []


@pytest.mark.usefixtures("config_file")
def test_source_is_optional(fake_slack: FakeSlackWebhook, journal_file: Path) -> None:
    exit_code = main(["send", "--title", "Title", "--message", "Message"])

    assert exit_code == 0
    assert read_single_notification(journal_file).source is None


@pytest.mark.usefixtures("config_file")
def test_no_database_lock_is_held_during_the_network_call(
    fake_slack: FakeSlackWebhook, journal_file: Path
) -> None:
    status_seen_during_the_call = []

    def answer_after_checking_the_lock(request: urllib.request.Request) -> FakeHttpResponse:
        other_connection = sqlite3.connect(journal_file, timeout=0, isolation_level=None)
        try:
            notification_row = other_connection.execute("SELECT status FROM notifications").fetchone()
            status_seen_during_the_call.append(notification_row[0])
            # Fails at once with "database is locked" if the send holds the write lock.
            other_connection.execute("BEGIN IMMEDIATE")
            other_connection.execute("ROLLBACK")
        finally:
            other_connection.close()
        return FakeHttpResponse(200, b'{"ok":true}')

    fake_slack.answer = answer_after_checking_the_lock

    assert main(SEND_ARGUMENTS) == 0
    assert status_seen_during_the_call == ["sending"]


@pytest.mark.parametrize(
    "answer",
    [
        raise_http_error(404, f"no trigger at {FAKE_WEBHOOK_SECRET_PATH}".encode()),
        raise_error(http.client.InvalidURL(f"URL can't contain control characters. {FAKE_WEBHOOK_SECRET_PATH!r}")),
        raise_error(urllib.error.URLError(f"cannot open {FAKE_WEBHOOK_URL}")),
        raise_error(TimeoutError(f"timed out on {FAKE_WEBHOOK_URL}")),
    ],
    ids=["http-error-body", "invalid-url-error", "url-error", "timeout"],
)
@pytest.mark.usefixtures("config_file")
def test_webhook_secret_never_reaches_output_or_journal(
    fake_slack: FakeSlackWebhook,
    journal_file: Path,
    notifier_home: Path,
    capsys: pytest.CaptureFixture[str],
    answer,
) -> None:
    fake_slack.answer = answer

    main(SEND_ARGUMENTS)
    main(["log", "--json"])
    main(["log", "1"])

    captured_output = capsys.readouterr()
    for output_text in (captured_output.out, captured_output.err):
        assert FAKE_WEBHOOK_SECRET_PATH not in output_text
    for state_file in notifier_home.glob("journal.db*"):
        assert FAKE_WEBHOOK_SECRET_PATH.encode() not in state_file.read_bytes()
    assert "<redacted>" in captured_output.out
