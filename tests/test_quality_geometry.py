from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

from flowmpeg import GraphError, JobCancelledError, Rational, measure_quality
from flowmpeg.probe import MediaInfo, VideoStreamInfo
from flowmpeg.quality import _matching_sar, _SpanParser


def _video(sar: Rational | None, rotation: float | None = None) -> VideoStreamInfo:
    return VideoStreamInfo(
        0,
        "video",
        "ffv1",
        None,
        1,
        None,
        width=96,
        height=64,
        sample_aspect_ratio=sar,
        rotation=rotation,
    )


def test_quality_matches_equal_non_square_pixels_without_resampling() -> None:
    assert _matching_sar(
        _video(Rational(16, 15)), _video(Rational(32, 30))
    ) == Rational(16, 15)


@pytest.mark.parametrize(
    ("left", "right"), [(Rational(16, 15), Rational(1, 1)), (None, Rational(4, 3))]
)
def test_quality_rejects_display_geometry_mismatches(
    left: Rational | None, right: Rational
) -> None:
    with pytest.raises(GraphError, match="sample aspect ratios"):
        _matching_sar(_video(left), _video(right))


def test_quality_inverts_sample_aspect_ratio_after_a_quarter_turn() -> None:
    assert _matching_sar(
        _video(Rational(2, 1), 90), _video(Rational(1, 2))
    ) == Rational(1, 2)


@pytest.mark.parametrize("known", [None, Rational(0, 1), Rational(1, 1)])
def test_unknown_sar_is_reported_unknown_not_guessed(known: Rational | None) -> None:
    assert _matching_sar(_video(None), _video(known)) is None


def test_quality_span_uses_observed_timestamps_and_keeps_no_frame_list() -> None:
    parser = _SpanParser()
    for index in range(100_000):
        parser.feed(
            f"[Parsed_showinfo] n: {index} pts: {index} pts_time:{index / 10:g} checksum:123"
        )
    assert parser.frames == 100_000
    assert parser.first == 0 and parser.last == 9999.9
    assert set(vars(parser)) == {"frames", "first", "last"}


def test_quality_cancellation_skips_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "flowmpeg.quality.probe", lambda *a, **k: pytest.fail("No probe")
    )
    with pytest.raises(JobCancelledError):
        measure_quality("reference.mp4", "candidate.mp4", cancelled=lambda: True)


@pytest.mark.parametrize("field", ["start", "duration", "timeout", "probe_timeout"])
def test_quality_overflowing_controls_are_typed_errors(field: str) -> None:
    with pytest.raises(GraphError):
        measure_quality(
            "reference.mp4", "candidate.mp4", **cast(Any, {field: 10**1000})
        )


@pytest.mark.integration
def test_quality_measures_non_square_pixels_and_a_requested_time_window(
    tmp_path: Path,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or shutil.which("ffprobe") is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source = tmp_path / "anamorphic.mkv"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=96x64:rate=10:duration=1",
            "-vf",
            "setsar=4/3",
            "-c:v",
            "ffv1",
            str(source),
        ],
        check=True,
        timeout=15,
    )
    report = measure_quality(source, source, start=0.2, duration=0.4, timeout=20)
    assert report.sample_aspect_ratio == Rational(4, 3)
    assert report.reference_sample_aspect_ratio == Rational(4, 3)
    assert len(report.comparisons) == 2
    for span in report.comparisons:
        assert span.frames == 4
        assert span.first_frame_time == pytest.approx(0)
        assert span.last_frame_time == pytest.approx(0.3)
    assert report.start == 0.2 and report.duration == 0.4


def test_quality_geometry_mismatch_fails_before_decoding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    videos = iter((_video(Rational(4, 3)), _video(Rational(1, 1))))
    monkeypatch.setattr(
        "flowmpeg.quality.probe", lambda *a, **k: MediaInfo(None, (next(videos),))
    )
    monkeypatch.setattr(
        "flowmpeg.quality.run_ffmpeg_analysis", lambda *a, **k: pytest.fail("No encode")
    )
    with pytest.raises(GraphError, match="sample aspect ratios"):
        measure_quality("reference.mkv", "candidate.mkv")
