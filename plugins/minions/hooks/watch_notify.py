"""Which watch events raise a desktop notification, and the one-per-event claim across sessions.

The computer's choices are in watches.json (`settings.notify`), read on every poll, so a change
applies in every session at once. Every session polls, so each one sees the same event:
<plugin data>/watch/notified.json records who has it, and only the session that claims an event
sends it. A claim is written before sending and taken back when sending fails.

    {"claims": {"<endpoint>|<org id>": {"DEMO-42": {"needs_you|clarify|q|118": 1731100000.0}}}}
"""

from __future__ import annotations

import time
from pathlib import Path

import notify
import watch_list
import watch_state

# In the order the settings question lists them: name -> (on by default, its label).
EVENTS = {
    "needs_you": (True, "Needs you"),
    "pr_ready": (True, "PR ready for review"),
    "done": (True, "Merged or done"),
    "run_failed": (False, "Agent run failed"),
    "stage": (False, "Stage changes"),
}
FAILED_OUTCOMES = ("failed", "error")
CLAIM_FILE = "notified.json"
CLAIM_SECONDS = 7 * 24 * 60 * 60
# The same stage or the same ending can come round again, so those claims only cover the other
# sessions' next polls.
REPEATABLE_SECONDS = 10 * 60


def choices() -> dict[str, bool]:
    stored = (watch_list.read_shared().get("settings") or {}).get("notify")
    stored = stored if isinstance(stored, dict) else {}
    return {name: stored[name] if isinstance(stored.get(name), bool) else default for name, (default, _) in EVENTS.items()}


def set_choices(changes: object) -> None:
    wanted = {name: value for name, value in changes.items() if name in EVENTS and isinstance(value, bool)} \
        if isinstance(changes, dict) else {}
    if not wanted:
        return
    with watch_list.update_shared() as shared:
        settings = shared.get("settings") if isinstance(shared.get("settings"), dict) else {}
        stored = settings.get("notify") if isinstance(settings.get("notify"), dict) else {}
        settings["notify"] = {**stored, **wanted}
        shared["settings"] = settings


def describe_choices() -> str:
    on = choices()
    return ", ".join(f"{label} {'on' if on[name] else 'off'}" for name, (_, label) in EVENTS.items())


def _path() -> Path:
    return watch_state.data_dir() / CLAIM_FILE


class _Claims:
    """notified.json, read and changed under its lock."""

    def __init__(self, scope: str, key: str, now: float) -> None:
        self.scope, self.key, self.now = scope, key, now

    def _update(self, change) -> object:
        path = _path()
        with watch_state.locked(path):
            data = watch_state.read_state(path) or {}
            claims = data.get("claims") if isinstance(data.get("claims"), dict) else {}
            kept: dict = {}
            for scope, keys in claims.items():
                for key, entries in (keys.items() if isinstance(keys, dict) else []):
                    fresh = {name: at for name, at in (entries.items() if isinstance(entries, dict) else [])
                             if isinstance(at, (int, float)) and self.now - at < CLAIM_SECONDS}
                    if fresh:
                        kept.setdefault(scope, {})[key] = fresh
            mine = kept.setdefault(self.scope, {}).setdefault(self.key, {})
            answer = change(mine)
            watch_state._write(path, {"claims": kept})  # noqa: SLF001 - the one atomic, owner-only writer
        return answer

    def take(self, name: str, again_after: float) -> bool:
        def change(mine: dict) -> bool:
            if name in mine and self.now - mine[name] < again_after:
                return False
            mine[name] = self.now
            return True
        return bool(self._update(change))

    def give_back(self, name: str) -> None:
        self._update(lambda mine: mine.pop(name, None))

    def clear_needs_you(self) -> None:
        def change(mine: dict) -> None:
            for name in [name for name in mine if name.startswith("needs_you|")]:
                del mine[name]
        self._update(change)


def cleared(scope: str, key: str, now: float) -> None:
    """The blocker is gone: the same one coming back notifies again."""
    _Claims(scope, key, now).clear_needs_you()


def shown_here(scope: str, task: dict, now: float) -> None:
    """Claim a blocker Claude is showing the user as the watch starts."""
    _Claims(scope, str(task.get("key")), now).take(needs_you_alert(task)["id"], CLAIM_SECONDS)


