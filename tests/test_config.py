"""Tests for config loading and channel validation."""

from pathlib import Path

import pytest

from conftest import FAKE_WEBHOOK_SECRET_PATH, FakeSlackWebhook
from notifier.cli import main

SEND_ARGUMENTS = ["send", "--title", "Title", "--message", "Message"]


def write_config(notifier_home: Path, config_text: str) -> None:
    """Write the config file in the temporary NOTIFIER_HOME."""
    (notifier_home / "config.toml").write_text(config_text, encoding="utf-8")


def test_missing_config_file_is_a_clear_error(capsys: pytest.CaptureFixture[str], notifier_home: Path) -> None:
    assert main(SEND_ARGUMENTS) == 2
    assert f"Config file not found: {notifier_home / 'config.toml'}" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("config_text", "expected_error_part"),
    [
        ("this is not toml", "is not valid TOML"),
        ('[channels.slack]\ntype = "slack_workflow_webhook"\n', "must set default_channel"),
        ('default_channel = "slack"\n', "at least one [channels.<name>] table"),
        (
            'default_channel = "missing"\n[channels.slack]\ntype = "slack_workflow_webhook"\n',
            "there is no [channels.missing] table",
        ),
        ('default_channel = "slack"\n[channels.slack]\nwebhook_url = "x"\n', "[channels.slack] must set type"),
        ('default_channel = "slack"\n[channels.slack]\ntype = "pigeon"\n', 'unknown type "pigeon"'),
        ('default_channel = "slack"\n[channels.slack]\ntype = "slack_workflow_webhook"\n', "webhook_url must be"),
    ],
    ids=[
        "not-toml",
        "no-default",
        "no-channels",
        "default-not-defined",
        "no-type",
        "unknown-type",
        "no-webhook-url",
    ],
)
def test_bad_config_is_a_clear_error(
    notifier_home: Path,
    fake_slack: FakeSlackWebhook,
    capsys: pytest.CaptureFixture[str],
    config_text: str,
    expected_error_part: str,
) -> None:
    write_config(notifier_home, config_text)

    assert main(SEND_ARGUMENTS) == 2
    assert expected_error_part in capsys.readouterr().err
    assert fake_slack.received_requests == []


@pytest.mark.parametrize(
    "bad_webhook_url",
    [
        f"http://hooks.slack.com{FAKE_WEBHOOK_SECRET_PATH}",
        f"https://evil.example.com{FAKE_WEBHOOK_SECRET_PATH}",
        f"https://hooks.slack.com{FAKE_WEBHOOK_SECRET_PATH} with-space",
        "https://hooks.slack.com/",
    ],
    ids=["http", "other-host", "space", "no-path"],
)
def test_bad_webhook_url_is_rejected_without_showing_it(
    notifier_home: Path,
    fake_slack: FakeSlackWebhook,
    capsys: pytest.CaptureFixture[str],
    bad_webhook_url: str,
) -> None:
    write_config(
        notifier_home,
        f'default_channel = "slack"\n[channels.slack]\ntype = "slack_workflow_webhook"\n'
        f'webhook_url = "{bad_webhook_url}"\n',
    )

    assert main(SEND_ARGUMENTS) == 2
    captured_output = capsys.readouterr()
    assert "webhook_url must be" in captured_output.err
    assert FAKE_WEBHOOK_SECRET_PATH not in captured_output.err
    assert fake_slack.received_requests == []
