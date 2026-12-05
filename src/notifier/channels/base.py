"""The channel interface: one way to deliver a notification, for example a Slack DM."""

from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

from notifier.status import NotificationStatus


@dataclass(frozen=True)
class ChannelResult:
    """What a channel reports after it tries to send one notification.

    Attributes:
        status: ACCEPTED, FAILED, or UNKNOWN. Never SENDING.
        summary: One short line for people, for example "HTTP 429: rate limited".
        delivery_details: Facts for the journal, for example "http_status" and
            "response_body". They must not contain secrets.
    """

    status: NotificationStatus
    summary: str
    delivery_details: dict[str, Any]


class Channel(Protocol):
    """One configured way to deliver a notification.

    Attributes:
        channel_type: The "type" value in the config file for this channel class.
    """

    channel_type: ClassVar[str]

    def send(self, title: str, message: str) -> ChannelResult:
        """Send one notification.

        It must not raise for delivery problems. It returns a FAILED or UNKNOWN
        result instead, so the journal always gets the outcome.

        Args:
            title: The short outcome line.
            message: The plain-text body.

        Returns:
            The outcome of the send.
        """
        ...
