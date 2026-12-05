"""Read the notifier config file (TOML) and check its shape.

Example config:

    default_channel = "slack"

    [channels.slack]
    type = "slack_workflow_webhook"
    webhook_url = "https://hooks.slack.com/triggers/..."

This module checks only the generic shape. Each channel class checks its own
settings when it is built (see notifier.channels).
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from notifier.errors import ConfigError


@dataclass(frozen=True)
class ChannelConfig:
    """One named channel from the config file.

    Attributes:
        channel_name: The name of the [channels.<name>] table, for example "slack".
        channel_type: The kind of channel, for example "slack_workflow_webhook".
        channel_settings: The other keys of the table. They can hold secrets,
            so they are not part of repr().
    """

    channel_name: str
    channel_type: str
    channel_settings: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class NotifierConfig:
    """The whole config file, after the shape check.

    Attributes:
        default_channel_name: The channel to use when the caller names none.
        channel_configs_by_name: Every configured channel, by its name.
    """

    default_channel_name: str
    channel_configs_by_name: dict[str, ChannelConfig]

    def select_channel(self, channel_name: str | None) -> ChannelConfig:
        """Return the named channel, or the default channel when no name is given.

        Args:
            channel_name: A channel name from the command line, or None.

        Returns:
            The config of the selected channel.

        Raises:
            ConfigError: The named channel is not in the config.
        """
        selected_channel_name = channel_name or self.default_channel_name
        channel_config = self.channel_configs_by_name.get(selected_channel_name)
        if channel_config is None:
            known_names = ", ".join(sorted(self.channel_configs_by_name))
            raise ConfigError(
                f'Unknown channel "{selected_channel_name}". Configured channels: {known_names}.'
            )
        return channel_config


def load_config(config_file: Path) -> NotifierConfig:
    """Read the config file and check its shape.

    Args:
        config_file: Path to the TOML config file.

    Returns:
        The parsed config.

    Raises:
        ConfigError: The file is missing, is not valid TOML, or has a wrong shape.
    """
    try:
        with config_file.open("rb") as config_stream:
            config_document = tomllib.load(config_stream)
    except FileNotFoundError:
        raise ConfigError(
            f"Config file not found: {config_file}. See the README for its format."
        ) from None
    except tomllib.TOMLDecodeError as toml_error:
        raise ConfigError(f"Config file {config_file} is not valid TOML: {toml_error}") from None

    default_channel_name = config_document.get("default_channel")
    if not isinstance(default_channel_name, str) or not default_channel_name:
        raise ConfigError(f'Config file {config_file} must set default_channel = "<channel name>".')

    channel_tables_by_name = config_document.get("channels")
    if not isinstance(channel_tables_by_name, dict) or not channel_tables_by_name:
        raise ConfigError(f"Config file {config_file} must have at least one [channels.<name>] table.")

    channel_configs_by_name = {}
    for channel_name, channel_table in channel_tables_by_name.items():
        channel_configs_by_name[channel_name] = _parse_channel_table(channel_name, channel_table)

    if default_channel_name not in channel_configs_by_name:
        raise ConfigError(
            f'default_channel is "{default_channel_name}", but there is no [channels.{default_channel_name}] table.'
        )
    return NotifierConfig(
        default_channel_name=default_channel_name,
        channel_configs_by_name=channel_configs_by_name,
    )


def _parse_channel_table(channel_name: str, channel_table: Any) -> ChannelConfig:
    """Check one [channels.<name>] table and split its type from its settings.

    Args:
        channel_name: The table name, for example "slack".
        channel_table: The parsed TOML value of the table.

    Returns:
        The channel config.

    Raises:
        ConfigError: The value is not a table, or it has no string "type" key.
    """
    if not isinstance(channel_table, dict):
        raise ConfigError(f"[channels.{channel_name}] must be a table.")
    channel_type = channel_table.get("type")
    if not isinstance(channel_type, str) or not channel_type:
        raise ConfigError(f'[channels.{channel_name}] must set type = "<channel type>".')
    channel_settings = dict(channel_table)
    del channel_settings["type"]
    return ChannelConfig(
        channel_name=channel_name,
        channel_type=channel_type,
        channel_settings=channel_settings,
    )
