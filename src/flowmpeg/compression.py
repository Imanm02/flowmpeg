"""Staged compression workflows with measured output contracts."""

from __future__ import annotations

import math
import os
import tempfile
import time
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from pathlib import Path

from flowmpeg.diagnostics import redact_text
from flowmpeg.errors import (
    FlowmpegError,
    GraphError,
    JobCancelledError,
    JobTimeoutError,
    OutputExistsError,
    ProbeError,
)
from flowmpeg.pathing import local_path, same_destination
from flowmpeg.plan import Plan, output
from flowmpeg.probe import MediaInfo, _positive_finite_number, probe
from flowmpeg.progress import Progress
from flowmpeg.runner import RunResult
from flowmpeg.shortcuts import _shrink_video_stream
from flowmpeg.streams import VideoStream, input


class TargetSizeError(FlowmpegError):
    """A completed candidate exceeded its requested byte limit."""

    def __init__(self, requested_bytes: int, actual_bytes: int) -> None:
        self.requested_bytes = requested_bytes
        self.actual_bytes = actual_bytes
        super().__init__(
            f"Encoded candidate is {actual_bytes} bytes, above the "
            f"{requested_bytes}-byte limit; the destination was not changed"
        )


@dataclass(frozen=True, slots=True)
class SizeBudget:
    """Bitrate allocation, with duration kept as the video timeline estimate.

    Audio duration is zero when audio is disabled. None is reserved for legacy
    manually constructed budgets that did not carry a separate audio estimate.
    """

    target_bytes: int
    duration: float
    reserve_bytes: int
    video_bitrate: int
    audio_bitrate: int
    audio_duration: float | None = None

    def __post_init__(self) -> None:
        for name, value in (
            ("Target bytes", self.target_bytes),
            ("Reserve bytes", self.reserve_bytes),
            ("Video bitrate", self.video_bitrate),
        ):
            _positive_int(name, value)
        if not _positive_finite_number(self.duration):
            raise GraphError("Budget duration must be positive and finite")
        if (
            isinstance(self.audio_bitrate, bool)
            or not isinstance(self.audio_bitrate, int)
            or self.audio_bitrate < 0
        ):
            raise GraphError("Budget audio bitrate must be a nonnegative integer")
        if self.reserve_bytes >= self.target_bytes:
            raise GraphError("Budget reserve must be less than the target")
        if self.audio_duration is not None and (
            isinstance(self.audio_duration, bool)
            or not isinstance(self.audio_duration, int | float)
            or not (
                self.audio_duration == 0 or _positive_finite_number(self.audio_duration)
            )
            or (self.audio_bitrate > 0 and self.audio_duration == 0)
            or (self.audio_bitrate == 0 and self.audio_duration != 0)
        ):
            raise GraphError("Budget audio duration must be finite and match audio")


@dataclass(frozen=True, slots=True)
class CompressionResult:
    """Measured candidate size and the published encoding result."""

    encoding: RunResult
    actual_bytes: int
    budget: SizeBudget | None = None


