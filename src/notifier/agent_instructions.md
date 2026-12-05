# notifier: instructions for agents

notifier sends the user a notification that interrupts them. Today it is a Slack DM
that rings their phone, also when all their other apps are muted. Use it with care.

## When to send

- Send a notification only when the user explicitly asked to be notified.
  Example: "notify me when CI passes".
- Never send a notification on your own initiative.
- You decide only WHEN to send: send when the event that the user named happens.
- Send one notification for each request, unless the user asked for more.

## How to send

    notifier send \
      --title "CI passed: PR #123 in acme-api" \
      --message "CI passed on PR #123.
    Project: acme-api. Thread: fix flaky CI.
    No action needed.
    https://github.com/acme/acme-api/pull/123" \
      --source "acme-api: fix flaky CI"

- Channel: do not pass --channel. Pass it only when the user named a channel in the
  request. Otherwise the configured default channel applies.
- Title: the short outcome, less than 80 characters.
  Examples: "CI passed: PR #123 in acme-api", "Deploy failed: acme-api staging".
- Message: plain text, one idea on each line, in this order:
  1. What happened.
  2. The project and the thread.
  3. What the user must do, or "No action needed."
  4. A bare URL, when one is useful.
- Do not use markdown or Slack formatting (*bold*, _italic_, `code`, <url|text>).
  The user sees these characters as they are.
- Source: always pass --source, with the project name and a short thread label.
  Use the same source each time in the same thread.

## Read the result

The command prints one line with the notification number and its status.
The exit code also tells the status:

| Status   | Exit code | Meaning                                                             |
|----------|-----------|---------------------------------------------------------------------|
| accepted | 0         | The channel took the request. Delivery to the phone is not confirmed. |
| failed   | 1         | The channel surely did not take the request.                        |
| unknown  | 3         | No clear answer. The notification can be on the phone already.      |
| (error)  | 2         | Wrong arguments, bad config, or a journal error. See the message.   |

When you tell the user about a notification, give its number.

## Resend rules: do not spam the user

A missed notification is better than too many notifications.

- Resend only when the status is "failed". That is the only status that confirms
  that the notification did not go out.
- Resend at most 2 times for one event (3 sends in total).
  Wait at least 5 seconds before each resend.
- Never resend when the status is "accepted", "unknown", or "sending".
- Never resend after exit code 2. Fix the command, or tell the user.
- If the last send is not "accepted", tell the user in your reply.
  Give the notification numbers and the errors.

## Check the journal

The journal records every send. Use it when the user asks if a notification went out,
and before a resend, to make sure that you did not send it already.

    notifier log --json --source "<your source>"   # notifications from this thread
    notifier log --json --limit 20                 # the latest notifications
    notifier log --json --status failed            # failures
    notifier log 42 --json                         # one notification, with all details

Status "sending" means that the process stopped during the send.
The result is not known. Do not resend.
