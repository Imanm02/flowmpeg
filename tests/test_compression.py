from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import warnings
from dataclasses import replace
from pathlib import Path

import pytest

from flowmpeg import (
    ExecutionError,
    FlowmpegError,
    GraphError,
    JobCancelledError,
    OutputExistsError,
    SizeBudget,
    TargetSizeError,
    shrink_to_size,
)
from flowmpeg.cli import main
from flowmpeg.compression import _publish, _workspace
from flowmpeg.plan import Plan
from flowmpeg.probe import MediaInfo, parse_probe_data, probe
from flowmpeg.runner import RunResult
from flowmpeg.ui.schema_builder import build_ui_schema


def _info(
    duration: object = "10", *, audio: bool = True, transfer: str = "bt709"
) -> MediaInfo:
    return parse_probe_data(
        {
            "format": {"duration": duration},
            "streams": [
                {"index": 0, "codec_type": "video", "color_transfer": transfer},
                *([{"index": 1, "codec_type": "audio"}] if audio else []),
            ],
        }
    )


def test_size_workflow_builds_without_reading_media() -> None:
    workflow = shrink_to_size("missing.mov", "small.mp4", target_bytes=2_000_000)
    budget = workflow.budget(_info())
    assert budget.audio_bitrate == 96_000
    assert budget.reserve_bytes == 100_000
    assert budget.video_bitrate == 1_424_000
    first, second = workflow.plans(budget)
    assert "-t" not in first.raw_argv()
    assert "-t" not in second.raw_argv()
    assert "-crf" not in first.raw_argv()
    assert "-pass 1" in first.command()
    assert "-pass 2" in second.command()
    assert "-b:v 1424000" in second.command()
    assert "at most 2000000 bytes" in workflow.explain()


def test_target_size_terminal_dry_run_reads_no_files(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        main(
            [
                "fit-size",
                "missing.mov",
                "--target-mb",
                "25",
                "-o",
                "small.mp4",
                "--dry-run",
            ]
        )
        == 0
    )
    assert "25000000 bytes" in capsys.readouterr().out
    command = build_ui_schema().command("shrink-to-size")
    assert command is not None
    assert any(field.name == "target_mb" and field.required for field in command.fields)


def test_target_size_terminal_rejects_overflow(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        main(["fit-size", "missing.mov", "--target-mb", "1e100", "-o", "small.mp4"])
        == 2
    )
    assert "byte limit" in capsys.readouterr().err


@pytest.mark.parametrize("duration", [None, 0, -1, "NaN"])
def test_size_workflow_requires_known_duration(duration: object) -> None:
    with pytest.raises(GraphError, match="known positive duration"):
        shrink_to_size("in.mov", "out.mp4", target_bytes=100_000).budget(
            _info(duration)
        )


def test_silent_size_workflow_does_not_budget_or_map_audio() -> None:
    workflow = shrink_to_size("in.mov", "out.mp4", target_bytes=2_000_000)
    budget = workflow.budget(_info(audio=False))
    assert budget.audio_bitrate == 0
    assert "-c:a" not in workflow.plans(budget)[1].raw_argv()


@pytest.mark.parametrize("value", [0, -1, True, 1.5])
def test_invalid_byte_targets_are_rejected(value: int) -> None:
    with pytest.raises(GraphError, match="Target bytes"):
        shrink_to_size("in.mov", "out.mp4", target_bytes=value)


def test_size_workflow_rejects_small_budget_and_hdr() -> None:
    workflow = shrink_to_size("in.mov", "out.mp4", target_bytes=70_000)
    with pytest.raises(GraphError, match="too small"):
        workflow.budget(_info())
    with pytest.raises(GraphError, match="HDR to SDR"):
        workflow.budget(_info(transfer="smpte2084"))


def test_size_failure_preserves_destination_and_cleans_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "out.mp4"
    target.write_bytes(b"keep")
    monkeypatch.setattr("flowmpeg.compression.probe", lambda *a, **k: _info("2"))
    workspaces: list[Path] = []

    def run(self: Plan, **kwargs: object) -> RunResult:
        directory = Path(str(kwargs["cwd"]))
        workspaces.append(directory)
        if self.outputs[0].destination == "candidate.mp4":
            (directory / "candidate.mp4").write_bytes(b"x" * 200_001)
        return RunResult(0, 0, "", None, ())

    monkeypatch.setattr(Plan, "run", run)
    workflow = shrink_to_size(
        tmp_path / "in.mov", target, target_bytes=200_000, overwrite=True
    )
    with pytest.raises(TargetSizeError) as error:
        workflow.run()
    assert error.value.actual_bytes == 200_001
    assert error.value.requested_bytes == 200_000
    assert target.read_bytes() == b"keep"
    assert all(not path.exists() for path in workspaces)


