from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import (
    BatchJob,
    CancellationToken,
    ExecutionError,
    JobCancelledError,
    OutputExistsError,
    WorkflowJob,
    load_batch_manifest,
    measure_loudness,
    normalize_loudness_two_pass,
    run_batch,
    shortcuts,
)
from flowmpeg.cli import main
from flowmpeg.loudness import LoudnessMeasurement
from flowmpeg.plan import Plan
from flowmpeg.runner import RunResult


def _measurement(source: str, **kwargs: Any) -> LoudnessMeasurement:
    return LoudnessMeasurement(
        source,
        kwargs.get("track", 0),
        -24,
        -8,
        0,
        -34,
        0,
        kwargs.get("target_integrated", -16),
        kwargs.get("target_peak", -1.5),
        kwargs.get("target_range", 11),
    )


def test_loudness_batch_keeps_measurements_and_one_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    monkeypatch.setattr("flowmpeg.compression.time.monotonic", lambda: clock[0])

    def inspect(source: str, **kwargs: Any) -> LoudnessMeasurement:
        assert kwargs["timeout"] == 5
        assert callable(kwargs["cancelled"])
        clock[0] += 2
        return _measurement(source, **kwargs)

    def encode(plan: Plan, **kwargs: Any) -> RunResult:
        assert kwargs["timeout"] == 8 and kwargs["expected_duration"] == 3
        Path(plan.outputs[0].destination).write_bytes(b"audio")
        clock[0] += 1
        return RunResult(0, 1, "", None, (plan.outputs[0].destination,))

    monkeypatch.setattr("flowmpeg.workflows.measure_loudness", inspect)
    monkeypatch.setattr(Plan, "run", encode)
    target = tmp_path / "exact.wav"
    workflow = normalize_loudness_two_pass("voice.wav", target)
    result = run_batch(
        (
            WorkflowJob(
                "voice",
                workflow,
                timeout=10,
                expected_duration=3,
                measurement_timeout=5,
            ),
        )
    )
    item = result.items[0]
    assert item.status == "completed" and item.published is True
    assert item.actual_bytes == 5 and item.elapsed == 3
    assert item.loudness is not None and item.loudness.integrated_lufs == -24
    assert item.failed_stage is None and item.outputs == (str(target),)
    assert not list(tmp_path.glob(".flowmpeg-loudness-*"))


@pytest.mark.parametrize("phase", ["measurement", "encoding"])
def test_loudness_failure_reports_its_stage_and_keeps_the_old_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    target = tmp_path / "exact.wav"
    target.write_bytes(b"original")

    def inspect(source: str, **kwargs: Any) -> LoudnessMeasurement:
        if phase == "measurement":
            raise ExecutionError(
                "Measurement failed", returncode=1, stderr="", command="ffmpeg"
            )
        return _measurement(source, **kwargs)

    def encode(plan: Plan, **kwargs: Any) -> RunResult:
        if Path(plan.outputs[0].destination).name == "candidate.wav":
            Path(plan.outputs[0].destination).write_bytes(b"partial")
            raise ExecutionError(
                "Encoding failed", returncode=1, stderr="", command="ffmpeg"
            )
        return RunResult(0, 0, "", None, (plan.outputs[0].destination,))

    monkeypatch.setattr("flowmpeg.workflows.measure_loudness", inspect)
    monkeypatch.setattr(Plan, "run", encode)
    result = run_batch(
        (
            WorkflowJob(
                "voice",
                normalize_loudness_two_pass("voice.wav", target, overwrite=True),
            ),
            BatchJob(
                "archive",
                shortcuts.extract_audio(
                    target, tmp_path / "archive.flac", codec="flac"
                ),
                depends_on=("voice",),
            ),
            BatchJob(
                "independent", shortcuts.transcode("other.mov", tmp_path / "other.mp4")
            ),
        ),
        continue_on_error=True,
    )
    failed = result.items[0]
    assert failed.status == "failed" and failed.failed_stage == phase
    assert failed.error_type == "ExecutionError" and failed.published is False
    assert (failed.loudness is not None) == (phase == "encoding")
    assert (
        result.items[1].blocked_by == ("voice",)
        and result.items[2].status == "completed"
    )
    assert target.read_bytes() == b"original"
    assert not list(tmp_path.glob(".flowmpeg-loudness-*"))


