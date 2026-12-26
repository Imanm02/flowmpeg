from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import (
    CancellationToken,
    GraphError,
    TargetSizeError,
    WorkflowJob,
    load_batch_manifest,
    run_batch,
    shrink_hdr,
    shrink_to_size,
)
from flowmpeg.cli import main
from flowmpeg.compression import CompressionResult, TargetSizeWorkflow
from flowmpeg.hdr import HdrResult, HdrWorkflow
from flowmpeg.runner import RunResult


def _result(path: str) -> RunResult:
    return RunResult(0, 0.01, "", None, (path,))


def test_saved_workflow_jobs_resolve_paths_without_probing(tmp_path: Path) -> None:
    manifest = tmp_path / "jobs.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "jobs": [
                    {
                        "name": "SDR",
                        "command": [
                            "hdr",
                            "phone.mov",
                            "--policy",
                            "sdr",
                            "--full-scan",
                            "-o",
                            "sdr.mp4",
                        ],
                        "timeout": 120,
                    },
                    {
                        "name": "Upload",
                        "command": [
                            "fit-size",
                            "sdr.mp4",
                            "--target-mb",
                            "24",
                            "-o",
                            "upload.mp4",
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    first, second = load_batch_manifest(manifest)
    assert isinstance(first, WorkflowJob) and isinstance(first.workflow, HdrWorkflow)
    assert first.workflow.source == str(tmp_path / "phone.mov")
    assert first.workflow.full_scan and first.timeout == 120
    assert isinstance(second, WorkflowJob) and isinstance(
        second.workflow, TargetSizeWorkflow
    )
    assert second.workflow.target_bytes == 24_000_000
    assert second.workflow.source == first.workflow.destination
    assert not (tmp_path / "sdr.mp4").exists()


def test_measured_batches_keep_hdr_and_size_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []

    def size_run(self: TargetSizeWorkflow, **kwargs: object) -> CompressionResult:
        assert kwargs["timeout"] == 30 and kwargs["expected_duration"] == 7
        called.append("size")
        return CompressionResult(_result(self.destination), 200_000)

    def hdr_run(self: HdrWorkflow, **kwargs: object) -> HdrResult:
        del kwargs
        called.append("hdr")
        return HdrResult(
            _result(self.destination), 300_000, self.policy, "smpte2084", ()
        )

    monkeypatch.setattr(TargetSizeWorkflow, "run", size_run)
    monkeypatch.setattr(HdrWorkflow, "run", hdr_run)
    result = run_batch(
        (
            WorkflowJob(
                "SDR", shrink_hdr("phone.mov", str(tmp_path / "sdr.mp4"), policy="sdr")
            ),
            WorkflowJob(
                "Upload",
                shrink_to_size(
                    "sdr.mp4", str(tmp_path / "upload.mp4"), target_bytes=240_000
                ),
                timeout=30,
                expected_duration=7,
            ),
        )
    )
    assert called == ["hdr", "size"] and result.ok
    assert (
        result.items[0].hdr_policy == "sdr" and result.items[0].actual_bytes == 300_000
    )
    assert (
        result.items[1].target_bytes == 240_000
        and result.items[1].actual_bytes == 200_000
    )
    assert all(item.published for item in result.items)


@pytest.mark.parametrize("continue_on_error", [False, True])
def test_batch_reports_rejected_candidate_size_and_keeps_an_existing_destination(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    continue_on_error: bool,
) -> None:
    destination = tmp_path / "keep.mp4"
    destination.write_bytes(b"old copy")

    def run(self: TargetSizeWorkflow, **kwargs: object) -> CompressionResult:
        del kwargs
        if self.destination == str(destination):
            raise TargetSizeError(200_000, 210_000)
        return CompressionResult(_result(self.destination), 100_000)

    monkeypatch.setattr(TargetSizeWorkflow, "run", run)
    result = run_batch(
        (
            WorkflowJob(
                "Rejected",
                shrink_to_size(
                    "in.mov", destination, target_bytes=200_000, overwrite=True
                ),
            ),
            WorkflowJob(
                "Independent",
                shrink_to_size(
                    "another.mov", tmp_path / "ok.mp4", target_bytes=200_000
                ),
            ),
        ),
        continue_on_error=continue_on_error,
    )
    assert result.items[0].status == "failed"
    assert result.items[0].error_type == "TargetSizeError"
    assert (
        result.items[0].target_bytes == 200_000
        and result.items[0].actual_bytes == 210_000
    )
    assert result.items[0].published is False
    assert result.items[1].status == ("completed" if continue_on_error else "skipped")
    assert destination.read_bytes() == b"old copy"


def test_cancelled_saved_workflows_never_start_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = CancellationToken()
    token.cancel()
    monkeypatch.setattr(
        TargetSizeWorkflow, "run", lambda *a, **k: pytest.fail("No encoder")
    )
    result = run_batch(
        (
            WorkflowJob(
                "Upload", shrink_to_size("in.mov", "out.mp4", target_bytes=200_000)
            ),
        ),
        token=token,
    )
    assert result.cancelled == 1 and result.items[0].published is False


def test_saved_workflow_dry_run_has_no_invented_argv(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = tmp_path / "jobs.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "jobs": [
                    {
                        "name": "Upload",
                        "command": [
                            "fit-size",
                            "missing.mov",
                            "--target-mb",
                            "24",
                            "-o",
                            "upload.mp4",
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    assert main(["manifest", str(manifest), "--dry-run", "--json"]) == 0
    job = json.loads(capsys.readouterr().out)["jobs"][0]
    assert job["command"] is None and "Pending probe:" in job["explanation"]
    assert job["outputs"] == [str(tmp_path / "upload.mp4")]
    assert not (tmp_path / "upload.mp4").exists()


def test_saved_workflow_outputs_cannot_alias_an_ordinary_plan_output(
    tmp_path: Path,
) -> None:
    manifest = tmp_path / "jobs.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "jobs": [
                    {
                        "name": "Encode",
                        "command": ["convert", "in.mov", "-o", "same.mp4"],
                    },
                    {
                        "name": "Upload",
                        "command": [
                            "fit-size",
                            "in.mov",
                            "--target-mb",
                            "24",
                            "-o",
                            "./same.mp4",
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(GraphError, match="destinations must be unique"):
        load_batch_manifest(manifest)


@pytest.mark.parametrize("filename", ["phone-delivery.json", "upload-deliveries.json"])
def test_ready_workflow_manifests_build_without_media(filename: str) -> None:
    jobs = load_batch_manifest(
        Path(__file__).parents[1] / "examples" / "batches" / filename
    )
    assert len(jobs) == 2 and all(isinstance(job, WorkflowJob) for job in jobs)


def test_batch_does_not_claim_publication_failure_when_cleanup_state_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from flowmpeg import FlowmpegError

    destination = tmp_path / "out.mp4"

    def run(self: TargetSizeWorkflow, **kwargs: object) -> CompressionResult:
        del kwargs
        destination.write_bytes(b"published before cleanup")
        raise FlowmpegError("Workspace cleanup failed")

    monkeypatch.setattr(TargetSizeWorkflow, "run", run)
    result = run_batch(
        (
            WorkflowJob(
                "Upload", shrink_to_size("in.mov", destination, target_bytes=200_000)
            ),
        )
    )
    assert result.failed == 1 and result.items[0].published is None
    assert destination.exists()


@pytest.mark.integration
def test_real_saved_batch_runs_a_plan_then_a_size_checked_workflow(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or shutil.which("ffprobe") is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source = tmp_path / "source.mov"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=96x64:rate=10:duration=1",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
        timeout=15,
    )
    manifest = tmp_path / "jobs.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "jobs": [
                    {
                        "name": "Working copy",
                        "command": ["convert", "source.mov", "-o", "working.mp4"],
                    },
                    {
                        "name": "Upload",
                        "command": [
                            "fit-size",
                            "working.mp4",
                            "--target-mb",
                            "0.2",
                            "-o",
                            "upload.mp4",
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    assert (
        main(["manifest", str(manifest), "--json", "--no-progress", "--timeout", "30"])
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["counts"]["completed"] == 2
    upload = report["items"][1]
    assert (
        upload["published"] is True
        and upload["actual_bytes"] <= upload["target_bytes"] == 200_000
    )
    assert (tmp_path / "working.mp4").exists()
    assert (tmp_path / "upload.mp4").stat().st_size == upload["actual_bytes"]
    assert not list(tmp_path.glob(".flowmpeg-size-*"))