def test_size_cancellation_cleans_pass_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flowmpeg.compression.probe", lambda *a, **k: _info("2"))
    workspaces: list[Path] = []

    def run(self: Plan, **kwargs: object) -> RunResult:
        directory = Path(str(kwargs["cwd"]))
        workspaces.append(directory)
        (directory / "encode-pass-0.log").write_text("pass data")
        raise JobCancelledError("cancelled")

    monkeypatch.setattr(Plan, "run", run)
    with pytest.raises(JobCancelledError):
        shrink_to_size(
            tmp_path / "in.mov", tmp_path / "out.mp4", target_bytes=200_000
        ).run()
    assert all(not path.exists() for path in workspaces)
    assert not (tmp_path / "out.mp4").exists()


def test_publish_does_not_replace_an_unexpected_destination(tmp_path: Path) -> None:
    target = tmp_path / "out.mp4"
    target.write_bytes(b"original")
    candidate = tmp_path / "candidate.mp4"
    candidate.write_bytes(b"new")
    with pytest.raises(OutputExistsError, match="already exists"):
        _publish(candidate, target, "in.mov", False)
    assert target.read_bytes() == b"original"


def test_workspace_storage_failure_has_a_typed_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.mp4"
    target.write_bytes(b"keep")
    monkeypatch.setattr("flowmpeg.compression.probe", lambda *a, **k: _info("2"))

    def deny(**kwargs: object) -> None:
        raise PermissionError("workspace denied")

    monkeypatch.setattr("flowmpeg.compression.tempfile.TemporaryDirectory", deny)
    with pytest.raises(FlowmpegError, match="workspace file operation"):
        shrink_to_size(
            tmp_path / "in.mov", target, target_bytes=200_000, overwrite=True
        ).run()
    assert target.read_bytes() == b"keep"


@pytest.mark.parametrize("warning_as_error", [False, True])
@pytest.mark.parametrize("cancelled", [False, True])
def test_cleanup_failure_preserves_workflow_encoding_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    warning_as_error: bool,
    cancelled: bool,
) -> None:
    target = tmp_path / "out.mp4"
    target.write_bytes(b"previous delivery")
    monkeypatch.setattr("flowmpeg.compression.probe", lambda *a, **k: _info("2"))
    temporary = tempfile.TemporaryDirectory(dir=tmp_path)
    root = Path(temporary.name)
    cleanup = temporary.cleanup
    primary = (
        JobCancelledError("Upload cancelled")
        if cancelled
        else ExecutionError(
            "Upload failed", returncode=1, stderr="encoder failed", command=""
        )
    )

    def deny_cleanup() -> None:
        raise PermissionError("Temporary file is still open")

    def run(self: Plan, **kwargs: object) -> RunResult:
        (Path(str(kwargs["cwd"])) / "encode-pass-0.log").write_text("pass data")
        raise primary

    monkeypatch.setattr(Plan, "run", run)
    monkeypatch.setattr(
        "flowmpeg.compression.tempfile.TemporaryDirectory", lambda **kwargs: temporary
    )
    monkeypatch.setattr(temporary, "cleanup", deny_cleanup)
    try:
        with warnings.catch_warnings(record=True) as reported:
            warnings.simplefilter("error" if warning_as_error else "always")
            with pytest.raises(type(primary)) as caught:
                shrink_to_size(
                    tmp_path / "in.mov", target, target_bytes=200_000, overwrite=True
                ).run()
        assert caught.value is primary
        if not warning_as_error:
            assert len(reported) == 1
            assert "Could not remove media workspace" in str(reported[0].message)
        assert target.read_bytes() == b"previous delivery"
        assert root.exists()
    finally:
        cleanup()


def test_media_workspace_cleanup_failure_without_active_error_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporary = tempfile.TemporaryDirectory(dir=tmp_path)
    cleanup = temporary.cleanup

    def deny_cleanup() -> None:
        raise PermissionError("Temporary file is still open")

    monkeypatch.setattr(
        "flowmpeg.compression.tempfile.TemporaryDirectory", lambda **kwargs: temporary
    )
    monkeypatch.setattr(temporary, "cleanup", deny_cleanup)
    try:
        with (
            pytest.raises(FlowmpegError, match="workspace file operation") as caught,
            _workspace(tmp_path / "out.mp4", "flowmpeg-test-"),
        ):
            pass
        assert isinstance(caught.value.__cause__, PermissionError)
    finally:
        cleanup()


@pytest.mark.parametrize("timeout", [0, -1, True, 10**1000])
def test_compression_rejects_invalid_timeouts_before_io(timeout: float) -> None:
    with pytest.raises(GraphError, match="Timeout"):
        shrink_to_size("missing.mov", "out.mp4", target_bytes=200_000).run(
            timeout=timeout
        )