@pytest.mark.parametrize("stop", ["cancel", "timeout"])
def test_loudness_stops_between_passes_without_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    clock = [100.0]
    token = CancellationToken()
    monkeypatch.setattr("flowmpeg.compression.time.monotonic", lambda: clock[0])

    def inspect(source: str, **kwargs: Any) -> LoudnessMeasurement:
        if stop == "cancel":
            token.cancel()
        else:
            clock[0] += 6
        return _measurement(source, **kwargs)

    monkeypatch.setattr("flowmpeg.workflows.measure_loudness", inspect)
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No encoding"))
    target = tmp_path / "exact.wav"
    result = run_batch(
        (
            WorkflowJob(
                "voice", normalize_loudness_two_pass("voice.wav", target), timeout=5
            ),
        ),
        token=token,
    )
    item = result.items[0]
    assert item.error_type == (
        "JobCancelledError" if stop == "cancel" else "JobTimeoutError"
    )
    assert item.failed_stage == "measurement" and item.loudness is not None
    assert not target.exists()


def test_saved_loudness_jobs_preview_without_measuring(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = Path(__file__).parents[1] / "examples/batches/podcast-delivery.json"
    jobs = load_batch_manifest(source)
    assert isinstance(jobs[0], WorkflowJob) and jobs[0].measurement_timeout == 600
    assert main(["manifest", str(source), "--dry-run", "--json"]) == 0
    first = json.loads(capsys.readouterr().out)["jobs"][0]
    assert first["command"] is None and "measure EBU R128" in first["explanation"]
    assert first["measurement_timeout"] == 600


@pytest.mark.parametrize("interrupt", ["cancel", "race"])
def test_loudness_rechecks_cancellation_and_target_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interrupt: str
) -> None:
    token = CancellationToken()
    target = tmp_path / "exact.wav"
    monkeypatch.setattr("flowmpeg.workflows.measure_loudness", _measurement)

    def encode(plan: Plan, **kwargs: Any) -> RunResult:
        Path(plan.outputs[0].destination).write_bytes(b"audio")
        return RunResult(0, 0, "", None, ())

    def stage(phase: str, measurement: LoudnessMeasurement | None) -> None:
        if phase == "publication":
            if interrupt == "cancel":
                token.cancel()
            else:
                target.write_bytes(b"competing output")

    monkeypatch.setattr(Plan, "run", encode)
    workflow = normalize_loudness_two_pass("voice.wav", target)
    with pytest.raises(
        JobCancelledError if interrupt == "cancel" else OutputExistsError
    ):
        workflow.run(cancelled=token.is_cancelled, on_stage=stage)
    assert not list(tmp_path.glob(".flowmpeg-loudness-*"))
    assert (
        not target.exists()
        if interrupt == "cancel"
        else target.read_bytes() == b"competing output"
    )


@pytest.mark.parametrize(
    "arguments",
    [
        ["normalize-exact", "voice.wav", "--analyze-only", "-o", "out.wav"],
        [
            "normalize-exact",
            "voice.wav",
            "--measurement-timeout",
            "10",
            "-o",
            "out.wav",
        ],
    ],
)
def test_manifest_loudness_cannot_skip_encoding_or_hide_execution_controls(
    tmp_path: Path, arguments: list[str]
) -> None:
    from flowmpeg import GraphError

    path = tmp_path / "invalid.json"
    path.write_text(
        json.dumps(
            {"schema_version": 1, "jobs": [{"name": "voice", "command": arguments}]}
        ),
        encoding="utf-8",
    )
    with pytest.raises(GraphError, match="both passes"):
        load_batch_manifest(path)


@pytest.mark.integration
def test_real_saved_loudness_and_dependency_chain(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is required")
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=700:duration=3",
            "-af",
            "volume=0.15",
            str(tmp_path / "interview.wav"),
        ),
        check=True,
        capture_output=True,
        timeout=15,
    )
    shutil.copyfile(tmp_path / "interview.wav", tmp_path / "intro.wav")
    manifest = tmp_path / "podcast-delivery.json"
    shutil.copyfile(
        Path(__file__).parents[1] / "examples/batches/podcast-delivery.json", manifest
    )
    assert (
        main(["manifest", str(manifest), "--ffmpeg", ffmpeg, "--no-progress", "--json"])
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["counts"]["completed"] == 3
    assert result["items"][0]["loudness"]["integrated_lufs"] is not None
    assert result["items"][0]["published"] is True
    assert result["items"][1]["depends_on"] == ["Interview loudness"]
    measured = measure_loudness(
        tmp_path / "interview-archive.flac",
        ffmpeg=ffmpeg,
        target_integrated=-18,
        timeout=15,
    )
    assert measured.integrated_lufs == pytest.approx(-18, abs=0.5)
