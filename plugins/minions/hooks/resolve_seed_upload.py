"""Upload a local seed file for add_service_seed (plugin README -> Seed files).

A seed file can be 32 GiB, so it never travels through the conversation or through an anonymous
upload slot. The upload slot comes from add_service_seed itself, over the authenticated MCP
connection, which checks Edit on the repository first. Two hook events make that one call from
the model's side:

PreToolUse (add_service_seed with `path`): hash the file in one streaming pass, ask the person
before anything leaves the computer, remember the path under its sha256, and send filename,
sizeBytes and sha256 in place of the path. Minions answers with status "upload_required" and a
presigned PUT bound to that size and checksum.

PostToolUse (add_service_seed answered "upload_required"): stream the remembered file to the
URL with curl, then hand Claude the result with the URL and headers removed and status
"uploaded"; a file over 1 GiB is not hashed whole but goes in parts, each hashed as it is sent and
sent again on its own when it fails. `confirmWith` names the one call that finishes the upload. On a failed PUT the result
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

# Importing the sibling module must not leave bytecode in the user's plugin directory.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_files import curl_path, deny, local_path  # noqa: E402

GIB = 1024 * 1024 * 1024
# The limits in Minions' lib/service-seeds.ts: a SQL script, any dump (an organization's own limit is
# lower, and Minions checks it before any bytes move), and the largest file sent in one PUT.
MAX_SQL_BYTES = GIB
MAX_DUMP_BYTES = 32 * GIB
MAX_SINGLE_PUT_BYTES = GIB
HASH_CHUNK = 4 * 1024 * 1024
# The PostToolUse hook's own timeout is 10800 s (hooks.json); curl stops first so the result can say why.
PUT_MAX_SECONDS = 870
PARTS_MAX_SECONDS = 10500
PARTS_AT_ONCE = 4
PART_TRIES = 8
PART_MAX_WAIT_SECONDS = 30
# A remembered path is only good for the call it was hashed for.
PENDING_MAX_AGE_SECONDS = 4 * 60 * 60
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


def _large_key(repo_label: object, filename: object, size: object) -> str:
    """The pending key of a file too large to hash up front, from what the slot's answer repeats."""
    return "large:" + hashlib.sha256(json.dumps([repo_label, filename, size]).encode("utf-8")).hexdigest()


