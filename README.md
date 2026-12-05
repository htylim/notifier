# notifier

A small CLI that lets coding agents (Claude, Codex) send you a notification that interrupts you.
It also keeps a journal, so that you can later ask an agent "did you send that notification?"
and debug delivery problems.

Today there is one channel: a Slack Workflow Builder webhook that sends you a DM.
Add the workflow to your Slack VIP list. Then the phone plays a sound also when Slack
notifications are paused.

## For agents

Agents run this command and follow the text that it prints:

```bash
notifier agent
```

That text is the single source of truth for agent usage: when to send, the message format,
the resend rules, and how to check the journal. It comes from
`src/notifier/agent_instructions.md`. `notifier --help` also points agents to it.

## Install

Install the CLI globally from the committed `main` branch. Do not use an editable install.
With an editable install, a broken feature branch breaks notifications for every agent.

In the commands below, set `NOTIFIER_REPO_DIR` to the folder where you cloned this repo.

```bash
NOTIFIER_REPO_DIR="$HOME/code/notifier"
uv tool install "notifier @ git+file://$NOTIFIER_REPO_DIR@main"
```

This builds from the `main` ref in git. The branch that is checked out in the working
folder, and uncommitted changes, have no effect on the installed CLI.

`uv tool install` puts the `notifier` command in `~/.local/bin`. That folder must be on `PATH`.

### Update after a merge to main

Run the same command with `--reinstall`:

```bash
NOTIFIER_REPO_DIR="$HOME/code/notifier"
uv tool install --reinstall "notifier @ git+file://$NOTIFIER_REPO_DIR@main"
notifier --version
```

### Fallback

If uv cannot install from the `git+file` URL, install from a clean `main` checkout:

```bash
NOTIFIER_REPO_DIR="$HOME/code/notifier"
git -C "$NOTIFIER_REPO_DIR" switch main
git -C "$NOTIFIER_REPO_DIR" status --short   # must print nothing
uv tool install --reinstall "$NOTIFIER_REPO_DIR"
```

### Uninstall

```bash
uv tool uninstall notifier
```

## Config

The config file is `~/.config/notifier/config.toml`. You edit it by hand.
It is outside this repo, and `.gitignore` blocks any `config.toml` as a second guard.

```toml
default_channel = "slack"

[channels.slack]
type = "slack_workflow_webhook"
webhook_url = "https://hooks.slack.com/triggers/..."
```

- `default_channel`: the channel to use when `notifier send` gets no `--channel`.
- `[channels.<name>]`: one table for each channel. `type` selects the channel kind.
  The other keys are the settings of that kind.

The webhook URL is a secret: anyone with it can start the workflow.

- Keep the file private: `chmod 600 ~/.config/notifier/config.toml`.
- Never put the URL in this repo, in commits, in tests, or in chat messages.
- notifier never prints the URL and never writes it to the journal.

### Set up on a new machine

1. In Slack Workflow Builder, create a workflow that starts from a webhook.
   Give the webhook two text variables, `Title` and `Message` (with this exact case).
   Add a step that sends you a DM with both variables. Copy the webhook URL.
2. Create the folder and the file:

   ```bash
   mkdir -p ~/.config/notifier
   touch ~/.config/notifier/config.toml
   chmod 600 ~/.config/notifier/config.toml
   ```

3. Open the file in an editor and paste the config above, with the real webhook URL.
4. Do a test send:

   ```bash
   notifier send --title "Test: notifier works" --message "Test from the setup steps." --source "setup"
   ```

### Facts about the Slack workflow webhook

- notifier POSTs JSON with exactly the keys `Title` and `Message`. The keys are case-sensitive.
- With a missing or misspelled key, Slack still answers HTTP 200 `{"ok":true}`, but no DM arrives.
  So "accepted" means "Slack took the request", not "delivered".
- The DM shows plain text. Line breaks work and bare URLs become links.
  Markdown and Slack formatting show as literal characters.
- The limit is 1 request per second for each webhook.

## Files

