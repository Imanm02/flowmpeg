from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from flowmpeg import JobCancelledError, JobTimeoutError, input, output
from flowmpeg.analysis import run_text_analysis
from flowmpeg.capture import capture_text
from flowmpeg.processes import release_process_tree, start_process, stop_process_tree


def _alive(pid: int) -> bool:
    if os.name == "nt":
        native_ctypes: Any = ctypes
        api: Any = native_ctypes.WinDLL("kernel32", use_last_error=True)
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


def test_owned_cleanup_permission_failure_is_reported_not_raised() -> None:
    class Owner:
        def stop(self, process: Any, grace: float) -> bool:
            raise PermissionError("Group termination was denied")

        def close(self) -> None:
            raise PermissionError("Group release was denied")

    process: Any = SimpleNamespace(_flowmpeg_owner=Owner())
    assert stop_process_tree(process, 0.1) is False
    with pytest.warns(RuntimeWarning, match="Could not release"):
        release_process_tree(process)
    assert not hasattr(process, "_flowmpeg_owner")


def test_exited_descendant_status_can_disappear_during_inspection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Status:
        def exists(self) -> bool:
            return True

        def read_text(self) -> str:
            raise FileNotFoundError("The descendant was reaped")

    monkeypatch.setitem(
        _alive.__globals__, "os", SimpleNamespace(name="posix", kill=lambda *a: None)
    )
    monkeypatch.setitem(_alive.__globals__, "Path", lambda path: Status())
    assert not _alive(123)


@pytest.mark.parametrize("kind", ["runner", "analysis", "capture"])
@pytest.mark.parametrize("cancel", [True, False])
def test_owned_descendant_is_stopped_after_its_launcher_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, cancel: bool
) -> None:
    pidfile = tmp_path / "descendant.pid"
    child_program = f"import os,time,pathlib; pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); print('ready',flush=True); time.sleep(10)"
    launcher = f"import subprocess,sys; subprocess.Popen([sys.executable,'-u','-c',{child_program!r}])"
    original = subprocess.Popen
    parents: list[subprocess.Popen[Any]] = []

    def start(argv: Any, **kwargs: Any) -> Any:
        if argv[0] != "test-launcher":
            return original(argv, **kwargs)
        parent = original((sys.executable, "-u", "-c", launcher), **kwargs)
        parents.append(parent)
        return parent

    monkeypatch.setattr(subprocess, "Popen", start)

    def cancelled() -> bool:
        return (
            cancel
            and bool(parents)
            and parents[0].poll() is not None
            and pidfile.exists()
        )

    started = time.monotonic()
    try:
        with pytest.raises(JobCancelledError if cancel else JobTimeoutError):
            if kind == "runner":
                plan = output(input("camera.mov").video(), to=tmp_path / "output.mp4")
                plan.run(
                    ffmpeg="test-launcher",
                    timeout=3 if cancel else 0.6,
                    cancelled=cancelled,
                    termination_grace=0.1,
                )
            elif kind == "analysis":
                run_text_analysis(
                    ("test-launcher",),
                    tool="fixture",
                    activity="launcher",
                    timeout=3 if cancel else 0.6,
                    cancelled=cancelled,
                    on_stdout=lambda line: None,
                )
            else:
                capture_text(
                    ("test-launcher",),
                    tool="fixture",
                    activity="launcher",
                    timeout=3 if cancel else 0.6,
                    cancelled=cancelled,
                )
        assert time.monotonic() - started < 3
        assert parents[0].poll() == 0
        assert pidfile.exists()
        deadline = time.monotonic() + 2
        while _alive(int(pidfile.read_text())) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not _alive(int(pidfile.read_text()))
        assert parents[0].stdout is not None and parents[0].stdout.closed
        assert parents[0].stderr is not None and parents[0].stderr.closed
    finally:
        if parents:
            stop_process_tree(parents[0], 0.1)
            release_process_tree(parents[0])
        if pidfile.exists() and _alive(pid := int(pidfile.read_text())):
            if os.name == "nt":
                subprocess.run(
                    ("taskkill", "/PID", str(pid), "/T", "/F"),
                    capture_output=True,
                    timeout=3,
                )
            else:
                posix_signal: Any = signal
                os.kill(pid, posix_signal.SIGKILL)


def test_releasing_successful_launcher_also_ends_pipe_free_descendants(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "background.pid"
    program = f"import os,time,pathlib; pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); time.sleep(10)"
    launcher = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{program!r}],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); time.sleep(0.2)"
    parent = start_process(
        (sys.executable, "-c", launcher),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        parent.wait(timeout=5)
        assert _alive(int(pidfile.read_text()))
        release_process_tree(parent)
        deadline = time.monotonic() + 2
        while _alive(int(pidfile.read_text())) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not _alive(int(pidfile.read_text()))
    finally:
        stop_process_tree(parent, 0.1)
        release_process_tree(parent)


@pytest.mark.skipif(os.name != "nt", reason="Windows suspended startup")
def test_job_assignment_failure_cannot_run_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flowmpeg.windows_job import WindowsJob

    marker = tmp_path / "must-not-run.txt"
    children: list[subprocess.Popen[Any]] = []
    original = subprocess.Popen

    def start(*args: Any, **kwargs: Any) -> Any:
        child = original(*args, **kwargs)
        children.append(child)
        return child

    failure = PermissionError("Test job assignment was denied")

    def deny(*args: Any) -> None:
        raise failure

    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(WindowsJob, "attach_and_resume", deny)
    with pytest.raises(PermissionError) as captured:
        start_process(
            (
                sys.executable,
                "-c",
                f"from pathlib import Path; Path({str(marker)!r}).write_text('started')",
            ),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    assert captured.value is failure
    assert not marker.exists()
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