@dataclass(frozen=True, slots=True)
class TargetSizeWorkflow:
    """Two-pass H.264 encoding with a checked final byte limit."""

    source: str
    destination: str
    target_bytes: int
    max_height: int | None = 720
    fps: int = 30
    audio_kbps: int = 96
    include_audio: bool = True
    overwrite: bool = False

    def __post_init__(self) -> None:
        _validate_paths(self.source, self.destination, self.overwrite)
        _positive_int("Target bytes", self.target_bytes)
        if self.target_bytes > 2**63 - 1:
            raise GraphError("Target bytes must fit a signed 64-bit integer")
        _positive_int("Audio kbps", self.audio_kbps)
        if not isinstance(self.include_audio, bool):
            raise GraphError("Include audio must be Boolean")
        self._video()

    def _video(self) -> VideoStream:
        return _shrink_video_stream(
            input(_source_path(self.source)).video(),
            max_width=None,
            max_height=self.max_height,
            fps=self.fps,
        )

    def budget(self, info: MediaInfo) -> SizeBudget:
        """Allocate bitrate from selected stream durations without starting tools."""

        if not info.video_streams:
            raise GraphError("Target-size encoding requires a video stream")
        video = info.video_streams[0]
        if video.color_transfer in {"smpte2084", "arib-std-b67"}:
            raise GraphError(
                "Convert HDR to SDR explicitly before target-size encoding"
            )
        duration = video.duration if video.duration is not None else info.duration
        if duration is None or not _positive_finite_number(duration):
            raise GraphError("Target-size encoding requires a known positive duration")
        audio_bitrate = (
            self.audio_kbps * 1000 if self.include_audio and info.audio_streams else 0
        )
        audio_duration = 0.0
        if audio_bitrate:
            selected_duration = info.audio_streams[0].duration
            audio_duration = next(
                value
                for value in (selected_duration, info.duration, duration)
                if value is not None and _positive_finite_number(value)
            )
        reserve = max(65_536, (self.target_bytes + 19) // 20)
        try:
            audio_bits = audio_bitrate * audio_duration
            video_bitrate = math.floor(
                ((self.target_bytes - reserve) * 8 - audio_bits) / duration
            )
        except (OverflowError, ValueError) as error:
            raise GraphError("The bitrate budget cannot be represented") from error
        if video_bitrate < 32_000:
            raise GraphError("Target is too small for the duration and audio budget")
        return SizeBudget(
            self.target_bytes,
            duration,
            reserve,
            video_bitrate,
            audio_bitrate,
            audio_duration,
        )

    def plans(self, budget: SizeBudget) -> tuple[Plan, Plan]:
        """Build both passes for an owned workspace used as the process cwd."""

        if (
            not isinstance(budget, SizeBudget)
            or budget.target_bytes != self.target_bytes
        ):
            raise GraphError("Size budget must match the workflow target")
        _positive_int("Video bitrate", budget.video_bitrate)
        common = (
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-pix_fmt",
            "yuv420p",
            "-b:v",
            str(budget.video_bitrate),
            "-passlogfile",
            "encode-pass",
        )
        first = output(
            self._video(),
            to=os.devnull,
            args=(*common, "-pass", "1", "-an", "-f", "null"),
        ).overwrite()
        audio = (
            (input(_source_path(self.source)).audio(),) if budget.audio_bitrate else ()
        )
        second = output(
            self._video(),
            *audio,
            to="candidate.mp4",
            args=(
                *common,
                "-pass",
                "2",
                "-movflags",
                "+faststart",
                *(("-c:a", "aac", "-b:a", str(budget.audio_bitrate)) if audio else ()),
            ),
        )
        return first, second

    def explain(self, ffmpeg: str = "ffmpeg") -> str:
        """Describe the workflow without probing or writing files."""

        return (
            f"Source: {redact_text(self.source)}\n"
            f"Target: at most {self.target_bytes} bytes\n"
            f"FFmpeg: {redact_text(ffmpeg)}\n"
            "Video: first video track, H.264 (libx264), yuv420p\n"
            "Rate control: two-pass bitrate, preset medium; CRF is not used\n"
            f"{_compression_geometry(self.max_height, self.fps)}\n"
            f"Audio: {f'first audio track if present, AAC {self.audio_kbps} kbit/s' if self.include_audio else 'disabled'}\n"
            "Other tracks: subtitles, extra audio, and data are not selected\n"
            "Budget reserve: max(5% of target, 65536 bytes)\n"
            "Budget timing: allocate video and audio by their separate durations\n"
            "Time range: full media; the duration estimate does not trim streams\n"
            "Tagged PQ or HLG input requires a separate SDR conversion\n"
            "Pending probe: video duration, audio duration/presence, video bitrate, final argv\n"
            "Run two passes in an owned temporary workspace\n"
            "Container: MP4 with faststart; publish only after measuring the candidate\n"
            f"Overwrite: {'allowed after the size check' if self.overwrite else 'no'}\n"
            f"Output: {redact_text(self.destination)}"
        )

    def run(
        self,
        *,
        ffmpeg: str = "ffmpeg",
        ffprobe: str = "ffprobe",
        probe_timeout: float | None = 10.0,
        timeout: float | None = None,
        cancelled: Callable[[], bool] | None = None,
        on_progress: Callable[[Progress], None] | None = None,
        expected_duration: float | None = None,
    ) -> CompressionResult:
        """Encode both passes and leave existing destinations intact on failure."""

        deadline = _deadline(timeout)
        progress_duration = _progress_duration(expected_duration)
        _check_cancelled(cancelled)
        target = _check_target(self.source, self.destination, self.overwrite)
        probe_limit = _probe_limit(deadline, probe_timeout)
        try:
            info = probe(
                _source_path(self.source),
                ffprobe=ffprobe,
                timeout=probe_limit,
                cancelled=cancelled,
            )
        except ProbeError:
            _check_cancelled(cancelled)
            _remaining(deadline)
            raise
        budget = self.budget(info)
        with _workspace(target, ".flowmpeg-size-") as directory:
            first, second = self.plans(budget)
            for plan, pass_duration in (
                (first, budget.duration),
                (second, max(budget.duration, budget.audio_duration or 0)),
            ):
                encoding = plan.run(
                    ffmpeg=ffmpeg,
                    cwd=directory,
                    cancelled=cancelled,
                    on_progress=on_progress,
                    expected_duration=progress_duration
                    if progress_duration is not None
                    else pass_duration,
                    timeout=_remaining(deadline),
                )
            candidate = Path(directory) / "candidate.mp4"
            actual = candidate.stat().st_size
            if actual > self.target_bytes:
                raise TargetSizeError(self.target_bytes, actual)
            _check_cancelled(cancelled)
            _remaining(deadline)
            _publish(candidate, target, self.source, self.overwrite)
        return CompressionResult(
            replace(encoding, outputs=(str(target),)), actual, budget
        )


def shrink_to_size(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    target_bytes: int,
    max_height: int | None = 720,
    fps: int = 30,
    audio_kbps: int = 96,
    include_audio: bool = True,
    overwrite: bool = False,
) -> TargetSizeWorkflow:
    """Build a target-size workflow without reading media."""

    return TargetSizeWorkflow(
        os.fspath(source),
        os.fspath(destination),
        target_bytes,
        max_height,
        fps,
        audio_kbps,
        include_audio,
        overwrite,
    )


def _compression_geometry(max_height: int | None, fps: int | None) -> str:
    height = "source size" if max_height is None else f"cap height at {max_height} px"
    timing = (
        "source timing (no fps filter)" if fps is None else f"{fps} fps (fps filter)"
    )
    return f"Geometry: {height}, no upscaling, even dimensions\nFrame rate: {timing}"


def _validate_paths(source: str, destination: str, overwrite: bool) -> None:
    for value in (source, destination):
        if (
            not isinstance(value, str)
            or not value
            or value.startswith("-")
            or local_path(value) is None
        ):
            raise GraphError("Compression workflows require local file paths")
    if Path(destination).suffix.lower() != ".mp4":
        raise GraphError("Compression output must be an MP4 file")
    if same_destination(source, destination):
        raise GraphError("Compression output cannot replace its input")
    if not isinstance(overwrite, bool):
        raise GraphError("Overwrite must be Boolean")


def _source_path(source: str) -> str:
    path = local_path(source)
    if path is None:
        raise GraphError("Compression requires a local input")
    return str(path.resolve())


def _check_target(source: str, destination: str, overwrite: bool) -> Path:
    _validate_paths(source, destination, overwrite)
    path = local_path(destination)
    assert path is not None
    target = Path(os.path.abspath(path))
    if not target.parent.is_dir():
        raise GraphError("Compression output parent directory must exist")
    if os.path.lexists(target) and (not overwrite or target.is_dir()):
        raise OutputExistsError("Compression output already exists")
    return target


def _publish(candidate: Path, target: Path, source: str, overwrite: bool) -> None:
    _check_target(source, str(target), overwrite)
    try:
        if overwrite:
            os.replace(candidate, target)
        else:
            os.link(candidate, target)
    except FileExistsError as error:
        raise OutputExistsError(
            "Compression output appeared during encoding"
        ) from error
    except OSError as error:
        raise FlowmpegError("Could not publish compression output") from error


def _positive_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise GraphError(f"{name} must be a positive integer")


@contextmanager
def _workspace(target: Path, prefix: str) -> Iterator[Path]:
    try:
        temporary = tempfile.TemporaryDirectory(prefix=prefix, dir=target.parent)
        try:
            yield Path(temporary.name)
        except BaseException:
            try:
                temporary.cleanup()
            except OSError:
                with suppress(Warning):
                    warnings.warn(
                        "Could not remove media workspace; the original error is preserved",
                        RuntimeWarning,
                        stacklevel=2,
                    )
            raise
        else:
            temporary.cleanup()
    except OSError as error:
        raise FlowmpegError("A media workspace file operation failed") from error


def _deadline(timeout: float | None) -> float | None:
    if timeout is None:
        return None
    if not _positive_finite_number(timeout):
        raise GraphError("Timeout must be positive and finite")
    return time.monotonic() + timeout


def _remaining(deadline: float | None) -> float | None:
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise JobTimeoutError("Media workflow timed out")
    return remaining


def _probe_limit(deadline: float | None, timeout: float | None) -> float | None:
    remaining = _remaining(deadline)
    if timeout is None:
        return remaining
    if not _positive_finite_number(timeout):
        raise GraphError("Probe timeout must be positive and finite")
    return timeout if remaining is None else min(remaining, timeout)


def _progress_duration(
    value: float | None, fallback: float | None = None
) -> float | None:
    if value is not None:
        if not _positive_finite_number(value):
            raise GraphError("Expected duration must be positive and finite")
        return value
    return fallback if _positive_finite_number(fallback) else None


def _check_cancelled(cancelled: Callable[[], bool] | None) -> None:
    if cancelled is not None and cancelled():
        raise JobCancelledError("Media workflow was cancelled")
