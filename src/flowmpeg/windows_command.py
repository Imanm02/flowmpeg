"""Install a user command that runs Flowmpeg through the selected Python."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

_PYTHON_VARIABLE = "FLOWMPEG_PYTHON"
_STATE_NAME = ".flowmpeg-command.json"
_COMMAND = (
    "@echo off\r\n"
    "rem Flowmpeg Python command\r\n"
    "setlocal DisableDelayedExpansion\r\n"
    "if not defined FLOWMPEG_PYTHON (\r\n"
    "  echo Open a new terminal after installing the Flowmpeg command. 1>&2\r\n"
    "  exit /b 1\r\n"
    ")\r\n"
    '"%FLOWMPEG_PYTHON%" -m flowmpeg %*\r\n'
    "exit /b %errorlevel%\r\n"
).encode("ascii")
_POWERSHELL_COMMAND = (
    "# Flowmpeg Python command\r\n"
    "if (-not $env:FLOWMPEG_PYTHON) {\r\n"
    "    Write-Error 'Open a new terminal after installing the Flowmpeg command'\r\n"
    "    exit 1\r\n"
    "}\r\n"
    "& $env:FLOWMPEG_PYTHON -m flowmpeg @args\r\n"
    "exit $LASTEXITCODE\r\n"
).encode("ascii")


@dataclass(frozen=True, slots=True)
class CommandInstallation:
    """Paths used by the user command installation."""

    command: Path
    python: str


def _require_windows() -> None:
    if sys.platform != "win32":
        raise OSError("The Windows command installer requires Windows")


def _read_value(name: str) -> tuple[str, int] | None:
    if sys.platform != "win32":
        raise OSError("Windows user environment values require Windows")
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, kind = winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return None
    if not isinstance(value, str) or kind not in {winreg.REG_SZ, winreg.REG_EXPAND_SZ}:
        raise ValueError(f"User environment value {name} must be text")
    return value, kind


def _write_value(name: str, value: tuple[str, int] | None) -> None:
    if sys.platform != "win32":
        raise OSError("Windows user environment values require Windows")
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        if value is None:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, name)
        else:
            winreg.SetValueEx(key, name, 0, value[1], value[0])


def _notify_environment() -> None:
    if sys.platform != "win32":
        return
    with contextlib.suppress(AttributeError, OSError):
        ctypes.windll.user32.SendMessageTimeoutW(
            0xFFFF, 0x001A, 0, ctypes.c_wchar_p("Environment"), 0x0002, 1000, None
        )


def _path_entries(value: str, directory: Path) -> list[str]:
    target = os.path.normcase(os.path.normpath(str(directory)))
    return [
        part
        for part in value.split(";")
        if part
        and os.path.normcase(os.path.normpath(os.path.expandvars(part.strip('"'))))
        != target
    ]


def _directory(directory: str | os.PathLike[str] | None) -> Path:
    if directory is not None:
        return Path(directory).resolve()
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise OSError("LOCALAPPDATA is required for a user command installation")
    return Path(local) / "Flowmpeg" / "bin"


def install_command(
    directory: str | os.PathLike[str] | None = None,
) -> CommandInstallation:
    """Add a managed CMD entry to the current user's PATH without admin access."""

    _require_windows()
    root = _directory(directory)
    command = root / "flowmpeg.cmd"
    powershell_command = root / "flowmpeg.ps1"
    state_path = root / _STATE_NAME
    python = str(Path(sys.executable).resolve())
    if any(char in python for char in ('"', "\r", "\n", "\0")):
        raise ValueError("The Python executable path contains unsupported characters")
    previous_python = _read_value(_PYTHON_VARIABLE)
    previous_path = _read_value("Path")
    if (
        powershell_command.exists()
        and powershell_command.read_bytes() != _POWERSHELL_COMMAND
    ):
        raise FileExistsError("The directory contains an unmanaged PowerShell command")
    if command.exists() or state_path.exists():
        if (
            not command.is_file()
            or command.read_bytes() != _COMMAND
            or not state_path.is_file()
        ):
            raise FileExistsError(
                "The command directory contains an unmanaged Flowmpeg command"
            )
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or state.get("schema_version") != 1:
            raise ValueError("The command ownership record is invalid")
        original_python = state.get("previous_python")
    else:
        original_python = previous_python
    root.mkdir(parents=True, exist_ok=True)
    command.write_bytes(_COMMAND)
    powershell_command.write_bytes(_POWERSHELL_COMMAND)
    state_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "python": python,
                "previous_python": original_python,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    new_path = ";".join(
        [str(root), *_path_entries(previous_path[0] if previous_path else "", root)]
    )
    try:
        _write_value(_PYTHON_VARIABLE, (python, 1))
        _write_value("Path", (new_path, previous_path[1] if previous_path else 2))
    except OSError:
        _write_value(_PYTHON_VARIABLE, previous_python)
        _write_value("Path", previous_path)
        raise
    _notify_environment()
    return CommandInstallation(command, python)


def uninstall_command(directory: str | os.PathLike[str] | None = None) -> None:
    """Remove only the managed command and its entries in the user environment."""

    _require_windows()
    root = _directory(directory)
    command = root / "flowmpeg.cmd"
    powershell_command = root / "flowmpeg.ps1"
    state_path = root / _STATE_NAME
    if not command.exists() and not state_path.exists():
        return
    if not command.is_file() or command.read_bytes() != _COMMAND:
        raise ValueError("Refusing to remove an unmanaged command")
    if (
        powershell_command.exists()
        and powershell_command.read_bytes() != _POWERSHELL_COMMAND
    ):
        raise ValueError("Refusing to remove an unmanaged PowerShell command")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or state.get("schema_version") != 1:
        raise ValueError("The command ownership record is invalid")
    previous = state.get("previous_python")
    if previous is not None and (
        not isinstance(previous, list)
        or len(previous) != 2
        or not isinstance(previous[0], str)
        or previous[1] not in {1, 2}
    ):
        raise ValueError("The saved Python environment value is invalid")
    current_path = _read_value("Path")
    if current_path:
        _write_value(
            "Path", (";".join(_path_entries(current_path[0], root)), current_path[1])
        )
    current_python = _read_value(_PYTHON_VARIABLE)
    if current_python and current_python[0] == state.get("python"):
        _write_value(
            _PYTHON_VARIABLE, tuple(previous) if previous is not None else None
        )
    command.unlink()
    powershell_command.unlink(missing_ok=True)
    state_path.unlink()
    _notify_environment()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--directory", help="Managed command directory")
    args = parser.parse_args(argv)
    try:
        if args.action == "install":
            result = install_command(args.directory)
            print(f"Installed {result.command}")
            print("Open a new terminal to use flowmpeg")
        else:
            uninstall_command(args.directory)
            print("Removed the managed command; open a new terminal")
    except (OSError, ValueError) as error:
        print(f"Windows command installation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
