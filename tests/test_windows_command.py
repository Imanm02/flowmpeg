from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from flowmpeg import windows_command as command


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[str, int]]:
    values = {"Path": (r"C:\existing;%TOOLS%", 2)}
    monkeypatch.setattr(command, "_require_windows", lambda: None)
    monkeypatch.setattr(command, "_notify_environment", lambda: None)
    monkeypatch.setattr(command, "_read_value", values.get)

    def write(name: str, value: tuple[str, int] | None) -> None:
        if value is None:
            values.pop(name, None)
        else:
            values[name] = value

    monkeypatch.setattr(command, "_write_value", write)
    return values


def test_installer_preserves_existing_path_and_is_repeatable(
    tmp_path: Path,
    environment: dict[str, tuple[str, int]],
) -> None:
    root = tmp_path / "command bin"
    result = command.install_command(root)
    command.install_command(root)
    assert result.command.read_bytes() == command._COMMAND
    assert (root / "flowmpeg.ps1").read_bytes() == command._POWERSHELL_COMMAND
    assert environment["Path"] == (str(root) + r";C:\existing;%TOOLS%", 2)
    assert environment["FLOWMPEG_PYTHON"] == (str(Path(sys.executable).resolve()), 1)


def test_uninstall_keeps_new_path_entries_and_restores_python(
    tmp_path: Path,
    environment: dict[str, tuple[str, int]],
) -> None:
    environment["FLOWMPEG_PYTHON"] = (r"C:\previous\python.exe", 1)
    command.install_command(tmp_path)
    command.install_command(tmp_path)
    (tmp_path / "personal.txt").write_text("keep", encoding="utf-8")
    environment["Path"] = (environment["Path"][0] + r";C:\new", 2)
    command.uninstall_command(tmp_path)
    assert environment["Path"] == (r"C:\existing;%TOOLS%;C:\new", 2)
    assert environment["FLOWMPEG_PYTHON"] == (r"C:\previous\python.exe", 1)
    assert (tmp_path / "personal.txt").read_text(encoding="utf-8") == "keep"
    assert not (tmp_path / "flowmpeg.cmd").exists()
    assert not (tmp_path / "flowmpeg.ps1").exists()


def test_uninstall_preserves_a_later_python_setting(
    tmp_path: Path,
    environment: dict[str, tuple[str, int]],
) -> None:
    command.install_command(tmp_path)
    environment["FLOWMPEG_PYTHON"] = (r"C:\new\python.exe", 1)
    command.uninstall_command(tmp_path)
    assert environment["FLOWMPEG_PYTHON"] == (r"C:\new\python.exe", 1)


def test_installer_will_not_replace_an_unmanaged_command(
    tmp_path: Path,
    environment: dict[str, tuple[str, int]],
) -> None:
    existing = tmp_path / "flowmpeg.cmd"
    existing.write_text("personal command", encoding="utf-8")
    before = environment.copy()
    with pytest.raises(FileExistsError):
        command.install_command(tmp_path)
    assert environment == before
    assert existing.read_text(encoding="utf-8") == "personal command"


def test_failed_environment_write_restores_previous_values(
    tmp_path: Path,
    environment: dict[str, tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = environment.copy()
    original = command._write_value
    calls = 0

    def fail_once(name: str, value: tuple[str, int] | None) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise PermissionError("Environment write denied")
        original(name, value)

    monkeypatch.setattr(command, "_write_value", fail_once)
    with pytest.raises(PermissionError):
        command.install_command(tmp_path)
    assert environment == before


@pytest.mark.skipif(sys.platform != "win32", reason="CMD requires Windows")
@pytest.mark.parametrize("shell", ["cmd", "powershell"])
def test_shell_preserves_arguments_and_exit_status(tmp_path: Path, shell: str) -> None:
    root = tmp_path / "command space ü"
    root.mkdir()
    (root / "flowmpeg.cmd").write_bytes(command._COMMAND)
    (root / "flowmpeg.ps1").write_bytes(command._POWERSHELL_COMMAND)
    (tmp_path / "flowmpeg.py").write_text(
        "import json, sys\nprint(json.dumps(sys.argv[1:]))\n"
        "sys.exit(7 if '--exit-seven' in sys.argv else 0)\n",
        encoding="utf-8",
    )
    arguments = [
        "space name.mp4",
        "unicode-ü-文.mov",
        "a&b|c>out.mp4",
        "100%literal%.mov",
        "!bang!.mov",
        "--exit-seven",
    ]
    child_env = os.environ.copy()
    child_env.update({"FLOWMPEG_PYTHON": sys.executable, "PYTHONPATH": str(tmp_path)})
    child_env["PATH"] = str(root) + os.pathsep + child_env["PATH"]
    for index, value in enumerate(arguments):
        child_env[f"FLOWMPEG_ARG_{index}"] = value
    invocation = "flowmpeg " + " ".join(
        f'"%FLOWMPEG_ARG_{index}%"' for index in range(len(arguments))
    )
    shell_command: str | list[str] = (
        f'"{os.environ["COMSPEC"]}" /d /v:off /s /c "{invocation}"'
    )
    if shell == "powershell":
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        assert powershell is not None
        invocation = "& flowmpeg " + " ".join(
            f"$env:FLOWMPEG_ARG_{i}" for i in range(len(arguments))
        )
        shell_command = [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            invocation + "; exit $LASTEXITCODE",
        ]
    result = subprocess.run(
        shell_command,
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 7, result.stderr
    assert json.loads(result.stdout) == arguments
    assert not (tmp_path / "out.mp4").exists()