def progress_alerts(entry: dict, task: dict) -> list[dict]:
    """The PR ready, run failed and stage alerts in one poll answer; records what it saw in `entry`.

    The first answer only seeds, like the progress lines, so starting a watch notifies nothing old.
    An older Minions without readyPrs sends no PR ready notification.
    """
    progress = task.get("progress")
    if not isinstance(progress, dict):
        return []
    job = progress.get("job") if isinstance(progress.get("job"), dict) else {}
    ready = {pr["url"]: pr for pr in progress.get("readyPrs") or [] if isinstance(pr, dict) and isinstance(pr.get("url"), str)}
    failed = job.get("id") if job.get("completedAt") and job.get("outcome") in FAILED_OUTCOMES else None
    status = progress.get("status")
    seen = entry.get("notifySeen")
    entry["notifySeen"] = {"ready": sorted(ready), "failed": failed, "status": status}
    if not isinstance(seen, dict):
        return []
    key, title, url = task.get("key"), task.get("title") or "", task.get("url")
    alerts = []
    for pr_url in ready:
        if pr_url not in (seen.get("ready") or []):
            number = ready[pr_url].get("number")
            alerts.append({"event": "pr_ready", "id": f"pr_ready|{pr_url}", "url": url, "number": number,
                           "heading": "PR ready for review", "body": f"{key} · PR #{number}, {title}"})
    if failed is not None and failed != seen.get("failed"):
        role = str(job.get("role") or "agent").replace("-", " ")
        alerts.append({"event": "run_failed", "id": f"run_failed|{failed}", "url": url, "heading": f"{key}: agent run failed",
                       "body": f"The {role} run on {job.get('key') or key} failed. {title}"})
    if status and seen.get("status") and status != seen["status"]:
        alerts.append({"event": "stage", "id": f"stage|{status}", "url": url, "again": REPEATABLE_SECONDS,
                       "heading": f"{key} moved to {status}", "body": title})
    return alerts


def needs_you_alert(task: dict, reminder_seconds: float | None = None) -> dict:
    """`reminder_seconds` for a reminder: the blocker's claim is old by then, so its age decides."""
    alert = {"event": "needs_you", "id": f"needs_you|{task.get('fingerprint') or ''}", "url": task.get("url"),
             "heading": f"{task.get('key')} needs you", "body": task.get("summary") or task.get("title") or ""}
    if reminder_seconds is not None:
        # A little under the gap: sessions reach it up to a poll apart, and only the first may send.
        alert["again"] = max(60.0, reminder_seconds - 120)
    return alert


def done_alert(task: dict) -> dict | None:
    """None for removed work: someone chose that, and it is not a finish."""
    progress = task.get("progress") if isinstance(task.get("progress"), dict) else {}
    outcome = progress.get("outcome")
    if outcome not in ("merged", "done"):
        if "outcome" in progress or task.get("status") != "Done":
            return None
        outcome = "done"
    return {"event": "done", "id": "done", "again": REPEATABLE_SECONDS, "url": task.get("url"),
            "heading": f"{task.get('key')} {'merged' if outcome == 'merged' else 'is done'}", "body": task.get("title") or ""}


def combine(alerts: list[dict]) -> list[tuple[dict, list[dict]]]:
    """One key's alerts from one poll as (what to show, every alert it stands for).

    The most useful one speaks for the rest: a task that needs you because its PR is ready is one
    notification. A failed run is a separate fact and keeps its own.
    """
    on = choices()
    wanted = [alert for alert in alerts if on[alert["event"]]]
    rest = [alert for alert in wanted if alert["event"] == "run_failed"]
    order = ("needs_you", "done", "pr_ready", "stage")
    main = sorted((alert for alert in wanted if alert["event"] in order), key=lambda alert: order.index(alert["event"]))
    shown = [(alert, [alert]) for alert in rest]
    if main:
        lead = dict(main[0])
        numbers = [f"PR #{alert['number']}" for alert in main if alert["event"] == "pr_ready"]
        if numbers and lead["event"] == "needs_you":
            lead["body"] = f"{lead['body'].rstrip('.')}. {' and '.join(numbers)} {'is' if len(numbers) == 1 else 'are'} ready for review."
        elif lead["event"] == "pr_ready" and len(numbers) > 1:
            lead["heading"], lead["body"] = "PRs ready for review", lead["body"].replace(numbers[0], " and ".join(numbers), 1)
        shown.insert(0, (lead, main))
    return shown


