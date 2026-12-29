from __future__ import annotations

from datetime import timedelta
from math import inf, nan
from typing import cast

import pytest

from flowmpeg.progress import ProgressParser


@pytest.mark.parametrize("value", [0, -1, inf, nan, True, "2", 10**1000])
def test_progress_parser_rejects_invalid_expected_duration(value: object) -> None:
    with pytest.raises(ValueError, match="positive and finite"):
        ProgressParser(cast(float, value))


@pytest.mark.parametrize("value", [1, 30, 3600])
def test_progress_parser_accepts_integer_expected_duration(value: int) -> None:
    parser = ProgressParser(value)
    parser.feed_line("out_time_us=500000")

    event = parser.feed_line("progress=end")

    assert event is not None
    assert event.percent == pytest.approx(50 / value)


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "1e999", "N/A", "wrong"])
def test_progress_parser_ignores_nonfinite_and_invalid_rates(value: str) -> None:
    parser = ProgressParser(2)
    parser.feed_line(f"fps={value}")
    parser.feed_line(f"speed={value}x")
    parser.feed_line("frame=wrong")
    parser.feed_line("total_size=wrong")

    event = parser.feed_line("progress=end")

    assert event is not None
    assert event.fps is None and event.speed is None
    assert event.frame is None and event.total_size is None
    assert ("fps", value) in event.raw


@pytest.mark.parametrize(
    "clock",
    [
        "00:00:nan",
        "00:00:inf",
        "00:00:1e999",
        "00:60:00",
        "00:00:60",
        "00:-1:00",
        "99" * 50 + ":00:00",
        "wrong",
    ],
)
def test_progress_parser_ignores_invalid_and_overflowing_clock_fields(
    clock: str,
) -> None:
    parser = ProgressParser(2)
    parser.feed_line("out_time_us=" + "9" * 100)
    parser.feed_line(f"out_time={clock}")

    event = parser.feed_line("progress=end")

    assert event is not None
    assert event.output_time is None and event.percent is None


@pytest.mark.parametrize("microseconds", ["wrong", "9" * 100])
def test_progress_parser_uses_clock_after_unusable_microseconds(
    microseconds: str,
) -> None:
    parser = ProgressParser(2)
    parser.feed_line(f"out_time_us={microseconds}")
    parser.feed_line("out_time=00:00:01.250000")

    event = parser.feed_line("progress=end")

    assert event is not None
    assert event.output_time == timedelta(seconds=1.25)
    assert event.percent == 62.5


def test_progress_parser_preserves_valid_negative_start_time() -> None:
    parser = ProgressParser(2)
    parser.feed_line("out_time=-00:00:00.250000")

    event = parser.feed_line("progress=continue")

    assert event is not None
    assert event.output_time == timedelta(seconds=-0.25)
    assert event.percent == 0


def test_progress_parser_recovers_after_invalid_numeric_fields() -> None:
    parser = ProgressParser(2)
    parser.feed_line("out_time_us=" + "9" * 100)
    invalid = parser.feed_line("progress=continue")
    parser.feed_line("out_time_us=1000000")
    parser.feed_line("fps=24")

    event = parser.feed_line("progress=end")

    assert invalid is not None and invalid.output_time is None
    assert event is not None
    assert event.output_time == timedelta(seconds=1)
    assert event.percent == 50 and event.fps == 24


@pytest.mark.parametrize("state", ["wrong", "", "end=wrong"])
def test_progress_parser_discards_invalid_states_without_leaking_fields(
    state: str,
) -> None:
    parser = ProgressParser(2)
    parser.feed_line("frame=17")
    assert parser.feed_line(f"progress={state}") is None
    parser.feed_line("fps=24")
    assert parser.feed_line("=wrong") is None

    event = parser.feed_line("progress=end")

    assert event is not None and event.frame is None
    assert event.fps == 24
    assert not any(key == "" for key, _ in event.raw)
