"""Parsing for FFmpeg's machine-readable progress protocol."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta

from flowmpeg.errors import ProtocolLimitError
from flowmpeg.protocol import MAX_PROGRESS_FIELDS, MAX_PROGRESS_RECORD, check_line


@dataclass(frozen=True, slots=True)
class Progress:
    """One complete progress record emitted by FFmpeg."""

    frame: int | None
    fps: float | None
    output_time: timedelta | None
    total_size: int | None
    speed: float | None
    percent: float | None
    state: str
    raw: tuple[tuple[str, str], ...]


class ProgressParser:
    """Collect protocol lines until FFmpeg completes a record."""

    def __init__(self, expected_duration: float | None = None) -> None:
        if expected_duration is not None and not _valid_duration(expected_duration):
            raise ValueError("Expected duration must be positive and finite")
        self._expected_duration = expected_duration
        self._values: dict[str, str] = {}
        self._record_size = 0

    def feed_line(self, line: str) -> Progress | None:
        """Consume one line and return a completed progress record."""

        try:
            check_line(line)
        except ProtocolLimitError:
            self._values.clear()
            self._record_size = 0
            raise
        text = line.strip()
        if not text or "=" not in text:
            return None
        key, value = text.split("=", 1)
        if not key:
            return None
        if (
            key not in self._values and len(self._values) >= MAX_PROGRESS_FIELDS
        ) or self._record_size + len(text) > MAX_PROGRESS_RECORD:
            self._values.clear()
            self._record_size = 0
            raise ProtocolLimitError(
                "FFmpeg progress record exceeds its field or text limit"
            )
        self._record_size += len(text)
        self._values[key] = value
        if key != "progress":
            return None

        values = self._values
        self._values = {}
        self._record_size = 0
        if value not in {"continue", "end"}:
            return None
        return _build_progress(values, self._expected_duration)


def _build_progress(
    values: dict[str, str], expected_duration: float | None
) -> Progress:
    output_time = _output_time(values)
    percent = None
    if (
        output_time is not None
        and expected_duration is not None
        and expected_duration > 0
    ):
        percent = min(
            100.0,
            max(0.0, output_time.total_seconds() / expected_duration * 100),
        )

    return Progress(
        frame=_integer(values.get("frame")),
        fps=_number(values.get("fps")),
        output_time=output_time,
        total_size=_integer(values.get("total_size")),
        speed=_speed(values.get("speed")),
        percent=percent,
        state=values["progress"],
        raw=tuple(values.items()),
    )


def _output_time(values: dict[str, str]) -> timedelta | None:
    microseconds = _integer(values.get("out_time_us"))
    if microseconds is not None:
        try:
            return timedelta(microseconds=microseconds)
        except OverflowError:
            pass

    text = values.get("out_time")
    if text is None:
        return None
    negative = text.startswith("-")
    pieces = text.removeprefix("-").split(":")
    if len(pieces) != 3:
        return None
    try:
        hours = int(pieces[0])
        minutes = int(pieces[1])
        seconds = float(pieces[2])
        if hours < 0 or not 0 <= minutes < 60 or not 0 <= seconds < 60:
            return None
        duration = timedelta(hours=hours, minutes=minutes, seconds=seconds)
        return -duration if negative else duration
    except (ValueError, OverflowError):
        return None


def _valid_duration(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value) and value > 0
    except OverflowError:
        return False


def _integer(value: str | None) -> int | None:
    if value is None or value == "N/A":
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _number(value: str | None) -> float | None:
    if value is None or value == "N/A":
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _speed(value: str | None) -> float | None:
    if value is None:
        return None
    return _number(value.removesuffix("x"))
