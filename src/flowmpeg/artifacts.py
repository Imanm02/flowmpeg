"""Owned multi-file streaming and image workflows."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import stat
import uuid
import warnings
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, cast

from flowmpeg.compression import (
    _check_cancelled,
    _deadline,
    _probe_limit,
    _progress_duration,
    _remaining,
)
from flowmpeg.errors import GraphError, OutputExistsError, ProbeError
from flowmpeg.model import expr
from flowmpeg.pathing import local_path, same_destination
from flowmpeg.plan import Plan, output
from flowmpeg.probe import probe
from flowmpeg.progress import Progress
from flowmpeg.recipes.video import scale
from flowmpeg.runner import RunResult
from flowmpeg.streams import Stream, input

ArtifactKind = Literal["hls", "dash", "frames"]
ImageFormat = Literal["jpg", "png"]
_MARKER_NAME = ".flowmpeg-artifacts.json"
_BITRATE = re.compile(r"(\d+(?:\.\d+)?)[kKmMgG]?")


@dataclass(frozen=True, slots=True)
class ArtifactSet:
    """Completed manifest and media files owned by one workflow."""

    kind: ArtifactKind
    root: str
    manifest: str
    files: tuple[str, ...]
    encoding: RunResult


@dataclass(frozen=True, slots=True)
class FrameSet:
    """Completed numbered images owned by one frame workflow."""

    root: str
    pattern: str
    files: tuple[str, ...]
    encoding: RunResult


@dataclass(frozen=True, slots=True)
class VideoRendition:
    """One named video representation with size caps and a target bitrate."""

    name: str
    width: int
    height: int
    bitrate_kbps: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.name, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,32}", self.name) is None
        ):
            raise GraphError(
                "Rendition names need 1 to 32 letters, digits, underscores, or hyphens"
            )
        for name, value in (("width", self.width), ("height", self.height)):
            if type(value) is not int or not 2 <= value <= 8192 or value % 2:
                raise GraphError(
                    f"Rendition {name} must be an even integer from 2 to 8192"
                )
        if (
            type(self.bitrate_kbps) is not int
            or not 1 <= self.bitrate_kbps <= 1_000_000
        ):
            raise GraphError(
                "Rendition bitrate must be an integer from 1 to 1000000 kbps"
            )


@dataclass(frozen=True, slots=True)
class SegmentWorkflow:
    """One staged HLS or DASH package with explicit directory ownership."""

    kind: ArtifactKind
    source: str
    destination: str
    segment_duration: float
    crf: int = 23
    audio_bitrate: str = "128k"
    include_audio: bool = True
    overwrite: bool = False
    renditions: tuple[VideoRendition, ...] = ()

    def __post_init__(self) -> None:
        _validate_workflow(self)

    @property
    def manifest_name(self) -> str:
        """Return the fixed manifest name for this package kind."""

        return "index.m3u8" if self.kind == "hls" else "manifest.mpd"

    def plan(self, destination: str | os.PathLike[str] | None = None) -> Plan:
        """Build the encoding plan without creating the artifact directory."""

        root = Path(self.destination if destination is None else destination).resolve()
        if self.renditions:
            return self._ladder_plan(root)
        manifest = root / self.manifest_name
        media = input(_plan_source(self.source))
        video = media.video().filter(
            "scale",
            w=expr("if(lt(iw,2)+lt(ih,2),iw*2,trunc(iw/2)*2)"),
            h=expr("if(lt(iw,2)+lt(ih,2),ih*2,trunc(ih/2)*2)"),
        )
        streams: list[Stream] = [video]
        if self.include_audio:
            streams.append(media.audio(optional=True))
        args = self._output_args()
        return output(*streams, to=manifest, args=args).overwrite(False)

    def _ladder_plan(self, root: Path) -> Plan:
        media = input(_plan_source(self.source))
        video = media.video()
        videos = (
            video.split(len(self.renditions)) if len(self.renditions) > 1 else (video,)
        )
        streams: list[Stream] = []
        args = self._output_args()
        variants: list[str] = []
        for index, (branch, rendition) in enumerate(
            zip(videos, self.renditions, strict=True)
        ):
            streams.append(
                branch.filter(
                    "scale",
                    w=expr(f"trunc(min(iw,{rendition.width})/2)*2"),
                    h=expr(f"trunc(min(ih,{rendition.height})/2)*2"),
                    force_original_aspect_ratio="decrease",
                    force_divisible_by=2,
                )
            )
            rate = rendition.bitrate_kbps
            args += (
                f"-b:v:{index}",
                f"{rate}k",
                f"-maxrate:v:{index}",
                f"{rate}k",
                f"-bufsize:v:{index}",
                f"{rate * 2}k",
            )
            variant = f"v:{index}"
            if self.kind == "hls" and self.include_audio:
                streams.append(media.audio())
                variant += f",a:{index}"
            variants.append(f"{variant},name:{rendition.name}")
        if self.kind == "hls":
            args += (
                "-var_stream_map",
                " ".join(variants),
                "-master_pl_name",
                self.manifest_name,
                "-hls_flags",
                "independent_segments",
            )
            manifest = root / "variant-%v.m3u8"
        else:
            if self.include_audio:
                streams.append(media.audio())
            sets = "id=0,streams=v" + (" id=1,streams=a" if self.include_audio else "")
            args += ("-adaptation_sets", sets)
            manifest = root / self.manifest_name
        return output(*streams, to=manifest, args=args)

    def explain(self, ffmpeg: str = "ffmpeg") -> str:
        """Describe ownership and the encoding plan without creating files."""

        return "\n".join(
            (
                f"Artifact kind: {self.kind}",
                f"Owned directory: {self.destination}",
                f"Manifest: {self.manifest_name}",
                f"Segment duration: {self.segment_duration:g}s",
                f"Video renditions: {len(self.renditions) or 1}",
                f"Overwrite owned set: {'yes' if self.overwrite else 'no'}",
                f"Command: {self.plan().command(ffmpeg)}",
            )
        )

    def run(
        self,
        *,
        ffmpeg: str = "ffmpeg",
        ffprobe: str = "ffprobe",
        probe_timeout: float | None = 10.0,
        cancelled: Callable[[], bool] | None = None,
        on_progress: Callable[[Progress], None] | None = None,
        expected_duration: float | None = None,
        timeout: float | None = None,
    ) -> ArtifactSet:
        """Encode into a staged owned directory and publish it on success."""

        deadline = _deadline(timeout)
        expected_duration = _progress_duration(expected_duration)
        _check_cancelled(cancelled)
        target = _artifact_target(self.destination)
        _check_input_directory(self.source, str(target))
        workflow = self
        if self.renditions and self.include_audio:
            try:
                info = probe(
                    _plan_source(self.source),
                    ffprobe=ffprobe,
                    timeout=_probe_limit(deadline, probe_timeout),
                    cancelled=cancelled,
                )
            except ProbeError:
                _check_cancelled(cancelled)
                _remaining(deadline)
                raise
            _check_cancelled(cancelled)
            _remaining(deadline)
            if not info.audio_streams:
                workflow = replace(self, include_audio=False)
        _check_cancelled(cancelled)
        _remaining(deadline)
        _check_target_path(self.destination, target)
        _check_input_directory(self.source, str(target))
        target.parent.mkdir(parents=True, exist_ok=True)
        existing_owned = _existing_owned_kind(target)
        if existing_owned is not None:
            if existing_owned != self.kind:
                raise OutputExistsError(
                    f"Artifact directory belongs to {existing_owned}: {target}"
                )
            if not self.overwrite:
                raise OutputExistsError(f"Artifact directory already exists: {target}")
            work_root = _sibling(target, "stage")
        elif os.path.lexists(target):
            raise OutputExistsError(
                f"Artifact directory is not Flowmpeg-owned: {target}"
            )
        else:
            work_root = target

        work_root.mkdir()
        try:
            _check_cancelled(cancelled)
            encoding = workflow.plan(work_root).run(
                ffmpeg=ffmpeg,
                cwd=work_root,
                cancelled=cancelled,
                on_progress=on_progress,
                expected_duration=expected_duration,
                timeout=_remaining(deadline),
            )
            _check_cancelled(cancelled)
            _remaining(deadline)
            files = _artifact_files(work_root)
            manifest = work_root / self.manifest_name
            if not manifest.is_file():
                raise GraphError(f"FFmpeg did not create {self.manifest_name}")
            if self.kind == "hls" and self.renditions:
                master = manifest.read_text(encoding="utf-8")
                if master.count("#EXT-X-STREAM-INF:") != len(self.renditions):
                    raise GraphError(
                        "HLS master did not list every rendition; use a longer clip or segment duration"
                    )
                for rendition in self.renditions:
                    if not (work_root / f"variant-{rendition.name}.m3u8").is_file():
                        raise GraphError("FFmpeg did not create every HLS variant")
            _write_marker(
                work_root,
                self.kind,
                files,
                manifest=self.manifest_name,
            )
            _check_cancelled(cancelled)
            _remaining(deadline)
            _check_target_path(self.destination, target)
            if work_root != target:
                _publish_replacement(work_root, target)
        except BaseException:
            _cleanup_failed_tree(work_root)
            raise

        final_files = tuple(
            str(target / relative) for relative in _artifact_files(target)
        )
        final_manifest = str(target / self.manifest_name)
        final_encoding = replace(encoding, outputs=(final_manifest,))
        return ArtifactSet(
            self.kind,
            str(target),
            final_manifest,
            final_files,
            final_encoding,
        )

    def _output_args(self) -> tuple[str, ...]:
        base: tuple[str, ...] = (
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-pix_fmt",
            "yuv420p",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{self.segment_duration:g})",
            "-sc_threshold",
            "0",
        )
        if not self.renditions:
            base += ("-crf", str(self.crf))
        if self.include_audio:
            base += ("-c:a", "aac", "-b:a", self.audio_bitrate)
        if self.kind == "hls":
            return (
                *base,
                "-f",
                "hls",
                "-hls_time",
                f"{self.segment_duration:g}",
                "-hls_playlist_type",
                "vod",
                "-hls_segment_filename",
                "segment-%v-%05d.ts" if self.renditions else "segment-%05d.ts",
            )
        return (
            *base,
            "-f",
            "dash",
            "-seg_duration",
            f"{self.segment_duration:g}",
            "-use_template",
            "1",
            "-use_timeline",
            "1",
            "-init_seg_name",
            "init-$RepresentationID$.m4s",
            "-media_seg_name",
            "chunk-$RepresentationID$-$Number%05d$.m4s",
        )


@dataclass(frozen=True, slots=True)
class FrameWorkflow:
    """A staged numbered-image extraction with directory ownership."""

    source: str
    destination: str
    interval: float | None = None
    fps: float | None = None
    start: float | None = None
    duration: float | None = None
    width: int | None = None
    image_format: ImageFormat = "jpg"
    quality: int = 2
    max_frames: int | None = None
    overwrite: bool = False

    def __post_init__(self) -> None:
        if self.interval is None and self.fps is None:
            object.__setattr__(self, "interval", 1.0)
        _validate_frame_workflow(self)

    @property
    def pattern_name(self) -> str:
        """Return the numbered filename pattern."""

        return f"frame-%06d.{self.image_format}"

    def plan(self, destination: str | os.PathLike[str] | None = None) -> Plan:
        """Build the frame plan without creating the artifact directory."""

        root = Path(self.destination if destination is None else destination).resolve()
        source_args: list[str] = []
        if self.start is not None:
            source_args.extend(("-ss", f"{self.start:g}"))
        if self.duration is not None:
            source_args.extend(("-t", f"{self.duration:g}"))
        video = input(_plan_source(self.source), *source_args).video()
        output_fps = (
            self.fps if self.fps is not None else 1 / cast(float, self.interval)
        )
        video = video.filter("fps", fps=output_fps, round="up", start_time=0)
        if self.width is not None:
            video = scale(video, width=self.width)
        args: tuple[str, ...] = ("-start_number", "1", "-f", "image2")
        if self.max_frames is not None:
            args += ("-frames:v", str(self.max_frames))
        if self.image_format == "jpg":
            args += ("-q:v", str(self.quality))
        return output(video, to=root / self.pattern_name, args=args).overwrite(False)

    def explain(self, ffmpeg: str = "ffmpeg") -> str:
        """Describe frame sampling and ownership without creating files."""

        sampling = (
            f"{self.fps:g} frame(s) per second"
            if self.fps is not None
            else f"one frame every {cast(float, self.interval):g}s"
        )
        return "\n".join(
            (
                "Artifact kind: frames",
                f"Owned directory: {self.destination}",
                f"Pattern: {self.pattern_name}",
                f"Sampling: {sampling}",
                f"Overwrite owned set: {'yes' if self.overwrite else 'no'}",
                f"Command: {self.plan().command(ffmpeg)}",
            )
        )

    def run(
        self,
        *,
        ffmpeg: str = "ffmpeg",
        cancelled: Callable[[], bool] | None = None,
        on_progress: Callable[[Progress], None] | None = None,
        expected_duration: float | None = None,
        timeout: float | None = None,
    ) -> FrameSet:
        """Extract frames into a staged owned directory and publish them."""

        deadline = _deadline(timeout)
        expected_duration = _progress_duration(expected_duration)
        _check_cancelled(cancelled)
        target = _artifact_target(self.destination)
        _check_input_directory(self.source, str(target))
        target.parent.mkdir(parents=True, exist_ok=True)
        existing_owned = _existing_owned_kind(target)
        if existing_owned is not None:
            if existing_owned != "frames":
                raise OutputExistsError(
                    f"Artifact directory belongs to {existing_owned}: {target}"
                )
            if not self.overwrite:
                raise OutputExistsError(f"Artifact directory already exists: {target}")
            work_root = _sibling(target, "stage")
        elif os.path.lexists(target):
            raise OutputExistsError(
                f"Artifact directory is not Flowmpeg-owned: {target}"
            )
        else:
            work_root = target

        work_root.mkdir()
        try:
            _check_cancelled(cancelled)
            encoding = self.plan(work_root).run(
                ffmpeg=ffmpeg,
                cancelled=cancelled,
                on_progress=on_progress,
                expected_duration=expected_duration,
                timeout=_remaining(deadline),
            )
            _check_cancelled(cancelled)
            _remaining(deadline)
            files = _artifact_files(work_root)
            if not files:
                raise GraphError("FFmpeg did not create any frame images")
            _write_marker(
                work_root,
                "frames",
                files,
                pattern=self.pattern_name,
            )
            _check_cancelled(cancelled)
            _remaining(deadline)
            _check_target_path(self.destination, target)
            if work_root != target:
                _publish_replacement(work_root, target)
        except BaseException:
            _cleanup_failed_tree(work_root)
            raise

        final_files = tuple(
            str(target / relative) for relative in _artifact_files(target)
        )
        final_encoding = replace(encoding, outputs=final_files)
        return FrameSet(
            str(target),
            self.pattern_name,
            final_files,
            final_encoding,
        )


def hls_package(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    segment_duration: float = 6,
    crf: int = 23,
    audio_bitrate: str = "128k",
    include_audio: bool = True,
    overwrite: bool = False,
    renditions: tuple[VideoRendition, ...] = (),
) -> SegmentWorkflow:
    """Build an owned HLS video-on-demand workflow."""

    return SegmentWorkflow(
        "hls",
        os.fspath(source),
        os.fspath(destination),
        segment_duration,
        crf,
        audio_bitrate,
        include_audio,
        overwrite,
        renditions,
    )


def dash_package(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    segment_duration: float = 4,
    crf: int = 23,
    audio_bitrate: str = "128k",
    include_audio: bool = True,
    overwrite: bool = False,
    renditions: tuple[VideoRendition, ...] = (),
) -> SegmentWorkflow:
    """Build an owned MPEG-DASH workflow."""

    return SegmentWorkflow(
        "dash",
        os.fspath(source),
        os.fspath(destination),
        segment_duration,
        crf,
        audio_bitrate,
        include_audio,
        overwrite,
        renditions,
    )


def frame_sequence(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    interval: float | None = None,
    fps: float | None = None,
    start: float | None = None,
    duration: float | None = None,
    width: int | None = None,
    image_format: ImageFormat = "jpg",
    quality: int = 2,
    max_frames: int | None = None,
    overwrite: bool = False,
) -> FrameWorkflow:
    """Build an owned numbered-image extraction workflow."""

    return FrameWorkflow(
        os.fspath(source),
        os.fspath(destination),
        interval,
        fps,
        start,
        duration,
        width,
        image_format,
        quality,
        max_frames,
        overwrite,
    )


def _validate_workflow(workflow: SegmentWorkflow) -> None:
    if not isinstance(workflow.renditions, tuple) or len(workflow.renditions) > 8:
        raise GraphError(
            "Renditions must be an immutable tuple with at most eight entries"
        )
    if not all(isinstance(item, VideoRendition) for item in workflow.renditions):
        raise GraphError("Renditions require VideoRendition values")
    if len({item.name for item in workflow.renditions}) != len(workflow.renditions):
        raise GraphError("Rendition names must be unique")
    if workflow.kind not in {"hls", "dash"}:
        raise GraphError(f"Unknown artifact kind: {workflow.kind}")
    if not workflow.source or workflow.source.startswith("-"):
        raise GraphError("Artifact sources cannot be empty or start with a dash")
    if not workflow.destination or workflow.destination.startswith("-"):
        raise GraphError("Artifact directories cannot be empty or start with a dash")
    if "://" in workflow.destination or workflow.destination.startswith("file:"):
        raise GraphError("Artifact directories must use local filesystem paths")
    if same_destination(workflow.source, workflow.destination):
        raise GraphError("An artifact directory cannot replace its input")
    _check_input_directory(workflow.source, workflow.destination)
    if (
        isinstance(workflow.segment_duration, bool)
        or not isinstance(workflow.segment_duration, int | float)
        or not math.isfinite(workflow.segment_duration)
        or workflow.segment_duration <= 0
        or workflow.segment_duration > 3_600
    ):
        raise GraphError("Segment duration must be above zero and at most 3600")
    if workflow.kind == "hls" and workflow.segment_duration < 1:
        raise GraphError("HLS segment duration must be at least 1 second")
    if isinstance(workflow.crf, bool) or not isinstance(workflow.crf, int):
        raise GraphError("CRF must be an integer from 0 through 51")
    if workflow.crf < 0 or workflow.crf > 51:
        raise GraphError("CRF must be an integer from 0 through 51")
    bitrate_match = (
        _BITRATE.fullmatch(workflow.audio_bitrate)
        if isinstance(workflow.audio_bitrate, str)
        else None
    )
    if bitrate_match is None:
        raise GraphError("Audio bitrate must be a positive value such as 128k")
    if float(bitrate_match.group(1)) <= 0:
        raise GraphError("Audio bitrate must be a positive value such as 128k")
    if not isinstance(workflow.include_audio, bool):
        raise GraphError("Audio inclusion must be Boolean")
    if not isinstance(workflow.overwrite, bool):
        raise GraphError("Overwrite state must be Boolean")


def _validate_frame_workflow(workflow: FrameWorkflow) -> None:
    if not workflow.source or workflow.source.startswith("-"):
        raise GraphError("Frame sources cannot be empty or start with a dash")
    if not workflow.destination or workflow.destination.startswith("-"):
        raise GraphError("Frame directories cannot be empty or start with a dash")
    if "://" in workflow.destination or workflow.destination.startswith("file:"):
        raise GraphError("Frame directories must use local filesystem paths")
    if same_destination(workflow.source, workflow.destination):
        raise GraphError("A frame directory cannot replace its input")
    _check_input_directory(workflow.source, workflow.destination)
    if (workflow.interval is None) == (workflow.fps is None):
        raise GraphError("Choose exactly one frame interval or frame rate")
    if workflow.interval is not None:
        _positive_finite("Frame interval", workflow.interval, maximum=86_400)
    if workflow.fps is not None:
        _positive_finite("Frame rate", workflow.fps, maximum=240)
    if workflow.start is not None:
        _nonnegative_finite("Frame start", workflow.start)
    if workflow.duration is not None:
        _positive_finite("Frame duration", workflow.duration, maximum=604_800)
    if workflow.width is not None and (
        isinstance(workflow.width, bool)
        or not isinstance(workflow.width, int)
        or workflow.width <= 0
    ):
        raise GraphError("Frame width must be a positive integer")
    if workflow.image_format not in {"jpg", "png"}:
        raise GraphError("Frame format must be jpg or png")
    if (
        isinstance(workflow.quality, bool)
        or not isinstance(workflow.quality, int)
        or not 1 <= workflow.quality <= 31
    ):
        raise GraphError("JPEG quality must be an integer from 1 through 31")
    if workflow.max_frames is not None and (
        isinstance(workflow.max_frames, bool)
        or not isinstance(workflow.max_frames, int)
        or workflow.max_frames <= 0
    ):
        raise GraphError("Maximum frames must be a positive integer")
    if not isinstance(workflow.overwrite, bool):
        raise GraphError("Overwrite state must be Boolean")


def _positive_finite(name: str, value: float, *, maximum: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value <= 0
        or value > maximum
    ):
        raise GraphError(f"{name} must be above zero and at most {maximum:g}")


def _nonnegative_finite(name: str, value: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value < 0
    ):
        raise GraphError(f"{name} must be nonnegative and finite")


def _check_input_directory(source: str, destination: str) -> None:
    path = local_path(source)
    if path is not None and path.resolve().is_relative_to(Path(destination).resolve()):
        raise GraphError("An artifact directory cannot contain its input")


def _plan_source(source: str) -> str:
    if "://" in source or source.startswith("file:"):
        return source
    return str(Path(source).resolve())


def _existing_owned_kind(root: Path) -> ArtifactKind | None:
    if not os.path.lexists(root):
        return None
    if _is_directory_link(root) or not root.is_dir():
        return None
    marker = root / _MARKER_NAME
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError):
        return None
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or data["schema_version"] != 1
    ):
        return None
    kind = data.get("kind")
    if not isinstance(kind, str) or kind not in {"hls", "dash", "frames"}:
        return None
    files = data.get("files")
    if (
        not isinstance(files, list)
        or not files
        or not all(isinstance(value, str) and value for value in files)
    ):
        return None
    detail = data.get("pattern" if kind == "frames" else "manifest")
    if not isinstance(detail, str) or not detail:
        return None
    return cast(ArtifactKind, kind)


def _artifact_files(root: Path) -> tuple[str, ...]:
    return tuple(
        path.relative_to(root).as_posix()
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name != _MARKER_NAME
    )


def _write_marker(
    root: Path,
    kind: ArtifactKind,
    files: tuple[str, ...],
    *,
    manifest: str | None = None,
    pattern: str | None = None,
) -> None:
    data: dict[str, object] = {
        "schema_version": 1,
        "kind": kind,
        "files": files,
    }
    if manifest is not None:
        data["manifest"] = manifest
    if pattern is not None:
        data["pattern"] = pattern
    (root / _MARKER_NAME).write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _publish_replacement(stage: Path, target: Path) -> None:
    _check_target_path(str(target), target)
    _check_target_path(str(stage), stage)
    backup = _sibling(target, "backup")
    target.rename(backup)
    try:
        stage.rename(target)
    except BaseException:
        backup.rename(target)
        raise
    try:
        _remove_created_tree(backup)
    except OSError as error:
        warnings.warn(
            f"Could not remove replaced artifact backup: {backup}: {error}",
            RuntimeWarning,
            stacklevel=2,
        )


def _sibling(target: Path, label: str) -> Path:
    return target.with_name(f".{target.name}.flowmpeg-{label}-{uuid.uuid4().hex}")


def _remove_created_tree(root: Path) -> None:
    if _is_directory_link(root):
        raise OSError(f"Refusing to remove artifact filesystem link: {root}")
    shutil.rmtree(root)


def _cleanup_failed_tree(root: Path) -> None:
    try:
        if os.path.lexists(root):
            _remove_created_tree(root)
    except OSError:
        with suppress(Warning):
            warnings.warn(
                "Could not remove artifact workspace; the original error is preserved",
                RuntimeWarning,
                stacklevel=2,
            )


def _is_directory_link(root: Path) -> bool:
    try:
        info = root.lstat()
    except FileNotFoundError:
        return False
    # Reparse points include junctions on Python versions without Path.is_junction.
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & 0x400
    )


def _artifact_target(destination: str) -> Path:
    requested = Path(destination)
    if _is_directory_link(requested):
        raise OutputExistsError(
            f"Artifact directory cannot be a filesystem link: {requested}"
        )
    target = requested.resolve()
    if _is_directory_link(target):
        raise OutputExistsError(
            f"Artifact directory cannot be a filesystem link: {target}"
        )
    return target


def _check_target_path(destination: str, target: Path) -> None:
    if _artifact_target(destination) != target:
        raise OutputExistsError(
            f"Artifact directory changed location during encoding: {destination}"
        )


__all__ = [
    "ArtifactKind",
    "ArtifactSet",
    "FrameSet",
    "FrameWorkflow",
    "ImageFormat",
    "SegmentWorkflow",
    "VideoRendition",
    "dash_package",
    "frame_sequence",
    "hls_package",
]