def deliver(scope: str, key: str, alerts: list[dict], state: dict, now: float | None = None) -> str | None:
    """Show one key's alerts. Returns how its needs_you alert went, for the line Claude reads:

    sent    a notification for it went out, from this session or another
    off     the user turned these off (in the settings, or all of them with
            MINIONS_DESKTOP_NOTIFICATIONS=off), so nothing else should alert them either
    failed  nothing reached the desktop
    """
    current = time.time() if now is None else now
    claims = _Claims(scope, key, current)
    place = state.get("desktop", notify.OK)
    reachable = place == notify.OK
    wants_answer = any(alert["event"] == "needs_you" for alert in alerts)
    answer = "off" if wants_answer and not choices()["needs_you"] else None
    for shown, covers in combine(alerts):
        speaks_for_need = any(alert["event"] == "needs_you" for alert in covers)
        if not reachable:
            if speaks_for_need:
                answer = "off" if place == notify.OFF else "failed"
            continue
        taken = [alert["id"] for alert in covers if claims.take(alert["id"], alert.get("again", CLAIM_SECONDS))]
        # Another session has already shown the one that speaks for the rest.
        sent = True
        if shown["id"] in taken:
            sent = notify.send(shown["heading"], shown["body"], shown.get("url"), state.get("desktopEnv"))
            if not sent:
                for name in taken:
                    claims.give_back(name)
        if speaks_for_need:
            answer = "sent" if sent else "failed"
    return answer


# What the hook tells Claude when a watch starts.

def start_note(keys: list[str], state: dict, endpoint: str) -> str:
    """Sends the test notification for newly watched keys, and says what the user should know."""
    named = ", ".join(keys)
    place = state.get("desktop")
    if place == notify.OFF:
        return ""
    if place == notify.OK:
        if notify.send("Minions notifications are on", f"Alerts for {named} will appear here.", None, state.get("desktopEnv")):
            allow = {"mac": "System Settings, then Notifications, and allow Script Editor",
                     "windows": "Windows Settings, then System, then Notifications, and allow Minions",
                     "linux": "their desktop's notification settings"}[_system()]
            on = [label for name, (_, label) in EVENTS.items() if choices()[name]]
            return (
                f"Minions desktop notifications: a test notification was just sent for {named}. Tell the user, in at most "
                f"three short lines: which events notify them ({', '.join(on) or 'none, they turned all of them off'}); that a test "
                f"notification was sent, and if they did not see it to turn off Do Not Disturb and open {allow}; and that "
                "/minions:watch settings chooses what notifies them."
            )
        why = "This computer refused the test notification. Tell them to check that notifications are allowed for " \
              f"{ {'mac': 'Script Editor', 'windows': 'Minions', 'linux': 'notify-send'}[_system()] }"
        return f"Minions desktop notifications: {named} is being watched, but desktop notifications will not appear. {why}. " \
               "Until then, alerts appear in this terminal only."
    if place == notify.NO_TOOL:
        missing = {
            "linux": "This Linux computer has no notify-send command. They can install it (libnotify-bin on Debian and Ubuntu, "
                     "libnotify on Fedora and Arch), then start the watch again",
            "mac": "This Mac has no osascript command",
            "windows": "PowerShell was not found on this computer",
        }[_system()]
        return f"Minions desktop notifications: tell the user {named} is being watched, but desktop notifications will not appear. " \
               f"{missing}. Until then, alerts appear in this terminal only."
    machine = "on a remote host over SSH" if place == notify.SSH else "inside a container"
    return (
        f"Minions desktop notifications: tell the user {named} is being watched, but desktop notifications will not appear on "
        f"their computer, because Claude Code is running {machine}. Alerts appear in this terminal while the session is open. To "
        f"get them on their desktop they can either run /minions:watch {' '.join(keys)} in Claude Code on their own computer, or turn on "
        f"desktop notifications in their Minions profile: {endpoint}/profile"
    )


def _system() -> str:
    import sys
    if notify.is_wsl() or sys.platform == "win32":
        return "windows"
    return "mac" if sys.platform == "darwin" else "linux"
