"""Channel that starts a Slack Workflow Builder workflow from its webhook.

The workflow sends the user a DM. Facts learned by testing this webhook:

- The body is JSON with exactly the keys "Title" and "Message". The keys are case-sensitive.
- With a missing or misspelled key, Slack still answers HTTP 200 {"ok": true}, but the
  workflow fails and no DM arrives. So "accepted" means "Slack took the request".
- Slack shows the text as plain text. Markdown shows as literal characters.
- The limit is 1 request per second for each webhook.

The webhook URL is a secret: anyone with it can start the workflow. This module never
puts it in a result, and it removes it from any error text.
"""

import http.client
import json
import urllib.error
import urllib.request
from typing import Any, ClassVar, Self
from urllib.parse import urlsplit

from notifier import __version__
from notifier.channels.base import ChannelResult
from notifier.errors import ConfigError
from notifier.status import NotificationStatus

SLACK_WEBHOOK_HOST = "hooks.slack.com"
REQUEST_TIMEOUT_SECONDS = 10
MAX_STORED_RESPONSE_BODY_CHARS = 2000
REDACTED_WEBHOOK_PATH = "/<redacted>"


class SlackWorkflowWebhookChannel:
    """Sends a notification as a POST to a Slack workflow webhook.

    Attributes:
        channel_type: The config "type" value for this channel.
    """

    channel_type: ClassVar[str] = "slack_workflow_webhook"

    def __init__(self, webhook_url: str) -> None:
        """Store the webhook URL.

        Args:
            webhook_url: The secret workflow webhook URL. It must be valid
                (see from_settings).
        """
        self._webhook_url = webhook_url

    def __repr__(self) -> str:
        """Return a repr without the secret webhook URL."""
        return f"{type(self).__name__}(webhook_url=<redacted>)"

    @classmethod
    def from_settings(cls, channel_name: str, channel_settings: dict[str, Any]) -> Self:
        """Build the channel from its [channels.<name>] settings.

        Args:
            channel_name: The channel name, used in error messages.
            channel_settings: The table keys other than "type".

        Returns:
            The channel.

        Raises:
            ConfigError: webhook_url is missing or is not a Slack webhook URL.
                The message does not show the URL.
        """
        webhook_url = channel_settings.get("webhook_url")
        if not isinstance(webhook_url, str) or not _is_valid_slack_webhook_url(webhook_url):
            raise ConfigError(
                f"[channels.{channel_name}] webhook_url must be an "
                f"https://{SLACK_WEBHOOK_HOST}/... URL with no spaces."
            )
        return cls(webhook_url)

    def send(self, title: str, message: str) -> ChannelResult:
        """POST the notification to the webhook and classify the answer.

        Classification:
        - HTTP 2xx with {"ok": true}: ACCEPTED.
        - HTTP 2xx with {"ok": false}, or any other HTTP status: FAILED.
          Slack answered and did not take the request.
        - No connection could be made: FAILED. Slack did not get the request.
        - The request went out but no clear answer came back (timeout,
          dropped connection, unexpected body, unexpected error): UNKNOWN.
          The DM can be on the phone already, so a resend is not safe.

        Args:
            title: The value for the workflow "Title" variable.
            message: The value for the workflow "Message" variable.

        Returns:
            The outcome. This method does not raise.
        """
        request = self._build_request(title, message)
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                return self._result_from_answer(response.status, response.read())
        except urllib.error.HTTPError as http_error:
            return self._result_from_answer(http_error.code, _read_error_body(http_error))
        except urllib.error.URLError as connection_error:
            # urllib raises URLError when it cannot connect or cannot write the
            # request. Slack did not get a complete request.
            error_text = self._redact(f"Connection failed: {connection_error.reason}")
            return ChannelResult(
                status=NotificationStatus.FAILED,
                summary=error_text,
                delivery_details={"error": error_text},
            )
        except Exception as no_answer_error:
            # The request went out, but no answer came back, or an unexpected
            # error happened. Report UNKNOWN, not FAILED, so that agents do not resend.
            error_text = self._redact(
                f"No answer: {type(no_answer_error).__name__}: {no_answer_error}"
            )
            return ChannelResult(
                status=NotificationStatus.UNKNOWN,
                summary=error_text,
                delivery_details={"error": error_text},
            )

    def _build_request(self, title: str, message: str) -> urllib.request.Request:
        """Build the POST request with the exact keys that the workflow expects.

        Args:
            title: The "Title" value.
            message: The "Message" value.

        Returns:
            The request, ready for urlopen.
        """
        request_body = json.dumps({"Title": title, "Message": message}).encode("utf-8")
        return urllib.request.Request(
            self._webhook_url,
            data=request_body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"notifier/{__version__}",
            },
            method="POST",
        )

    def _result_from_answer(self, http_status: int, response_body_bytes: bytes) -> ChannelResult:
        """Classify an HTTP answer from Slack.

        Args:
            http_status: The HTTP status code.
            response_body_bytes: The raw response body.

        Returns:
            ACCEPTED, FAILED, or UNKNOWN (see send).
        """
        response_body = response_body_bytes.decode("utf-8", errors="replace")
        response_body = self._redact(response_body)[:MAX_STORED_RESPONSE_BODY_CHARS]
        delivery_details = {"http_status": http_status, "response_body": response_body}
        if not 200 <= http_status < 300:
            return ChannelResult(
                status=NotificationStatus.FAILED,
                summary=f"HTTP {http_status}: {response_body}",
                delivery_details=delivery_details,
            )
        ok_flag = _read_ok_flag(response_body)
        if ok_flag is True:
            return ChannelResult(
                status=NotificationStatus.ACCEPTED,
                summary=f"HTTP {http_status}",
                delivery_details=delivery_details,
            )
        if ok_flag is False:
            return ChannelResult(
                status=NotificationStatus.FAILED,
                summary=f"HTTP {http_status} with ok=false: {response_body}",
                delivery_details=delivery_details,
            )
        return ChannelResult(
            status=NotificationStatus.UNKNOWN,
            summary=f"HTTP {http_status} with an unexpected body: {response_body}",
            delivery_details=delivery_details,
        )

    def _redact(self, text: str) -> str:
        """Remove the secret part of the webhook URL from a text.

        The path is the secret part. Some urllib and http.client errors quote
        the full URL or only its path. Replacing the path covers both cases.

        Args:
            text: Any text that can go to the journal or to the screen.

        Returns:
            The text without the secret.
        """
        webhook_path = urlsplit(self._webhook_url).path
        return text.replace(webhook_path, REDACTED_WEBHOOK_PATH)


