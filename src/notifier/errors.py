"""Errors that the CLI shows to the user as one clear line."""


class NotifierError(Exception):
    """A problem that the user or the agent must fix. The CLI exits with code 2.

    Messages must never contain secrets, such as a webhook URL.
    """


class ConfigError(NotifierError):
    """The config file is missing, is not valid TOML, or has a wrong shape."""


class JournalSchemaError(NotifierError):
    """The journal database has a schema that this notifier version cannot use."""
