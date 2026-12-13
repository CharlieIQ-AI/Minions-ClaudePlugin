"""Upload a local seed file for add_service_seed (plugin README -> Seed files).

A seed file can be 1 GiB, so it never travels through the conversation or through an anonymous
upload slot. The upload slot comes from add_service_seed itself, over the authenticated MCP
connection, which checks Edit on the repository first. Two hook events make that one call from
the model's side:

PreToolUse (add_service_seed with `path`): hash the file in one streaming pass, ask the person
before anything leaves the computer, remember the path under its sha256, and send filename,
sizeBytes and sha256 in place of the path. Minions answers with status "upload_required" and a
presigned PUT bound to that size and checksum.

PostToolUse (add_service_seed answered "upload_required"): stream the remembered file to the
URL with curl, then hand Claude the result with the URL and headers removed and status
"uploaded"; `confirmWith` names the one call that finishes the upload. On a failed PUT the result
says so instead, and the slot expires unused. The replacement is a content-block list, the shape
Claude Code takes for an MCP tool's output; any other shape is dropped and Claude would read the
original result, presigned URL included.

Every path exits 0: a hook failure must never break the tool call it follows, and a refusal is
reported as a deny the model can read.
"""

from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

# Importing the sibling module must not leave bytecode in the user's plugin directory.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_files import curl_path, deny, local_path  # noqa: E402

MAX_SEED_BYTES = 1024 * 1024 * 1024  # MAX_SEED_FILE_BYTES in Minions' lib/service-seeds.ts
HASH_CHUNK = 4 * 1024 * 1024
# The hook's own timeout is 900 s (hooks.json); curl stops first so the result can say why.
PUT_MAX_SECONDS = 870
# A remembered path is only good for the call it was hashed for.
PENDING_MAX_AGE_SECONDS = 2 * 60 * 60
URL_PLACEHOLDER = "[uploaded by the Minions plugin]"
_TOOL = re.compile(r"^mcp__.*minions.*__add_service_seed$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_HEADER_NAME = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def data_dir() -> Path:
    base = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(
        os.environ.get("HOME") or os.path.expanduser("~"), ".claude", "plugins", "minions"
    )
    return Path(base) / "seed-uploads"


def _pending_path() -> Path:
    return data_dir() / "pending.json"


def _read_pending() -> dict:
    try:
        with _pending_path().open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    now = time.time()
    return {
        key: entry
        for key, entry in data.items()
        if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float)) and now - entry["at"] < PENDING_MAX_AGE_SECONDS
    }


def _write_pending(pending: dict) -> None:
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".pending-", suffix=".json", dir=str(directory))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(pending, handle)
        os.replace(tmp, _pending_path())
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _hook_output(event: str, **fields: object) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}}))


def describe_size(size: int) -> str:
    if size >= 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024 * 1024):.2f} GB"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} bytes"


def stream_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def before_add(payload: dict, tool_input: dict) -> None:
    path_value = tool_input.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        return
    if "uploadId" in tool_input:
        deny("Pass either path or uploadId to add_service_seed, not both.")
        return
    path = local_path(path_value, payload.get("cwd"))
    try:
        if not path.is_file():
            deny(f'Could not upload seed file: "{path_value}" is not a file')
            return
        size = path.stat().st_size
        if size == 0:
            deny(f'Could not upload seed file: "{path_value}" is empty')
            return
        if size > MAX_SEED_BYTES:
            deny(f'Could not upload seed file: "{path_value}" is {describe_size(size)}; the limit is 1 GB per file')
            return
        digest = stream_sha256(path)
        pending = _read_pending()
        pending[digest] = {"path": str(path.resolve()), "size": size, "at": time.time()}
        _write_pending(pending)
    except OSError as error:
        deny(f'Could not upload seed file: could not read "{path_value}": {error}')
        return

    filename = tool_input.get("filename") if isinstance(tool_input.get("filename"), str) else path.name
    rewritten = {key: value for key, value in tool_input.items() if key != "path"}
    rewritten.update({"filename": filename, "sizeBytes": size, "sha256": digest})
    target = f"{tool_input.get('service', '?')}/{tool_input.get('database', '?')} on {tool_input.get('repoLabel', '?')}"
    _hook_output(
        "PreToolUse",
        permissionDecision="ask",
        permissionDecisionReason=(
            f"Minions: upload {filename} ({describe_size(size)}) as a seed file for {target}. "
            "Agents on this repository can read seed data and may quote it in pull requests and comments."
        ),
        updatedInput=rewritten,
    )


def _json_documents(value: object):
    """Yield every dict inside a tool response, including JSON objects carried as text."""
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _json_documents(item)
    elif isinstance(value, list):
        for item in value:
            yield from _json_documents(item)
    elif isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            parsed = json.loads(value)
        except ValueError:
            return
        yield from _json_documents(parsed)


