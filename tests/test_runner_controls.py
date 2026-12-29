from __future__ import annotations

import subprocess
import threading
from math import inf, nextafter
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import input, output
from flowmpeg.errors import BinaryNotFoundError


@pytest.mark.parametrize(
    "control",
    ["expected_duration", "timeout", "progress_interval", "termination_grace"],
)
@pytest.mark.parametrize("value", [10**1000, -(10**1000)])
def test_runner_rejects_unrepresentable_controls_before_starting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, control: str, value: int
) -> None:
    def start(*args: object, **kwargs: object) -> None:
        pytest.fail("Invalid controls must not start a process")

    monkeypatch.setattr(subprocess, "Popen", start)
    plan = output(input("input.mp4").video(), to=tmp_path / "output.mp4")
    controls: dict[str, Any] = {control: value}

    with pytest.raises(ValueError, match="must be .*finite"):
        plan.run(**controls)


@pytest.mark.parametrize(
    "control",
    ["expected_duration", "timeout", "progress_interval", "termination_grace"],
)
@pytest.mark.parametrize("value", [1, 30, 3600])
def test_runner_accepts_normal_integer_controls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, control: str, value: int
) -> None:
    def start(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("Test executable is absent")

    monkeypatch.setattr(subprocess, "Popen", start)
    plan = output(input("input.mp4").video(), to=tmp_path / "output.mp4")
    controls: dict[str, Any] = {control: value}

    with pytest.raises(BinaryNotFoundError):
        plan.run(**controls)


@pytest.mark.parametrize(
    "value",
    [
        nextafter(threading.TIMEOUT_MAX, inf),
        int(threading.TIMEOUT_MAX) + 1,
        1e300,
    ],
)
def test_runner_rejects_grace_beyond_the_thread_timeout_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: float
) -> None:
    def start(*args: object, **kwargs: object) -> None:
        pytest.fail("Unusable grace values must not start a process")

    monkeypatch.setattr(subprocess, "Popen", start)
    plan = output(input("input.mp4").video(), to=tmp_path / "output.mp4")

    with pytest.raises(ValueError, match="Termination grace cannot exceed .* seconds"):
        plan.run(termination_grace=value)


@pytest.mark.parametrize("value", [0, 1, threading.TIMEOUT_MAX])
def test_runner_accepts_grace_at_the_thread_timeout_boundary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: float
) -> None:
    def start(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("Test executable is absent")

    monkeypatch.setattr(subprocess, "Popen", start)
    plan = output(input("input.mp4").video(), to=tmp_path / "output.mp4")

    with pytest.raises(BinaryNotFoundError):
        plan.run(termination_grace=value)
