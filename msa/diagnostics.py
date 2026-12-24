"""Best-effort, sanitized diagnostics for the isolated executor process.

Nothing in this module may change a task's outcome.  Callers get False when a
log record cannot be written; they never get an exception from logging.
"""

from __future__ import annotations

import os
import re
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

MAX_LOG_BYTES = 1024 * 1024
LOCK_TIMEOUT_SECONDS = 0.05
SOURCE_ROOT = Path(__file__).resolve().parents[1]

_SENSITIVE_VALUE = re.compile(
    r"""(?i)(["']?(?:cdk|access[_-]?token|refresh[_-]?token|id[_-]?token|token|api[_-]?key|apikey|client[_-]?secret|secret|password|passwd|pwd|authorization|cookie|private[_-]?key)["']?\s*[:=]\s*)(["']?)([^"'\r\n,;&}]+)\2"""
)
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_KNOWN_TOKEN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"
)
_WINDOWS_PROFILE = re.compile(
    r"""(?i)(?<![A-Za-z0-9])[A-Za-z]:[\\/]{1,2}Users[\\/]{1,2}[^\\/\s"'<>|:*?]+"""
)
_UNIX_PROFILE = re.compile(r"""(?i)(?<![A-Za-z0-9])/(?:home|Users)/[^/\s"']+""")


def data_root(root=None) -> Path:
    if root is not None:
        return Path(root)
    configured = os.getenv("MSA_DATA")
    return Path(configured) if configured else SOURCE_ROOT / "user"


def _path_variants(value: str) -> set[str]:
    value = value.rstrip("\\/")
    if len(value) < 3:
        return set()
    variants = {value}
    if "\\" in value:
        variants.add(value.replace("\\", "/"))
        variants.add(value.replace("\\", "\\\\"))
        variants.add(value.replace("\\", "\\/"))
    try:
        uri = Path(value).as_uri()
        variants.update((uri, uri.replace("%3A", ":").replace("%3a", ":")))
    except (ValueError, OSError):
        pass
    return {item for item in variants if len(item) >= 3}


def _identity_replacements(root=None):
    root = data_root(root)
    candidates: list[tuple[str, str]] = [(str(root), "<DATA>")]
    for variable in ("USERPROFILE", "HOME"):
        if os.getenv(variable):
            candidates.append((os.environ[variable], "<USER>"))
    candidates.append((str(SOURCE_ROOT), "<APP>"))
    candidates.append((str(Path(sys.executable).resolve().parent), "<APP>"))
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        candidates.append((str(bundle_dir), "<APP>"))
    for value, label in candidates:
        if os.getenv("MSA_DATA") and value == str(root):
            # The explicit override is the data directory even when it looks
            # like the source tree (for example during diagnostics tests).
            label = "<DATA>"
        try:
            path_key = os.path.normcase(os.path.abspath(value))
        except (OSError, ValueError):
            path_key = value
        if len(value.strip("\\/")) < 3:
            continue
        for variant in _path_variants(value):
            yield variant, label, path_key


def redact(text: str, root=None) -> str:
    """Remove local identity prefixes and common credential forms from text.

    This is a defense-in-depth text filter, not a promise that unconstrained
    free-form data can never contain a newly invented secret. Structured
    diagnostics are allow-listed before they reach this function.
    """
    text = str(text)
    replacements: dict[str, str] = {}
    for variant, label, _ in _identity_replacements(root):
        replacements.setdefault(variant, label)
    # Longest first keeps the data directory distinct from its source parent.
    for variant in sorted(replacements, key=len, reverse=True):
        text = re.sub(
            re.escape(variant), replacements[variant], text, flags=re.IGNORECASE
        )
    machine = os.getenv("COMPUTERNAME") or os.getenv("HOSTNAME")
    if machine and len(machine) >= 4:
        text = re.sub(re.escape(machine), "<MACHINE>", text, flags=re.IGNORECASE)
    text = _WINDOWS_PROFILE.sub("<USER>", text)
    text = _UNIX_PROFILE.sub("<USER>", text)
    text = _BEARER.sub(r"\1 <REDACTED>", text)
    text = _KNOWN_TOKEN.sub("<REDACTED>", text)
    return _SENSITIVE_VALUE.sub(
        lambda match: match.group(1) + match.group(2) + "<REDACTED>" + match.group(2),
        text,
    )


def clip_utf8(text: str, limit: int, *, tail: bool = False) -> str:
    raw = str(text).encode("utf-8", "replace")
    if len(raw) <= max(0, limit):
        return str(text)
    if tail:
        raw = raw[-limit:] if limit else b""
        # Do not start in the middle of a multi-byte UTF-8 character.
        while raw and raw[0] & 0xC0 == 0x80:
            raw = raw[1:]
        return raw.decode("utf-8", "replace")
    return raw[:limit].decode("utf-8", "ignore")


def summarize(text: str, limit: int = 2048) -> str:
    return clip_utf8(redact(text), max(0, limit))


