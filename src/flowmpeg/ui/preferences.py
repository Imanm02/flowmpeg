"""Opt-in, bounded local preferences with one writer and atomic replacement."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from flowmpeg.ui.request_data import decode_json_body

MAX_PREFERENCES_BYTES = 65_536


def _text(value: object, limit: int) -> bool:
    return isinstance(value, str) and 0 < len(value) <= limit and "\0" not in value


def _validate(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {"theme", "favorites", "presets"}:
        raise ValueError("Preferences require theme, favorites, and presets")
    if value["theme"] not in ("system", "light", "dark"):
        raise ValueError("Unknown preference theme")
    favorites, presets = value["favorites"], value["presets"]
    if (
        not isinstance(favorites, list)
        or len(favorites) > 256
        or not all(_text(item, 100) for item in favorites)
    ):
        raise ValueError("Favorites require at most 256 command names")
    if len(set(favorites)) != len(favorites):
        raise ValueError("Favorites cannot repeat command names")
    if not isinstance(presets, list) or len(presets) > 100:
        raise ValueError("Preferences support at most 100 presets")
    ids: set[str] = set()
    for preset in presets:
        if not isinstance(preset, dict) or set(preset) != {
            "id",
            "name",
            "command",
            "values",
        }:
            raise ValueError("Preset fields are invalid")
        if not all(
            _text(preset[key], limit)
            for key, limit in (("id", 128), ("name", 200), ("command", 100))
        ):
            raise ValueError("Preset names and identifiers are invalid")
        if preset["id"] in ids:
            raise ValueError("Preset identifiers must be unique")
        ids.add(preset["id"])
        fields = preset["values"]
        if not isinstance(fields, dict) or len(fields) > 256:
            raise ValueError("Preset values must be a bounded object")
        for key, item in fields.items():
            if not _text(key, 100):
                raise ValueError("Preset field names are invalid")
            if item is None or isinstance(item, bool):
                continue
            if isinstance(item, str) and len(item) <= 4096 and "\0" not in item:
                continue
            if isinstance(item, int | float):
                try:
                    if math.isfinite(item):
                        continue
                except OverflowError:
                    pass
            if (
                isinstance(item, list)
                and len(item) <= 1000
                and all(
                    isinstance(part, str) and len(part) <= 4096 and "\0" not in part
                    for part in item
                )
            ):
                continue
            raise ValueError("Preset values must be finite scalars or lists of strings")
    return value


def encode_preferences(values: Any) -> bytes:
    """Validate the storage schema and byte budget without accessing files."""

    validated = _validate(values)
    raw = json.dumps(
        {
            "application": "flowmpeg-ui-preferences",
            "schema_version": 1,
            "preferences": validated,
        },
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    if len(raw) > MAX_PREFERENCES_BYTES:
        raise ValueError("Preferences exceed their 64 KiB byte limit")
    return raw


class PreferencesFile:
    """Persist only explicit UI choices, never job state or startup actions."""

    def __init__(self, path: Path) -> None:
        self.path = path.absolute()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = self.path.with_name(self.path.name + ".lock")
        if self.path.is_symlink() or lock_path.is_symlink():
            raise ValueError("Preferences and lock files cannot be symbolic links")
        self._lock = lock_path.open("a+b")
        try:
            self._lock.seek(0)
            if not self._lock.read(1):
                self._lock.write(b"0")
                self._lock.flush()
            self._lock.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(self._lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self._lock.close()
            raise ValueError("Another UI is using these preferences") from error
        self._writer = threading.Lock()
        self.values: dict[str, Any] = {
            "theme": "system",
            "favorites": [],
            "presets": [],
        }
        try:
            if self.path.exists():
                with self.path.open("rb") as stream:
                    raw = stream.read(MAX_PREFERENCES_BYTES + 1)
                if len(raw) > MAX_PREFERENCES_BYTES:
                    raise ValueError("Preferences exceed their byte limit")
                data = decode_json_body(raw)
                if (
                    not isinstance(data, dict)
                    or set(data) != {"application", "schema_version", "preferences"}
                    or data["application"] != "flowmpeg-ui-preferences"
                    or type(data["schema_version"]) is not int
                    or data["schema_version"] != 1
                ):
                    raise ValueError("Preferences schema is invalid")
                self.values = _validate(data["preferences"])
        except BaseException:
            self.close()
            raise

    def save(self, values: Any) -> None:
        raw = encode_preferences(values)
        with self._writer:
            if self._lock.closed:
                raise ValueError("Preferences storage is closed")
            if self.path.is_symlink():
                raise ValueError("Preferences file cannot be a symbolic link")
            temporary: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    prefix=".preferences-", dir=self.path.parent, delete=False
                ) as stream:
                    temporary = Path(stream.name)
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path)
                self.values = json.loads(raw)["preferences"]
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

    def close(self) -> None:
        self._lock.close()
