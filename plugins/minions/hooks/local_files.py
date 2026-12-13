"""Helpers the local-file hooks share: resolve_attachment_paths.py and resolve_seed_upload.py.

Both turn a path the model passed into a file on this computer, refuse with a PreToolUse deny the
model can read, and send bytes with curl. One copy, so a fix to path handling reaches both.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path


def deny(reason: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


def local_path(value: str, cwd: object) -> Path:
    """The file `value` names: `~` expanded, a relative path taken from the session's cwd."""
    expanded = os.path.expanduser(value)
    if os.path.isabs(expanded):
        return Path(expanded)
    base = cwd if isinstance(cwd, str) and cwd else os.environ.get("PWD", os.getcwd())
    return Path(base) / expanded


def curl_path() -> str:
    command = shutil.which("curl")
    if command is None:
        raise ValueError("curl is unavailable")
    return command
