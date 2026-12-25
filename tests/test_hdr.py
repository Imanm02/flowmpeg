from __future__ import annotations

import subprocess
from typing import cast

import pytest

from flowmpeg import GraphError, shrink_hdr
from flowmpeg.cli import main
from flowmpeg.hdr import HdrPolicy, _require_capabilities, _static_parameters
from flowmpeg.probe import parse_probe_data, probe_raw
from flowmpeg.ui.schema_builder import build_ui_schema


def test_hdr_plans_require_known_input_colour() -> None:
    workflow = shrink_hdr("in.mov", "out.mp4", policy="sdr")
    with pytest.raises(GraphError, match="known BT.2020"):
        workflow.plan(
            parse_probe_data({"streams": [{"index": 0, "codec_type": "video"}]}), {}
        )
    with pytest.raises(GraphError, match="requires a video"):
        workflow.plan(parse_probe_data({}), {})


def test_hdr_terminal_dry_run_and_ui_policy(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["hdr", "missing.mov", "--policy", "sdr", "-o", "out.mp4", "--dry-run"])
        == 0
    )
    assert "Policy: sdr" in capsys.readouterr().out
    command = build_ui_schema().command("shrink-hdr")
    assert command is not None
    policy = next(field for field in command.fields if field.name == "policy")
    assert policy.required and policy.choices == ("preserve", "sdr")


def test_dynamic_retention_is_not_a_supported_policy() -> None:
    with pytest.raises(GraphError, match="dynamic HDR retention"):
        shrink_hdr("in.mov", "out.mp4", policy=cast(HdrPolicy, "dolby-vision"))


@pytest.mark.parametrize(
    "kind", ["DOVI configuration record", "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"]
)
def test_detected_dynamic_metadata_stops_encoding(kind: str) -> None:
    with pytest.raises(GraphError, match="dynamic HDR"):
        _static_parameters({"frames": [{"side_data_list": [{"side_data_type": kind}]}]})


def test_static_metadata_requires_exact_encoder_units() -> None:
    with pytest.raises(GraphError, match="invalid rational"):
        _static_parameters(
            {
                "streams": [
                    {
                        "side_data_list": [
                            {"side_data_type": "Mastering display metadata"}
                        ]
                    }
                ]
            }
        )
    with pytest.raises(GraphError, match="represented"):
        _static_parameters(
            {
                "frames": [
                    {
                        "side_data_list": [
                            {
                                "side_data_type": "Content light level metadata",
                                "max_content": "1/3",
                                "max_average": 0,
                            }
                        ]
                    }
                ]
            }
        )


def test_static_light_metadata_is_deduplicated_and_must_not_change() -> None:
    light = {
        "side_data_type": "Content light level metadata",
        "max_content": 1000,
        "max_average": 400,
    }
    sample = {"frames": [{"side_data_list": [light, light]}]}
    assert _static_parameters(sample) == ("max-cll=1000,400",)
    with pytest.raises(GraphError, match="Changing static"):
        _static_parameters(
            {"frames": [{"side_data_list": [light, {**light, "max_content": 2000}]}]}
        )


def test_missing_tone_map_filter_has_an_explanation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess([], 0, " ... scale\n", ""),
    )
    with pytest.raises(GraphError, match="Missing FFmpeg filters: tonemap, zscale"):
        _require_capabilities("ffmpeg", {"zscale", "tonemap"}, set(), 10)


@pytest.mark.parametrize("packets", [0, 65, True, 1.5])
def test_probe_frame_sample_is_bounded(packets: int) -> None:
    with pytest.raises(ValueError, match="between 1 and 64"):
        probe_raw("source.mov", video_packets=packets)
