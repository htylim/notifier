"""Delivery channels, and the map from a config "type" to the channel class.

To add a channel type: write a class that follows the Channel protocol and has a
from_settings() class method, then add it to CHANNEL_CLASSES_BY_TYPE.
"""

from notifier.channels.base import Channel, ChannelResult
from notifier.channels.slack_workflow_webhook import SlackWorkflowWebhookChannel
from notifier.config import ChannelConfig
from notifier.errors import ConfigError

CHANNEL_CLASSES_BY_TYPE = {
    SlackWorkflowWebhookChannel.channel_type: SlackWorkflowWebhookChannel,
}

__all__ = ["Channel", "ChannelResult", "build_channel"]


def build_channel(channel_config: ChannelConfig) -> Channel:
    """Build the channel object for one configured channel.

    Args:
        channel_config: The channel from the config file.

    Returns:
        The channel, ready to send.

    Raises:
        ConfigError: The type is unknown, or the channel settings are not valid.
    """
    channel_class = CHANNEL_CLASSES_BY_TYPE.get(channel_config.channel_type)
    if channel_class is None:
        known_types = ", ".join(sorted(CHANNEL_CLASSES_BY_TYPE))
        raise ConfigError(
            f'[channels.{channel_config.channel_name}] has unknown type "{channel_config.channel_type}". '
            f"Known types: {known_types}."
        )
    return channel_class.from_settings(channel_config.channel_name, channel_config.channel_settings)
