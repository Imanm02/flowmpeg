import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


def test_repository_content_scan_passes() -> None:
    completed = subprocess.run(
        (sys.executable, "scripts/content_scan.py"),
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout


@pytest.mark.parametrize("suffix", [".js", ".html", ".css"])
@pytest.mark.parametrize("issue", ["credential", "writing"])
def test_content_scan_includes_browser_asset_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    suffix: str,
    issue: str,
) -> None:
    spec = importlib.util.spec_from_file_location(
        "flowmpeg_content_scan_test", _ROOT / "scripts" / "content_scan.py"
    )
    assert spec is not None and spec.loader is not None
    scan = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scan)
    source = tmp_path / f"app{suffix}"
    source.write_text(
        "access_" + "token = '" + "ghp_" + "x" * 24 + "'"
        if issue == "credential"
        else "compre" + "hensive",
        encoding="utf-8",
    )
    monkeypatch.setattr(scan, "ROOT", tmp_path)
    monkeypatch.setattr(
        scan.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a[0], 0, source.name + "\n"),
    )
    assert scan.main() == 1
    output = capsys.readouterr().out
    assert source.name in output
    assert (
        "possible credential" if issue == "credential" else "prohibited writing term"
    ) in output
