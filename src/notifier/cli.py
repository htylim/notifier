"""Command line interface: `notifier send`, `notifier log`, and `notifier agent`."""

import argparse
import importlib.resources
import json
import sqlite3
import sys

from notifier import __version__
from notifier.channels import build_channel
from notifier.config import load_config
from notifier.errors import NotifierError
from notifier.journal import Journal
from notifier.log_rendering import render_log_detail, render_log_table
from notifier.paths import resolve_notifier_paths
from notifier.sending import SendOutcome, send_notification
from notifier.status import NotificationStatus

EXIT_CODE_ERROR = 2
EXIT_CODES_BY_STATUS = {
    NotificationStatus.ACCEPTED: 0,
    NotificationStatus.FAILED: 1,
    NotificationStatus.UNKNOWN: 3,
}
STATUS_EXPLANATIONS = {
    NotificationStatus.ACCEPTED: "The channel took the request. Delivery is not confirmed.",
    NotificationStatus.FAILED: (
        "The channel did not take the request. A resend is allowed (see `notifier agent` for the limits)."
    ),
    NotificationStatus.UNKNOWN: "No clear answer. It can be on the phone already. Do not resend.",
}
DEFAULT_LOG_LIMIT = 20

PARSER_DESCRIPTION = """\
Send the user a notification that interrupts them, and keep a journal of every send.

Agents: run `notifier agent` first. It prints the rules for when and how to send."""

EXIT_CODES_HELP = """\
exit codes of `notifier send`:
  0  accepted: the channel took the request (delivery is not confirmed)
  1  failed:   the channel surely did not take the request
  2  error:    wrong arguments, bad config, or a journal error
  3  unknown:  no clear answer; the notification can be on the phone already"""


