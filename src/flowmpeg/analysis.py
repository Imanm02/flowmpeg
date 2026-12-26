"""Shared process handling for FFmpeg media analysis."""

from __future__ import annotations

import subprocess
import warnings

from flowmpeg.errors import (
    BinaryNotFoundError,
    BinaryUnusableError,
    JobTimeoutError,
)
from flowmpeg.processes import popen_group_options, stop_process_tree


def run_ffmpeg_analysis(
    argv: tuple[str, ...],
    *,
    timeout: float | None,
    activity: str,
) -> tuple[str, int]:
    """Run one bounded FFmpeg analysis and collect its diagnostic output."""

    try:
        process = subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            **popen_group_options(),
        )
    except FileNotFoundError as error:
        raise BinaryNotFoundError(
            f"FFmpeg was not found: {argv[0]}",
            tool="ffmpeg",
        ) from error
    except OSError as error:
        raise BinaryUnusableError(
            f"FFmpeg could not be started: {argv[0]}",
            tool="ffmpeg",
        ) from error
    try:
        try:
            _, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise JobTimeoutError(f"FFmpeg {activity} timed out") from error
        if process.returncode is None:
            raise BinaryUnusableError(
                "FFmpeg ended without a return code",
                tool="ffmpeg",
            )
        return stderr, process.returncode
    except BaseException:
        _stop_after_failure(process)
        raise
    finally:
        _close_pipes(process)


def _stop_after_failure(process: subprocess.Popen[str]) -> None:
    try:
        stopped = stop_process_tree(process, 2.0)
    except BaseException:
        stopped = False
    if not stopped:
        try:
            warnings.warn(
                "FFmpeg analysis cleanup could not confirm process exit",
                RuntimeWarning,
                stacklevel=3,
            )
        except Warning:
            return


def _close_pipes(process: subprocess.Popen[str]) -> None:
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(process, name, None)
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except BaseException:
                continue


__all__ = ["run_ffmpeg_analysis"]
