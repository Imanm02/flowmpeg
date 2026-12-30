from __future__ import annotations

import importlib
import json
import subprocess
import sys
import zlib
from types import SimpleNamespace
from typing import Any

import pytest

from flowmpeg import ProbeError, probe_raw


def _source(
    monkeypatch: pytest.MonkeyPatch, payload: bytes, pipe: int = 1, sleep: bool = False
) -> list[subprocess.Popen[bytes]]:
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []
    program = (
        f"import os, time, zlib; os.write({pipe}, zlib.decompress({zlib.compress(payload)!r})); "
        + ("time.sleep(20)" if sleep else "")
    )

    def start(argv: Any, **kwargs: Any) -> Any:
        if argv[0] != "test-ffprobe":
            return original(argv, **kwargs)
        child = original((sys.executable, "-u", "-c", program), **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    return children


@pytest.mark.parametrize("pipe", [1, 2])
def test_probe_stops_a_live_child_at_its_stream_byte_limit(
    monkeypatch: pytest.MonkeyPatch, pipe: int
) -> None:
    module = importlib.import_module("flowmpeg.probe")
    monkeypatch.setattr(module, "MAX_PROBE_BYTES", 128)
    monkeypatch.setattr(module, "MAX_PROBE_STDERR_BYTES", 128)
    children = _source(monkeypatch, b"x" * 129, pipe, sleep=True)
    with pytest.raises(ProbeError, match="128 byte limit"):
        probe_raw("camera.mov", ffprobe="test-ffprobe", timeout=5)
    assert children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed


@pytest.mark.parametrize("depth", [64, 65])
def test_probe_checks_nesting_before_json_allocation(
    monkeypatch: pytest.MonkeyPatch, depth: int
) -> None:
    payload = ('{"tag":' + "[" * (depth - 1) + "0" + "]" * (depth - 1) + "}").encode()
    _source(monkeypatch, payload)
    if depth == 65:
        module = importlib.import_module("flowmpeg.probe")
        monkeypatch.setattr(
            module,
            "json",
            SimpleNamespace(loads=lambda *a, **k: pytest.fail("No JSON allocation")),
        )
        with pytest.raises(ProbeError, match="nesting limit"):
            probe_raw("camera.mov", ffprobe="test-ffprobe", timeout=5)
    else:
        assert "tag" in probe_raw("camera.mov", ffprobe="test-ffprobe", timeout=5)


def test_large_single_line_and_escaped_brackets_are_valid_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = {"tag": '[[{\\"' * 5000, "streams": []}
    _source(monkeypatch, json.dumps(data).encode())
    assert probe_raw("camera.mov", ffprobe="test-ffprobe", timeout=5) == data


def test_probe_rejects_unbounded_integer_digits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _source(monkeypatch, b'{"value":' + b"9" * 1025 + b"}")
    with pytest.raises(ProbeError, match="digit limit"):
        probe_raw("camera.mov", ffprobe="test-ffprobe", timeout=5)