def _fit_record(data: bytes, maximum: int) -> bytes:
    if len(data) <= maximum:
        return data
    marker = f"\n… [已截断，原始记录 {len(data)} 字节] …\n".encode()
    if len(marker) + 64 >= maximum:
        return data[:maximum].decode("utf-8", "ignore").encode("utf-8")
    budget = maximum - len(marker)
    head_size = min(len(data), budget // 3)
    tail_size = budget - head_size
    head = data[:head_size].decode("utf-8", "ignore").encode("utf-8")
    tail_raw = data[-tail_size:]
    while tail_raw and tail_raw[0] & 0xC0 == 0x80:
        tail_raw = tail_raw[1:]
    tail = tail_raw.decode("utf-8", "ignore").encode("utf-8")
    return head + marker + tail


@contextmanager
def _file_lock(path: Path, timeout: float):
    stream = None
    locked = False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            candidate = None
            try:
                candidate = path.open("a+b")
                if os.name == "nt":
                    import msvcrt

                    candidate.seek(0)
                    msvcrt.locking(candidate.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(candidate, fcntl.LOCK_EX | fcntl.LOCK_NB)
                stream, locked = candidate, True
                break
            except OSError:
                if candidate is not None:
                    candidate.close()
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.004)
    except OSError:
        pass
    try:
        yield locked
    finally:
        if stream is not None:
            try:
                if locked and os.name == "nt":
                    import msvcrt

                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                elif locked:
                    import fcntl

                    fcntl.flock(stream, fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                stream.close()


def _append(
    root: Path, filename: str, data: bytes, max_bytes: int, timeout: float
) -> bool:
    folder = root / "logs"
    target = folder / filename
    rolled = Path(str(target) + ".1")
    lock_path = root / ".locks" / (filename + ".lock")
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    try:
        with _file_lock(lock_path, timeout) as acquired:
            if not acquired:
                return False
            try:
                size = target.stat().st_size if target.exists() else 0
                if size > 0 and size + len(data) > max_bytes:
                    try:
                        os.replace(target, rolled)
                        size = 0
                        try:
                            _trim_rotated_tail(rolled, max_bytes)
                        except OSError:
                            # An oversized historical file must not consume the
                            # whole quota; an empty history is safer than excess.
                            try:
                                rolled.unlink()
                            except OSError:
                                pass
                    except OSError:
                        # A reader may hold the old file without delete sharing.
                        # Respect the limit rather than growing without bound.
                        if size + len(data) > max_bytes:
                            return False
                with target.open("ab") as stream:
                    stream.write(data)
                    stream.flush()
                return True
            except OSError:
                return False
    except OSError:
        return False


def _trim_rotated_tail(path: Path, limit: int) -> None:
    """Bound a legacy oversized history file without rewriting the live log."""
    if path.stat().st_size <= limit:
        return
    with path.open("r+b") as stream:
        stream.seek(0, os.SEEK_END)
        stream.seek(stream.tell() - limit)
        tail = stream.read(limit)
        start = 0
        while start < len(tail) and tail[start] & 0xC0 == 0x80:
            start += 1
        newline = tail.find(b"\n", start)
        if newline >= 0 and newline + 1 < len(tail):
            start = newline + 1
        stream.seek(0)
        stream.write(tail[start:])
        stream.truncate()
        stream.flush()


def write_log(
    message: str,
    *,
    level: str = "INFO",
    root=None,
    clock=None,
    max_bytes: int = MAX_LOG_BYTES,
    timeout: float = LOCK_TIMEOUT_SECONDS,
) -> bool:
    """Append one sanitized UTF-8 record to engine.log; never raise."""
    try:
        now = clock() if clock is not None else datetime.now().astimezone()
        stamp = now.isoformat(timespec="milliseconds")
        safe_level = level if level in {"INFO", "WARN", "ERROR"} else "INFO"
        body = redact(str(message), root)
        data = f"{stamp} [{safe_level}] {body}\n".encode("utf-8", "replace")
        if max_bytes < 256:
            return False
        data = _fit_record(data, max_bytes)
        return _append(Path(data_root(root)), "engine.log", data, max_bytes, timeout)
    except Exception:  # noqa: BLE001 - diagnostics must not affect task control
        return False


def record_request(message, *, version: str | None = None) -> bool:
    """Record the operation shape, never its serial, arguments, or payload."""
    if not isinstance(message, dict):
        return write_log("request invalid payload=invalid", level="INFO")
    raw_op = message.get("op")
    op = (
        raw_op
        if isinstance(raw_op, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,39}", raw_op)
        else "invalid"
    )
    serial = message.get("serial")
    pc_only = op in {"pc_display", "boot", "players"}
    platform = (
        "pc"
        if isinstance(serial, str) and serial.startswith("pc-cn-")
        else ("pc" if message.get("pc") is True or pc_only else "android")
    )
    raw_version = version or os.getenv("MSA_VERSION") or "unknown"
    safe_version = (
        raw_version
        if re.fullmatch(r"[0-9A-Za-z.+_-]{1,48}", raw_version)
        else "unknown"
    )
    return write_log(
        f"request op={op} platform={platform} version={safe_version}", level="INFO"
    )


def warning(event: str, **fields) -> bool:
    try:
        parts = []
        for key, value in fields.items():
            if re.fullmatch(r"[a-z][a-z0-9_]{0,31}", key):
                parts.append(f"{key}={summarize(value, 2048)}")
        return write_log(" | ".join([event, *parts]), level="WARN")
    except Exception:  # noqa: BLE001
        return False


def exception(error: BaseException | None = None, context: str = "") -> bool:
    """Log a complete Python traceback at a request boundary."""
    try:
        if error is None:
            body = traceback.format_exc()
        else:
            body = "".join(
                traceback.format_exception(type(error), error, error.__traceback__)
            )
        prefix = summarize(context, 1024) if context else "执行器异常"
        return write_log(f"{prefix}\n{body.rstrip()}", level="ERROR")
    except Exception:  # noqa: BLE001
        return False
