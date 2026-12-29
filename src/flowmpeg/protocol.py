"""Bound text read from media-process protocol and diagnostic pipes."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TextIO

from flowmpeg.errors import ProtocolLimitError

MAX_PROTOCOL_LINE = 16_384
MAX_PROGRESS_FIELDS = 256
MAX_PROGRESS_RECORD = 65_536


def bounded_lines(stream: TextIO) -> Iterator[str]:
    """Read at most one bounded line plus its optional CRLF terminator."""

    while line := stream.readline(MAX_PROTOCOL_LINE + 2):
        check_line(line)
        yield line


def check_line(line: str) -> None:
    content = line.removesuffix("\n").removesuffix("\r")
    if len(content) > MAX_PROTOCOL_LINE:
        raise ProtocolLimitError(
            f"FFmpeg protocol line exceeds {MAX_PROTOCOL_LINE} characters"
        )
