from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

from flowmpeg import (
    BatchJob,
    GraphError,
    WorkflowJob,
    input,
    load_batch_manifest,
    output,
    run_batch,
    shortcuts,
    shrink_to_size,
)
from flowmpeg.cli import main
from flowmpeg.plan import Plan
from flowmpeg.runner import RunResult


def _job(root: Path, name: str, dependencies: tuple[str, ...] = ()) -> BatchJob:
    return BatchJob(
        name,
        output(input(name + ".mov").video(), to=root / (name + ".mp4")),
        depends_on=dependencies,
    )


@pytest.mark.parametrize("keep_going", [False, True])
def test_failed_prerequisites_skip_chains_but_not_independent_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keep_going: bool
) -> None:
    calls: list[str] = []

    def encode(plan: Plan, **kwargs: Any) -> RunResult:
        name = Path(plan.outputs[0].destination).stem
        calls.append(name)
        if name == "master":
            raise GraphError("Input is unavailable")
        return RunResult(0, 0.1, "", None, (plan.outputs[0].destination,))

    monkeypatch.setattr(Plan, "run", encode)
    jobs = (
        _job(tmp_path, "master"),
        _job(tmp_path, "upload", ("master",)),
        _job(tmp_path, "poster", ("upload",)),
        _job(tmp_path, "slides"),
    )
    result = run_batch(jobs, continue_on_error=keep_going)
    assert calls == (["master", "slides"] if keep_going else ["master"])
    assert result.items[1].blocked_by == ("master",)
    assert result.items[2].blocked_by == ("upload",)
    assert result.items[1].error_type == "DependencyFailed"
    assert result.items[1].depends_on == ("master",)
    assert result.items[1].outputs == ()
    assert result.failed == 1 and result.skipped == (2 if keep_going else 3)


def test_workflow_dependencies_are_checked_without_starting_measurements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        Plan, "run", lambda *a, **k: (_ for _ in ()).throw(GraphError("Failed"))
    )
    dependent = WorkflowJob(
        "measured",
        shrink_to_size("stale.mp4", tmp_path / "small.mp4", target_bytes=1_000_000),
        depends_on=("master",),
    )
    result = run_batch((_job(tmp_path, "master"), dependent), continue_on_error=True)
    assert result.items[1].status == "skipped" and result.items[1].published is False


@pytest.mark.parametrize("dependencies", [("unknown",), ("later",)])
def test_bad_dependencies_fail_before_any_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dependencies: tuple[str, ...]
) -> None:
    monkeypatch.setattr(Plan, "run", lambda *a, **k: pytest.fail("No process"))
    with pytest.raises(ValueError, match="dependency|dependencies"):
        run_batch((_job(tmp_path, "first", dependencies), _job(tmp_path, "later")))


@pytest.mark.parametrize(
    "dependencies", ["one", ["one"], ("",), ("one", "one"), ("self",)]
)
def test_dependency_fields_reject_invalid_values(
    tmp_path: Path, dependencies: object
) -> None:
    with pytest.raises(ValueError, match="depend"):
        _job(tmp_path, "self", cast(tuple[str, ...], dependencies))


def test_saved_dependencies_round_trip_through_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "jobs": [
                    {
                        "name": "master",
                        "command": ["transcode", "camera.mov", "-o", "master.mp4"],
                    },
                    {
                        "name": "upload",
                        "depends_on": ["master"],
                        "command": [
                            "fit-size",
                            "master.mp4",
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
    jobs = load_batch_manifest(path)
    assert jobs[1].depends_on == ("master",)
    assert main(["manifest", str(path), "--dry-run", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["jobs"][1]["depends_on"] == ["master"]


@pytest.mark.parametrize(
    "dependencies",
    [
        None,
        1,
        "master",
        [1],
        [""],
        ["master", "master"],
        ["child"],
        ["unknown"],
        ["later"],
    ],
)
def test_saved_dependency_errors_fail_during_loading(
    tmp_path: Path, dependencies: object
) -> None:
    path = tmp_path / "invalid.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "jobs": [
                    {
                        "name": "master",
                        "command": ["transcode", "a.mov", "-o", "a.mp4"],
                    },
                    {
                        "name": "child",
                        "depends_on": dependencies,
                        "command": ["transcode", "a.mp4", "-o", "b.mp4"],
                    },
                    {"name": "later", "command": ["transcode", "c.mov", "-o", "c.mp4"]},
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(GraphError, match="depend"):
        load_batch_manifest(path)


def test_multiple_successful_prerequisites_allow_a_job_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def encode(plan: Plan, **kwargs: Any) -> RunResult:
        calls.append(Path(plan.outputs[0].destination).stem)
        return RunResult(0, 0.1, "", None, (plan.outputs[0].destination,))

    monkeypatch.setattr(Plan, "run", encode)
    result = run_batch(
        (
            _job(tmp_path, "one"),
            _job(tmp_path, "two"),
            _job(tmp_path, "joined", ("one", "two")),
        )
    )
    assert result.ok and calls == ["one", "two", "joined"]
    assert result.items[-1].depends_on == ("one", "two")
    assert not result.items[-1].blocked_by


def test_conference_manifest_builds_without_input_files() -> None:
    jobs = load_batch_manifest(
        Path(__file__).parents[1] / "examples/batches/conference-review.json"
    )
    assert len(jobs) == 4
    assert jobs[1].depends_on == jobs[2].depends_on == ("Camera master",)
    assert not jobs[-1].depends_on


@pytest.mark.integration
def test_a_stale_intermediate_does_not_satisfy_a_failed_dependency(
    tmp_path: Path,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is required")
    source, stale = tmp_path / "slides.mp4", tmp_path / "master.mp4"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:size=64x48:rate=10:duration=0.4",
            "-c:v",
            "libx264",
            str(source),
        ),
        check=True,
        capture_output=True,
        timeout=15,
    )
    shutil.copyfile(source, stale)
    original = stale.read_bytes()
    result = run_batch(
        (
            BatchJob(
                "master",
                shortcuts.transcode(tmp_path / "missing.mov", stale, overwrite=True),
            ),
            BatchJob(
                "upload",
                shortcuts.transcode(stale, tmp_path / "upload.mp4"),
                depends_on=("master",),
            ),
            BatchJob("slides", shortcuts.transcode(source, tmp_path / "review.mp4")),
        ),
        ffmpeg=ffmpeg,
        continue_on_error=True,
    )
    assert [item.status for item in result.items] == ["failed", "skipped", "completed"]
    assert result.items[1].blocked_by == ("master",)
    assert not (tmp_path / "upload.mp4").exists()
    assert stale.read_bytes() == original and (tmp_path / "review.mp4").exists()
