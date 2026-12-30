"""Cross-platform process group cleanup."""

from __future__ import annotations

import os
import signal
import subprocess
import warnings
from collections.abc import Sequence
from contextlib import suppress
from typing import Any

_POPEN_TYPE = subprocess.Popen

_WINDOWS = os.name == "nt"
_WINDOWS_CREATE_NEW_PROCESS_GROUP = int(
    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
)


def start_process(argv: Sequence[str], **options: Any) -> subprocess.Popen[Any]:
    """Start an isolated media process with caller-selected pipes."""

    job: Any = None
    if _WINDOWS:
        from flowmpeg.windows_job import WindowsJob

        job = WindowsJob()
        options["creationflags"] = (
            options.get("creationflags", 0) | _WINDOWS_CREATE_NEW_PROCESS_GROUP | 4
        )
    else:
        options["start_new_session"] = True
    child = None
    try:
        child = subprocess.Popen(argv, **options)
        if not isinstance(child, _POPEN_TYPE):
            if job is not None:
                job.close()
            return child
        if job is not None:
            job.attach_and_resume(child)
        owner_slot: Any = child
        owner_slot._flowmpeg_owner = job if job is not None else _PosixOwner(child.pid)
        return child
    except BaseException:
        if job is not None:
            job.close()
        if child is not None:
            with suppress(OSError):
                child.kill()
            with suppress(OSError, subprocess.TimeoutExpired):
                child.wait(timeout=2)
            for stream in (child.stdin, child.stdout, child.stderr):
                if stream is not None:
                    with suppress(OSError):
                        stream.close()
        raise


def release_process_tree(process: subprocess.Popen[Any]) -> None:
    """Release owned kernel state after every pipe reader has finished."""
    owner = getattr(process, "_flowmpeg_owner", None)
    if owner is not None:
        try:
            owner.close()
        except OSError:
            with suppress(Warning):
                warnings.warn(
                    "Could not release the owned process tree",
                    RuntimeWarning,
                    stacklevel=2,
                )
        finally:
            delattr(process, "_flowmpeg_owner")


class _PosixOwner:
    def __init__(self, pgid: int) -> None:
        self.pgid = pgid
        self.closed = False

    def stop(self, process: Any, grace: float) -> bool:
        if self.closed:
            return process.poll() is not None
        try:
            posix_os: Any = os
            posix_signal: Any = signal
            posix_os.killpg(self.pgid, posix_signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError:
            return False
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=grace)
        self.close()
        try:
            process.wait(timeout=max(grace, 0.1))
            return True
        except (OSError, subprocess.TimeoutExpired):
            return False

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        with suppress(ProcessLookupError):
            posix_os: Any = os
            posix_signal: Any = signal
            posix_os.killpg(self.pgid, posix_signal.SIGKILL)


def popen_group_options() -> dict[str, Any]:
    """Return Popen options that isolate a new process tree."""

    if _WINDOWS:
        return {"creationflags": _WINDOWS_CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def stop_process_tree(process: subprocess.Popen[Any], grace: float) -> bool:
    """Stop a process group, then force it down after the grace period."""

    owner = getattr(process, "_flowmpeg_owner", None)
    if owner is not None:
        try:
            return bool(owner.stop(process, grace))
        except (OSError, subprocess.SubprocessError):
            return False
    try:
        stopped = process.poll() is not None
    except OSError:
        return _kill_process_tree(process, grace)
    if stopped:
        return True
    _signal_process_tree(process, force=False, grace=grace)
    try:
        process.wait(timeout=grace)
        return True
    except (AttributeError, subprocess.TimeoutExpired, OSError):
        return _kill_process_tree(process, grace)


def _kill_process_tree(process: subprocess.Popen[Any], grace: float) -> bool:
    if not _signal_process_tree(process, force=True, grace=grace):
        return False
    try:
        process.wait(timeout=grace)
        return True
    except (AttributeError, subprocess.TimeoutExpired, OSError):
        return False


def _signal_process_tree(
    process: subprocess.Popen[Any],
    *,
    force: bool,
    grace: float,
) -> bool:
    if _WINDOWS:
        return _signal_windows_process_tree(process, force=force, grace=grace)
    posix_os: Any = os
    posix_signal: Any = signal
    try:
        process_group = posix_os.getpgid(process.pid)
        signal_value = posix_signal.SIGKILL if force else signal.SIGTERM
        posix_os.killpg(process_group, signal_value)
        return True
    except (AttributeError, OSError):
        return _signal_direct_process(process, force=force)


def _signal_windows_process_tree(
    process: subprocess.Popen[Any],
    *,
    force: bool,
    grace: float,
) -> bool:
    try:
        pid = process.pid
    except AttributeError:
        return _signal_direct_process(process, force=force)
    command = ["taskkill", "/PID", str(pid), "/T"]
    if force:
        command.append("/F")
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            check=False,
            shell=False,
            timeout=max(grace, 0.1),
        )
    except (OSError, subprocess.TimeoutExpired):
        return _signal_direct_process(process, force=force)
    if completed.returncode == 0:
        return True
    return _signal_direct_process(process, force=force)


def _signal_direct_process(
    process: subprocess.Popen[Any],
    *,
    force: bool,
) -> bool:
    try:
        if force:
            process.kill()
        else:
            process.terminate()
        return True
    except (AttributeError, OSError):
        return False
