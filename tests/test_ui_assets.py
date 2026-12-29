from flowmpeg.ui.assets import load_asset, render_index


def asset_text(name: str) -> str:
    asset = load_asset(name)

    assert asset is not None
    return asset.data.decode()


def test_ui_assets_load_from_the_installed_package() -> None:
    index = load_asset("index.html")
    script = load_asset("app.js")
    style = load_asset("app.css")

    assert index is not None and b"<!doctype html>" in index.data
    assert script is not None and script.content_type.startswith("text/javascript")
    assert style is not None and style.content_type.startswith("text/css")


def test_ui_exposes_pending_submission_cancellation() -> None:
    assert 'id="cancel-submission"' in asset_text("index.html")
    script = asset_text("app.js")
    assert "submission.cancelRequested" in script
    assert "await cancelJob(job.id, elements.cancelSubmission)" in script


def test_ui_asset_loader_rejects_unknown_paths() -> None:
    assert load_asset("../pyproject.toml") is None
    assert load_asset("missing.js") is None


def test_ui_index_receives_only_the_current_session_token() -> None:
    index = render_index("local-test-token")

    assert b'content="local-test-token"' in index.data
    assert b"__FLOWMPEG_SESSION_TOKEN__" not in index.data


def test_ui_index_has_semantic_command_and_activity_regions() -> None:
    index = render_index("local-test-token").data.decode()

    assert 'id="command-list"' in index
    assert 'id="command-form"' in index
    assert 'id="job-list"' in index
    assert 'aria-live="polite"' in index
    assert 'id="file-dialog"' in index


def test_ui_index_exposes_readiness_targets() -> None:
    index = render_index("local-test-token").data.decode()

    assert 'id="readiness-card"' in index
    assert 'id="ffmpeg-status"' in index
    assert 'id="ffprobe-status"' in index


def test_ui_script_loads_readiness_endpoint() -> None:
    script = asset_text("app.js")

    assert 'api("/api/readiness")' in script
    assert "renderReadiness(readiness)" in script


def test_ui_index_and_script_expose_command_examples() -> None:
    index = render_index("local-test-token").data.decode()
    script = asset_text("app.js")

    assert 'id="example-panel"' in index
    assert 'id="example-list"' in index
    assert "renderExamples(command)" in script
    assert "Example command copied." in script


def test_ui_index_and_script_expose_preset_files() -> None:
    index = render_index("local-test-token").data.decode()
    script = asset_text("app.js")

    assert 'id="export-presets"' in index
    assert 'id="import-presets"' in index
    assert 'id="preset-file"' in index
    assert "flowmpeg-presets.json" in script
    assert "Preset file could not be imported." in script


def test_ui_script_exposes_job_copy_actions() -> None:
    script = asset_text("app.js")

    assert "Copy command" in script
    assert "Job command copied." in script
    assert "Copy output" in script
    assert "Job output copied." in script


def test_ui_polling_removes_evicted_records_without_losing_new_submissions() -> None:
    script = asset_text("app.js")

    assert "const knownIds = new Set(state.jobs.keys());" in script
    assert "knownIds.delete(job.id);" in script
    assert "for (const jobId of knownIds)" in script
    assert "state.jobs.delete(jobId);" in script
