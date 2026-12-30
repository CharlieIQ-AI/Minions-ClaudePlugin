# Minions Claude Code plugin

## Secret references

When setting a repository secret, provide a local reference rather than pasting the credential into chat. Use `env:NAME` for an environment variable, `file:PATH` for a UTF-8 file, or `keychain:SERVICE/ACCOUNT` for an operating-system keychain entry. macOS uses Keychain Access, Linux uses Secret Service (`secret-tool`), and Windows uses Credential Manager, where the generic credential's target name is the literal `SERVICE/ACCOUNT` (for example `cmdkey /generic:npm/ci /user:ci /pass`). The plugin resolves and stages the value locally, then asks for confirmation before writing it to Minions.

Never put a credential in a prompt or transcript.

## What this plugin installs

The plugin installs a `minions` MCP server connection for Claude Code, the `minions` skill
(`skills/minions/SKILL.md` — filing work, clearing blocked work, reporting status, diagnosing runs,
setting up a repository), plus SessionStart version-check and PreToolUse secret-reference and local-attachment upload hooks and the seed file upload hook (Pre- and PostToolUse on `add_service_seed`) in `hooks/hooks.json`, the task watch (PostToolUse and SessionStart hooks in `hooks/hooks.json` and a background monitor in `monitors/monitors.json`), and twenty slash commands:

- `/task` — File a work request with Minions
- `/unblock` — Review and unblock Minions work
- `/status` — Report Minions work status
- `/runs` — Report how Minions runs are looking
- `/reports` — Report Minions usage and analytics numbers
- `/setup-repo` — Set up a repository for Minions
- `/spec` — File an already-written spec with Minions verbatim
- `/why` — Explain what happened on a Minions ticket
- `/fix-ci` — Review a waiting CI auto-fix and decide it
- `/answer` — Answer a Minions clarification question
- `/merge` — Merge a Minions task that is ready
- `/depends` — Make one Minions task wait on one or more others
- `/pause` — Pause a Minions task
- `/resume` — Resume a paused Minions task
- `/delete` — Delete a Minions task or feature
- `/restore` — Restore a removed Minions task or feature
- `/watch` — Watch a Minions task or feature and alert me when it needs me
- `/unwatch` — Stop watching a Minions task or feature
- `/bugs` — List open Minions bugs
- `/org` — Show or switch the organization this Minions connection works in.
- `/mcp-servers` — Manage the MCP servers Minions agents can use.

## Seed files

`add_service_seed` with a local `path` uploads a database dump or SQL script for a repository's
pipeline service: SQL scripts up to 1 GB, dumps up to the limit your organization has (1 GB unless
Minions raised it, 32 GB at most). `hooks/resolve_seed_upload.py` hashes the file in one streaming pass
and asks you before anything is sent; Minions then hands back an upload URL over your
authenticated MCP connection, after checking you have Edit on the repository, and the hook streams
the file to it with curl. A file over 1 GB goes up in parts, each retried if it fails, and the
conversation waits until it is done, which can take hours on a slow connection. The URL never reaches the conversation. Claude
then calls `add_service_seed` once more with the `confirmWith` it is given, and Minions checks the
file's size, checksum and format before adding it.

## Watching tasks

The plugin can watch the tasks and features you hand off and tell you the moment one needs you:
a question to answer, a blocker, a CI auto-fix to decide, a handback or PR feedback, a sign-off,
CI failing at review, a task paused too long, or work ready for you to merge. When one does, the
plugin raises a desktop notification, and Claude shows what it needs with its full context and
offers the action. Nothing is changed without your answer.

**Nothing runs until you watch something.** The background monitor that checks watches starts in
a session only when you watch a task there (the `minions:watch` skill, `/watch`), so a session
that never watches anything runs nothing.

- **In the Claude Code desktop app** the plugin's monitor does not start, because the app starts no
  plugin monitors. Claude runs the same check as a background command instead. It appears among the
  session's background tasks, ends each time there is something to tell you, and Claude starts it
  again. Claude Code may ask you to allow the command (`watch-poller.sh … --until-event`); allow it for
  good, or it asks each time. While nothing changes it costs nothing. If you stop it, the session stops
  checking until you run `/watch` again.
- **Starting.** After you create, adopt, start or resume a task, or create a feature, Claude asks
  whether to watch it. `/watch [ticket key …]` starts one any time. A watched feature alerts when
  the feature itself, or any of its tasks, needs you. A watch ends on its own when the task or
  feature merges, reaches Done or is removed, with one line saying so.
- **One list for the computer.** Watches are not tied to the session that started them. Every
  Claude Code session on your computer that is checking watches alerts, and a watch started in one
  is checked by the others from their next check. `/unwatch [ticket key]` stops one watch, and
  `/unwatch` alone or `/unwatch all` stops every watch on the session's Minions organization, in
  every session; the others each say so in one line. A computer watches at most 25 tasks and
  features.
- **Next session.** When you start Claude Code in a folder a watch was started from, Claude asks
  whether this session should check your watches. `/clear`, `/compact` and `/resume` keep a
  session's checking running.
- **Settings** (`/plugin configure minions`): **Watch tasks** is `ask` (the default: offer first),
  `auto` (start without asking, here and in a new session) or `off` (never offer; `/watch` still
  works). **Watch reminder (minutes)** repeats the alert while the same thing still needs you,
  every 60 minutes by default; `0` turns reminders off. A session keeps the reminder setting it
  started watching with.
