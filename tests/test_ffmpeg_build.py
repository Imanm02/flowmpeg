from __future__ import annotations

import hashlib
import json
import re
import runpy
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).parents[1]


def test_ffmpeg_matrix_versions_match_reviewed_source_pins() -> None:
    pins = json.loads(
        (ROOT / "scripts" / "ffmpeg_versions.json").read_text(encoding="utf-8")
    )
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    row = next(line for line in workflow.splitlines() if "ffmpeg: [" in line)
    assert set(re.findall(r"'([0-9]+\.[0-9]+\.[0-9]+)'", row)) == set(pins)
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in pins.values())
    jobs = re.split(
        r"^  [a-z][a-z-]*:\n", workflow.split("\njobs:\n", 1)[1], flags=re.MULTILINE
    )[1:]
    assert jobs
    assert all(
        re.search(
            r"^    if: github\.event\.repository\.private == false$",
            job,
            re.MULTILINE,
        )
        for job in jobs
    )
    assert "upload-artifact" not in workflow and "actions/cache" not in workflow


def test_ffmpeg_build_description_needs_no_network_or_compiler() -> None:
    result = subprocess.run(
        (sys.executable, "scripts/build_ffmpeg.py", "8.0.4", "--describe"),
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    data = json.loads(result.stdout)
    assert data["version"] == "8.0.4"
    assert "--enable-libzimg" in data["flags"] and "--enable-libx265" in data["flags"]
    assert "--disable-doc" in data["flags"]


def test_ffmpeg_archive_hash_is_verified_before_extraction(tmp_path: Path) -> None:
    module = runpy.run_path(str(ROOT / "scripts" / "build_ffmpeg.py"))
    verify = cast(Callable[[Path, str], None], module["verify_archive"])
    archive = tmp_path / "source.tar.xz"
    archive.write_bytes(b"fixture bytes")
    verify(archive, hashlib.sha256(b"fixture bytes").hexdigest())
    with pytest.raises(ValueError, match="checksum"):
        verify(archive, "0" * 64)


def test_ffmpeg_source_build_rejects_unpinned_versions_and_corrupt_archives(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = runpy.run_path(str(ROOT / "scripts" / "build_ffmpeg.py"))
    build = cast(Callable[[str, Path | None], Path], module["build"])
    with pytest.raises(ValueError, match="pinned"):
        build("../invalid", None)
    archive = tmp_path / "corrupt.tar.xz"
    archive.write_bytes(b"not the reviewed archive")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: pytest.fail("No extraction or compiler")
    )
    with pytest.raises(ValueError, match="checksum"):
        build("8.0.4", archive)


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["README.md", "docs/quality.md", "ROADMAP.md"], False),
        (["src/flowmpeg/quality.py"], True),
        (["tests/test_quality.py"], True),
        (["examples/batches/jobs.json"], True),
        (["scripts/check_wheel.py"], True),
        (["pyproject.toml"], True),
        (["uv.lock"], True),
        ([".github/workflows/ci.yml"], True),
    ],
)
def test_documentation_only_changes_do_not_rebuild_native_binaries(
    paths: list[str], expected: bool
) -> None:
    module = runpy.run_path(str(ROOT / "scripts" / "ci_media_changes.py"))
    needs = cast(Callable[[list[str]], bool], module["needs_integration"])
    assert needs(paths) is expected


def test_unknown_git_base_still_runs_the_native_matrix() -> None:
    module = runpy.run_path(str(ROOT / "scripts" / "ci_media_changes.py"))
    changed = cast(Callable[[str, str], bool], module["changed"])
    assert changed("", "a" * 40)
    assert changed("0" * 40, "a" * 40)
