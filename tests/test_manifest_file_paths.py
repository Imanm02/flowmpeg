from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from flowmpeg import BatchJob, GraphError, WorkflowJob, load_batch_manifest, probe
from flowmpeg.cli import main


def _write_manifest(root: Path, commands: list[list[str]]) -> Path:
    path = root / "jobs.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "jobs": [
                    {"name": f"Delivery {index}", "command": command}
                    for index, command in enumerate(commands)
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    ("command", "destination"),
    [
        ("remux", "copy.mkv"),
        ("shrink-to-size", "small.mp4"),
        ("shrink-hdr", "sdr.mp4"),
        ("normalize-exact", "voice.wav"),
    ],
)
def test_relative_file_protocol_paths_follow_the_manifest(
    tmp_path: Path, command: str, destination: str
) -> None:
    arguments = [command, "file:./source.mov", "-o", f"file:{destination}"]
    if command == "shrink-to-size":
        arguments.extend(["--target-mb", "24"])
    if command == "shrink-hdr":
        arguments.extend(["--policy", "sdr"])
    path = _write_manifest(tmp_path, [arguments])
    (job,) = load_batch_manifest(path)
    source = f"file:{tmp_path / 'source.mov'}"
    target = f"file:{tmp_path / destination}"
    if isinstance(job, BatchJob):
        assert source in job.plan.raw_argv()
        assert job.plan.outputs[0].destination == target
    else:
        assert isinstance(job, WorkflowJob)
        assert job.workflow.source == source
        assert job.workflow.destination == target


def test_absolute_file_protocol_paths_are_not_rebased(tmp_path: Path) -> None:
    source = f"file:{tmp_path / 'source.mkv'}"
    output = f"file:{tmp_path / 'copy.mkv'}"
    folder = tmp_path / "manifests"
    folder.mkdir()
    path = _write_manifest(folder, [["remux", source, "-o", output]])
    (job,) = load_batch_manifest(path)
    assert isinstance(job, BatchJob)
    assert source in job.plan.raw_argv()
    assert job.plan.outputs[0].destination == output


def test_relative_file_protocol_output_alias_is_rejected(tmp_path: Path) -> None:
    path = _write_manifest(
        tmp_path,
        [
            ["remux", "one.mkv", "-o", "copy.mkv"],
            ["remux", "two.mkv", "-o", "file:copy.mkv"],
        ],
    )
    with pytest.raises(GraphError, match="output destinations must be unique"):
        load_batch_manifest(path)


def test_remote_sources_remain_unchanged(tmp_path: Path) -> None:
    source = "https://example.com/lecture.mkv"
    path = _write_manifest(tmp_path, [["remux", source, "-o", "copy.mkv"]])
    (job,) = load_batch_manifest(path)
    assert isinstance(job, BatchJob)
    assert source in job.plan.raw_argv()


@pytest.mark.integration
def test_file_protocol_manifest_runs_from_a_different_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source = tmp_path / "source.mkv"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:rate=10:duration=0.2",
            "-c:v",
            "ffv1",
            str(source),
        ),
        capture_output=True,
        check=True,
        timeout=15,
    )
    path = _write_manifest(
        tmp_path, [["remux", "file:source.mkv", "-o", "file:copy.mkv"]]
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert main(["manifest", str(path), "--ffmpeg", ffmpeg, "--no-progress"]) == 0
    assert (tmp_path / "copy.mkv").is_file()
    assert not (elsewhere / "copy.mkv").exists()
    assert probe(tmp_path / "copy.mkv", ffprobe=ffprobe).video_streams[0].width == 64
