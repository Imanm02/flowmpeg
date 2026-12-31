from __future__ import annotations

import subprocess
import sys
import time
from typing import Any

import pytest

from flowmpeg import JobCancelledError, quality
from flowmpeg.probe import parse_probe_data

_VIDEO_JSON = (
    '{"streams": [{"index": 0, "codec_type": "video", "width": 64, "height": 48}]}'
)
_PSNR = "[Parsed_psnr_0] PSNR y:42 average:42 min:40 max:45\n"


def test_quality_forwards_cancellation_to_both_probes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    def inspect(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return parse_probe_data(
            {
                "streams": [
                    {"index": 0, "codec_type": "video", "width": 64, "height": 48}
                ]
            }
        )

    def token() -> bool:
        return False

    monkeypatch.setattr(quality, "probe", inspect)
    monkeypatch.setattr(quality, "run_ffmpeg_analysis", lambda *a, **k: (_PSNR, 0))
    report = quality.measure_quality(
        "master.mkv", "delivery.mp4", metric="psnr", cancelled=token
    )
    assert report.psnr is not None
    assert len(calls) == 2
    assert all(call["cancelled"] is token for call in calls)


def test_pre_cancelled_quality_does_not_start_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("No child"))
    with pytest.raises(JobCancelledError):
        quality.measure_quality("master.mkv", "delivery.mp4", cancelled=lambda: True)


@pytest.mark.parametrize("blocked_probe", [1, 2])
def test_quality_cancels_a_quiet_reference_or_candidate_probe(
    monkeypatch: pytest.MonkeyPatch, blocked_probe: int
) -> None:
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def start(argv: tuple[str, ...], **kwargs: Any) -> subprocess.Popen[bytes]:
        assert argv[0] == "test-ffprobe"
        program = (
            "import time; time.sleep(20)"
            if len(children) + 1 == blocked_probe
            else f"print({_VIDEO_JSON!r})"
        )
        child = original((sys.executable, "-u", "-c", program), **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(
        quality, "run_ffmpeg_analysis", lambda *a, **k: pytest.fail("No metric pass")
    )
    started = time.monotonic()
    with pytest.raises(JobCancelledError):
        quality.measure_quality(
            "master.mkv",
            "delivery.mp4",
            ffprobe="test-ffprobe",
            probe_timeout=2,
            cancelled=lambda: len(children) >= blocked_probe,
        )
    assert time.monotonic() - started < 5
    assert len(children) == blocked_probe
    assert all(child.poll() is not None for child in children)
    assert children[-1].stdout is not None and children[-1].stdout.closed
    assert children[-1].stderr is not None and children[-1].stderr.closed


def test_quality_probe_callback_failure_cleans_up_without_metric_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []
    failure = RuntimeError("Cancel control is unavailable")

    def start(argv: tuple[str, ...], **kwargs: Any) -> subprocess.Popen[bytes]:
        child = original(
            (sys.executable, "-u", "-c", "import time; time.sleep(20)"), **kwargs
        )
        children.append(child)
        return child

    def cancelled() -> bool:
        if children:
            raise failure
        return False

    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(
        quality, "run_ffmpeg_analysis", lambda *a, **k: pytest.fail("No metric pass")
    )
    with pytest.raises(RuntimeError) as captured:
        quality.measure_quality(
            "master.mkv", "delivery.mp4", probe_timeout=2, cancelled=cancelled
        )
    assert captured.value is failure
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout is not None and children[0].stdout.closed
    assert children[0].stderr is not None and children[0].stderr.closed