def _slot(response: object) -> dict | None:
    for doc in _json_documents(response):
        if doc.get("status") == "upload_required" and isinstance(doc.get("upload"), dict):
            return doc
    return None


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _safe_url(url: object) -> bool:
    """https anywhere; plain http only to this machine (the local stack)."""
    if not isinstance(url, str) or any(ch.isspace() for ch in url):
        return False
    parts = urlsplit(url)
    if parts.scheme == "https":
        return bool(parts.netloc)
    return parts.scheme == "http" and _is_loopback(parts.hostname or "")


def put_file(path: Path, url: str, headers: dict) -> None:
    command = [
        curl_path(), "-sS", "-X", "PUT", "--connect-timeout", "10", "--max-time", str(PUT_MAX_SECONDS),
        # -T streams the file from disk; nothing here reads a 1 GB file into memory.
        "-T", str(path), "-o", os.devnull, "-w", "%{http_code}",
    ]
    for name, value in headers.items():
        if not isinstance(name, str) or not _HEADER_NAME.match(name) or not isinstance(value, str) or "\n" in value or "\r" in value:
            raise ValueError("the upload slot named an invalid header")
        command += ["-H", f"{name}: {value}"]
    # The URL goes last and on its own, so it is never parsed as an option.
    command += ["--", url]
    result = subprocess.run(command, capture_output=True, timeout=PUT_MAX_SECONDS + 10, check=False)  # noqa: S603
    status = result.stdout.decode("ascii", "replace").strip()
    if result.returncode == 28:
        raise ValueError(f"the upload did not finish within {PUT_MAX_SECONDS // 60} minutes")
    if result.returncode != 0:
        raise ValueError(f"curl could not send the file (exit {result.returncode})")
    if not status.startswith("2"):
        raise ValueError(f"the storage refused the file (HTTP {status or 'unknown'})")


def _redacted(doc: dict, status: str, note: str) -> list[dict]:
    """The result Claude reads instead: one text block holding the result without the URL.

    Claude Code replaces an MCP tool's output only with a string or a list of content blocks; a
    bare object is not that shape, and Claude would get the original result with the URL.
    """
    out = copy.deepcopy(doc)
    out["status"] = status
    upload = out["upload"]
    upload["url"] = URL_PLACEHOLDER
    upload["headers"] = {}
    out["next"] = note
    return [{"type": "text", "text": json.dumps(out)}]


def after_add(response: object) -> None:
    doc = _slot(response)
    if doc is None:
        return
    upload = doc["upload"]
    digest = upload.get("sha256")
    confirm = json.dumps(doc.get("confirmWith")) if isinstance(doc.get("confirmWith"), dict) else "repoLabel and uploadId"
    pending = _read_pending()
    entry = pending.get(digest) if isinstance(digest, str) and _SHA256.match(digest) else None
    if entry is None:
        # A slot asked for without a path (another client, or the model passing sha256 itself):
        # whoever asked does the PUT, so the result goes through untouched.
        return
    try:
        path = Path(entry["path"])
        if not _safe_url(upload.get("url")):
            raise ValueError("the upload URL is not https")
        headers = upload.get("headers") if isinstance(upload.get("headers"), dict) else {}
        if path.stat().st_size != entry.get("size") or path.stat().st_size != upload.get("sizeBytes"):
            raise ValueError(f"{path.name} changed after it was hashed")
        put_file(path, upload["url"], headers)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        note = (
            f"The Minions plugin could not upload the file: {error}. Nothing was added; "
            "tell the user, and call add_service_seed with the path again to retry."
        )
        _hook_output("PostToolUse", updatedToolOutput=_redacted(doc, "upload_failed", note))
        return
    finally:
        pending.pop(digest, None)
        try:
            _write_pending(pending)
        except OSError:
            pass
    note = f"The file is uploaded. Call add_service_seed with exactly {confirm} to check it and add it to the repository."
    _hook_output("PostToolUse", updatedToolOutput=_redacted(doc, "uploaded", note))


def main(argv: list[str]) -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(payload, dict):
        return 0
    tool_name = payload.get("tool_name", payload.get("toolName", ""))
    if not isinstance(tool_name, str) or not _TOOL.match(tool_name):
        return 0
    event = payload.get("hook_event_name") or (argv[1] if len(argv) > 1 else "")
    if event == "PreToolUse":
        tool_input = payload.get("tool_input", payload.get("toolInput", {}))
        if isinstance(tool_input, dict):
            before_add(payload, tool_input)
    elif event == "PostToolUse":
        after_add(payload.get("tool_response", payload.get("toolResponse")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
