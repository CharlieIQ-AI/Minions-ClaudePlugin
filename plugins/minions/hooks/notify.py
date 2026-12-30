"""Desktop notifications for the Minions task watch (plugin README -> Watching tasks).

where() says whether this session can reach the user's desktop, and send() raises one notification:

    Windows and WSL  a toast named Minions, with an Open in Minions button, through PowerShell
    macOS            osascript, which macOS shows as Script Editor; clicking it opens nothing
    Linux            notify-send

Ticket text is untrusted. It is handed over as data (JSON on stdin, or arguments), never placed in
a script. Nothing here prints: the poller's stdout is what Claude reads.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

SEND_SECONDS = 10
HEADING_LIMIT = 100
BODY_LIMIT = 240

# What where() answers besides OK. The watch hook turns each into words for the user.
OK, OFF, SSH, CONTAINER, NO_TOOL = "ok", "off", "ssh", "container", "no_tool"
# Linux finds the desktop through these, and a monitor may be started without them, so the hook
# (which has the terminal's environment) stores them for the poller.
DESKTOP_VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")

_WSL_POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"

# Reads {"heading","body","url"} from stdin. Text goes in through the XML document's own methods, so
# it cannot add elements. The registry entry (per user) is what makes Windows name the sender
# "Minions"; without it Windows drops a toast from an unknown sender.
_TOAST = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json
$id = 'Minions.ClaudeCode'
$key = "HKCU:\Software\Classes\AppUserModelId\$id"
if (-not (Test-Path $key)) { New-Item -Path $key -Force | Out-Null }
New-ItemProperty -Path $key -Name DisplayName -Value 'Minions' -PropertyType String -Force | Out-Null
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text/><text/></binding></visual></toast>')
$text = $xml.GetElementsByTagName('text')
[void]$text.Item(0).AppendChild($xml.CreateTextNode($data.heading))
[void]$text.Item(1).AppendChild($xml.CreateTextNode($data.body))
if ($data.url) {
  $toast = $xml.DocumentElement
  $toast.SetAttribute('activationType', 'protocol')
  $toast.SetAttribute('launch', $data.url)
  $actions = $xml.CreateElement('actions')
  $action = $xml.CreateElement('action')
  $action.SetAttribute('content', 'Open in Minions')
  $action.SetAttribute('activationType', 'protocol')
  $action.SetAttribute('arguments', $data.url)
  [void]$actions.AppendChild($action)
  [void]$toast.AppendChild($actions)
}
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id)
$notifier.Show((New-Object Windows.UI.Notifications.ToastNotification $xml))
Start-Sleep -Milliseconds 300
if ("$($notifier.Setting)" -like 'Disabled*') { exit 3 }
"""


def is_wsl() -> bool:
    return sys.platform.startswith("linux") and bool(os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"))


def _powershell() -> str | None:
    if os.name == "nt":
        # By its full path: a search by name can find a powershell.exe in the project folder first.
        windows = os.environ.get("SystemRoot") or r"C:\Windows"
        path = os.path.join(windows, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        return path if os.path.exists(path) else None
    found = shutil.which("powershell.exe")
    if found:
        return found
    return _WSL_POWERSHELL if is_wsl() and os.path.exists(_WSL_POWERSHELL) else None


def where() -> str:
    """Whether a notification sent from here appears on the user's own desktop."""
    if (os.environ.get("MINIONS_DESKTOP_NOTIFICATIONS") or "").strip().lower() == "off":
        return OFF
    if any(os.environ.get(name) for name in ("REMOTE_CONTAINERS", "CODESPACES", "DEVCONTAINER")):
        return CONTAINER
    if any(os.environ.get(name) for name in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")):
        return SSH
    if sys.platform.startswith("linux") and any(Path(marker).exists() for marker in ("/.dockerenv", "/run/.containerenv")):
        return CONTAINER
    return OK if _command("", "", None) else NO_TOOL


def _command(heading: str, body: str, url: str | None) -> tuple[list[str], str | None] | None:
    """The command for this system and what goes on its stdin, or None when it has no notifier."""
    if os.name == "nt" or is_wsl():
        shell = _powershell()
        if shell is None:
            return None
        script = base64.b64encode(_TOAST.encode("utf-16-le")).decode("ascii")
        # ASCII JSON, so no console code page can change the text on the way.
        return ([shell, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", script],
                json.dumps({"heading": heading, "body": body, "url": url or ""}))
    if sys.platform == "darwin":
        tool = shutil.which("osascript")
        return ([tool, "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                 "-e", "end run", heading, body], None) if tool else None
    tool = shutil.which("notify-send")
    # The body may hold markup on Linux, so ticket text is escaped; "--" ends the options.
    escaped = body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return ([tool, "--app-name=Minions", "--", heading, escaped], None) if tool else None


def _clean(text: object, limit: int) -> str:
    line = " ".join("".join(char if char.isprintable() else " " for char in str(text or "")).split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _safe_url(url: object) -> str | None:
    """Only a web page: the button hands this to Windows, which would run any other scheme."""
    if not isinstance(url, str):
        return None
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    local = parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")
    return url if (parsed.scheme == "https" and parsed.hostname) or local else None


def send(heading: object, body: object, url: object = None, desktop: dict[str, str] | None = None) -> bool:
    """Raise one notification. False when it could not be shown; never raises."""
    built = _command(_clean(heading, HEADING_LIMIT), _clean(body, BODY_LIMIT), _safe_url(url))
    if built is None:
        return False
    command, data = built
    env = {**os.environ, **{name: value for name, value in (desktop or {}).items() if name in DESKTOP_VARIABLES}}
    # No input is an empty stream, never this process's own: a hook's stdin is Claude Code's.
    options: dict = {"input": (data or "").encode("ascii")}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,  # noqa: S603 - fixed command
                              timeout=SEND_SECONDS, check=False, env=env, **options)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return done.returncode == 0


def desktop_variables() -> dict[str, str]:
    return {name: os.environ[name] for name in DESKTOP_VARIABLES if os.environ.get(name)}
