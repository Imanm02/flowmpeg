from __future__ import annotations

from pathlib import Path

import pytest

from flowmpeg import GraphError, SizeBudget, shrink_to_size
from flowmpeg.plan import Plan
from flowmpeg.probe import MediaInfo, parse_probe_data
from flowmpeg.runner import RunResult


def _media(
    video: float = 10,
    audio: float | None = 20,
    total: float | None = 20,
) -> MediaInfo:
    return parse_probe_data(
        {
            "format": {"duration": total},
            "streams": [
                {"index": 0, "codec_type": "video", "duration": video},
                {"index": 1, "codec_type": "audio", "duration": audio},
            ],
        }
    )


@pytest.mark.parametrize(
    ("audio_duration", "video_bitrate"),
    [(20, 1_328_000), (10, 1_424_000), (4, 1_481_600)],
)
def test_size_budget_uses_selected_audio_duration(
    audio_duration: float,
    video_bitrate: int,
) -> None:
    budget = shrink_to_size("in.mov", "out.mp4", target_bytes=2_000_000).budget(
        _media(audio=audio_duration)
    )

    assert budget.duration == 10
    assert budget.audio_duration == audio_duration
    assert budget.video_bitrate == video_bitrate
    assert budget.audio_bitrate == 96_000
    total_bits = budget.video_bitrate * budget.duration + 96_000 * audio_duration
    assert total_bits <= (budget.target_bytes - budget.reserve_bytes) * 8


@pytest.mark.parametrize(
    ("audio_duration", "format_duration", "expected_duration"),
    [(None, 20, 20), (0, 20, 20), (None, None, 10), (0, None, 10)],
)
def test_unknown_audio_duration_falls_back_to_container_then_video_estimate(
    audio_duration: float | None,
    format_duration: float | None,
    expected_duration: float,
) -> None:
    budget = shrink_to_size("in.mov", "out.mp4", target_bytes=2_000_000).budget(
        _media(audio=audio_duration, total=format_duration)
    )

    assert budget.audio_duration == expected_duration


def test_disabled_audio_has_no_duration_or_bitrate_reservation() -> None:
    budget = shrink_to_size(
        "in.mov",
        "out.mp4",
        target_bytes=2_000_000,
        include_audio=False,
    ).budget(_media(audio=100))

    assert budget.audio_duration == 0
    assert budget.audio_bitrate == 0
    assert budget.video_bitrate == 1_520_000


def test_a_longer_unselected_audio_track_does_not_take_video_bits() -> None:
    info = parse_probe_data(
        {
            "format": {"duration": 100},
            "streams": [
                {"index": 0, "codec_type": "video", "duration": 10},
                {"index": 1, "codec_type": "audio", "duration": 4},
                {"index": 2, "codec_type": "audio", "duration": 100},
            ],
        }
    )
    budget = shrink_to_size("in.mov", "out.mp4", target_bytes=2_000_000).budget(info)

    assert budget.audio_duration == 4
    assert budget.video_bitrate == 1_481_600


def test_long_audio_can_make_a_previously_plausible_target_too_small() -> None:
    workflow = shrink_to_size("in.mov", "out.mp4", target_bytes=300_000)
    assert workflow.budget(_media(audio=10)).video_bitrate > 32_000
    with pytest.raises(GraphError, match="too small"):
        workflow.budget(_media(audio=20))


@pytest.mark.parametrize(
    "audio_duration", [True, -1, 0, float("nan"), float("inf"), 10**1000]
)
def test_size_budget_validates_audio_duration(audio_duration: float) -> None:
    with pytest.raises(GraphError, match="audio duration"):
        SizeBudget(2_000_000, 10, 100_000, 1_000_000, 96_000, audio_duration)


def test_silent_budget_rejects_an_audio_timeline_but_keeps_legacy_construction() -> (
    None
):
    with pytest.raises(GraphError, match="audio duration"):
        SizeBudget(2_000_000, 10, 100_000, 1_000_000, 0, 10)
    assert SizeBudget(2_000_000, 10, 100_000, 1_000_000, 0).audio_duration is None


def test_bitrate_arithmetic_overflow_is_a_typed_validation_error() -> None:
    workflow = shrink_to_size("in.mov", "out.mp4", target_bytes=2_000_000)
    with pytest.raises(GraphError, match="cannot be represented"):
        workflow.budget(_media(video=5e-324))
    workflow = shrink_to_size(
        "in.mov",
        "out.mp4",
        target_bytes=2_000_000,
        audio_kbps=10**1000,
    )
    with pytest.raises(GraphError, match="cannot be represented"):
        workflow.budget(_media())


def test_container_reserve_rounds_up_using_integer_arithmetic() -> None:
    target = 2**63 - 1
    budget = shrink_to_size("in.mov", "out.mp4", target_bytes=target).budget(_media())

    assert budget.reserve_bytes == (target + 19) // 20
    assert budget.reserve_bytes * 20 >= target
    assert (budget.reserve_bytes - 1) * 20 < target


@pytest.mark.parametrize("override", [None, 7.5])
def test_progress_uses_each_pass_timeline_unless_an_explicit_estimate_is_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    override: float | None,
) -> None:
    monkeypatch.setattr("flowmpeg.compression.probe", lambda *a, **k: _media())
    durations: list[object] = []

    def run(self: Plan, **kwargs: object) -> RunResult:
        durations.append(kwargs["expected_duration"])
        if self.outputs[0].destination == "candidate.mp4":
            (Path(str(kwargs["cwd"])) / "candidate.mp4").write_bytes(b"candidate")
        return RunResult(0, 0, "", None, ())

    monkeypatch.setattr(Plan, "run", run)
    result = shrink_to_size(
        tmp_path / "in.mov",
        tmp_path / "out.mp4",
        target_bytes=2_000_000,
    ).run(expected_duration=override)

    assert durations == ([10, 20] if override is None else [override, override])
    assert result.budget is not None and result.budget.audio_duration == 20
    assert result.budget.video_bitrate == 1_328_000
