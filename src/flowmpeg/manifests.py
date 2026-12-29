"""Load bounded JSON batches through the existing media command parser."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path

from flowmpeg.batch import (
    BatchEntry,
    BatchJob,
    WorkflowJob,
    _validate_dependencies,
    _validate_jobs,
    job_outputs,
)
from flowmpeg.catalog import MANIFEST_COMMANDS, command_spec
from flowmpeg.errors import GraphError
from flowmpeg.pathing import local_path

MAX_MANIFEST_BYTES = 1_048_576
MAX_MANIFEST_JOBS = 1_000
_EXECUTION_FLAGS = frozenset(
    {
        "-h",
        "--help",
        "--version",
        "--ffmpeg",
        "--ffprobe",
        "--probe-timeout",
        "--dry-run",
        "--explain",
        "--progress",
        "--no-progress",
        "--overwrite",
        "--timeout",
        "--expected-duration",
        "--json",
    }
)


def load_batch_manifest(path: str | os.PathLike[str]) -> tuple[BatchEntry, ...]:
    """Validate a version-one manifest and build plans without starting tools."""

    source = Path(path).resolve()
    try:
        with source.open("rb") as stream:
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES:
            raise GraphError("Batch manifests cannot exceed 1 MiB")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        raise GraphError("Batch manifest could not be read as valid JSON") from error
    if not isinstance(data, dict) or set(data) != {"schema_version", "jobs"}:
        raise GraphError("Batch manifests require only schema_version and jobs")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise GraphError("Batch manifest schema_version must be 1")
    entries = data["jobs"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_MANIFEST_JOBS:
        raise GraphError("Batch manifests require between 1 and 1000 jobs")
    jobs = tuple(_build_job(entry, source.parent) for entry in entries)
    if len({job.name for job in jobs}) != len(jobs):
        raise GraphError("Batch manifest job names must be unique")
    try:
        _validate_jobs(jobs)
    except (TypeError, ValueError) as error:
        raise GraphError(str(error)) from error
    _validate_destinations(jobs)
    return jobs


def _validate_destinations(jobs: tuple[BatchEntry, ...]) -> None:
    paths: set[str] = set()
    files: set[tuple[int, int]] = set()
    for job in jobs:
        for destination in job_outputs(job):
            path = local_path(destination)
            identity = (
                destination
                if path is None
                else os.path.normcase(os.path.realpath(path))
            )
            if identity in paths:
                raise GraphError("Batch manifest output destinations must be unique")
            paths.add(identity)
            if path is not None:
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if not stat.st_ino:
                    continue
                file_id = (stat.st_dev, stat.st_ino)
                if file_id in files:
                    raise GraphError(
                        "Batch manifest output destinations must be unique"
                    )
                files.add(file_id)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise GraphError("Batch manifest objects cannot repeat keys")
        result[key] = value
    return result


def _build_job(entry: object, root: Path) -> BatchEntry:
    from flowmpeg.cli import (
        _build_hdr_workflow,
        _build_loudness_workflow,
        _build_media_plan,
        _build_size_workflow,
        build_parser,
    )

    if not isinstance(entry, dict) or set(entry) - {
        "name",
        "command",
        "timeout",
        "depends_on",
        "measurement_timeout",
    }:
        raise GraphError(
            "Batch jobs accept only name, command, timeout, depends_on, and measurement_timeout"
        )
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise GraphError("Batch job names require 1 to 200 characters")
    dependencies = entry.get("depends_on", [])
    if (
        not isinstance(dependencies, list)
        or len(dependencies) > MAX_MANIFEST_JOBS
        or any(
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 200
            or "\0" in value
            for value in dependencies
        )
    ):
        raise GraphError("Batch job dependencies require a list of nonempty job names")
    depends_on = tuple(dependencies)
    try:
        _validate_dependencies(name, depends_on)
    except ValueError as error:
        raise GraphError(str(error)) from error
    arguments = entry.get("command")
    if (
        not isinstance(arguments, list)
        or not 1 <= len(arguments) <= 256
        or not all(isinstance(value, str) and "\0" not in value for value in arguments)
    ):
        raise GraphError("Batch job commands require 1 to 256 string arguments")
    spec = command_spec(arguments[0])
    if spec is None or spec.name not in MANIFEST_COMMANDS:
        raise GraphError("This command is not supported in batch manifests")
    if any(value.split("=", 1)[0] in _EXECUTION_FLAGS for value in arguments):
        raise GraphError("Set execution controls on run-manifest, not inside jobs")
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            args = build_parser().parse_args(arguments)
    except SystemExit as error:
        raise GraphError("Batch job has invalid command arguments") from error
    measured = spec.name in {
        "shrink-to-size",
        "shrink-hdr",
        "normalize-loudness-two-pass",
    }
    if spec.name == "normalize-loudness-two-pass" and (
        args.analyze_only or args.measurement_timeout is not None
    ):
        raise GraphError(
            "Manifest loudness jobs run both passes; set measurement_timeout on the job"
        )
    if (
        entry.get("measurement_timeout") is not None
        and spec.name != "normalize-loudness-two-pass"
    ):
        raise GraphError("measurement_timeout only applies to loudness jobs")
    fields = ("source", "output") if measured else (*args.positionals, "output")
    for field in fields:
        value = getattr(args, field)
        if not isinstance(value, str):
            raise GraphError("Batch manifest paths must be strings")
        setattr(args, field, _manifest_path(value, root))
    try:
        if measured:
            workflow = (
                _build_hdr_workflow(args)
                if spec.name == "shrink-hdr"
                else _build_loudness_workflow(args)
                if spec.name == "normalize-loudness-two-pass"
                else _build_size_workflow(args)
            )
            return WorkflowJob(
                name,
                workflow,
                timeout=entry.get("timeout"),
                depends_on=depends_on,
                measurement_timeout=entry.get("measurement_timeout"),
            )
        plan, duration = _build_media_plan(args)
        return BatchJob(
            name,
            plan,
            expected_duration=duration,
            timeout=entry.get("timeout"),
            depends_on=depends_on,
        )
    except (TypeError, ValueError) as error:
        raise GraphError(
            "Batch job timeout must be a positive finite number"
        ) from error


def _manifest_path(value: str, root: Path) -> str:
    if value.startswith("file:"):
        path = local_path(value)
        if path is not None and not path.is_absolute():
            return "file:" + str(root / path)
        return value
    return value if "://" in value else str(root / value)


__all__ = ["load_batch_manifest"]