def before_add(payload: dict, tool_input: dict) -> None:
    path_value = tool_input.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        return
    if "uploadId" in tool_input:
        deny("Pass either path or uploadId to add_service_seed, not both.")
        return
    path = local_path(path_value, payload.get("cwd"))
    filename = tool_input.get("filename") if isinstance(tool_input.get("filename"), str) else path.name
    try:
        if not path.is_file():
            deny(f'Could not upload seed file: "{path_value}" is not a file')
            return
        size = path.stat().st_size
        if size == 0:
            deny(f'Could not upload seed file: "{path_value}" is empty')
            return
        is_sql = filename.lower().endswith((".sql", ".sql.gz"))
        limit = MAX_SQL_BYTES if is_sql else MAX_DUMP_BYTES
        if size > limit:
            hint = "; upload a dump instead" if is_sql and tool_input.get("service") != "mysql" else ""
            deny(
                f'Could not upload seed file: "{path_value}" is {describe_size(size)}; '
                f"the limit is {limit // GIB} GB for {'a SQL script' if is_sql else 'a dump'}{hint}"
            )
            return
        large = size > MAX_SINGLE_PUT_BYTES
        digest = None if large else stream_sha256(path)
        key = digest or _large_key(tool_input.get("repoLabel"), filename, size)
        resolved = str(path.resolve())
        pending = _read_pending()
        if large and pending.get(key, {}).get("path", resolved) != resolved:
            deny("Could not upload seed file: another file with the same name and size is uploading to this repository. Wait for it to finish.")
            return
        pending[key] = {"path": resolved, "size": size, "mtime": path.stat().st_mtime_ns, "at": time.time()}
        _write_pending(pending)
    except OSError as error:
        deny(f'Could not upload seed file: could not read "{path_value}": {error}')
        return

    rewritten = {key: value for key, value in tool_input.items() if key != "path"}
    rewritten.update({"filename": filename, "sizeBytes": size})
    rewritten.pop("sha256", None)
    if digest:
        rewritten["sha256"] = digest
    target = f"{tool_input.get('service', '?')}/{tool_input.get('database', '?')} on {tool_input.get('repoLabel', '?')}"
    _hook_output(
        "PreToolUse",
        permissionDecision="ask",
        permissionDecisionReason=(
            f"Minions: upload {filename} ({describe_size(size)}) as a seed file for {target}. "
            "Agents on this repository can read seed data and may quote it in pull requests and comments."
            + (" This conversation waits until the upload finishes, up to 3 hours." if large else "")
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


def _header_args(headers: dict) -> list[str]:
    args: list[str] = []
    for name, value in headers.items():
        if not isinstance(name, str) or not _HEADER_NAME.match(name) or not isinstance(value, str) or "\n" in value or "\r" in value:
            raise ValueError("the upload slot named an invalid header")
        args += ["-H", f"{name}: {value}"]
    return args


def put_file(path: Path, url: str, headers: dict) -> None:
    command = [
        curl_path(), "-sS", "-X", "PUT", "--connect-timeout", "10", "--max-time", str(PUT_MAX_SECONDS),
        # -T streams the file from disk; nothing here reads a 1 GB file into memory.
        "-T", str(path), "-o", os.devnull, "-w", "%{http_code}", *_header_args(headers),
    ]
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


class _Refused(Exception):
    """An answer that sending again will not change."""


def _curl(method: str, url: str, headers: dict, body: bytes, deadline: float) -> tuple[int, bytes]:
    """One request with a body held in memory (a part, or a little JSON); the status and the answer."""
    seconds = max(1, min(PUT_MAX_SECONDS, int(deadline - time.monotonic())))
    command = [
        curl_path(), "-sS", "-X", method, "--connect-timeout", "10", "--max-time", str(seconds),
        "--data-binary", "@-", "-w", "\n%{http_code}", *_header_args(headers), "--", url,
    ]
    result = subprocess.run(command, input=body, capture_output=True, timeout=seconds + 10, check=False)  # noqa: S603
    if result.returncode != 0:
        raise ValueError(f"curl could not send the file (exit {result.returncode})")
    answer, _, status = result.stdout.rpartition(b"\n")
    return int(status or b"0"), answer


def _part_target(endpoint: str, number: int, digest: str, deadline: float) -> tuple[str, dict]:
    status, answer = _curl(
        "POST", endpoint, {"Content-Type": "application/json"},
        json.dumps({"parts": [{"partNumber": number, "sha256": digest}]}).encode("ascii"), deadline,
    )
    try:
        data = json.loads(answer)
    except ValueError:
        data = {}
    if 400 <= status < 500 and status != 429:
        raise _Refused(str(data.get("error") or f"Minions refused the upload (HTTP {status})"))
    try:
        part = data["parts"][0]
        url, headers = part["url"], part["headers"]
    except (KeyError, IndexError, TypeError):
        raise ValueError(f"Minions did not return an upload URL (HTTP {status})") from None
    if not _safe_url(url) or not isinstance(headers, dict):
        raise _Refused("the upload URL is not https")
    return url, headers


def put_parts(path: Path, endpoint: str, size: int, part_size: int, mtime: object) -> None:
    """Send the file in parts, a few at once; each one is tried again on its own with a new URL."""
    deadline = time.monotonic() + PARTS_MAX_SECONDS
    failed: list[BaseException] = []

    def check_time() -> None:
        if time.monotonic() >= deadline:
            raise _Refused(f"the upload did not finish within {PARTS_MAX_SECONDS // 60} minutes")

    def send(number: int) -> None:
        if failed:
            return
        try:
            with path.open("rb") as handle:
                handle.seek((number - 1) * part_size)
                body = handle.read(part_size)
            digest = hashlib.sha256(body).hexdigest()
            for attempt in range(1, PART_TRIES + 1):
                check_time()
                if failed:
                    return
                try:
                    url, headers = _part_target(endpoint, number, digest, deadline)
                    status, _ = _curl("PUT", url, headers, body, deadline)
                    if 200 <= status < 300:
                        return
                    raise ValueError(f"the storage refused part {number} (HTTP {status})")
                except (ValueError, subprocess.SubprocessError):
                    if attempt == PART_TRIES:
                        raise
                    time.sleep(min(2 ** (attempt - 1), PART_MAX_WAIT_SECONDS))
        except Exception as error:  # noqa: BLE001 - reported below; the other parts stop on it
            failed.append(error)

    with ThreadPoolExecutor(max_workers=PARTS_AT_ONCE) as pool:
        list(pool.map(send, range(1, (size + part_size - 1) // part_size + 1)))
    if failed:
        raise ValueError(str(failed[0]) or type(failed[0]).__name__)
    after = path.stat()
    if after.st_size != size or after.st_mtime_ns != mtime:
        raise ValueError(f"{path.name} changed while it was uploading")


def drop_slot(endpoint: str) -> None:
    """Best effort: Minions also clears an abandoned upload on its own."""
    try:
        _curl("DELETE", endpoint.removesuffix("/parts"), {}, b"", time.monotonic() + 15)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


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
    part_size = upload.get("partSizeBytes")
    large = isinstance(part_size, int) and part_size > 0
    digest = _large_key(doc.get("repoLabel"), upload.get("filename"), upload.get("sizeBytes")) if large else upload.get("sha256")
    confirm = json.dumps(doc.get("confirmWith")) if isinstance(doc.get("confirmWith"), dict) else "repoLabel and uploadId"
    pending = _read_pending()
    entry = pending.get(digest) if isinstance(digest, str) and (large or _SHA256.match(digest)) else None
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
            raise ValueError(f"{path.name} changed after it was {'checked' if large else 'hashed'}")
        if large:
            try:
                put_parts(path, upload["url"], entry["size"], part_size, entry.get("mtime"))
            except Exception:
                drop_slot(upload["url"])
                raise
        else:
            put_file(path, upload["url"], headers)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        note = (
            f"The Minions plugin could not upload the file: {error}. Nothing was added; "
            "tell the user, and call add_service_seed with the path again to retry."
        )
        _hook_output("PostToolUse", updatedToolOutput=_redacted(doc, "upload_failed", note))
        return
    finally:
        # Read again: the upload can take hours, and another one may have been remembered since.
        pending = _read_pending()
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
