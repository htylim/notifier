"""Send one notification and record it in the journal."""

from dataclasses import dataclass

from notifier.channels import Channel, ChannelResult
from notifier.journal import Journal


@dataclass(frozen=True)
class SendOutcome:
    """The result of one send, for the CLI to show.

    Attributes:
        notification_id: The notification number in the journal.
        channel_name: The configured channel that was used.
        channel_result: What the channel reported.
    """

    notification_id: int
    channel_name: str
    channel_result: ChannelResult


def send_notification(
    journal: Journal,
    channel_name: str,
    channel: Channel,
    title: str,
    message: str,
    source: str | None,
) -> SendOutcome:
    """Send a notification in three steps, and never hold a database lock during the network call.

    1. Insert the journal row with status SENDING, and commit.
    2. Call the channel, with no transaction open.
    3. Update the row to the final status, and commit.

    If the process stops during step 2, the row stays in SENDING. The journal
    shows this.

    Args:
        journal: The open journal.
        channel_name: The configured channel name, for example "slack".
        channel: The channel built from that config.
        title: The short outcome line.
        message: The plain-text body.
        source: The project or thread that sends it, or None.

    Returns:
        The notification number and the channel result.
    """
    notification_id = journal.record_sending(
        channel_name=channel_name,
        channel_type=channel.channel_type,
        source=source,
        title=title,
        message=message,
    )
    channel_result = channel.send(title, message)
    delivery_details = {"channel_type": channel.channel_type, **channel_result.delivery_details}
    journal.record_result(notification_id, channel_result.status, delivery_details)
    return SendOutcome(
        notification_id=notification_id,
        channel_name=channel_name,
        channel_result=channel_result,
    )
