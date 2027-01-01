"""Real browser interactions, separate from asset and HTTP unit checks."""

from __future__ import annotations

import importlib
import json
import os
import threading
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from flowmpeg.ui.application import UiApplication
from flowmpeg.ui.config import UiAddress
from flowmpeg.ui.files import list_directory
from flowmpeg.ui.http_types import ApiResponse
from flowmpeg.ui.jobs import JobManager, UiJob
from flowmpeg.ui.preferences import PreferencesFile
from flowmpeg.ui.readiness import SystemReadiness, ToolReadiness, ToolState
from flowmpeg.ui.schema_builder import build_ui_schema
from flowmpeg.ui.server import create_server
from flowmpeg.ui.session import UiSession

pytestmark = pytest.mark.browser


def test_preferences_survive_new_port_and_new_browser_profile(
    browser_engine: Any, tmp_path: Path
) -> None:
    path = tmp_path / "preferences.json"
    ready = SystemReadiness(
        ToolReadiness("ffmpeg", ToolState.READY),
        ToolReadiness("ffprobe", ToolState.READY),
    )
    resources: list[tuple[Any, Any, Any, Any]] = []

    def launch() -> tuple[Any, Any, Any, Any]:
        manager = JobManager(
            runner=lambda job: pytest.fail("Preferences must not start jobs")
        )
        app = UiApplication(
            build_ui_schema(),
            UiSession.create(),
            manager,
            lambda: ready,
            preferences=PreferencesFile(path),
        )
        server = create_server(UiAddress(), app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        context = browser_engine.new_context(reduced_motion="reduce")
        page = context.new_page()
        page.goto(server.bound_address.url)
        _expect(page.locator("#connection-status")).to_contain_text("Ready, version")
        resource = (app, server, context, page)
        resources.append(resource)
        return resource

    try:
        first_app, first_server, first_context, page = launch()
        _choose(page, "grid")
        page.locator("#field-sources").fill("tape.mkv\nphone.mov")
        page.locator("#field-output").fill("review.mp4")
        page.once("dialog", lambda dialog: dialog.accept("Delivery"))
        page.locator("#save-preset").click()
        _expect(page.locator("#preferences-status")).to_have_text(
            "Preferences saved on this computer."
        )
        page.locator("#theme-select").select_option("dark")
        page.locator("#favorite-button").click()
        _expect(page.locator("#preferences-status")).to_have_text(
            "Preferences saved on this computer."
        )
        first_context.close()
        first_server.shutdown()
        first_app.close()
        # Keep its closed request loop's socket bound so the next automatic port differs.
        _, second_server, second_context, page = launch()
        assert second_server.bound_address.port != first_server.bound_address.port
        _expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        _choose(page, "grid")
        _expect(page.locator("#favorite-button")).to_have_text("Remove favorite")
        page.locator("#preset-select").select_option(label="Delivery")
        _expect(page.locator("#field-sources")).to_have_value("tape.mkv\nphone.mov")
        _expect(page.locator("#field-output")).to_have_value("review.mp4")
        assert second_context.storage_state()["origins"] == []
    finally:
        for app, server, context, _ in reversed(resources):
            context.close()
            server.shutdown()
            server.server_close()
            app.close()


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
    preferences: PreferencesFile | None = None


@pytest.fixture
def workbench(
    browser_engine: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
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
    preferences = (
        PreferencesFile(tmp_path / "preferences.json")
        if getattr(request, "param", False)
        else None
    )
    app = TestApplication(
        build_ui_schema(),
        UiSession.create(),
        manager,
        lambda: ready,
        preferences=preferences,
    )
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
            page,
            tmp_path,
            calls,
            release_jobs,
            release_response,
            submission_seen,
            preferences,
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
        if preferences is not None:
            preferences.close()


@dataclass
class DelayedPreviews:
    page: Any
    requests: list[tuple[Any, Any]]
    delivered: set[int]

    def wait_for(self, count: int) -> None:
        self.page.wait_for_function(
            "count => window.__flowmpegTestPreviewCount === count",
            arg=count,
            timeout=8_000,
        )
        assert len(self.requests) == count

    def release(self, index: int) -> None:
        route, response = self.requests[index]
        with self.page.expect_response(
            lambda received: received.request == route.request
        ) as received:
            route.fulfill(response=response)
        received.value.finished()
        response.dispose()
        self.delivered.add(index)
        self.page.evaluate("() => new Promise(requestAnimationFrame)")


@pytest.fixture
def delayed_previews(workbench: Workbench) -> Iterator[DelayedPreviews]:
    page = workbench.page
    pending = DelayedPreviews(page, [], set())

    def hold(route: Any) -> None:
        pending.requests.append((route, route.fetch(timeout=8_000)))
        page.evaluate(
            "count => { window.__flowmpegTestPreviewCount = count; }",
            len(pending.requests),
        )

    page.evaluate("window.__flowmpegTestPreviewCount = 0")
    page.route("**/api/preview", hold)
    try:
        yield pending
    finally:
        for index, (route, response) in enumerate(pending.requests):
            if index not in pending.delivered:
                with suppress(Exception):
                    route.abort()
                with suppress(Exception):
                    response.dispose()
        page.unroute("**/api/preview", hold)


def _choose(page: Any, name: str) -> None:
    page.locator("#command-search").fill(name)
    page.locator("#command-list .command-card").filter(
        has=page.get_by_text(name, exact=True)
    ).click()
    _expect(page.locator("#command-title")).to_have_text(name.replace("-", " ").title())


def _fill_media(workbench: Workbench) -> None:
    workbench.page.locator("#field-source").fill(str(workbench.root / "lecture.mov"))
    workbench.page.locator("#field-output").fill(str(workbench.root / "review.mp4"))


def _import_presets(page: Any, presets: list[dict[str, Any]]) -> None:
    with page.expect_file_chooser() as chooser:
        page.locator("#import-presets").click()
    chooser.value.set_files(
        {
            "name": "presets.json",
            "mimeType": "application/json",
            "buffer": json.dumps(presets).encode(),
        }
    )
    _expect(page.locator("#toast-region")).to_contain_text(
        f"{len(presets)} presets imported"
    )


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


def test_saved_preset_restores_blank_duration_before_preview(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "extract-frames")
    page.locator("#field-source").fill(str(workbench.root / "lecture.mov"))
    page.locator("#field-output").fill(str(workbench.root / "frame-%03d.jpg"))
    page.once("dialog", lambda dialog: dialog.accept("Full lecture frames"))
    page.locator("#save-preset").click()
    _expect(page.locator("#toast-region")).to_contain_text("Preset saved")
    preset_id = page.locator("#preset-select option").last.get_attribute("value")
    assert preset_id
    page.locator("#field-duration").fill("10")
    page.locator("#field-width").fill("320")
    page.locator("#field-image_format").select_option("png")
    page.locator("#preset-select").select_option(preset_id)
    _expect(page.locator("#field-duration")).to_have_value("")
    _expect(page.locator("#field-width")).to_have_value("")
    _expect(page.locator("#field-image_format")).to_have_value("jpg")
    page.locator("#preview-button").click()
    _expect(page.locator("#command-preview")).to_contain_text("extract-frames")
    assert "--duration" not in page.locator("#command-preview").inner_text()
    assert not workbench.calls


@pytest.mark.parametrize("explicit_clears", [False, True])
def test_preset_restores_defaults_and_explicit_clears(
    workbench: Workbench, explicit_clears: bool
) -> None:
    page = workbench.page
    _choose(page, "make-gif")
    values: dict[str, Any] = {
        "source": str(workbench.root / "lecture.mov"),
        "output": str(workbench.root / "review.gif"),
    }
    if explicit_clears:
        values.update(
            start=0,
            loop=0,
            duration=None,
            width=None,
            progress=False,
            overwrite=False,
            ffmpeg="",
        )
    _import_presets(
        page,
        [{"id": "gif", "name": "GIF review", "command": "make-gif", "values": values}],
    )
    page.locator("#advanced-section summary").click()
    for name, value in {
        "start": "8",
        "loop": "3",
        "duration": "12",
        "width": "320",
    }.items():
        page.locator(f"#field-{name}").fill(value)
    page.locator("#field-ffmpeg").fill("alternate-ffmpeg")
    page.locator('[name="progress"]').uncheck()
    page.locator('[name="overwrite"]').check()
    page.locator('[data-clear-for="duration"]').check()
    page.locator('[data-clear-for="width"]').check()
    page.locator("#preset-select").select_option("gif")
    _expect(page.locator("#field-start")).to_have_value("0")
    _expect(page.locator("#field-loop")).to_have_value("0")
    _expect(page.locator("#field-duration")).to_have_value("5")
    _expect(page.locator("#field-width")).to_have_value("480")
    _expect(page.locator('[name="overwrite"]')).not_to_be_checked()
    _expect(page.locator("#field-ffmpeg")).to_have_value(
        "" if explicit_clears else "ffmpeg"
    )
    for name in ("duration", "width"):
        clear = page.locator(f'[data-clear-for="{name}"]')
        control = page.locator(f"#field-{name}")
        if explicit_clears:
            _expect(clear).to_be_checked()
            _expect(control).to_be_disabled()
        else:
            _expect(clear).not_to_be_checked()
            _expect(control).to_be_enabled()
    if explicit_clears:
        _expect(page.locator('[name="progress"]')).not_to_be_checked()
    else:
        _expect(page.locator('[name="progress"]')).to_be_checked()
    assert not workbench.calls


@pytest.mark.parametrize("sources", [[], ["one.wav", "two.wav"]])
def test_preset_lists_and_choices_replace_stale_values(
    workbench: Workbench, sources: list[str]
) -> None:
    page = workbench.page
    _choose(page, "join-audio")
    values: dict[str, Any] = {"sources": sources, "output": ""}
    if sources:
        values["codec"] = "flac"
    _import_presets(
        page,
        [
            {
                "id": "audio",
                "name": "Audio files",
                "command": "join-audio",
                "values": values,
            }
        ],
    )
    page.locator("#field-sources").fill("stale.wav")
    page.locator("#field-output").fill("stale.wav")
    page.locator("#field-codec").select_option("mp3")
    page.locator("#preset-select").select_option("audio")
    _expect(page.locator("#field-sources")).to_have_value("\n".join(sources))
    _expect(page.locator("#field-output")).to_have_value("")
    _expect(page.locator("#field-codec")).to_have_value("flac" if sources else "wav")
    assert not workbench.calls


def test_preset_keeps_explicit_zero_instead_of_a_nonzero_default(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "compress-video")
    _import_presets(
        page,
        [
            {
                "id": "lossless",
                "name": "Lossless review",
                "command": "compress-video",
                "values": {"crf": 0},
            }
        ],
    )
    page.locator("#field-crf").fill("27")
    page.locator("#preset-select").select_option("lossless")
    _expect(page.locator("#field-crf")).to_have_value("0")
    assert not workbench.calls


@pytest.mark.parametrize("old_source", ["old.mov", "--bad-input"])
def test_preview_response_is_discarded_after_form_edit(
    workbench: Workbench, delayed_previews: DelayedPreviews, old_source: str
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill(old_source)
    page.locator("#preview-button").click()
    delayed_previews.wait_for(1)
    page.locator("#field-source").fill("new.mov")
    _expect(page.locator("#preview-button")).to_be_enabled()
    delayed_previews.release(0)
    _expect(page.locator("#copy-command")).to_be_disabled()
    _expect(page.locator("#preview-button")).to_be_enabled()
    _expect(page.locator("#form-errors")).to_be_hidden()
    _expect(page.locator("#field-source")).not_to_have_attribute("aria-invalid", "true")
    _expect(page.locator("#command-preview")).to_have_text(
        "The form changed. Preview it again."
    )
    assert not workbench.calls


@pytest.mark.parametrize("old_source", ["old.mov", "--bad-input"])
@pytest.mark.parametrize("release_old_first", [False, True])
def test_out_of_order_preview_responses_keep_the_latest_request(
    workbench: Workbench,
    delayed_previews: DelayedPreviews,
    old_source: str,
    release_old_first: bool,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill(old_source)
    page.locator("#preview-button").click()
    delayed_previews.wait_for(1)
    page.locator("#field-source").fill("new.mov")
    page.locator("#preview-button").click()
    delayed_previews.wait_for(2)
    if release_old_first:
        delayed_previews.release(0)
        _expect(page.locator("#preview-button")).to_be_disabled()
        _expect(page.locator("#copy-command")).to_be_disabled()
        _expect(page.locator("#command-preview")).to_have_text(
            "Building command preview..."
        )
        _expect(page.locator("#form-errors")).to_be_hidden()
        delayed_previews.release(1)
    else:
        delayed_previews.release(1)
        _expect(page.locator("#command-preview")).to_contain_text("new.mov")
        delayed_previews.release(0)
    _expect(page.locator("#command-preview")).to_contain_text("new.mov")
    _expect(page.locator("#command-preview")).not_to_contain_text("old.mov")
    _expect(page.locator("#copy-command")).to_be_enabled()
    _expect(page.locator("#preview-button")).to_be_enabled()
    _expect(page.locator("#form-errors")).to_be_hidden()
    _expect(page.locator("#field-source")).not_to_have_attribute("aria-invalid", "true")
    assert not workbench.calls


@pytest.mark.parametrize("release_old_first", [False, True])
def test_old_preview_success_cannot_hide_newer_validation_errors(
    workbench: Workbench,
    delayed_previews: DelayedPreviews,
    release_old_first: bool,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill("old.mov")
    page.locator("#preview-button").click()
    delayed_previews.wait_for(1)
    page.locator("#field-source").fill("--new-bad-input")
    page.locator("#preview-button").click()
    delayed_previews.wait_for(2)
    if release_old_first:
        delayed_previews.release(0)
        _expect(page.locator("#preview-button")).to_be_disabled()
        _expect(page.locator("#copy-command")).to_be_disabled()
        _expect(page.locator("#command-preview")).to_have_text(
            "Building command preview..."
        )
        delayed_previews.release(1)
    else:
        delayed_previews.release(1)
        _expect(page.locator("#form-errors")).to_be_visible()
        delayed_previews.release(0)
    _expect(page.locator("#command-preview")).to_have_text(
        "The command needs attention."
    )
    _expect(page.locator("#copy-command")).to_be_disabled()
    _expect(page.locator("#preview-button")).to_be_enabled()
    _expect(page.locator("#form-errors")).to_be_visible()
    _expect(page.locator("#field-source")).to_have_attribute("aria-invalid", "true")
    assert not workbench.calls


@pytest.mark.parametrize("old_source", ["old.mov", "--bad-input"])
def test_preview_response_is_discarded_after_command_switch(
    workbench: Workbench, delayed_previews: DelayedPreviews, old_source: str
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill(old_source)
    page.locator("#preview-button").click()
    delayed_previews.wait_for(1)
    _choose(page, "probe")
    page.locator("#field-source").fill("new.mov")
    delayed_previews.release(0)
    _expect(page.locator("#command-title")).to_have_text("Probe")
    _expect(page.locator("#copy-command")).to_be_disabled()
    _expect(page.locator("#preview-button")).to_be_enabled()
    _expect(page.locator("#form-errors")).to_be_hidden()
    _expect(page.locator("#field-source")).not_to_have_attribute("aria-invalid", "true")
    _expect(page.locator("#command-preview")).to_have_text(
        "The form changed. Preview it again."
    )
    assert not workbench.calls


@pytest.mark.parametrize("old_source", ["old.mov", "--bad-input"])
def test_preview_response_is_discarded_after_preset_restore(
    workbench: Workbench, delayed_previews: DelayedPreviews, old_source: str
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _import_presets(
        page,
        [
            {
                "id": "new",
                "name": "New recording",
                "command": "remove-audio",
                "values": {"source": "preset.mov", "output": "muted.mp4"},
            }
        ],
    )
    _fill_media(workbench)
    page.locator("#field-source").fill(old_source)
    page.locator("#preview-button").click()
    delayed_previews.wait_for(1)
    page.locator("#preset-select").select_option("new")
    delayed_previews.release(0)
    _expect(page.locator("#field-source")).to_have_value("preset.mov")
    _expect(page.locator("#copy-command")).to_be_disabled()
    _expect(page.locator("#preview-button")).to_be_enabled()
    _expect(page.locator("#form-errors")).to_be_hidden()
    _expect(page.locator("#field-source")).not_to_have_attribute("aria-invalid", "true")
    page.locator("#preview-button").click()
    delayed_previews.wait_for(2)
    delayed_previews.release(1)
    _expect(page.locator("#command-preview")).to_contain_text("preset.mov")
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


@dataclass
class DelayedDirectories:
    page: Any
    requests: list[tuple[Any, Any]]
    delivered: set[int]

    def wait_for(self, count: int) -> None:
        self.page.wait_for_function(
            "count => window.__flowmpegTestDirectoryCount === count",
            arg=count,
            timeout=8_000,
        )
        assert len(self.requests) == count

    def release(self, index: int) -> None:
        route, response = self.requests[index]
        with self.page.expect_response(
            lambda received: received.request == route.request
        ) as received:
            route.fulfill(response=response)
        received.value.finished()
        response.dispose()
        self.delivered.add(index)
        self.page.evaluate("() => new Promise(requestAnimationFrame)")


@pytest.fixture
def delayed_directories(workbench: Workbench) -> Iterator[DelayedDirectories]:
    page = workbench.page
    pending = DelayedDirectories(page, [], set())

    def hold(route: Any) -> None:
        pending.requests.append((route, route.fetch(timeout=8_000)))
        page.evaluate(
            "count => { window.__flowmpegTestDirectoryCount = count; }",
            len(pending.requests),
        )

    page.evaluate("window.__flowmpegTestDirectoryCount = 0")
    page.route("**/api/files", hold)
    try:
        yield pending
    finally:
        for index, (route, response) in enumerate(pending.requests):
            if index not in pending.delivered:
                with suppress(Exception):
                    route.abort()
                with suppress(Exception):
                    response.dispose()
        page.unroute("**/api/files", hold)


def _browse_output(page: Any) -> None:
    page.locator(".path-control").filter(has=page.locator("#field-output")).get_by_role(
        "button", name="Browse"
    ).click()


def _request_directory(page: Any, path: Path) -> None:
    page.locator("#file-current-path").fill(str(path))
    page.locator("#file-go").click()


@pytest.mark.parametrize("old_path_missing", [False, True])
@pytest.mark.parametrize("release_old_first", [False, True])
def test_picker_keeps_newest_directory_response(
    workbench: Workbench,
    delayed_directories: DelayedDirectories,
    old_path_missing: bool,
    release_old_first: bool,
) -> None:
    page = workbench.page
    older, newer = workbench.root / "older", workbench.root / "newer"
    if not old_path_missing:
        older.mkdir()
    newer.mkdir()
    _choose(page, "grid")
    _browse_output(page)
    delayed_directories.wait_for(1)
    delayed_directories.release(0)
    _request_directory(page, older)
    delayed_directories.wait_for(2)
    _request_directory(page, newer)
    delayed_directories.wait_for(3)
    _expect(page.locator("#file-use-path")).to_be_disabled()
    _expect(page.locator("#file-new-folder")).to_be_disabled()
    _expect(page.locator("#file-parent")).to_be_disabled()
    if release_old_first:
        delayed_directories.release(1)
        _expect(page.locator("#file-use-path")).to_be_disabled()
        _expect(page.locator("#file-entries")).to_contain_text("Loading local paths")
        delayed_directories.release(2)
    else:
        delayed_directories.release(2)
        delayed_directories.release(1)
    _expect(page.locator("#file-current-path")).to_have_value(str(newer))
    _expect(page.locator("#file-entries .form-errors")).to_have_count(0)
    _expect(page.locator("#file-use-path")).to_be_enabled()
    page.locator("#output-file-name").fill("review.mp4")
    page.locator("#file-use-path").click()
    _expect(page.locator("#field-output")).to_have_value(str(newer / "review.mp4"))
    assert not workbench.calls


@pytest.mark.parametrize("close_action", ["cancel", "escape", "close"])
def test_picker_ignores_response_from_an_earlier_dialog(
    workbench: Workbench,
    delayed_directories: DelayedDirectories,
    close_action: str,
) -> None:
    page = workbench.page
    newer = workbench.root / "newer"
    newer.mkdir()
    _choose(page, "grid")
    _browse_output(page)
    delayed_directories.wait_for(1)
    if close_action == "escape":
        page.keyboard.press("Escape")
    else:
        page.locator(
            "#file-cancel" if close_action == "cancel" else "#file-dialog-close"
        ).click()
    _expect(page.locator("#file-dialog")).not_to_be_visible()
    _browse_output(page)
    delayed_directories.wait_for(2)
    delayed_directories.release(1)
    _request_directory(page, newer)
    delayed_directories.wait_for(3)
    delayed_directories.release(2)
    delayed_directories.release(0)
    _expect(page.locator("#file-current-path")).to_have_value(str(newer))
    page.locator("#output-file-name").fill("review.mp4")
    page.locator("#file-use-path").click()
    _expect(page.locator("#field-output")).to_have_value(str(newer / "review.mp4"))
    assert not workbench.calls


def test_failed_picker_navigation_cannot_use_the_previous_directory(
    workbench: Workbench, delayed_directories: DelayedDirectories
) -> None:
    page = workbench.page
    _choose(page, "grid")
    _browse_output(page)
    delayed_directories.wait_for(1)
    delayed_directories.release(0)
    page.locator("#output-file-name").fill("review.mp4")
    _expect(page.locator("#file-use-path")).to_be_enabled()
    _request_directory(page, workbench.root / "missing")
    delayed_directories.wait_for(2)
    delayed_directories.release(1)
    _expect(page.locator("#file-entries")).to_contain_text("directory does not exist")
    _expect(page.locator("#file-use-path")).to_be_disabled()
    _expect(page.locator("#file-new-folder")).to_be_disabled()
    page.evaluate(
        "document.querySelector('#file-use-path').dispatchEvent(new MouseEvent('click'))"
    )
    _expect(page.locator("#field-output")).to_have_value("")
    _request_directory(page, workbench.root)
    delayed_directories.wait_for(3)
    delayed_directories.release(2)
    _expect(page.locator("#file-use-path")).to_be_enabled()
    page.locator("#file-use-path").click()
    _expect(page.locator("#field-output")).to_have_value(
        str(workbench.root / "review.mp4")
    )
    assert not workbench.calls


def test_old_folder_creation_does_not_refresh_a_reopened_picker(
    workbench: Workbench, delayed_directories: DelayedDirectories
) -> None:
    page = workbench.page
    destination = workbench.root / "destination"
    destination.mkdir()
    pending: list[tuple[Any, Any]] = []

    def hold_creation(route: Any) -> None:
        pending.append((route, route.fetch(timeout=8_000)))
        page.evaluate("window.__flowmpegTestCreationHeld = true")

    _choose(page, "grid")
    _browse_output(page)
    delayed_directories.wait_for(1)
    delayed_directories.release(0)
    page.route("**/api/directories", hold_creation)
    try:
        page.once("dialog", lambda dialog: dialog.accept("created"))
        page.locator("#file-new-folder").click()
        page.wait_for_function("() => window.__flowmpegTestCreationHeld === true")
        page.locator("#file-cancel").click()
        _browse_output(page)
        delayed_directories.wait_for(2)
        delayed_directories.release(1)
        _request_directory(page, destination)
        delayed_directories.wait_for(3)
        delayed_directories.release(2)
        route, response = pending.pop()
        with page.expect_response(
            lambda received: received.request == route.request
        ) as received:
            route.fulfill(response=response)
        received.value.finished()
        response.dispose()
        page.evaluate("() => new Promise(requestAnimationFrame)")
        assert (workbench.root / "created").is_dir()
        assert len(delayed_directories.requests) == 3
        _expect(page.locator("#file-current-path")).to_have_value(str(destination))
        _expect(page.locator("#file-use-path")).to_be_enabled()
    finally:
        for route, response in pending:
            with suppress(Exception):
                route.abort()
            with suppress(Exception):
                response.dispose()
        page.unroute("**/api/directories", hold_creation)
    assert not workbench.calls


@pytest.mark.parametrize("error_name", ["SecurityError", "QuotaExceededError", "Error"])
def test_storage_write_failures_keep_preferences_usable_in_the_current_tab(
    workbench: Workbench, error_name: str
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.evaluate(
        """name => {
            Storage.prototype.setItem = function() {
                throw name === 'Error' ? new Error('Storage failed')
                    : new DOMException('Storage denied', name);
            };
        }""",
        error_name,
    )
    page.locator("#theme-select").select_option("dark")
    _expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    _expect(page.locator("#preferences-status")).to_contain_text("Unsaved changes")
    page.locator("#favorite-button").click()
    _expect(page.locator("#favorite-button")).to_have_text("Remove favorite")
    _expect(page.locator("#preferences-status")).to_contain_text("Unsaved changes")
    page.once("dialog", lambda dialog: dialog.accept("This tab"))
    page.locator("#save-preset").click()
    _expect(page.locator("#toast-region")).to_contain_text(
        "Preset added in this tab only"
    )
    preset_id = page.locator("#preset-select option").last.get_attribute("value")
    assert preset_id
    page.locator("#field-output").fill("changed.mp4")
    page.locator("#preset-select").select_option(preset_id)
    _expect(page.locator("#field-output")).to_have_value(
        str(workbench.root / "review.mp4")
    )
    with page.expect_download() as download:
        page.locator("#export-presets").click()
    exported = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    assert len(exported) == 1
    assert exported[0]["name"] == "This tab"
    page.locator("#delete-preset").click()
    _expect(page.locator("#preset-select option")).to_have_count(1)
    _expect(page.locator("#toast-region")).to_contain_text(
        "Preset removed in this tab only"
    )
    _import_presets(page, exported)
    _expect(page.locator("#preset-select option")).to_have_count(2)
    _expect(page.locator("#preferences-status")).to_contain_text(
        "may be lost on reload"
    )
    assert "Preset saved" not in page.locator("#toast-region").inner_text()
    assert "Favorite saved" not in page.locator("#toast-region").inner_text()
    page.reload()
    _expect(page.locator("#connection-status")).to_contain_text("Ready, version")
    _expect(page.locator("#theme-select")).to_have_value("system")
    _expect(page.locator("html")).not_to_have_attribute("data-theme", "dark")
    _expect(page.locator("#favorite-button")).to_have_text("Save favorite")
    _expect(page.locator("#preset-select option")).to_have_count(1)
    _fill_media(workbench)
    page.locator("#preview-button").click()
    _expect(page.locator("#command-preview")).to_contain_text("remove-audio")
    assert not workbench.calls


def test_successful_storage_write_does_not_hide_another_unsaved_preference(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    page.evaluate(
        """() => {
            window.__flowmpegOriginalSetItem = Storage.prototype.setItem;
            Storage.prototype.setItem = function(key, value) {
                if (key === 'flowmpeg-theme') {
                    throw new DOMException('Storage full', 'QuotaExceededError');
                }
                window.__flowmpegOriginalSetItem.call(this, key, value);
            };
        }"""
    )
    page.locator("#theme-select").select_option("dark")
    page.locator("#favorite-button").click()
    _expect(page.locator("#favorite-button")).to_have_text("Remove favorite")
    _expect(page.locator("#preferences-status")).to_contain_text("Unsaved changes")
    page.evaluate(
        "() => { Storage.prototype.setItem = window.__flowmpegOriginalSetItem; }"
    )
    page.locator("#theme-select").select_option("light")
    _expect(page.locator("#preferences-status")).to_have_text(
        "Preferences saved in this browser."
    )
    page.reload()
    _expect(page.locator("html")).to_have_attribute("data-theme", "light")
    _expect(page.locator("#favorite-button")).to_have_text("Remove favorite")
    assert not workbench.calls


def test_failed_file_preference_save_does_not_fall_back_to_browser_storage(
    workbench: Workbench,
) -> None:
    page = workbench.page
    writes: list[dict[str, Any]] = []

    def file_preferences(route: Any) -> None:
        if route.request.method == "GET":
            route.fulfill(
                content_type="application/json",
                body=json.dumps(
                    {
                        "enabled": True,
                        "values": {"theme": "system", "favorites": [], "presets": []},
                        "warning": None,
                    }
                ),
            )
        else:
            writes.append(route.request.post_data_json)
            route.fulfill(
                status=503,
                content_type="application/json",
                body=json.dumps({"message": "The local preference file is read-only"}),
            )

    page.route("**/api/preferences", file_preferences)
    page.reload()
    _expect(page.locator("#connection-status")).to_contain_text("Ready, version")
    _choose(page, "remove-audio")
    page.evaluate(
        """() => {
            window.__flowmpegBrowserWrites = 0;
            Storage.prototype.setItem = function() {
                window.__flowmpegBrowserWrites += 1;
                throw new Error('The file backend must not write browser storage');
            };
        }"""
    )
    page.locator("#theme-select").select_option("dark")
    page.locator("#favorite-button").click()
    page.once("dialog", lambda dialog: dialog.accept("Unsaved file preset"))
    page.locator("#save-preset").click()
    _expect(page.locator("#preferences-status")).to_contain_text(
        "Preferences were not saved"
    )
    _expect(page.locator("#preferences-status")).to_contain_text("read-only")
    _expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    _expect(page.locator("#favorite-button")).to_have_text("Remove favorite")
    _expect(page.locator("#preset-select option")).to_have_count(2)
    assert page.evaluate("window.__flowmpegBrowserWrites") == 0
    assert page.context.storage_state()["origins"] == []
    assert len(writes) == 3
    assert not workbench.calls


@pytest.mark.parametrize("edge", [" ", "\t", "\u00a0"])
def test_multi_input_paths_keep_edge_whitespace_through_presets_and_run(
    workbench: Workbench, edge: str
) -> None:
    page = workbench.page
    paths = [f"{edge}camera one.mov{edge}", f"tape.mov{edge}"]
    _choose(page, "grid")
    page.locator("#field-sources").fill("\n" + "\r\n".join(paths) + "\n")
    page.locator("#field-output").fill(str(workbench.root / "review.mp4"))
    with page.expect_request("**/api/preview") as request:
        page.locator("#preview-button").click()
    assert request.value.post_data_json["values"]["sources"] == paths
    _expect(page.locator("#copy-command")).to_be_enabled()
    page.once("dialog", lambda dialog: dialog.accept("Exact archive paths"))
    page.locator("#save-preset").click()
    with page.expect_download() as download:
        page.locator("#export-presets").click()
    exported = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    assert exported[0]["values"]["sources"] == paths
    page.locator("#field-sources").fill("different.mov")
    page.locator("#preset-select").select_option(label="Exact archive paths")
    _expect(page.locator("#field-sources")).to_have_value("\n".join(paths))
    page.locator("#run-button").click()
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "succeeded")
    assert workbench.calls[0][1:3] == tuple(paths)


def test_picker_keeps_exact_multi_input_paths(workbench: Workbench) -> None:
    page = workbench.page
    paths = [str(workbench.root / " camera.mov "), str(workbench.root / "tape.mov ")]

    def listing(route: Any) -> None:
        route.fulfill(
            content_type="application/json",
            body=json.dumps(
                {
                    "path": str(workbench.root),
                    "parent": None,
                    "truncated": False,
                    "entries": [
                        {
                            "name": f"Clip {index}",
                            "path": path,
                            "directory": False,
                            "size": 1,
                        }
                        for index, path in enumerate(paths)
                    ],
                }
            ),
        )

    page.route("**/api/files", listing)
    _choose(page, "grid")
    page.locator(".path-control").filter(
        has=page.locator("#field-sources")
    ).get_by_role("button", name="Browse").click()
    for index in range(2):
        page.locator(".file-entry").nth(index).click()
    page.locator("#file-use-path").click()
    page.locator("#field-output").fill(str(workbench.root / "review.mp4"))
    with page.expect_request("**/api/preview") as request:
        page.locator("#preview-button").click()
    assert request.value.post_data_json["values"]["sources"] == paths
    assert not workbench.calls


def test_nonpath_multi_value_options_still_trim_lines(workbench: Workbench) -> None:
    page = workbench.page
    _choose(page, "package-hls")
    _fill_media(workbench)
    control = page.locator("#field-renditions")
    if not control.is_visible():
        page.locator("#advanced-section summary").click()
    control.fill("  sd:640:360:800  \n\t hd:1280:720:2500 \t\n\n")
    with page.expect_request("**/api/preview") as request:
        page.locator("#preview-button").click()
    assert request.value.post_data_json["values"]["renditions"] == [
        "sd:640:360:800",
        "hd:1280:720:2500",
    ]
    assert not workbench.calls


def _upload_preset_bytes(page: Any, payload: bytes) -> None:
    with page.expect_file_chooser() as chooser:
        page.locator("#import-presets").click()
    chooser.value.set_files(
        {
            "name": "presets.json",
            "mimeType": "application/json",
            "buffer": payload,
        }
    )


def _exported_presets(page: Any) -> list[dict[str, Any]]:
    with page.expect_download() as download:
        page.locator("#export-presets").click()
    values = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    assert isinstance(values, list)
    assert all(isinstance(value, dict) for value in values)
    return values


def _wait_for_preset_save(workbench: Workbench) -> None:
    if workbench.preferences is not None:
        _expect(workbench.page.locator("#preferences-status")).to_have_text(
            "Preferences saved on this computer."
        )


@pytest.mark.parametrize("workbench", [False, True], indirect=True)
@pytest.mark.parametrize("invalid", ["nested", "long-field", "bytes", "infinite"])
def test_rejected_import_keeps_presets_and_later_saves_work(
    workbench: Workbench, invalid: str
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    original = [
        {
            "id": "saved",
            "name": "Saved review",
            "command": "remove-audio",
            "values": {"source": "lecture.mov", "output": "muted.mp4"},
        }
    ]
    _import_presets(page, original)
    _wait_for_preset_save(workbench)
    before = workbench.preferences.path.read_bytes() if workbench.preferences else None
    bad_choices: dict[str, dict[str, Any]] = {
        "nested": {"source": {"nested": True}},
        "long-field": {"source": "x" * 4097},
        "bytes": {str(index): "\u00e9" * 4000 for index in range(3)},
        "infinite": {"factor": "OVERFLOW_NUMBER"},
    }
    bad_values = bad_choices[invalid]
    incoming = [
        {
            "id": "valid",
            "name": "Valid incoming",
            "command": "remove-audio",
            "values": {},
        },
        {
            "id": "bad",
            "name": "Bad incoming",
            "command": "remove-audio",
            "values": bad_values,
        },
    ]
    payload = (
        json.dumps(incoming, ensure_ascii=False)
        .replace('"OVERFLOW_NUMBER"', "1e999")
        .encode()
    )
    _upload_preset_bytes(page, payload)
    _expect(page.locator("#toast-region")).to_contain_text("Existing presets were kept")
    _expect(page.locator("#import-presets")).to_be_enabled()
    assert _exported_presets(page) == original
    _expect(page.locator("#field-output")).to_have_value(
        str(workbench.root / "review.mp4")
    )
    if workbench.preferences is not None:
        assert workbench.preferences.path.read_bytes() == before
    page.locator("#theme-select").select_option("dark")
    page.locator("#favorite-button").click()
    _wait_for_preset_save(workbench)
    if workbench.preferences is not None:
        assert workbench.preferences.values["presets"] == original
        assert workbench.preferences.values["theme"] == "dark"
        assert "remove-audio" in workbench.preferences.values["favorites"]
    else:
        assert (
            page.evaluate("JSON.parse(localStorage.getItem('flowmpeg-presets'))")
            == original
        )
        assert page.evaluate("localStorage.getItem('flowmpeg-theme')") == "dark"
    assert not workbench.calls


@pytest.mark.parametrize("workbench", [False, True], indirect=True)
def test_import_and_new_preset_respect_the_merged_count_limit(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    original = [
        {
            "id": str(index),
            "name": f"Review {index}",
            "command": "remove-audio",
            "values": {},
        }
        for index in range(100)
    ]
    _import_presets(page, original)
    _wait_for_preset_save(workbench)
    incoming = [
        {"id": "overflow", "name": "Overflow", "command": "remove-audio", "values": {}}
    ]
    _upload_preset_bytes(page, json.dumps(incoming).encode())
    _expect(page.locator("#toast-region")).to_contain_text("at most 100 presets")
    assert _exported_presets(page) == original
    page.once("dialog", lambda dialog: dialog.accept("One too many"))
    page.locator("#save-preset").click()
    _expect(page.locator("#toast-region")).to_contain_text("Preset was not added")
    assert _exported_presets(page) == original
    replacement = {**original[0], "name": "Revised review"}
    _import_presets(page, [replacement])
    _wait_for_preset_save(workbench)
    assert _exported_presets(page) == [replacement, *original[1:]]
    assert not workbench.calls


def test_raw_preset_file_limit_is_checked_before_reading(workbench: Workbench) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    page.evaluate("""() => {
        window.__presetFileReads = 0;
        File.prototype.text = async function() {
            window.__presetFileReads += 1;
            throw new Error('Oversized file must not be read');
        };
    }""")
    _upload_preset_bytes(page, b" " * 1_048_577)
    _expect(page.locator("#toast-region")).to_contain_text("cannot exceed 1 MiB")
    assert page.evaluate("window.__presetFileReads") == 0
    _expect(page.locator("#preset-select option")).to_have_count(1)
    assert not workbench.calls


@pytest.mark.parametrize("change", ["theme", "favorite", "preset"])
def test_import_does_not_overwrite_preferences_changed_during_validation(
    workbench: Workbench, change: str
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    original = [
        {"id": "saved", "name": "Saved review", "command": "remove-audio", "values": {}}
    ]
    _import_presets(page, original)
    pending: list[tuple[Any, Any]] = []
    released: set[int] = set()
    page.evaluate("window.__presetChecks = 0")

    def hold(route: Any) -> None:
        pending.append((route, route.fetch(timeout=8_000)))
        page.evaluate("count => { window.__presetChecks = count; }", len(pending))

    def wait_for(count: int) -> None:
        page.wait_for_function("count => window.__presetChecks === count", arg=count)

    def release(index: int) -> None:
        route, response = pending[index]
        route.fulfill(response=response)
        response.dispose()
        released.add(index)

    page.route("**/api/preferences/validate", hold)
    try:
        incoming = [
            {
                "id": "incoming",
                "name": "Incoming",
                "command": "remove-audio",
                "values": {},
            }
        ]
        _upload_preset_bytes(page, json.dumps(incoming).encode())
        wait_for(1)
        release(0)
        wait_for(2)
        if change == "theme":
            page.locator("#theme-select").select_option("dark")
        elif change == "favorite":
            page.locator("#favorite-button").click()
        else:
            page.once("dialog", lambda dialog: dialog.accept("New saved review"))
            page.locator("#save-preset").click()
            wait_for(3)
            release(2)
            _expect(page.locator("#preset-select option")).to_have_count(3)
        release(1)
        _expect(page.locator("#toast-region")).to_contain_text(
            "Preferences changed while checking"
        )
        exported = _exported_presets(page)
        assert not any(preset["id"] == "incoming" for preset in exported)
        assert exported[0] == original[0]
        if change == "preset":
            assert len(exported) == 2 and exported[1]["name"] == "New saved review"
        else:
            assert exported == original
    finally:
        for index, (route, response) in enumerate(pending):
            if index not in released:
                with suppress(Exception):
                    route.abort()
                response.dispose()
        page.unroute("**/api/preferences/validate", hold)
    assert not workbench.calls


def test_unavailable_preset_validation_does_not_replace_existing_presets(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    original = [
        {"id": "saved", "name": "Saved", "command": "remove-audio", "values": {}}
    ]
    _import_presets(page, original)
    page.route(
        "**/api/preferences/validate",
        lambda route: route.fulfill(
            status=503,
            content_type="application/json",
            body=json.dumps({"message": "Unavailable"}),
        ),
    )
    _upload_preset_bytes(page, json.dumps(original).encode())
    _expect(page.locator("#toast-region")).to_contain_text(
        "could not be read or checked"
    )
    assert _exported_presets(page) == original
    _expect(page.locator("#import-presets")).to_be_enabled()
    assert not workbench.calls


def test_import_skips_valid_unknown_commands_but_rejects_malformed_ones(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    known = {"id": "saved", "name": "Saved", "command": "remove-audio", "values": {}}
    unknown = {
        "id": "future",
        "name": "Future",
        "command": "future-command",
        "values": {},
    }
    _upload_preset_bytes(page, json.dumps([known, unknown]).encode())
    _expect(page.locator("#toast-region")).to_contain_text("1 presets imported")
    assert _exported_presets(page) == [known]
    _upload_preset_bytes(
        page,
        json.dumps(
            [
                {**known, "name": "Must not replace"},
                {**unknown, "values": {"source": {"nested": True}}},
            ]
        ).encode(),
    )
    _expect(page.locator("#toast-region")).to_contain_text("Existing presets were kept")
    assert _exported_presets(page) == [known]
    assert not workbench.calls


@dataclass
class DelayedJobLists:
    page: Any
    requests: list[tuple[Any, Any]]
    delivered: set[int]

    def wait_for(self, count: int) -> None:
        self.page.wait_for_function(
            "count => window.__flowmpegTestJobListCount >= count",
            arg=count,
            timeout=8_000,
        )

    def release(self, index: int, *, failure: bool = False) -> None:
        route, response = self.requests[index]
        with self.page.expect_response(
            lambda received: received.request == route.request
        ) as received:
            if failure:
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body=json.dumps({"message": "Earlier history failure"}),
                )
            else:
                route.fulfill(response=response)
        received.value.finished()
        response.dispose()
        self.delivered.add(index)
        self.page.evaluate("() => new Promise(requestAnimationFrame)")


@pytest.fixture
def delayed_job_lists(workbench: Workbench) -> Iterator[DelayedJobLists]:
    page = workbench.page
    pending = DelayedJobLists(page, [], set())

    def hold(route: Any) -> None:
        if route.request.method != "GET":
            route.continue_()
            return
        pending.requests.append((route, route.fetch(timeout=8_000)))
        page.evaluate(
            "count => { window.__flowmpegTestJobListCount = count; }",
            len(pending.requests),
        )

    page.evaluate("window.__flowmpegTestJobListCount = 0")
    page.route("**/api/jobs", hold)
    try:
        yield pending
    finally:
        for index, (route, response) in enumerate(pending.requests):
            if index not in pending.delivered:
                with suppress(Exception):
                    route.abort()
                with suppress(Exception):
                    response.dispose()
        page.unroute("**/api/jobs", hold)


@pytest.mark.parametrize("failure", [False, True])
def test_old_job_list_cannot_restore_cleared_history_or_report_stale_errors(
    workbench: Workbench,
    delayed_job_lists: DelayedJobLists,
    failure: bool,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    workbench.release_jobs.clear()
    page.locator("#run-button").click()
    page.evaluate("void loadJobs()")
    delayed_job_lists.wait_for(1)
    delayed_job_lists.release(0)
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "running")
    workbench.release_jobs.set()
    delayed_job_lists.wait_for(2)
    delayed_job_lists.release(1)
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "succeeded")
    page.evaluate("void loadJobs()")
    delayed_job_lists.wait_for(3)
    page.locator("#clear-jobs").click()
    delayed_job_lists.wait_for(4)
    delayed_job_lists.release(3)
    _expect(page.locator(".job-card")).to_have_count(0)
    delayed_job_lists.release(2, failure=failure)
    _expect(page.locator(".job-card")).to_have_count(0)
    _expect(page.locator("#toast-region")).not_to_contain_text(
        "Earlier history failure"
    )
    _expect(page.locator("#clear-jobs")).to_be_disabled()
    assert len(workbench.calls) == 1


def test_clear_history_keeps_new_jobs_and_their_completion_updates(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#run-button").click()
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "succeeded")
    pending: list[tuple[Any, Any]] = []

    def hold(route: Any) -> None:
        pending.append((route, route.fetch(timeout=8_000)))
        page.evaluate("window.__flowmpegTestClearHeld = true")

    page.route("**/api/jobs/clear", hold)
    try:
        page.locator("#clear-jobs").click()
        page.wait_for_function("() => window.__flowmpegTestClearHeld === true")
        workbench.release_jobs.clear()
        page.locator("#field-output").fill(str(workbench.root / "second-review.mp4"))
        page.locator("#run-button").click()
        second = page.locator(".job-card").filter(has_text="second-review.mp4")
        _expect(second).to_have_attribute("data-status", "running")
        workbench.release_jobs.set()
        _expect(second).to_have_attribute("data-status", "succeeded")
        _expect(page.locator("#clear-jobs")).to_be_disabled()
        route, response = pending.pop()
        with page.expect_response(lambda received: received.request == route.request):
            route.fulfill(response=response)
        response.dispose()
        _expect(second).to_have_attribute("data-status", "succeeded")
        _expect(page.locator(".job-card")).to_have_count(1)
        _expect(page.locator("#clear-jobs")).to_be_enabled()
        assert len(workbench.calls) == 2
    finally:
        for route, response in pending:
            with suppress(Exception):
                route.abort()
            response.dispose()
        page.unroute("**/api/jobs/clear", hold)


def test_old_running_job_list_cannot_replace_confirmed_cancellation(
    workbench: Workbench, delayed_job_lists: DelayedJobLists
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    workbench.release_jobs.clear()
    page.locator("#run-button").click()
    page.evaluate("void loadJobs()")
    delayed_job_lists.wait_for(1)
    delayed_job_lists.release(0)
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "running")
    page.evaluate("void loadJobs()")
    delayed_job_lists.wait_for(2)
    page.get_by_role("button", name="Cancel job", exact=True).click()
    delayed_job_lists.wait_for(3)
    delayed_job_lists.release(2)
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "cancelled")
    delayed_job_lists.release(1)
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "cancelled")
    _expect(page.get_by_role("button", name="Cancel job", exact=True)).to_have_count(0)
    assert len(workbench.calls) == 1


def test_delayed_accepted_job_does_not_replace_a_completed_snapshot(
    workbench: Workbench,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    workbench.release_jobs.clear()
    workbench.release_response.clear()
    page.locator("#run-button").click()
    assert workbench.submission_seen.wait(3)
    workbench.release_jobs.set()
    page.evaluate("void loadJobs()")
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "succeeded")
    workbench.release_response.set()
    _expect(page.locator("#run-button")).to_be_enabled()
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "succeeded")
    assert len(workbench.calls) == 1


@dataclass
class DelayedSubmissions:
    page: Any
    requests: list[tuple[Any, Any]]
    delivered: set[int]

    def wait_for(self, count: int) -> None:
        self.page.wait_for_function(
            "count => window.__flowmpegTestSubmissionCount === count",
            arg=count,
            timeout=8_000,
        )

    def release(self, index: int, *, failure: str = "actual") -> None:
        route, response = self.requests[index]
        with self.page.expect_response(
            lambda received: received.request == route.request
        ) as received:
            if failure == "general":
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body=json.dumps({"message": "Worker capacity is unavailable"}),
                )
            elif failure == "mixed":
                payload = response.json()
                payload["issues"].append(
                    {"message": "Worker capacity is unavailable", "field": None}
                )
                route.fulfill(response=response, json=payload)
            else:
                route.fulfill(response=response)
        received.value.finished()
        response.dispose()
        self.delivered.add(index)
        self.page.evaluate("() => new Promise(requestAnimationFrame)")


@pytest.fixture
def delayed_submissions(workbench: Workbench) -> Iterator[DelayedSubmissions]:
    page = workbench.page
    pending = DelayedSubmissions(page, [], set())

    def hold(route: Any) -> None:
        if route.request.method != "POST":
            route.continue_()
            return
        pending.requests.append((route, route.fetch(timeout=8_000)))
        page.evaluate(
            "count => { window.__flowmpegTestSubmissionCount = count; }",
            len(pending.requests),
        )

    page.evaluate("window.__flowmpegTestSubmissionCount = 0")
    page.route("**/api/jobs", hold)
    try:
        yield pending
    finally:
        for index, (route, response) in enumerate(pending.requests):
            if index not in pending.delivered:
                with suppress(Exception):
                    route.abort()
                with suppress(Exception):
                    response.dispose()
        page.unroute("**/api/jobs", hold)


@pytest.mark.parametrize("change", ["original", "edited", "switched"])
@pytest.mark.parametrize("failure", ["actual", "general", "mixed"])
def test_submission_errors_belong_to_the_original_form(
    workbench: Workbench,
    delayed_submissions: DelayedSubmissions,
    change: str,
    failure: str,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill("--bad-input")
    page.locator("#run-button").click()
    delayed_submissions.wait_for(1)
    _expect(page.locator("#run-button")).to_be_disabled()
    _expect(page.locator("#preview-button")).to_be_enabled()
    _expect(page.locator("#field-source")).to_be_enabled()
    _expect(page.locator("#cancel-submission")).to_be_visible()
    if change == "switched":
        _choose(page, "probe")
    expected_source = "--bad-input"
    if change != "original":
        expected_source = str(workbench.root / "current-valid.mov")
        page.locator("#field-source").fill(expected_source)
        page.locator("#cancel-submission").click()
        _expect(page.locator("#cancel-submission")).to_be_disabled()
    delayed_submissions.release(0, failure=failure)
    if change == "original" and failure != "general":
        _expect(page.locator("#form-errors")).to_be_visible()
        _expect(page.locator("#field-source")).to_have_attribute("aria-invalid", "true")
    else:
        _expect(page.locator("#form-errors")).to_be_hidden()
        _expect(page.locator("#field-source")).not_to_have_attribute(
            "aria-invalid", "true"
        )
    if change != "original" or failure != "actual":
        _expect(page.locator("#toast-region")).to_contain_text(
            "Could not start remove-audio:"
        )
    if failure in {"general", "mixed"}:
        _expect(page.locator("#toast-region")).to_contain_text(
            "Worker capacity is unavailable"
        )
    _expect(page.locator("#field-source")).to_have_value(expected_source)
    _expect(page.locator("#field-source")).to_be_enabled()
    _expect(page.locator("#run-button")).to_be_enabled()
    _expect(page.locator("#cancel-submission")).to_be_hidden()
    _expect(page.locator(".job-card")).to_have_count(0)
    assert len(delayed_submissions.requests) == 1
    assert not workbench.calls


def test_stale_submission_failure_preserves_new_preview_errors(
    workbench: Workbench, delayed_submissions: DelayedSubmissions
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill("--bad-input")
    page.locator("#run-button").click()
    delayed_submissions.wait_for(1)
    page.locator("#field-source").fill(str(workbench.root / "fixed.mov"))
    page.route(
        "**/api/preview",
        lambda route: route.fulfill(
            status=422,
            content_type="application/json",
            body=json.dumps(
                {
                    "issues": [
                        {
                            "message": "The current destination needs attention",
                            "field": "output",
                        }
                    ]
                }
            ),
        ),
    )
    page.locator("#preview-button").click()
    _expect(page.locator("#form-errors")).to_have_text(
        "The current destination needs attention"
    )
    delayed_submissions.release(0)
    _expect(page.locator("#form-errors")).to_have_text(
        "The current destination needs attention"
    )
    _expect(page.locator("#field-output")).to_have_attribute("aria-invalid", "true")
    _expect(page.locator("#field-source")).not_to_have_attribute("aria-invalid", "true")
    _expect(page.locator("#toast-region")).to_contain_text(
        "Could not start remove-audio:"
    )
    _expect(page.locator("#run-button")).to_be_enabled()
    assert not workbench.calls


@pytest.mark.parametrize("cancel", [False, True])
def test_editing_a_pending_submission_keeps_accepted_job_and_cancellation(
    workbench: Workbench,
    delayed_submissions: DelayedSubmissions,
    cancel: bool,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    workbench.release_jobs.clear()
    page.locator("#run-button").click()
    delayed_submissions.wait_for(1)
    page.locator("#field-source").fill(str(workbench.root / "next.mov"))
    page.locator("#field-output").fill(str(workbench.root / "next-review.mp4"))
    if cancel:
        page.locator("#cancel-submission").click()
    delayed_submissions.release(0)
    _expect(page.locator(".job-card")).to_have_attribute(
        "data-status", "cancelled" if cancel else "running"
    )
    _expect(page.locator(".job-card")).to_contain_text("lecture.mov")
    _expect(page.locator(".job-card")).to_contain_text("review.mp4")
    _expect(page.locator(".job-card")).not_to_contain_text("next.mov")
    _expect(page.locator(".job-card")).not_to_contain_text("next-review.mp4")
    _expect(page.locator("#field-source")).to_have_value(
        str(workbench.root / "next.mov")
    )
    _expect(page.locator("#form-errors")).to_be_hidden()
    _expect(page.locator("#run-button")).to_be_enabled()
    _expect(page.locator("#cancel-submission")).to_be_hidden()
    assert len(workbench.calls) == 1


@pytest.mark.parametrize("switch_command", [False, True])
def test_cancelled_rejected_submission_does_not_cancel_the_next_job(
    workbench: Workbench,
    delayed_submissions: DelayedSubmissions,
    switch_command: bool,
) -> None:
    page = workbench.page
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.locator("#field-source").fill("--bad-input")
    page.locator("#run-button").click()
    delayed_submissions.wait_for(1)
    if switch_command:
        _choose(page, "probe")
    page.locator("#field-source").fill(str(workbench.root / "fixed.mov"))
    page.locator("#cancel-submission").click()
    delayed_submissions.release(0)
    _expect(page.locator("#run-button")).to_be_enabled()
    workbench.release_jobs.clear()
    page.locator("#run-button").click()
    delayed_submissions.wait_for(2)
    delayed_submissions.release(1)
    _expect(page.locator(".job-card")).to_have_attribute("data-status", "running")
    _expect(page.locator(".job-card")).to_contain_text("fixed.mov")
    _expect(page.locator(".job-card")).not_to_contain_text("--bad-input")
    _expect(page.locator("#cancel-submission")).to_be_hidden()
    _expect(page.locator("#run-button")).to_be_enabled()
    assert len(workbench.calls) == 1
    assert workbench.calls[0][0] == ("probe" if switch_command else "remove-audio")


@pytest.mark.parametrize("shortcut", ["Control+Enter", "Meta+Enter"])
@pytest.mark.parametrize("pending_submission", [False, True])
def test_output_picker_keeps_command_shortcuts_local_until_closed(
    workbench: Workbench,
    delayed_submissions: DelayedSubmissions,
    shortcut: str,
    pending_submission: bool,
) -> None:
    page = workbench.page
    actions: list[str] = []
    page.on(
        "request",
        lambda request: (
            actions.append(request.url)
            if request.method == "POST"
            and request.url.endswith(("/api/jobs", "/api/preview"))
            else None
        ),
    )
    _choose(page, "remove-audio")
    _fill_media(workbench)
    if pending_submission:
        workbench.release_jobs.clear()
        page.locator("#run-button").click()
        delayed_submissions.wait_for(1)
    _browse_output(page)
    _expect(page.locator("#file-current-path")).to_have_value(str(workbench.root))
    page.locator("#output-file-name").fill("picked-review.mp4")
    previous_preview = page.locator("#command-preview").inner_text()
    page.keyboard.press(shortcut)
    page.evaluate("() => new Promise(requestAnimationFrame)")
    _expect(page.locator("#file-dialog")).to_be_visible()
    _expect(page.locator("#field-output")).to_have_value(
        str(workbench.root / "review.mp4")
    )
    _expect(page.locator("#command-preview")).to_have_text(previous_preview)
    assert len(actions) == int(pending_submission)
    assert len(workbench.calls) == int(pending_submission)
    page.locator("#file-use-path").focus()
    page.keyboard.press("Enter")
    _expect(page.locator("#file-dialog")).not_to_be_visible()
    _expect(page.locator("#field-output")).to_have_value(
        str(workbench.root / "picked-review.mp4")
    )
    page.keyboard.press(shortcut)
    if pending_submission:
        _expect(page.locator("#command-preview")).to_contain_text("picked-review.mp4")
        assert len(actions) == 2 and actions[-1].endswith("/api/preview")
        page.locator("#cancel-submission").click()
        delayed_submissions.release(0)
        _expect(page.locator(".job-card")).to_have_attribute("data-status", "cancelled")
        _expect(page.locator(".job-card")).not_to_contain_text("picked-review.mp4")
    else:
        delayed_submissions.wait_for(1)
        delayed_submissions.release(0)
        _expect(page.locator(".job-card")).to_have_attribute("data-status", "succeeded")
        _expect(page.locator(".job-card")).to_contain_text("picked-review.mp4")
        assert len(actions) == 1 and actions[0].endswith("/api/jobs")
    assert len(workbench.calls) == 1


@pytest.mark.parametrize("shortcut", ["Control+Enter", "Meta+Enter"])
@pytest.mark.parametrize("picker", ["input-file", "input-files", "output-directory"])
def test_other_path_pickers_keep_shortcuts_and_escape_inside_the_dialog(
    workbench: Workbench, shortcut: str, picker: str
) -> None:
    page = workbench.page
    actions: list[str] = []
    page.on(
        "request",
        lambda request: (
            actions.append(request.url)
            if request.method == "POST"
            and request.url.endswith(("/api/jobs", "/api/preview"))
            else None
        ),
    )
    if picker == "input-files":
        _choose(page, "grid")
        page.locator("#field-sources").fill("camera-a.mov\ncamera-b.mov")
        page.locator("#field-output").fill("grid.mp4")
        field = "sources"
    elif picker == "output-directory":
        _choose(page, "extract-frames")
        page.locator("#field-source").fill("lecture.mov")
        page.locator("#field-output").fill("review-frames")
        field = "output"
    else:
        _choose(page, "remove-audio")
        _fill_media(workbench)
        field = "source"
    page.locator(".path-control").filter(
        has=page.locator(f"#field-{field}")
    ).get_by_role("button", name="Browse").click()
    _expect(page.locator("#file-current-path")).to_have_value(str(workbench.root))
    page.locator("#file-current-path").focus()
    page.keyboard.press(shortcut)
    _expect(page.locator("#file-use-path")).to_be_enabled()
    page.evaluate("() => new Promise(requestAnimationFrame)")
    _expect(page.locator("#file-dialog")).to_be_visible()
    assert not actions
    page.keyboard.press("Escape")
    _expect(page.locator("#file-dialog")).not_to_be_visible()
    _expect(page.locator("#command-title")).to_be_visible()
    assert not workbench.calls


def test_picker_does_not_consume_slash_search_or_break_normal_folder_enter(
    workbench: Workbench,
) -> None:
    page = workbench.page
    destination = workbench.root / "reviews"
    destination.mkdir()
    _choose(page, "remove-audio")
    _fill_media(workbench)
    _browse_output(page)
    _expect(page.locator("#file-current-path")).to_have_value(str(workbench.root))
    page.evaluate(
        """() => {
            window.__flowmpegTestSlashPrevented = null;
            window.addEventListener('keydown', event => {
                if (event.key === '/') {
                    window.__flowmpegTestSlashPrevented = event.defaultPrevented;
                }
            });
        }"""
    )
    page.locator("#file-cancel").focus()
    page.keyboard.press("/")
    _expect(page.locator("#file-cancel")).to_be_focused()
    assert page.evaluate("window.__flowmpegTestSlashPrevented") is False
    _expect(page.locator("#command-search")).to_have_value("remove-audio")
    page.locator("#file-current-path").fill(str(destination))
    page.keyboard.press("Enter")
    _expect(page.locator("#file-current-path")).to_have_value(str(destination))
    _expect(page.locator("#file-use-path")).to_be_enabled()
    page.keyboard.press("Escape")
    _expect(page.locator("#file-dialog")).not_to_be_visible()
    _expect(page.locator("#field-output")).to_have_value(
        str(workbench.root / "review.mp4")
    )
    page.locator("#command-preview").focus()
    page.keyboard.press("/")
    _expect(page.locator("#command-search")).to_be_focused()
    page.keyboard.press("Escape")
    _expect(page.locator("#command-search")).to_have_value("")
    assert not workbench.calls


@pytest.mark.parametrize("shortcut", ["Control+Enter", "Meta+Enter"])
def test_command_shortcuts_respect_other_open_dialogs(
    workbench: Workbench, shortcut: str
) -> None:
    page = workbench.page
    actions: list[str] = []
    page.on(
        "request",
        lambda request: (
            actions.append(request.url)
            if request.method == "POST"
            and request.url.endswith(("/api/jobs", "/api/preview"))
            else None
        ),
    )
    _choose(page, "remove-audio")
    _fill_media(workbench)
    page.evaluate(
        """() => {
            const dialog = document.createElement('dialog');
            dialog.id = 'notes-dialog';
            dialog.textContent = 'Review notes';
            dialog.append(document.createElement('input'));
            document.body.append(dialog);
            dialog.showModal();
        }"""
    )
    page.keyboard.press(shortcut)
    page.evaluate("() => new Promise(requestAnimationFrame)")
    _expect(page.locator("#notes-dialog")).to_be_visible()
    assert not actions
    page.keyboard.press("Escape")
    _expect(page.locator("#notes-dialog")).not_to_be_visible()
    assert not workbench.calls