def _is_valid_slack_webhook_url(webhook_url: str) -> bool:
    """Tell if a text looks like a usable Slack webhook URL.

    The path must be longer than "/", because redaction replaces the path
    in error texts.

    Args:
        webhook_url: The value from the config file.

    Returns:
        True for an https URL on hooks.slack.com with a path and no spaces
        or control characters.
    """
    for character in webhook_url:
        if character.isspace() or not character.isprintable():
            return False
    parsed_url = urlsplit(webhook_url)
    if parsed_url.scheme != "https" or parsed_url.hostname != SLACK_WEBHOOK_HOST:
        return False
    return len(parsed_url.path) > 1


def _read_ok_flag(response_body: str) -> bool | None:
    """Read the "ok" flag from a Slack JSON answer.

    Args:
        response_body: The response body text.

    Returns:
        The flag when the body is a JSON object with a boolean "ok" key, else None.
    """
    try:
        parsed_body = json.loads(response_body)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed_body, dict):
        return None
    ok_flag = parsed_body.get("ok")
    if isinstance(ok_flag, bool):
        return ok_flag
    return None


def _read_error_body(http_error: urllib.error.HTTPError) -> bytes:
    """Read the body of an HTTP error answer, or return nothing if that fails.

    Slack already answered with an error status, so the result is FAILED
    even when the body cannot be read.

    Args:
        http_error: The error that urlopen raised.

    Returns:
        The body bytes, or b"" when the read fails.
    """
    try:
        return http_error.read()
    except (OSError, http.client.HTTPException):
        return b""
