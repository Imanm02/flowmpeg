"""Real browser interactions, separate from asset and HTTP unit checks."""

from __future__ import annotations

import importlib
import json
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.files import list_directory
from flowmpeg.ui.http_types import ApiResponse
from flowmpeg.ui.jobs import JobManager, UiJob
from flowmpeg.ui.readiness import SystemReadiness, ToolReadiness, ToolState
from flowmpeg.ui.schema_builder import build_ui_schema
from flowmpeg.ui.server import create_server
from flowmpeg.ui.session import UiSession

pytestmark = pytest.mark.browser


def _expect(locator: Any) -> Any:
    return importlib.import_module("playwright.sync_api").expect(locator)


@pytest.fixture(scope="module")
def browser_engine() -> Iterator[Any]:
    if os.environ.get("FLOWMPEG_BROWSER_TESTS") != "1":
        pytest.skip("Set FLOWMPEG_BROWSER_TESTS=1 to run real-browser checks")
    try:
        api = importlib.import_module("playwright.sync_api")
    except ImportError:
        pytest.fail("Install Flowmpeg's browser extra and the Chromium test browser")
    api.expect.set_options(timeout=8_000)
    with api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, channel=os.environ.get("FLOWMPEG_BROWSER_CHANNEL") or None
        )
        try:
            yield browser
        finally:
            browser.close()


@dataclass
class Workbench:
    page: Any
    root: Path
    calls: list[tuple[str, ...]]
    release_jobs: threading.Event
    release_response: threading.Event
    submission_seen: threading.Event


@pytest.fixture
def workbench(
    browser_engine: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Workbench]:
    calls: list[tuple[str, ...]] = []
    release_jobs, release_response, submission_seen = (
        threading.Event(),
        threading.Event(),
        threading.Event(),
    )
    release_jobs.set()
    release_response.set()

    def run_job(job: UiJob) -> int:
        calls.append(job.arguments)
        while not release_jobs.wait(0.02):
            with job.lock:
                if job.cancel_requested:
                    return 130
        return 0

    class TestApplication(UiApplication):
        def handle(
            self,
            method: str,
            path: str,
            *,
            headers: dict[str, str] | None = None,
            body: bytes = b"",
        ) -> ApiResponse:
            response = super().handle(method, path, headers=headers, body=body)
            if method == "POST" and path == "/api/jobs" and response.status == 202:
                submission_seen.set()
                if not release_response.wait(10):
                    raise TimeoutError("The browser test did not release its response")
            return response

    monkeypatch.setattr(
        "flowmpeg.ui.application.list_directory",
        lambda path: list_directory(path or str(tmp_path)),
    )
    manager = JobManager(runner=run_job)
    ready = SystemReadiness(
        ToolReadiness("ffmpeg", ToolState.READY),
        ToolReadiness("ffprobe", ToolState.READY),
    )
    app = TestApplication(build_ui_schema(), UiSession.create(), manager, lambda: ready)
    server = create_server(UiAddress(port=0), app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    context = browser_engine.new_context(
        viewport={"width": 1440, "height": 1000}, reduced_motion="reduce"
    )
    base = server.bound_address.url
    context.route(
        "**/*",
        lambda route: (
            route.continue_() if route.request.url.startswith(base) else route.abort()
        ),
    )
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(base)
        _expect(page.locator("#connection-status")).to_contain_text("Ready, version")
        yield Workbench(
            page, tmp_path, calls, release_jobs, release_response, submission_seen
        )
        assert errors == []
    finally:
        release_jobs.set()
        release_response.set()
        context.close()
        manager.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _choose(page: Any, name: str) -> None:
    page.locator("#command-search").fill(name)
    page.locator("#command-list .command-card").filter(has_text=name).first.click()
    _expect(page.locator("#command-title")).to_have_text(name.replace("-", " ").title())


def _fill_media(workbench: Workbench) -> None:
    workbench.page.locator("#field-source").fill(str(workbench.root / "lecture.mov"))
    workbench.page.locator("#field-output").fill(str(workbench.root / "review.mp4"))


def _tab_to(page: Any, target: Any) -> None:
    for _ in range(60):
        if target.evaluate("element => element === document.activeElement"):
            return
        page.keyboard.press("Tab")
    pytest.fail("The control was not reachable using Tab")


def test_keyboard_only_edit_preview_and_run(workbench: Workbench) -> None:
    page = workbench.page
    page.keyboard.press("/")
    _expect(page.locator("#command-search")).to_be_focused()
    page.keyboard.type("remove-audio")
    card = page.locator("#command-list .command-card").first
    _expect(page.locator("#command-list .command-card")).to_have_count(1)
    _tab_to(page, card)
    page.keyboard.press("Enter")
    _tab_to(page, page.locator("#field-source"))
    page.keyboard.type(str(workbench.root / "lecture.mov"))
    _tab_to(page, page.locator("#field-output"))
    page.keyboard.type(str(workbench.root / "review.mp4"))
    _tab_to(page, page.locator("#preview-button"))
    page.keyboard.press("Enter")
    _expect(page.locator("#command-preview")).to_contain_text("remove-audio")
    assert not workbench.calls
    page.keyboard.press("Control+Enter")
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "succeeded")
    assert len(workbench.calls) == 1
    assert str(workbench.root / "lecture.mov") in workbench.calls[0]