def main(argv: list[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: The arguments without the program name. None means sys.argv[1:].

    Returns:
        The process exit code.
    """
    argument_parser = build_argument_parser()
    parsed_arguments = argument_parser.parse_args(argv)
    try:
        return parsed_arguments.run_command(parsed_arguments)
    except NotifierError as notifier_error:
        print(f"notifier: error: {notifier_error}", file=sys.stderr)
        return EXIT_CODE_ERROR
    except sqlite3.Error as database_error:
        print(f"notifier: journal database error: {database_error}", file=sys.stderr)
        return EXIT_CODE_ERROR


def build_argument_parser() -> argparse.ArgumentParser:
    """Build the parser for all commands.

    Returns:
        The parser. Each command sets `run_command` to its handler function.
    """
    argument_parser = argparse.ArgumentParser(
        prog="notifier",
        description=PARSER_DESCRIPTION,
        epilog=EXIT_CODES_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    argument_parser.add_argument("--version", action="version", version=f"notifier {__version__}")
    command_parsers = argument_parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    send_parser = command_parsers.add_parser(
        "send",
        help="send a notification",
        description="Send a notification and record it in the journal.",
        epilog=EXIT_CODES_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    send_parser.add_argument("--title", required=True, type=_non_blank_text, help="the short outcome line")
    send_parser.add_argument(
        "--message", required=True, type=_non_blank_text, help="the plain-text body; line breaks are kept"
    )
    send_parser.add_argument(
        "--channel", help="a configured channel name (default: default_channel in the config)"
    )
    send_parser.add_argument("--source", type=_non_blank_text, help="the project or thread that sends it")
    send_parser.set_defaults(run_command=_run_send_command)

    log_parser = command_parsers.add_parser(
        "log",
        help="show sent notifications from the journal",
        description="Show notifications from the journal, newest first.",
    )
    log_parser.add_argument(
        "notification_number",
        nargs="?",
        type=_positive_int,
        help="show one notification with all details",
    )
    log_parser.add_argument(
        "--limit", type=_positive_int, help=f"the maximum number of notifications (default: {DEFAULT_LOG_LIMIT})"
    )
    log_parser.add_argument(
        "--status",
        choices=[str(notification_status) for notification_status in NotificationStatus],
        help="show only notifications with this status",
    )
    log_parser.add_argument("--source", help="show only notifications with exactly this source")
    log_parser.add_argument("--json", dest="as_json", action="store_true", help="print JSON for agents")
    log_parser.set_defaults(run_command=_run_log_command)

    agent_parser = command_parsers.add_parser(
        "agent",
        help="print the instructions that an agent needs to use notifier",
        description="Print the instructions that an agent needs to use notifier.",
    )
    agent_parser.set_defaults(run_command=_run_agent_command)
    return argument_parser


def _run_send_command(parsed_arguments: argparse.Namespace) -> int:
    """Send one notification and print its number and status.

    Config and channel errors happen before the journal row is created,
    so nothing is sent in that case.

    Args:
        parsed_arguments: The parsed `send` arguments.

    Returns:
        The exit code for the final status (see EXIT_CODES_BY_STATUS).
    """
    notifier_paths = resolve_notifier_paths()
    notifier_config = load_config(notifier_paths.config_file)
    channel_config = notifier_config.select_channel(parsed_arguments.channel)
    channel = build_channel(channel_config)
    with Journal.open(notifier_paths.journal_file) as journal:
        send_outcome = send_notification(
            journal=journal,
            channel_name=channel_config.channel_name,
            channel=channel,
            title=parsed_arguments.title,
            message=parsed_arguments.message,
            source=parsed_arguments.source,
        )
    print(_describe_send_outcome(send_outcome))
    return EXIT_CODES_BY_STATUS[send_outcome.channel_result.status]


def _run_log_command(parsed_arguments: argparse.Namespace) -> int:
    """Print one notification, or a filtered list, as text or JSON.

    Args:
        parsed_arguments: The parsed `log` arguments.

    Returns:
        0.

    Raises:
        NotifierError: A number and filters are given together, or the number does not exist.
    """
    notifier_paths = resolve_notifier_paths()
    if parsed_arguments.notification_number is not None:
        if _has_log_filters(parsed_arguments):
            raise NotifierError("Give a notification number or filters (--limit, --status, --source), not both.")
        with Journal.open(notifier_paths.journal_file) as journal:
            notification_record = journal.get(parsed_arguments.notification_number)
        if notification_record is None:
            raise NotifierError(f"Notification #{parsed_arguments.notification_number} is not in the journal.")
        if parsed_arguments.as_json:
            print(json.dumps(notification_record.to_json_dict(), indent=2, ensure_ascii=False))
        else:
            print(render_log_detail(notification_record))
        return 0

    status_filter = None
    if parsed_arguments.status is not None:
        status_filter = NotificationStatus(parsed_arguments.status)
    with Journal.open(notifier_paths.journal_file) as journal:
        notification_records = journal.list_recent(
            limit=parsed_arguments.limit or DEFAULT_LOG_LIMIT,
            status=status_filter,
            source=parsed_arguments.source,
        )
    if parsed_arguments.as_json:
        json_records = [notification_record.to_json_dict() for notification_record in notification_records]
        print(json.dumps(json_records, indent=2, ensure_ascii=False))
    else:
        print(render_log_table(notification_records))
    return 0


def _run_agent_command(parsed_arguments: argparse.Namespace) -> int:
    """Print the agent instructions that ship with the package.

    Args:
        parsed_arguments: The parsed `agent` arguments. There are none.

    Returns:
        0.
    """
    instructions_file = importlib.resources.files("notifier") / "agent_instructions.md"
    print(instructions_file.read_text(encoding="utf-8"), end="")
    return 0


def _describe_send_outcome(send_outcome: SendOutcome) -> str:
    """Build the one-line result of `notifier send`.

    Args:
        send_outcome: The result of the send.

    Returns:
        For example: Notification #42 accepted on channel "slack" (HTTP 200).
        The channel took the request. Delivery is not confirmed.
    """
    channel_result = send_outcome.channel_result
    return (
        f'Notification #{send_outcome.notification_id} {channel_result.status} '
        f'on channel "{send_outcome.channel_name}" ({channel_result.summary}). '
        f"{STATUS_EXPLANATIONS[channel_result.status]}"
    )


def _has_log_filters(parsed_arguments: argparse.Namespace) -> bool:
    """Tell if any `log` filter option is given.

    Args:
        parsed_arguments: The parsed `log` arguments.

    Returns:
        True when --limit, --status, or --source is given.
    """
    log_filter_values = (parsed_arguments.limit, parsed_arguments.status, parsed_arguments.source)
    return any(log_filter_value is not None for log_filter_value in log_filter_values)


def _non_blank_text(argument_text: str) -> str:
    """Accept a text argument only when it is not empty or only spaces.

    An empty Slack workflow variable makes the workflow fail, but Slack still answers "ok".

    Args:
        argument_text: The raw argument.

    Returns:
        The argument, unchanged.

    Raises:
        argparse.ArgumentTypeError: The text is blank.
    """
    if not argument_text.strip():
        raise argparse.ArgumentTypeError("must not be blank")
    return argument_text


def _positive_int(argument_text: str) -> int:
    """Accept an integer argument that is 1 or more.

    Args:
        argument_text: The raw argument.

    Returns:
        The integer.

    Raises:
        argparse.ArgumentTypeError: The text is not a positive integer.
    """
    try:
        parsed_number = int(argument_text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{argument_text!r} is not an integer") from None
    if parsed_number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return parsed_number
