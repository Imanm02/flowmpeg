"""Full-file HDR side-data inspection without retaining decoded frame lists."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass

from flowmpeg.analysis import run_text_analysis
from flowmpeg.compression import _source_path
from flowmpeg.diagnostics import display_argv
from flowmpeg.errors import AnalysisLimitError, GraphError, ProbeError

_SIDE_FIELDS = (
    "side_data_type,red_x,red_y,green_x,green_y,blue_x,blue_y,"
    "white_point_x,white_point_y,max_luminance,min_luminance,max_content,max_average"
)


@dataclass(frozen=True, slots=True)
class HdrMetadataReport:
    """Observed metadata from every decoded frame and the selected stream."""

    source: str
    track: int
    frames_scanned: int
    metadata_types: tuple[str, ...]
    static_parameters: tuple[str, ...]
    dynamic_metadata: tuple[str, ...]
    changing_static_metadata: bool

    def require_static(self) -> None:
        """Reject metadata the static HDR encoder policy cannot retain."""

        if self.dynamic_metadata:
            raise GraphError(
                "Detected dynamic HDR metadata is not supported; no output was written"
            )
        if self.changing_static_metadata:
            raise GraphError("Changing static HDR metadata is not supported")


class _HdrParser:
    def __init__(self) -> None:
        self.parser: ET.XMLPullParser[ET.Element[str]] = ET.XMLPullParser(
            ("start", "end")
        )
        self.stack: list[ET.Element] = []
        self.frames = 0
        self.types: set[str] = set()
        self.dynamic: set[str] = set()
        self.parameters: dict[str, str] = {}
        self.changing = False
        self.side: dict[str, str] | None = None

    def feed(self, line: str) -> None:
        if "<!" in line:
            raise GraphError("HDR probe declarations are not supported")
        try:
            self.parser.feed(line + "\n")
            for item in self.parser.read_events():
                if len(item) != 2 or not isinstance(item[1], ET.Element):
                    raise GraphError("FFprobe returned an unexpected XML event")
                event, element = item
                if event == "start":
                    self.stack.append(element)
                    if len(self.stack) > 16:
                        raise AnalysisLimitError(
                            "HDR metadata nesting exceeds its limit"
                        )
                    if element.tag == "frame":
                        self.frames += 1
                    if element.tag == "side_data":
                        if self.side is not None:
                            raise GraphError("Nested HDR side data is not supported")
                        self.side = dict(element.attrib)
                        if "type" in self.side:
                            self.side.setdefault("side_data_type", self.side["type"])
                    elif element.tag == "side_datum" and self.side is not None:
                        key = element.get("key", "")
                        if key in _SIDE_FIELDS.split(","):
                            self.side[key] = element.get("value", "")
                else:
                    if element.tag == "side_data" and self.side is not None:
                        self._side_data(self.side)
                        self.side = None
                    self.stack.pop()
                    if self.stack:
                        self.stack[-1].remove(element)
                    element.clear()
        except ET.ParseError as error:
            raise GraphError("FFprobe returned invalid HDR metadata XML") from error

    def _side_data(self, data: dict[str, str]) -> None:
        from flowmpeg.hdr import _static_parameters

        kind = data.get("side_data_type", "")
        if not kind:
            return
        self.types.add(kind)
        if len(self.types) > 64:
            raise AnalysisLimitError("HDR metadata types exceed their limit")
        if any(term in kind.lower() for term in ("dovi", "dolby", "dynamic", "hdr10+")):
            self.dynamic.add(kind)
            return
        for parameter in _static_parameters({"frames": [{"side_data_list": [data]}]}):
            name = parameter.split("=", 1)[0]
            previous = self.parameters.setdefault(name, parameter)
            self.changing |= previous != parameter

    def finish(self) -> None:
        try:
            self.parser.close()
        except ET.ParseError as error:
            raise GraphError("FFprobe returned incomplete HDR metadata XML") from error


def scan_hdr_metadata(
    source: str | os.PathLike[str],
    *,
    track: int = 0,
    ffprobe: str = "ffprobe",
    timeout: float | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> HdrMetadataReport:
    """Scan the entire selected video, retaining only counts and metadata values."""

    if type(track) is not int or track < 0:
        raise GraphError("HDR scan track must be a nonnegative integer")
    source_text = os.fspath(source)
    argv = (
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        f"v:{track}",
        "-show_frames",
        "-show_streams",
        "-show_entries",
        f"stream=:stream_tags=:stream_disposition=:frame=best_effort_timestamp_time:frame_side_data={_SIDE_FIELDS}:stream_side_data={_SIDE_FIELDS}",
        "-of",
        "xml",
        _source_path(source_text),
    )
    parser = _HdrParser()
    stderr, code = run_text_analysis(
        argv,
        tool="ffprobe",
        timeout=timeout,
        activity="full HDR metadata scan",
        on_stdout=parser.feed,
        cancelled=cancelled,
    )
    if code != 0:
        raise ProbeError(
            "FFprobe failed during the full HDR metadata scan",
            returncode=code,
            stderr=stderr,
            command=display_argv(argv),
        )
    parser.finish()
    if parser.frames == 0:
        raise GraphError("HDR scan requires at least one decoded video frame")
    return HdrMetadataReport(
        source_text,
        track,
        parser.frames,
        tuple(sorted(parser.types)),
        tuple(parser.parameters.values()),
        tuple(sorted(parser.dynamic)),
        parser.changing,
    )


__all__ = ["HdrMetadataReport", "scan_hdr_metadata"]