def test_preset_import_export_and_reload(workbench: Workbench) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    presets: list[dict[str, Any]] = [
        {
            "id": "review",
            "name": "Review preset",
            "command": "remove-audio",
            "values": {
                "source": str(workbench.root / "caf\u00e9.mov"),
                "output": str(workbench.root / "muted.mp4"),
            },
        }
    ]
    with page.expect_file_chooser() as chooser:
        page.locator("#import-presets").click()
    chooser.value.set_files(
        {
            "name": "presets.json",
            "mimeType": "application/json",
            "buffer": json.dumps(presets).encode(),
        }
    )
    _expect(page.locator("#toast-region")).to_contain_text("1 presets imported")
    page.locator("#preset-select").select_option("review")
    _expect(page.locator("#field-source")).to_have_value(presets[0]["values"]["source"])
    with page.expect_download() as download:
        page.locator("#export-presets").click()
    assert (
        json.loads(Path(download.value.path()).read_text(encoding="utf-8")) == presets
    )
    page.reload()
    _expect(page.locator("#preset-select option[value='review']")).to_have_count(1)
    page.locator("#preset-select").select_option("review")
    _expect(page.locator("#field-output")).to_have_value(
        str(workbench.root / "muted.mp4")
    )
    assert not workbench.calls


def test_bad_preset_import_keeps_existing_form(workbench: Workbench) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    with page.expect_file_chooser() as chooser:
        page.locator("#import-presets").click()
    chooser.value.set_files(
        {"name": "bad.json", "mimeType": "application/json", "buffer": b"not JSON"}
    )
    _expect(page.locator("#toast-region")).to_contain_text("could not be imported")
    _expect(page.locator("#field-source")).to_have_value(
        str(workbench.root / "lecture.mov")
    )
    assert not workbench.calls


@pytest.mark.parametrize("name", ["Review 2026", "C:outside"])
def test_picker_creates_only_a_valid_direct_child(
    workbench: Workbench, name: str
) -> None:
    page = workbench.page
    _choose(page, "package-hls")
    page.locator(".path-control").filter(has=page.locator("#field-output")).get_by_role(
        "button", name="Browse"
    ).click()
    _expect(page.locator("#file-current-path")).to_have_value(str(workbench.root))
    page.once("dialog", lambda dialog: dialog.accept(name))
    page.locator("#file-new-folder").click()
    if name.startswith("C:"):
        _expect(page.locator("#toast-region")).to_contain_text("plain path component")
        assert not list(workbench.root.iterdir())
    else:
        folder = page.locator("#file-entries [role=option]").filter(has_text=name)
        _expect(folder).to_have_count(1)
        folder.click()
        page.locator("#file-use-path").click()
        _expect(page.locator("#field-output")).to_have_value(str(workbench.root / name))
        assert (workbench.root / name).is_dir()


def test_pending_submission_can_be_cancelled_after_command_switch(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    workbench.release_jobs.clear()
    workbench.release_response.clear()
    page.locator("#run-button").click()
    assert workbench.submission_seen.wait(3)
    _expect(page.locator("#cancel-submission")).to_be_visible()
    _choose(page, "probe")
    _expect(page.locator("#run-button")).to_be_disabled()
    page.locator("#field-source").fill(str(workbench.root / "lecture.mov"))
    page.keyboard.press("Control+Enter")
    _expect(page.locator("#command-preview")).to_contain_text("probe")
    assert len(workbench.calls) == 1
    page.locator("#cancel-submission").click()
    workbench.release_response.set()
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "cancelled")
    _expect(page.locator("#cancel-submission")).to_be_hidden()
    _expect(page.locator("#run-button")).to_be_enabled()
    assert len(workbench.calls) == 1 and workbench.calls[0][0] == "remove-audio"


def test_rejected_submission_restores_controls(workbench: Workbench) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill("--bad-input")
    page.locator("#run-button").click()
    _expect(page.locator("#form-errors")).to_be_visible()
    _expect(page.locator("#run-button")).to_be_enabled()
    _expect(page.locator("#cancel-submission")).to_be_hidden()
    assert not workbench.calls
