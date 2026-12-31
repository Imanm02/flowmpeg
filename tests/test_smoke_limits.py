from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from flowmpeg import cli

_VIDEO = '{"streams":[{"codec_name":"mpeg4","width":16,"height":16}]}'


def _tools(
    monkeypatch: pytest.MonkeyPatch, encode: str, inspect: str
) -> list[subprocess.Popen[bytes]]:
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def start(argv: Any, **kwargs: Any) -> Any:
        program = {"fixture-ffmpeg": encode, "fixture-ffprobe": inspect}.get(argv[0])
        if program is None:
            return original(argv, **kwargs)
        child = original((sys.executable, "-u", "-c", program), **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    return children


@pytest.mark.parametrize("stage", ["encode", "probe"])
@pytest.mark.parametrize("pipe", ["stdout", "stderr"])
@pytest.mark.parametrize("oversized", [False, True])
def test_smoke_output_byte_budgets(
    monkeypatch: pytest.MonkeyPatch, stage: str, pipe: str, oversized: bool
) -> None:
    limit = 65_536 if pipe == "stdout" else 131_072
    prefix = _VIDEO if stage == "probe" and pipe == "stdout" else ""
    program = (
        "import sys,time; "
        f"sys.{pipe}.buffer.write({prefix.encode()!r} + b' ' * "
        f"{limit + int(oversized) - len(prefix)}); sys.{pipe}.flush(); "
        + ("time.sleep(20)" if oversized else "")
    )
    if stage == "probe" and pipe == "stderr" and not oversized:
        program += f"print({_VIDEO!r})"
    children = _tools(
        monkeypatch,
        program if stage == "encode" else "pass",
        program if stage == "probe" else f"print({_VIDEO!r})",
    )
    if oversized and stage == "probe":
        monkeypatch.setattr(
            cli,
            "json",
            SimpleNamespace(loads=lambda *a, **k: pytest.fail("No truncated JSON")),
        )
    report = cli._smoke_report("fixture-ffmpeg", "fixture-ffprobe", 1)
    if oversized:
        assert report["ok"] is False
        assert report["status"] == f"{stage}-error"
        assert "byte limit" in str(report["reason"])
        assert report["video"] is None
    else:
        assert report["status"] == "ready"
    assert len(children) == (1 if oversized and stage == "encode" else 2)
    for child in children:
        assert child.poll() is not None
        assert child.stdout is not None and child.stdout.closed
        assert child.stderr is not None and child.stderr.closed


@pytest.mark.parametrize("stage", ["encode", "probe"])
def test_smoke_timeout_status_still_stops_quiet_children(
    monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    children = _tools(
        monkeypatch,
        "import time; time.sleep(20)" if stage == "encode" else "pass",
        "import time; time.sleep(20)",
    )
    report = cli._smoke_report("fixture-ffmpeg", "fixture-ffprobe", 1)
    assert report["status"] == f"{stage}-timeout"
    assert report["video"] is None
    assert children[-1].poll() is not None
    assert children[-1].stdout is not None and children[-1].stdout.closed
    assert children[-1].stderr is not None and children[-1].stderr.closed


@pytest.mark.parametrize("failure", [ValueError("Invalid integer"), RecursionError()])
def test_smoke_invalid_probe_json_is_a_normal_failure(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def decode(text: str) -> None:
        raise failure

    monkeypatch.setattr(
        cli,
        "_run_captured_process",
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, "{}", ""),
    )
    monkeypatch.setattr(cli, "json", SimpleNamespace(loads=decode))
    report = cli._smoke_report("fixture-ffmpeg", "fixture-ffprobe", 1)
    assert report["status"] == "invalid-probe"
    assert report["video"] is None