@pytest.mark.parametrize("use_cli", [False, True])
def test_progress_duration_does_not_change_the_size_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    use_cli: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("flowmpeg.compression.probe", lambda *a, **k: _info("2"))
    durations: list[object] = []

    def run(self: Plan, **kwargs: object) -> RunResult:
        durations.append(kwargs["expected_duration"])
        if self.outputs[0].destination == "candidate.mp4":
            (Path(str(kwargs["cwd"])) / "candidate.mp4").write_bytes(b"candidate")
        return RunResult(0, 0, "", None, ())

    monkeypatch.setattr(Plan, "run", run)
    source, target = tmp_path / "in.mov", tmp_path / "out.mp4"
    if use_cli:
        assert (
            main(
                [
                    "fit-size",
                    str(source),
                    "-o",
                    str(target),
                    "--target-mb",
                    "0.2",
                    "--expected-duration",
                    "7.5",
                    "--json",
                    "--no-progress",
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["budget"]["duration"] == 2
    else:
        result = shrink_to_size(source, target, target_bytes=200_000).run(
            expected_duration=7.5
        )
        assert result.budget is not None and result.budget.duration == 2
    assert durations == [7.5, 7.5]


def test_size_budget_rejects_unrepresentable_duration() -> None:
    with pytest.raises(GraphError, match="positive and finite"):
        SizeBudget(100_000, 10**1000, 1_000, 50_000, 0)


@pytest.mark.parametrize("duration", [0, True, float("nan"), 10**1000])
def test_progress_duration_is_validated_before_media_io(duration: float) -> None:
    with pytest.raises(GraphError, match="Expected duration"):
        shrink_to_size("missing.mov", "out.mp4", target_bytes=200_000).run(
            expected_duration=duration
        )


@pytest.mark.integration
def test_two_pass_target_size_encodes_real_media(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is required")
    source = tmp_path / "in.mov"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x240:rate=30:duration=2",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
        timeout=15,
    )
    result = shrink_to_size(source, tmp_path / "out.mp4", target_bytes=300_000).run(
        timeout=30
    )
    assert 0 < result.actual_bytes <= 300_000
    assert (tmp_path / "out.mp4").stat().st_size == result.actual_bytes
    assert result.budget is not None and result.budget.audio_bitrate == 0
    assert not list(tmp_path.glob(".flowmpeg-size-*"))
    assert (
        main(
            [
                "fit-size",
                str(source),
                "--target-mb",
                "0.3",
                "-o",
                str(tmp_path / "cli.mp4"),
                "--json",
                "--no-progress",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert 0 < report["actual_bytes"] <= report["budget"]["target_bytes"] == 300_000


@pytest.mark.integration
def test_target_size_keeps_vfr_tail_despite_a_short_duration_estimate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "vfr.mov", tmp_path / "small.mp4"
    # Keep synthetic timestamps outside MOV edit-list and frame-reordering rules.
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
            r"setpts=if(lt(N\,4)\,N\,2*N-4)",
            "-vsync",
            "vfr",
            "-c:v",
            "libx264",
            "-bf",
            "0",
            "-use_editlist",
            "0",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=15,
    )
    original = json.loads(
        subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_frames",
                "-show_entries",
                "frame=best_effort_timestamp_time",
                "-of",
                "json",
                str(source),
            ],
            check=True,
            capture_output=True,
            timeout=10,
        ).stdout
    )["frames"]
    assert len(original) == 10
    assert float(original[-1]["best_effort_timestamp_time"]) == pytest.approx(1.4)
    info = probe(source, ffprobe=ffprobe, timeout=10)
    assert info.format is not None
    estimate = replace(
        info,
        format=replace(info.format, duration=1.3),
        streams=(replace(info.video_streams[0], duration=1.3),),
    )
    monkeypatch.setattr("flowmpeg.compression.probe", lambda *a, **k: estimate)
    result = shrink_to_size(source, target, target_bytes=200_000).run(
        ffmpeg=ffmpeg, ffprobe=ffprobe, timeout=20
    )
    frames = json.loads(
        subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_frames",
                "-show_entries",
                "frame=best_effort_timestamp_time",
                "-of",
                "json",
                str(target),
            ],
            check=True,
            capture_output=True,
            timeout=10,
        ).stdout
    )["frames"]
    assert result.budget is not None and result.budget.duration == 1.3
    assert result.actual_bytes <= 200_000
    assert len(frames) == 45
    assert float(frames[-1]["best_effort_timestamp_time"]) == pytest.approx(
        44 / 30, abs=0.0001
    )


@pytest.mark.integration
@pytest.mark.parametrize(("video_duration", "audio_duration"), [(1, 2), (2, 1)])
def test_target_size_keeps_unequal_stream_durations(
    tmp_path: Path, video_duration: int, audio_duration: int
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "long-audio.mov", tmp_path / "small.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=96x64:rate=10:duration={video_duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={audio_duration}",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=15,
    )
    original = probe(source, ffprobe=ffprobe, timeout=10)
    result = shrink_to_size(source, target, target_bytes=200_000).run(
        ffmpeg=ffmpeg, ffprobe=ffprobe, timeout=20
    )
    after = probe(target, ffprobe=ffprobe, timeout=10)
    assert result.actual_bytes <= 200_000
    assert result.budget is not None
    assert result.budget.duration == pytest.approx(video_duration, abs=0.05)
    assert result.budget.audio_duration == pytest.approx(audio_duration, abs=0.05)
    assert after.video_streams[0].duration is not None
    assert after.video_streams[0].duration >= video_duration - 0.05
    assert original.audio_streams[0].duration is not None
    assert after.audio_streams[0].duration is not None
    assert after.audio_streams[0].duration >= original.audio_streams[0].duration - 0.05