- **Desktop notifications.** On by default: a watched item needs you, its PR is ready for review,
  and it merged or is done. Off by default: an agent run failed, and every stage change. Choose with
  `/minions:watch settings`, or directly, for example `/minions:watch settings notify failed on`.
  The choice is this computer's and applies in every session; a `quiet` watch still notifies. With
  several sessions open you get one notification for each event. Starting a watch sends a test
  notification, so you know they work.
  - **Windows and WSL:** shown as Minions, with an Open in Minions button. The plugin adds one
    registry entry for your user (`HKCU\Software\Classes\AppUserModelId\Minions.ClaudeCode`), which
    is what gives them that name.
  - **macOS:** shown as Script Editor. Allow it under System Settings → Notifications. Clicking one
    does not open the task.
  - **Linux:** needs `notify-send` (`libnotify-bin` on Debian and Ubuntu, `libnotify` on Fedora and
    Arch).
  - **Over SSH, in a dev container or in Codespaces** they cannot reach your desktop, and Claude says
    so when the watch starts. Run the watch in Claude Code on your own computer, or turn on desktop
    notifications in your Minions profile.
  - **To turn all of them off on a computer,** set `MINIONS_DESKTOP_NOTIFICATIONS=off` in the
    environment Claude Code starts with. A watch already running picks it up when it is started
    again.
- **Needs Python 3.8 or newer.** Without it a watch is refused, and Claude says why.
- **Reported in the terminal only:** a watched task now waiting on another task, and a watch being
  stopped in another session.
- **How it works.** The watch list is `watch/watches.json` in the plugin's data folder, one list
  per Minions server and organization. The monitor (`monitors/monitors.json`,
  `hooks/watch_poller.py`; `"when": "on-skill-invoke:minions:watch"`) reads it once a minute,
  asks Minions about the watched tasks, and prints only when one changes in a way that matters, so
  a quiet watch costs nothing and an empty list costs no request. Sessions checking the same list
  share one answer (`watch/poll-*.json`) and one record of what was notified (`watch/notified.json`), so they send about one request a minute between them. Each session uses its own
  read-only watch token from the `watch_tasks` tool, valid 12 hours and accepted only by
  `GET /api/mcp/watch`; the plugin keeps it in `watch/<session id>.json`, out of the conversation,
  and asks for a new one when it expires. Once started, the monitor runs until its Claude Code
  window is closed (a monitor that exits is reported to Claude). A running monitor names itself in
  `watch/pid-<process>.running`, and a watch starts only while one is running, waiting up to 20
  seconds for one that is still starting.
- **Limits.** Alerts arrive only while a Claude Code session that is checking watches is open.
  Watches on another computer are separate. The list and the shared answer assume one Minions
  account per computer user: two accounts in the same organization signed in from one computer
  user share one list, and a session can show task titles and summaries fetched with the other
  account's token.

## Install from the marketplace

In Claude Code, add the marketplace and install the plugin:

```text
/plugin marketplace add charlieiq-ai/minions-claudeplugin
/plugin install minions@minions
```

Anyone working in this repository is offered the plugin automatically through the committed
`.claude/settings.json`.

## Use a non-production Minions host

The default MCP endpoint is `https://minions.charlieiq.ai/api/mcp`. To target staging or test,
run the same command used by the Minions profile page, replacing `<host>` with
`staging.minions.charlieiq.ai` or `test.minions.charlieiq.ai`:

```bash
claude mcp add --transport http minions https://<host>/api/mcp
```

You can also edit the `url` in a local copy of `.mcp.json`.

## Version check on session start

On every `SessionStart`, the hook compares the installed `plugin.json` version with the one served by your Minions host's `/api/plugin/version` (the host from your `minions` MCP configuration, else production). It prints a notice only when a newer version exists and says nothing when you are current or offline; it asks the server at most once every 24 hours and repeats a pending notice from its cache in between. It never runs the update itself — run `claude plugin update minions@minions` and then `/reload-plugins`, or ask Claude to run it.

## Run the developer-request eval suite

The plugin includes 42 developer-request cases under `evals/`. They exercise filing work,
clearing blockers, reporting status, diagnosing runs, repository setup, plugin updates, and the destructive-action safety gate.
Each case has an expectation and a mechanical prohibition; MCP responses come from local mocks,
so the suite does not contact a production Minions server or require a real ticket.

From the repository root, run one inexpensive pass with:

```bash
claude plugin eval ./plugins/minions --mocks record --runs 1 --no-publish
```

Use `--verbose` to inspect tool traces while developing a case. The command writes an HTML report
and `aggregate-result.json` below `plugins/minions/evals/results/` by default. Open the HTML report
to review each case's expectation/prohibition grader and its trace; a score of `1` means all
configured graders passed. Pass `--output-dir <path>` or `--report <path>` when you need a stable
artifact location. Keep `evals/case-index.yaml` in sync with the case directories.

The suite intentionally uses placeholder repositories, branches, and ticket keys. Do not run it
with `--mocks off` unless you deliberately want to authorize the real MCP server.

## Migration note

Personal permission allow-lists and `additionalDirectories` belong in
`.claude/settings.local.json`. If you already have an untracked `.claude/settings.json`, move
its contents to `.claude/settings.local.json` (or delete the file) before pulling this change.
Otherwise, `git pull` fails with `untracked working tree file '.claude/settings.json' would be
overwritten`. The committed settings file is shared and stays minimal.
