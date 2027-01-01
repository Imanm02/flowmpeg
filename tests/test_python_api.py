from __future__ import annotations

import runpy
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

import flowmpeg
from flowmpeg import shortcuts

_ROOT = Path(__file__).resolve().parents[1]


def test_generated_python_api_is_current() -> None:
    completed = subprocess.run(
        [sys.executable, "scripts/python_api.py", "--check"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr


def test_python_api_lists_every_public_export() -> None:
    text = (_ROOT / "docs" / "python-api.md").read_text(encoding="utf-8")
    for name in {*flowmpeg.__all__, *shortcuts.__all__}:
        assert f"[`{name}`](../src/flowmpeg/" in text


def test_api_generation_does_not_start_processes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_process(*args: object, **kwargs: object) -> None:
        pytest.fail("API indexing must not start a process")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    namespace = runpy.run_path(str(_ROOT / "scripts" / "python_api.py"))
    render = cast(Callable[[], str], namespace["render"])

    assert render() == render()
    assert "# Python API index" in render()
