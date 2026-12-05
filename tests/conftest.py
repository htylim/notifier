"""Shared test fixtures.

Two autouse fixtures keep every test safe:
- NOTIFIER_HOME points to a temporary folder, so no test touches the real config or journal.
- urllib.request.urlopen fails the test unless the test replaces it, so no test sends a real
  notification.
"""

import urllib.request
from collections.abc import Callable
from pathlib import Path

import pytest

FAKE_WEBHOOK_SECRET_PATH = "/triggers/TFAKE0000/1234567890/fake-secret-token-abc"
FAKE_WEBHOOK_URL = f"https://hooks.slack.com{FAKE_WEBHOOK_SECRET_PATH}"

VALID_CONFIG_TEXT = f"""\
default_channel = "slack"

[channels.slack]
type = "slack_workflow_webhook"
webhook_url = "{FAKE_WEBHOOK_URL}"

[channels.other_slack]
type = "slack_workflow_webhook"
webhook_url = "{FAKE_WEBHOOK_URL}-other"
"""


class FakeHttpResponse:
    """A stand-in for the object that urlopen returns.

    Attributes:
        status: The HTTP status code.
    """

    def __init__(self, status: int, body: bytes) -> None:
        """Store the status and body.

        Args:
            status: The HTTP status code.
            body: The response body.
        """
        self.status = status
        self._body = body

    def read(self) -> bytes:
        """Return the response body."""
        return self._body

    def __enter__(self) -> "FakeHttpResponse":
        """Return the response itself."""
        return self

    def __exit__(self, *exception_info: object) -> None:
        """Do nothing. There is no real connection to close."""


class FakeSlackWebhook:
    """A fake Slack webhook that replaces urlopen.

    Attributes:
        received_requests: Every request that the code sent, in order.
        answer: A function that gets the request and returns a FakeHttpResponse,
            or raises an error. The default answers HTTP 200 {"ok":true}.
    """

    def __init__(self) -> None:
        """Start with no requests and an "ok" answer."""
        self.received_requests: list[urllib.request.Request] = []
        self.answer: Callable[[urllib.request.Request], FakeHttpResponse] = answer_ok

    def urlopen(self, request: urllib.request.Request, timeout: float) -> FakeHttpResponse:
        """Record the request and return the configured answer.

        Args:
            request: The request that the code built.
            timeout: The request timeout. Not used.

        Returns:
            The configured answer.
        """
        self.received_requests.append(request)
        return self.answer(request)


def answer_ok(request: urllib.request.Request) -> FakeHttpResponse:
    """Answer like Slack does when it takes the request.

    Args:
        request: The request. Not used.

    Returns:
        HTTP 200 with {"ok":true}.
    """
    return FakeHttpResponse(200, b'{"ok":true}')


@pytest.fixture(autouse=True)
def notifier_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point NOTIFIER_HOME to an empty temporary folder.

    Returns:
        The folder. Config and journal go here.
    """
    notifier_home_dir = tmp_path / "notifier-home"
    notifier_home_dir.mkdir()
    monkeypatch.setenv("NOTIFIER_HOME", str(notifier_home_dir))
    return notifier_home_dir


@pytest.fixture(autouse=True)
def block_real_http_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any real HTTP request fail the test."""

    def refuse_real_http_request(*arguments: object, **keyword_arguments: object) -> None:
        raise AssertionError("A test tried to send a real HTTP request. Use the fake_slack fixture.")

    monkeypatch.setattr(urllib.request, "urlopen", refuse_real_http_request)


@pytest.fixture
def journal_file(notifier_home: Path) -> Path:
    """Return the journal path inside the temporary NOTIFIER_HOME."""
    return notifier_home / "journal.db"


@pytest.fixture
def config_file(notifier_home: Path) -> Path:
    """Write a valid config with two Slack channels and a fake webhook URL.

    Returns:
        The config file path.
    """
    config_path = notifier_home / "config.toml"
    config_path.write_text(VALID_CONFIG_TEXT, encoding="utf-8")
    return config_path


@pytest.fixture
def fake_slack(monkeypatch: pytest.MonkeyPatch) -> FakeSlackWebhook:
    """Replace urlopen with a fake Slack webhook.

    Returns:
        The fake. Set its `answer` to change what it returns.
    """
    fake_slack_webhook = FakeSlackWebhook()
    monkeypatch.setattr(urllib.request, "urlopen", fake_slack_webhook.urlopen)
    return fake_slack_webhook
