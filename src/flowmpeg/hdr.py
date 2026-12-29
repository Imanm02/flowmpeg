"""Explicit static HDR compression and HDR-to-SDR conversion."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from typing import Literal, cast

from flowmpeg.compression import (
    _check_cancelled,
    _check_target,
    _compression_geometry,
    _deadline,
    _probe_limit,
    _progress_duration,
    _publish,
    _remaining,
    _source_path,
    _validate_paths,
    _workspace,
)
from flowmpeg.diagnostics import redact_text
from flowmpeg.errors import (
    BinaryNotFoundError,
    BinaryUnusableError,
    GraphError,
    JobTimeoutError,
    ProbeError,
)
from flowmpeg.hdr_scan import scan_hdr_metadata
from flowmpeg.plan import Plan, output
from flowmpeg.probe import MediaInfo, probe, probe_raw
from flowmpeg.progress import Progress
from flowmpeg.runner import RunResult
from flowmpeg.shortcuts import EncoderPreset, _shrink_video_stream, shrink_video
from flowmpeg.streams import input

HdrPolicy = Literal["preserve", "sdr"]


@dataclass(frozen=True, slots=True)
class HdrResult:
    """Published file size and the chosen HDR policy."""

    encoding: RunResult
    actual_bytes: int
    policy: HdrPolicy
    source_transfer: str
    static_metadata: tuple[str, ...]
    metadata_scan: str = "sample"
    scanned_frames: int | None = None


@dataclass(frozen=True, slots=True)
class HdrWorkflow:
    """Shrink known BT.2020 PQ or HLG with an explicit colour policy."""

    source: str
    destination: str
    policy: HdrPolicy
    max_height: int | None = 720
    fps: int | None = None
    crf: int = 28
    preset: EncoderPreset = "medium"
    include_audio: bool = True
    overwrite: bool = False
    full_scan: bool = False

    def __post_init__(self) -> None:
        _validate_paths(self.source, self.destination, self.overwrite)
        if self.policy not in {"preserve", "sdr"}:
            raise GraphError(
                "HDR policy must be preserve or sdr; dynamic HDR retention is not supported"
            )
        shrink_video(
            self.source,
            self.destination,
            codec="hevc" if self.policy == "preserve" else "h264",
            max_height=self.max_height,
            fps=self.fps,
            crf=self.crf,
            encoder_preset=self.preset,
        )
        if not isinstance(self.include_audio, bool):
            raise GraphError("Include audio must be Boolean")
        if not isinstance(self.full_scan, bool):
            raise GraphError("Full scan must be Boolean")

    def plan(self, info: MediaInfo, sample: Mapping[str, object]) -> Plan:
        """Build a plan from explicit source tags and sampled frame metadata."""

        return self._plan(info, _static_parameters(sample))

    def _plan(self, info: MediaInfo, metadata: tuple[str, ...]) -> Plan:
        if not info.video_streams:
            raise GraphError("HDR compression requires a video stream")
        source_video = info.video_streams[0]
        transfer = source_video.color_transfer
        if (
            transfer not in {"smpte2084", "arib-std-b67"}
            or source_video.color_primaries != "bt2020"
            or source_video.color_space != "bt2020nc"
            or source_video.color_range not in {"tv", "pc"}
        ):
            raise GraphError(
                "HDR input requires known BT.2020 primaries, PQ or HLG transfer, BT.2020 nonconstant matrix, and range"
            )
        clip = input(_source_path(self.source))
        video = clip.video()
        if self.policy == "sdr":
            video = (
                video.filter(
                    "zscale",
                    transferin=transfer,
                    primariesin="bt2020",
                    matrixin="bt2020nc",
                    rangein="limited" if source_video.color_range == "tv" else "full",
                    transfer="linear",
                    npl=100,
                )
                .filter("format", "gbrpf32le")
                .filter("tonemap", tonemap="hable", desat=2)
                .filter(
                    "zscale",
                    primaries="bt709",
                    transfer="bt709",
                    matrix="bt709",
                    range="limited",
                    dither="error_diffusion",
                )
                .filter("format", "yuv420p")
                .filter("sidedata", mode="delete")
            )
        else:
            video = video.filter("format", "yuv420p10le")
        video = _shrink_video_stream(
            video, max_width=None, max_height=self.max_height, fps=self.fps
        )
        preserve = self.policy == "preserve"
        args = (
            "-c:v",
            "libx265" if preserve else "libx264",
            "-crf",
            str(self.crf),
            "-preset",
            self.preset,
            "-pix_fmt",
            "yuv420p10le" if preserve else "yuv420p",
            "-color_primaries",
            "bt2020" if preserve else "bt709",
            "-color_trc",
            transfer if preserve else "bt709",
            "-colorspace",
            "bt2020nc" if preserve else "bt709",
            "-color_range",
            source_video.color_range if preserve else "tv",
            "-movflags",
            "+faststart",
            "-map_metadata",
            "-1",
            *(("-fps_mode", "passthrough") if self.fps is None else ()),
            *(
                (
                    "-tag:v",
                    "hvc1",
                    "-x265-params",
                    ":".join(metadata) or "log-level=error",
                )
                if preserve
                else ()
            ),
        )
        audio = (clip.audio(),) if self.include_audio and info.audio_streams else ()
        return output(
            video,
            *audio,
            to="candidate.mp4",
            args=(*args, *(("-c:a", "aac", "-b:a", "96k") if audio else ())),
        )

    def explain(self, ffmpeg: str = "ffmpeg") -> str:
        """Describe preflight and publication without inspecting media."""

        preserve = self.policy == "preserve"
        video = (
            "HEVC (libx265), yuv420p10le, hvc1 tag"
            if preserve
            else "H.264 (libx264), yuv420p"
        )
        colour = (
            "BT.2020, source PQ or HLG transfer and range"
            if preserve
            else "BT.709, limited range; Hable tone mapping (desat=2, npl=100)"
        )
        scan_description = (
            "Scan every decoded frame for metadata; reject detected dynamic HDR"
            if self.full_scan
            else "Sample up to 64 packets for static metadata; reject detected dynamic HDR"
        )
        return (
            f"Source: {redact_text(self.source)}\nPolicy: {self.policy}\n"
            f"FFmpeg: {redact_text(ffmpeg)}\n"
            f"Video: first video track, {video}\n"
            f"Rate control: CRF {self.crf}, preset {self.preset}\n"
            f"{_compression_geometry(self.max_height, self.fps)}\n"
            f"Colour: {colour}\n"
            f"Audio: {'first audio track if present, AAC 96 kbit/s' if self.include_audio else 'disabled'}\n"
            "Other tracks: subtitles, extra audio, and data are not selected\n"
            "Container: MP4 with faststart; general metadata is not copied\n"
            "Time range: full media\n"
            "Require explicit BT.2020 PQ or HLG input tags\n"
            f"{scan_description}\n"
            f"Static HDR metadata: {'pass sampled values to x265' if preserve else 'remove after conversion'}\n"
            "Pending probe: source tags, audio presence, metadata, final argv\n"
            "Required capabilities are checked for the selected policy\n"
            "Stage the candidate and publish only on success\n"
            f"Overwrite: {'allowed after a successful encode' if self.overwrite else 'no'}\n"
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
    ) -> HdrResult:
        """Inspect, check capabilities, and encode a staged HDR or SDR candidate."""

        deadline = _deadline(timeout)
        progress_duration = _progress_duration(expected_duration)
        _check_cancelled(cancelled)
        target = _check_target(self.source, self.destination, self.overwrite)
        source = _source_path(self.source)
        try:
            info = probe(
                source,
                ffprobe=ffprobe,
                timeout=_probe_limit(deadline, probe_timeout),
                cancelled=cancelled,
            )
        except ProbeError:
            _check_cancelled(cancelled)
            _remaining(deadline)
            raise
        _check_cancelled(cancelled)
        scanned_frames = None
        if self.full_scan:
            report = scan_hdr_metadata(
                source,
                ffprobe=ffprobe,
                timeout=_remaining(deadline),
                cancelled=cancelled,
            )
            report.require_static()
            metadata = report.static_parameters
            scanned_frames = report.frames_scanned
        else:
            try:
                sample = probe_raw(
                    source,
                    ffprobe=ffprobe,
                    timeout=_probe_limit(deadline, probe_timeout),
                    video_packets=64,
                    cancelled=cancelled,
                )
            except ProbeError:
                _check_cancelled(cancelled)
                _remaining(deadline)
                raise
            metadata = _static_parameters(sample)
        plan = self._plan(info, metadata)
        filters = {"format", "scale"}
        if self.fps is not None:
            filters.add("fps")
        if self.policy == "sdr":
            filters.update({"zscale", "tonemap", "sidedata"})
        encoders = {"libx265" if self.policy == "preserve" else "libx264"}
        if self.include_audio and info.audio_streams:
            encoders.add("aac")
        _require_capabilities(
            ffmpeg,
            filters,
            encoders,
            probe_timeout,
            deadline=deadline,
            cancelled=cancelled,
        )
        _check_cancelled(cancelled)
        with _workspace(target, ".flowmpeg-hdr-") as directory:
            encoding = plan.run(
                ffmpeg=ffmpeg,
                cwd=directory,
                cancelled=cancelled,
                on_progress=on_progress,
                expected_duration=_progress_duration(progress_duration, info.duration),
                timeout=_remaining(deadline),
            )
            candidate = Path(directory) / "candidate.mp4"
            actual = candidate.stat().st_size
            _check_cancelled(cancelled)
            _remaining(deadline)
            _publish(candidate, target, self.source, self.overwrite)
        fields = (
            tuple(part.split("=", 1)[0] for part in metadata)
            if self.policy == "preserve"
            else ()
        )
        return HdrResult(
            replace(encoding, outputs=(str(target),)),
            actual,
            self.policy,
            cast(str, info.video_streams[0].color_transfer),
            fields,
            "full" if self.full_scan else "sample",
            scanned_frames,
        )


def shrink_hdr(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    policy: HdrPolicy,
    max_height: int | None = 720,
    fps: int | None = None,
    crf: int = 28,
    preset: EncoderPreset = "medium",
    include_audio: bool = True,
    overwrite: bool = False,
    full_scan: bool = False,
) -> HdrWorkflow:
    """Build an explicit HDR workflow without reading input files."""

    return HdrWorkflow(
        os.fspath(source),
        os.fspath(destination),
        policy,
        max_height,
        fps,
        crf,
        preset,
        include_audio,
        overwrite,
        full_scan,
    )


def _static_parameters(sample: Mapping[str, object]) -> tuple[str, ...]:
    entries: list[Mapping[str, object]] = []
    for group in (sample.get("streams"), sample.get("frames")):
        if isinstance(group, list):
            for item in group:
                if isinstance(item, dict) and isinstance(
                    item.get("side_data_list"), list
                ):
                    entries.extend(
                        side
                        for side in item["side_data_list"]
                        if isinstance(side, dict)
                    )
    values: dict[str, str] = {}
    for item in entries:
        kind = str(item.get("side_data_type", ""))
        if any(term in kind.lower() for term in ("dovi", "dolby", "dynamic", "hdr10+")):
            raise GraphError(
                "Detected dynamic HDR metadata is not supported; no output was written"
            )
        parameter: str | None = None
        if kind == "Mastering display metadata":

            def xy(color: str, data: Mapping[str, object] = item) -> str:
                return ",".join(
                    str(_scaled(data, f"{color}_{axis}", 50_000, 65_535))
                    for axis in ("x", "y")
                )

            parameter = f"master-display=G({xy('green')})B({xy('blue')})R({xy('red')})WP({xy('white_point')})L({_scaled(item, 'max_luminance', 10_000, 2**32 - 1)},{_scaled(item, 'min_luminance', 10_000, 2**32 - 1)})"
        elif kind == "Content light level metadata":
            parameter = f"max-cll={_scaled(item, 'max_content', 1, 65_535)},{_scaled(item, 'max_average', 1, 65_535)}"
        if parameter is not None:
            key = parameter.split("=", 1)[0]
            if key in values and values[key] != parameter:
                raise GraphError("Changing static HDR metadata is not supported")
            values[key] = parameter
    return tuple(values.values())


def _scaled(item: Mapping[str, object], key: str, scale: int, upper: int) -> int:
    try:
        value = Fraction(str(item[key])) * scale
    except (KeyError, ValueError, ZeroDivisionError) as error:
        raise GraphError(
            "Static HDR metadata contains an invalid rational value"
        ) from error
    if value.denominator != 1 or not 0 <= value <= upper:
        raise GraphError("Static HDR metadata cannot be represented by the encoder")
    return value.numerator


def _require_capabilities(
    ffmpeg: str,
    filters: set[str],
    encoders: set[str],
    timeout: float | None,
    *,
    deadline: float | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> None:
    for kind, required in (("filters", filters), ("encoders", encoders)):
        _check_cancelled(cancelled)
        try:
            result = subprocess.run(
                (ffmpeg, "-hide_banner", f"-{kind}"),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_probe_limit(deadline, timeout),
                check=False,
            )
        except FileNotFoundError as error:
            raise BinaryNotFoundError("FFmpeg was not found", tool="ffmpeg") from error
        except OSError as error:
            raise BinaryUnusableError(
                "FFmpeg could not be started", tool="ffmpeg"
            ) from error
        except subprocess.TimeoutExpired as error:
            raise JobTimeoutError("HDR capability check timed out") from error
        available = {
            parts[1]
            for line in result.stdout.splitlines()
            if len(parts := line.split()) >= 2
        }
        missing = required - available
        if result.returncode != 0 or missing:
            raise GraphError(
                f"Missing FFmpeg {kind}: {', '.join(sorted(missing or required))}"
            )
