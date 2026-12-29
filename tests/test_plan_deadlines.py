from __future__ import annotations

import importlib
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, cast

import pytest

from flowmpeg import JobTimeoutError, input, output, probe, shortcuts
from flowmpeg.plan import Plan
from flowmpeg.probe import parse_probe_data
from flowmpeg.runner import RunResult


@pytest.mark.parametrize(
    ("timeout", "probe_timeout", "limits", "encoding_limit"),
    [
        (10, 5, [5, 5], 6),
        (3, 10, [3, 1], None),
        (10, None, [10, 8], 6),
        (None, 3, [3, 3], None),
        (None, None, [None, None], None),
    ],
)
def test_plan_probes_share_one_execution_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    timeout: float | None,
    probe_timeout: float | None,
    limits: list[float | None],
    encoding_limit: float | None,
) -> None:
    clock = [100.0]
    monkeypatch.setattr("flowmpeg.plan.time.monotonic", lambda: clock[0])
    sources = [input("one.mp4"), input("two.mp4")]
    plan = output(sources[0].video(), to=tmp_path / "out.mp4")
    plan = plan.with_missing_audio_fallback(plan, "one.mp4", "two.mp4")
    observed: list[float | None] = []
    encoded: list[float | None] = []

    def inspect(*args: Any, **kwargs: Any) -> object:
        observed.append(kwargs["timeout"])
        clock[0] += 2
        return parse_probe_data({"streams": [{"index": 0, "codec_type": "audio"}]})

    def encode(selected: Plan, **kwargs: Any) -> RunResult:
        encoded.append(kwargs["timeout"])
        assert selected.missing_audio_fallback is None
        clock[0] += 1
        return RunResult(0, 1, "", None, (str(tmp_path / "out.mp4"),))

    monkeypatch.setattr(importlib.import_module("flowmpeg.probe"), "probe", inspect)
    monkeypatch.setattr("flowmpeg.runner.run", encode)
    if timeout == 3:
        with pytest.raises(JobTimeoutError):
            plan.run(timeout=timeout, probe_timeout=probe_timeout)
        assert not encoded
    else:
        result = plan.run(timeout=timeout, probe_timeout=probe_timeout)
        assert encoded == [encoding_limit]
        assert result.elapsed == 5
    assert observed == limits


@pytest.mark.parametrize(
    "control",
    [
        "timeout",
        "expected_duration",
        "progress_interval",
        "termination_grace",
        "probe_timeout",
    ],
)
def test_invalid_controls_do_not_start_automatic_probes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control: str
) -> None:
    plan = output(input("input.mp4").video(), to=tmp_path / "out.mp4")
    plan = plan.with_missing_audio_fallback(plan, "input.mp4")
    monkeypatch.setattr(
        importlib.import_module("flowmpeg.probe"),
        "probe",
        lambda *a, **k: pytest.fail("No probe"),
    )
    with pytest.raises(ValueError):
        controls: dict[str, Any] = {control: 10**1000}
        plan.run(**controls)


def test_fast_encoding_cannot_hide_an_expired_plan_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]
    monkeypatch.setattr("flowmpeg.plan.time.monotonic", lambda: clock[0])
    plan = output(input("input.mp4").video(), to=tmp_path / "out.mp4")

    def encode(*args: Any, **kwargs: Any) -> RunResult:
        clock[0] += 4
        return RunResult(0, 4, "", None, ())

    monkeypatch.setattr("flowmpeg.runner.run", encode)
    with pytest.raises(JobTimeoutError):
        plan.run(timeout=3)


@pytest.mark.integration
def test_real_silent_trim_spends_part_of_its_budget_on_audio_inspection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and FFprobe are required")
    source, target = tmp_path / "silent.mkv", tmp_path / "trimmed.mp4"
    subprocess.run(
        (
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:rate=10:duration=0.4",
            "-c:v",
            "ffv1",
            str(source),
        ),
        capture_output=True,
        check=True,
        timeout=15,
    )
    probe_module = importlib.import_module("flowmpeg.probe")
    runner_module = importlib.import_module("flowmpeg.runner")
    real_probe, real_run = probe_module.probe, runner_module.run
    budgets: list[float] = []

    def inspect(*args: Any, **kwargs: Any) -> Any:
        time.sleep(0.03)
        return real_probe(*args, **kwargs)

    def encode(*args: Any, **kwargs: Any) -> RunResult:
        budgets.append(kwargs["timeout"])
        return cast(RunResult, real_run(*args, **kwargs))

    monkeypatch.setattr(probe_module, "probe", inspect)
    monkeypatch.setattr(runner_module, "run", encode)
    result = shortcuts.trim(source, target, duration=0.2).run(
        ffmpeg=ffmpeg, ffprobe=ffprobe, timeout=10, probe_timeout=5
    )
    assert len(budgets) == 1 and 0 < budgets[0] <= 9.97
    assert result.elapsed >= 0.03
    assert not probe(target, ffprobe=ffprobe).audio_streams
