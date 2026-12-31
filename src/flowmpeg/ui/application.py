"""Request router for the local Flowmpeg interface."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from flowmpeg import __version__
from flowmpeg.pathing import same_destination
from flowmpeg.ui.assets import load_asset, render_index
from flowmpeg.ui.files import create_directory, list_directory
from flowmpeg.ui.http_types import ApiResponse, json_response
from flowmpeg.ui.invocation import parse_invocation
from flowmpeg.ui.jobs import JobManager, JobQueueFullError
from flowmpeg.ui.preferences import PreferencesFile, encode_preferences
from flowmpeg.ui.preview import preview_invocation
from flowmpeg.ui.readiness import SystemReadiness, check_readiness
from flowmpeg.ui.request_data import decode_json_body
from flowmpeg.ui.schema import UiSchema
from flowmpeg.ui.schema_builder import build_ui_schema
from flowmpeg.ui.serialization import (
    directory_data,
    job_data,
    readiness_data,
    schema_data,
)
from flowmpeg.ui.session import TOKEN_HEADER, UiSession
from flowmpeg.ui.validation import UiValidationError


@dataclass(frozen=True, slots=True)
class UiApplication:
    """State and routes for one local interface session."""

    schema: UiSchema
    session: UiSession
    jobs: JobManager = field(default_factory=JobManager, compare=False)
    readiness_provider: Callable[[], SystemReadiness] = field(
        default=check_readiness,
        compare=False,
        repr=False,
    )
    preferences: PreferencesFile | None = field(default=None, compare=False)
    preferences_warning: str | None = None

    @classmethod
    def create(
        cls, history_file: str | None = None, preferences_file: str | None = None
    ) -> UiApplication:
        """Create an application from the installed command surface."""

        if (
            history_file
            and preferences_file
            and same_destination(history_file, preferences_file)
        ):
            raise ValueError("History and preferences need different files")
        preferences = None
        warning = None
        if preferences_file is not None:
            try:
                preferences = PreferencesFile(Path(preferences_file))
            except (ValueError, RecursionError) as error:
                warning = f"Persistent preferences are unavailable: {error}. Browser storage is used"
            except OSError:
                warning = "Preferences could not be read; check the path and permissions. Browser storage is used"
        return cls(
            schema=build_ui_schema(),
            session=UiSession.create(),
            jobs=JobManager(
                history_file=None if history_file is None else Path(history_file)
            ),
            preferences=preferences,
            preferences_warning=warning,
        )

    def close(self) -> None:
        """Cancel local jobs and release worker threads."""

        self.jobs.close(wait=False)
        if self.preferences is not None:
            self.preferences.close()

    def handle(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> ApiResponse:
        """Handle one API request."""

        request_headers = {
            name.lower(): value for name, value in (headers or {}).items()
        }
        if method in {"POST", "PUT", "PATCH", "DELETE"} and not self.session.accepts(
            request_headers.get(TOKEN_HEADER.lower())
        ):
            return json_response(
                {
                    "error": "invalid-token",
                    "message": "The local UI request token is missing or invalid",
                },
                status=403,
            ).with_security_headers()
        if method == "GET" and path == "/":
            index_asset = render_index(self.session.token)
            return ApiResponse(
                200, index_asset.data, index_asset.content_type
            ).with_security_headers()
        if method == "GET" and path in {"/app.css", "/app.js"}:
            static_asset = load_asset(path.removeprefix("/"))
            if static_asset is not None:
                return ApiResponse(
                    200,
                    static_asset.data,
                    static_asset.content_type,
                    (("Cache-Control", "no-cache"),),
                ).with_security_headers()
        if method == "GET" and path == "/api/health":
            return json_response(
                {
                    "status": "ok",
                    "version": __version__,
                    "schemaVersion": self.schema.version,
                }
            ).with_security_headers()
        if method == "GET" and path == "/api/schema":
            return json_response(schema_data(self.schema)).with_security_headers()
        if method == "GET" and path == "/api/preferences":
            return json_response(
                {
                    "enabled": self.preferences is not None,
                    "values": None
                    if self.preferences is None
                    else self.preferences.values,
                    "warning": self.preferences_warning,
                }
            ).with_security_headers()
        if method == "POST" and path == "/api/preferences/validate":
            try:
                encode_preferences(decode_json_body(body))
            except (ValueError, RecursionError) as error:
                return json_response(
                    {"error": "invalid-preferences", "message": str(error)}, status=400
                ).with_security_headers()
            return json_response({"valid": True}).with_security_headers()
        if method == "POST" and path == "/api/preferences":
            if self.preferences is None:
                return json_response(
                    {
                        "error": "preferences-disabled",
                        "message": "Persistent preferences are disabled",
                    },
                    status=409,
                ).with_security_headers()
            try:
                self.preferences.save(decode_json_body(body))
            except (ValueError, RecursionError):
                return json_response(
                    {
                        "error": "invalid-preferences",
                        "message": "Preferences are invalid or exceed storage limits",
                    },
                    status=400,
                ).with_security_headers()
            except OSError:
                return json_response(
                    {
                        "error": "preferences-write-failed",
                        "message": "Preferences could not be saved; export presets to keep a copy",
                    },
                    status=503,
                ).with_security_headers()
            return json_response({"saved": True}).with_security_headers()
        if method == "GET" and path == "/api/readiness":
            return json_response(
                readiness_data(self.readiness_provider())
            ).with_security_headers()
        if method == "GET" and path == "/api/jobs":
            return json_response(
                {
                    "jobs": [job_data(job) for job in self.jobs.list()],
                    "historyWarning": self.jobs.history_error,
                }
            ).with_security_headers()
        if method == "GET" and path.startswith("/api/jobs/"):
            job_id = path.removeprefix("/api/jobs/")
            if "/" not in job_id:
                job = self.jobs.get(job_id)
                if job is not None:
                    return json_response(job_data(job)).with_security_headers()
                return json_response(
                    {"error": "job-not-found", "message": "Local job not found"},
                    status=404,
                ).with_security_headers()
        if method == "POST" and path == "/api/preview":
            try:
                invocation = parse_invocation(decode_json_body(body))
                preview = preview_invocation(self.schema, invocation)
            except UiValidationError as error:
                return json_response(
                    {
                        "error": "validation",
                        "issues": [
                            {
                                "code": issue.code,
                                "message": issue.message,
                                "field": issue.field,
                            }
                            for issue in error.issues
                        ],
                    },
                    status=422,
                ).with_security_headers()
            except ValueError as error:
                return json_response(
                    {"error": "bad-request", "message": str(error)},
                    status=400,
                ).with_security_headers()
            return json_response(
                {
                    "arguments": list(preview.arguments),
                    "display": preview.display,
                }
            ).with_security_headers()
        if method == "POST" and path == "/api/jobs":
            try:
                invocation = parse_invocation(decode_json_body(body))
                preview = preview_invocation(self.schema, invocation)
                job = self.jobs.start(preview.arguments, preview.display)
            except JobQueueFullError as error:
                return json_response(
                    {"error": "queue-full", "message": str(error)}, status=429
                ).with_security_headers()
            except UiValidationError as error:
                return json_response(
                    {
                        "error": "validation",
                        "issues": [
                            {
                                "code": issue.code,
                                "message": issue.message,
                                "field": issue.field,
                            }
                            for issue in error.issues
                        ],
                    },
                    status=422,
                ).with_security_headers()
            except ValueError as error:
                return json_response(
                    {"error": "bad-request", "message": str(error)},
                    status=400,
                ).with_security_headers()
            return json_response(job_data(job), status=202).with_security_headers()
        if method == "POST" and path == "/api/jobs/clear":
            count = self.jobs.clear_finished()
            return json_response({"cleared": count}).with_security_headers()
        if method == "POST" and path == "/api/files":
            try:
                request = decode_json_body(body)
                if not isinstance(request, dict):
                    raise ValueError("file request must be an object")
                requested_path = request.get("path")
                if requested_path is not None and not isinstance(requested_path, str):
                    raise ValueError("file request path must be text or null")
                listing = list_directory(requested_path)
            except (OSError, ValueError) as error:
                return json_response(
                    {"error": "file-request", "message": str(error)},
                    status=400,
                ).with_security_headers()
            return json_response(directory_data(listing)).with_security_headers()
        if method == "POST" and path == "/api/directories":
            try:
                request = decode_json_body(body)
                if not isinstance(request, dict):
                    raise ValueError("folder request must be an object")
                parent = request.get("parent")
                name = request.get("name")
                if not isinstance(parent, str) or not isinstance(name, str):
                    raise ValueError("folder parent and name must be text")
                created = create_directory(parent, name)
            except (OSError, ValueError) as error:
                return json_response(
                    {"error": "folder-request", "message": str(error)},
                    status=400,
                ).with_security_headers()
            return json_response({"path": created}, status=201).with_security_headers()
        if (
            method == "POST"
            and path.startswith("/api/jobs/")
            and path.endswith("/cancel")
        ):
            job_id = path.removeprefix("/api/jobs/").removesuffix("/cancel")
            if "/" in job_id or not job_id:
                return json_response(
                    {"error": "job-not-found", "message": "Local job not found"},
                    status=404,
                ).with_security_headers()
            job = self.jobs.cancel_snapshot(job_id)
            if job is None:
                status = 404 if self.jobs.get(job_id) is None else 409
                return json_response(
                    {
                        "error": "job-not-cancellable",
                        "message": "Local job is missing or already finished",
                    },
                    status=status,
                ).with_security_headers()
            return json_response(job_data(job), status=202).with_security_headers()
        return json_response(
            {"error": "not-found", "message": "Route not found"},
            status=404,
        ).with_security_headers()


__all__ = ["UiApplication"]
