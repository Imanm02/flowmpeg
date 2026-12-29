"""Bounded local job history with one writer and atomic replacement."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import BinaryIO, cast

from flowmpeg.diagnostics import redact_text

MAX_HISTORY_BYTES = 4_194_304
MAX_HISTORY_JOBS = 100
_FIELDS = {
    "id",
    "display",
    "status",
    "created_at",
    "started_at",
    "finished_at",
    "returncode",
    "output",
}
_STATUSES = {"queued", "running", "succeeded", "failed", "cancelled", "interrupted"}


def default_history_path() -> Path:
    """Choose a per-user state directory without creating it."""

    if sys.platform == "win32":
        root = Path(
            os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
        )
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(
            os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))
        )
    return root / "Flowmpeg" / "ui-history.json"


class JobHistory:
    """Persist public snapshots, never executable arguments or process state."""

    def __init__(self, path: Path) -> None:
        self.path = path.absolute()
        self._lock: BinaryIO | None = None
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = self.path.with_name(self.path.name + ".lock")
        if self.path.is_symlink() or lock_path.is_symlink():
            raise ValueError("History and lock files cannot be symbolic links")
        handle = lock_path.open("a+b")
        try:
            handle.seek(0)
            if not handle.read(1):
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            handle.close()
            raise ValueError("Another UI is using this history file") from error
        self._lock = handle

    def close(self) -> None:
        """Release the writer lock, also released by the OS after a crash."""

        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def load(self) -> list[dict[str, object]]:
        """Read bounded validated data without changing an existing file."""

        if not self.path.exists():
            return []
        with self.path.open("rb") as stream:
            raw = stream.read(MAX_HISTORY_BYTES + 1)
        if len(raw) > MAX_HISTORY_BYTES:
            raise ValueError("History file exceeds its storage limit")
        data = json.loads(raw)
        if (
            not isinstance(data, dict)
            or set(data) != {"application", "schema_version", "jobs"}
            or data["application"] != "flowmpeg-ui-history"
            or type(data["schema_version"]) is not int
            or data["schema_version"] != 1
        ):
            raise ValueError("History file has an unsupported schema")
        jobs = data["jobs"]
        if not isinstance(jobs, list) or len(jobs) > MAX_HISTORY_JOBS:
            raise ValueError("History records exceed their storage limit")
        values = [_record(item) for item in jobs]
        if len({item["id"] for item in values}) != len(values):
            raise ValueError("History job IDs must be unique")
        return values

    def save(self, records: list[dict[str, object]]) -> None:
        """Replace only validated Flowmpeg history, keeping the newest records."""

        if self._lock is None:
            return
        if self.path.is_symlink():
            raise ValueError("History file cannot be a symbolic link")
        values = sorted(
            (_record(item) for item in records),
            key=lambda item: cast(float, item["created_at"]),
        )[-MAX_HISTORY_JOBS:]
        while True:
            raw = json.dumps(
                {
                    "application": "flowmpeg-ui-history",
                    "schema_version": 1,
                    "jobs": values,
                },
                ensure_ascii=True,
                allow_nan=False,
            ).encode("utf-8")
            if len(raw) <= MAX_HISTORY_BYTES:
                break
            values.pop(0)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=".history-", dir=self.path.parent, delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _text(value: object, limit: int) -> str:
    """Keep a bounded UTF-8 tail without losing whole filename surrogates."""

    if not isinstance(value, str):
        raise ValueError("History text fields must be strings")
    data = redact_text(value).encode("utf-8", errors="surrogatepass")
    start = max(0, len(data) - limit)
    while start < len(data) and data[start] & 0xC0 == 0x80:
        start += 1
    return data[start:].decode("utf-8", errors="surrogatepass")


def _record(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError("History records have invalid fields")
    identifier = value["id"]
    if (
        not isinstance(identifier, str)
        or not 1 <= len(identifier) <= 128
        or any(
            not (char.isascii() and (char.isalnum() or char in "_-"))
            for char in identifier
        )
    ):
        raise ValueError("History job ID is invalid")
    if not isinstance(value["status"], str) or value["status"] not in _STATUSES:
        raise ValueError("History job status is invalid")
    for field in ("created_at", "started_at", "finished_at"):
        number = value[field]
        if number is None and field != "created_at":
            continue
        if (
            isinstance(number, bool)
            or not isinstance(number, int | float)
            or not 0 <= number <= 1e13
            or not math.isfinite(number)
        ):
            raise ValueError("History timestamps must be finite numbers")
    code = value["returncode"]
    if code is not None and (isinstance(code, bool) or not isinstance(code, int)):
        raise ValueError("History return code must be an integer or null")
    return {
        **value,
        "display": _text(value["display"], 4_000),
        "output": _text(value["output"], 16_000),
    }