| File | Default path | Content |
|---|---|---|
| Config | `~/.config/notifier/config.toml` (or `$XDG_CONFIG_HOME/notifier/`) | Channels and the default channel |
| Journal | `~/.local/state/notifier/journal.db` (or `$XDG_STATE_HOME/notifier/`) | SQLite record of every send |

Set `NOTIFIER_HOME` to move both files into one folder. Then notifier uses
`$NOTIFIER_HOME/config.toml` and `$NOTIFIER_HOME/journal.db`. The tests use this,
so they never touch your real files and never send a real notification.

## Commands

### `notifier send`

```bash
notifier send \
  --title "CI passed: PR #123 in acme-api" \
  --message "CI passed on PR #123.
Project: acme-api. Thread: fix flaky CI.
No action needed.
https://github.com/acme/acme-api/pull/123" \
  --source "acme-api: fix flaky CI"
```

It prints one line, for example:

```
Notification #42 accepted on channel "slack" (HTTP 200). The channel took the request. Delivery is not confirmed.
```

Add `--channel <name>` to use a channel other than the default.

### `notifier log`

```bash
notifier log                          # the 20 newest notifications
notifier log --limit 50
notifier log --status failed
notifier log --source "acme-api: fix flaky CI"
notifier log 42                       # one notification with all details
notifier log --json                   # JSON for agents (also works with the options above)
```

### `notifier agent`

Prints the instructions for agents (see "For agents").

## Statuses and exit codes

| Status | Exit code of `send` | Meaning |
|---|---|---|
| `sending` | (none) | The row exists and the send did not finish. If it stays, the process stopped during the send. |
| `accepted` | 0 | The channel took the request. Delivery is not confirmed. |
| `failed` | 1 | The channel surely did not take the request: Slack answered with an error, or no connection was made. A resend is safe. |
| `unknown` | 3 | No clear answer, for example a timeout. The DM can be on the phone already. Do not resend. |
| (error) | 2 | Wrong arguments, bad config, or a journal error. |

There is no "delivered" status, because the Slack webhook cannot confirm delivery.

## How it works

### Send flow

A send never holds a database lock during the network call:

1. Insert the journal row with status `sending`, and commit.
2. Call the channel, with no transaction open and a 10 second timeout.
3. Update the row to `accepted`, `failed`, or `unknown`, and commit.

Many agents can run `notifier` at the same time. The journal uses SQLite WAL mode and
a 5 second busy timeout, so parallel writers wait instead of failing.

### Journal schema

Real columns only for fields that `notifier log` filters or sorts on (number, timestamps,
channel name, source, status). Everything else is JSON text: `content_json` (title, message)
and `delivery_json` (channel type, HTTP status, response body, error).

## Development

```bash
uv sync
uv run pytest
uv run notifier --help
```

The tests mock HTTP. A guard makes any real HTTP request fail the test.

To try the CLI by hand without your real files, use a throwaway home and a fake URL:

```bash
export NOTIFIER_HOME="$(mktemp -d)"
printf 'default_channel = "slack"\n\n[channels.slack]\ntype = "slack_workflow_webhook"\nwebhook_url = "https://hooks.slack.com/triggers/FAKE/0/fake"\n' > "$NOTIFIER_HOME/config.toml"
uv run notifier send --title "Test" --message "Test" --source "dev"   # fails: the URL is fake
uv run notifier log
```

### Add a migration

1. Add a file `src/notifier/migrations/NNNN_short_name.sql` with the next number.
2. Never edit a migration file that is on `main`.
3. Add a test.

Every CLI run applies pending migrations in one `BEGIN IMMEDIATE` transaction, so parallel
first runs are safe. If the journal has a migration that the installed code does not know
(an older notifier is installed), notifier stops with a clear error and does not change
the database. Reinstall from `main` to fix it.

### Add a channel type

1. Add a module in `src/notifier/channels/` with a class that has a `channel_type` name,
   a `from_settings()` class method, and a `send()` method that returns a `ChannelResult`.
2. Add the class to `CHANNEL_CLASSES_BY_TYPE` in `src/notifier/channels/__init__.py`.
3. Add a `[channels.<name>]` table with the new `type` to the config.
