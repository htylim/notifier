"""The statuses of a notification. This module is the single source of truth for them."""

from enum import StrEnum


class NotificationStatus(StrEnum):
    """Where a notification is in its life.

    The journal stores the value as text. There is no "delivered" status:
    the Slack webhook cannot confirm that the DM arrived.

    Attributes:
        SENDING: The journal row exists and the channel call has not finished.
            If the row stays in this status, the process stopped during the send.
        ACCEPTED: The channel took the request. Delivery is not confirmed.
        FAILED: The channel surely did not take the request. A resend is safe.
        UNKNOWN: No clear answer came back (for example, a timeout).
            The notification can be on the phone already, so a resend is not safe.
    """

    SENDING = "sending"
    ACCEPTED = "accepted"
    FAILED = "failed"
    UNKNOWN = "unknown"
