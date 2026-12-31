from __future__ import annotations

import ctypes
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from flowmpeg import cli
from flowmpeg.ui import readiness


def _check(kind: str, timeout: float = 3) -> tuple[bool, str]:
    if kind == "listing":
        listing = cli._listing("fixture-tool", "-filters", timeout)
        return listing is not None, listing or ""
    if kind == "cli":
        report = cli._tool_report("ffmpeg", timeout, "ffmpeg")
        return report["ok"] is True, str(report.get("reason") or "")
    report_ui = readiness.check_tool("ffmpeg", timeout)
    return report_ui.ready, report_ui.reason or ""


def _replace_tool(
    monkeypatch: pytest.MonkeyPatch, program: str
) -> list[subprocess.Popen[Any]]:
    original = subprocess.Popen
    children: list[subprocess.Popen[Any]] = []
    monkeypatch.setattr(shutil, "which", lambda value: "fixture-tool")

    def start(argv: Any, **options: Any) -> Any:
        if argv[0] != "fixture-tool":
            return original(argv, **options)
        child = original((sys.executable, "-u", "-c", program), **options)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    return children


@pytest.mark.parametrize("kind", ["cli", "ui", "listing"])
@pytest.mark.parametrize("pipe", ["stdout", "stderr"])
def test_tool_checks_stop_at_their_byte_budget(
    monkeypatch: pytest.MonkeyPatch, kind: str, pipe: str
) -> None:
    bound = 4_194_304 if kind == "listing" and pipe == "stdout" else 131_072
    program = f"import sys,time; sys.{pipe}.buffer.write(b'x' * {bound + 1}); sys.{pipe}.flush(); time.sleep(10)"
    children = _replace_tool(monkeypatch, program)
    started = time.monotonic()

    okay, reason = _check(kind)

    assert not okay
    if kind != "listing":
        assert "byte limit" in reason
    assert time.monotonic() - started < 5
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed


def _alive(pid: int) -> bool:
    if os.name == "nt":
        native: Any = ctypes
        api: Any = native.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        api.OpenProcess.restype = ctypes.c_void_p
        api.GetExitCodeProcess.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ulong),
        ]
        api.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = api.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(
                api.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259
            )
        finally:
            api.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        status = Path(f"/proc/{pid}/stat")
        return not (status.exists() and status.read_text().split()[2] == "Z")
    except (ProcessLookupError, FileNotFoundError):
        return False


@pytest.mark.parametrize("kind", ["cli", "ui", "listing"])
def test_tool_check_timeout_stops_descendants_after_launcher_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    pidfile = tmp_path / "tool-child.pid"
    descendant = f"import pathlib,os,time; pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); print('ready',flush=True); time.sleep(10)"
    launcher = f"import subprocess,sys; subprocess.Popen([sys.executable,'-u','-c',{descendant!r}])"
    children = _replace_tool(monkeypatch, launcher)
    started = time.monotonic()
    try:
        okay, reason = _check(kind, 1)

        assert not okay
        if kind != "listing":
            assert "second" in reason
        assert time.monotonic() - started < 5
        assert children[0].poll() == 0
        assert pidfile.exists()
        deadline = time.monotonic() + 2
        while _alive(int(pidfile.read_text())) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not _alive(int(pidfile.read_text()))
        assert children[0].stdout is not None and children[0].stdout.closed
        assert children[0].stderr is not None and children[0].stderr.closed
    finally:
        if pidfile.exists() and _alive(pid := int(pidfile.read_text())):
            if os.name == "nt":
                subprocess.run(
                    ("taskkill", "/PID", str(pid), "/T", "/F"),
                    capture_output=True,
                    timeout=3,
                )
            else:
                native_signal: Any = signal
                os.kill(pid, native_signal.SIGKILL)


@pytest.mark.parametrize("name", ["ffmpeg", "ffprobe"])
@pytest.mark.parametrize("version", ["", "ffplay version 8.0\n"])
def test_ui_readiness_requires_the_requested_tool_identity(
    monkeypatch: pytest.MonkeyPatch, name: str, version: str
) -> None:
    monkeypatch.setattr(shutil, "which", lambda value: value)
    monkeypatch.setattr(
        readiness,
        "capture_text",
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, version, ""),
    )

    report = readiness.check_tool(name)

    assert report.state is readiness.ToolState.UNUSABLE
    assert report.reason == f"Expected {name} version output"


@pytest.mark.parametrize("name", ["ffmpeg", "ffprobe"])
def test_ui_readiness_accepts_a_wrapper_version_on_stderr(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(shutil, "which", lambda value: value)
    monkeypatch.setattr(
        readiness,
        "capture_text",
        lambda argv, **kwargs: subprocess.CompletedProcess(
            argv, 0, "", f"{name} version 8.0\nconfiguration\n"
        ),
    )

    report = readiness.check_tool(name)

    assert report.state is readiness.ToolState.READY
    assert report.version == f"{name} version 8.0"
