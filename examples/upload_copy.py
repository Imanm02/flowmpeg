"""Create a size-checked upload copy and print measured delivery data as JSON."""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

import flowmpeg
from flowmpeg.diagnostics import redact_text

_QUALITY_NOTE = "File size does not measure visual quality. Keep the original."


def _target_bytes(text: str) -> int:
    try:
        megabytes = Decimal(text)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError(
            "Target MB must be a decimal number"
        ) from error
    if (
        not megabytes.is_finite()
        or megabytes < Decimal("0.000001")
        or megabytes > Decimal("9223372036854.775807")
    ):
        raise argparse.ArgumentTypeError(
            "Target MB must allow at least one byte and fit a signed 64-bit byte limit"
        )
    with localcontext() as context:
        context.prec = max(28, len(megabytes.as_tuple().digits) + 7)
        return int(megabytes * 1_000_000)


def _emit(report: dict[str, object]) -> None:
    print(
        json.dumps(
            report, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True
        )
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path, help="Local input media file")
    parser.add_argument("-o", "--output", type=Path, required=True, help="New MP4 path")
    parser.add_argument(
        "--target-mb",
        type=_target_bytes,
        dest="target_bytes",
        required=True,
        help="Decimal MB limit; fractional bytes are rounded down",
    )
    parser.add_argument("--no-audio", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--timeout", type=float, default=300.0, help="Workflow seconds")
    args = parser.parse_args(argv)
    source = args.source.expanduser()
    destination = args.output.expanduser()
    report: dict[str, object] = {
        "schema_version": 1,
        "source": redact_text(str(source)),
        "output": redact_text(str(destination)),
        "target_bytes": args.target_bytes,
        "quality_note": _QUALITY_NOTE,
    }
    try:
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise flowmpeg.GraphError("Timeout must be positive and finite")
        workflow = flowmpeg.shrink_to_size(
            source,
            destination,
            target_bytes=args.target_bytes,
            include_audio=not args.no_audio,
            overwrite=args.overwrite,
        )
        if args.dry_run:
            _emit(
                {
                    **report,
                    "status": "planned",
                    "published": False,
                    "workflow": workflow.explain(),
                }
            )
            return 0
        source_bytes = source.stat().st_size
        result = workflow.run(timeout=args.timeout)
        budget = result.budget
        _emit(
            {
                **report,
                "status": "completed",
                "published": True,
                "source_bytes": source_bytes,
                "actual_bytes": result.actual_bytes,
                "within_limit": result.actual_bytes <= workflow.target_bytes,
                "size_change_bytes": result.actual_bytes - source_bytes,
                "size_change_percent": (
                    (result.actual_bytes - source_bytes) / source_bytes * 100
                    if source_bytes
                    else None
                ),
                "budget": None
                if budget is None
                else {
                    "video_duration_seconds": budget.duration,
                    "audio_duration_seconds": budget.audio_duration,
                    "video_bits_per_second": budget.video_bitrate,
                    "audio_bits_per_second": budget.audio_bitrate,
                    "reserved_container_bytes": budget.reserve_bytes,
                },
            }
        )
        return 0
    except flowmpeg.TargetSizeError as error:
        _emit(
            {
                **report,
                "status": "rejected",
                "published": False,
                "actual_bytes": error.actual_bytes,
                "error_type": type(error).__name__,
                "message": redact_text(str(error)),
            }
        )
        return 1
    except (flowmpeg.FlowmpegError, OSError) as error:
        _emit(
            {
                **report,
                "status": "failed",
                "error_type": type(error).__name__,
                "message": redact_text(str(error)),
            }
        )
        if isinstance(error, flowmpeg.GraphError):
            return 2
        if isinstance(
            error, flowmpeg.BinaryNotFoundError | flowmpeg.BinaryUnusableError
        ):
            return 3
        if isinstance(error, flowmpeg.OutputExistsError):
            return 4
        if isinstance(error, flowmpeg.ProbeError):
            return 5
        if isinstance(error, flowmpeg.ExecutionError):
            return 6
        if isinstance(error, flowmpeg.JobTimeoutError):
            return 7
        if isinstance(error, flowmpeg.JobCancelledError):
            return 130
        return 1
    except KeyboardInterrupt:
        _emit(
            {
                **report,
                "status": "cancelled",
                "error_type": "KeyboardInterrupt",
                "message": "Cancelled; inspect the destination before retrying",
            }
        )
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
