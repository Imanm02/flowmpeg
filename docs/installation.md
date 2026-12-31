# Install Flowmpeg and FFmpeg

Flowmpeg is a Python package. FFmpeg and FFprobe are separate programs that do
the media work. A working installation needs all three commands:

```console
python --version
ffmpeg -version
ffprobe -version
```

Flowmpeg supports Python 3.10 or newer. Its Python package has no required
runtime dependencies.

## Quick start

Install the current repository version:

```console
python -m pip install "git+https://github.com/Imanm02/flowmpeg.git"
flowmpeg --version
flowmpeg setup
```

`flowmpeg setup` checks both media tools and reports a package manager command
when one is available. The default check is read-only. Its final line says
`No changes were made`.

Run the full capability check after both tools are found:

```console
flowmpeg doctor
```

`doctor` checks every filter, encoder, and muxer named by the command catalog.
Use JSON in scripts:

```console
flowmpeg doctor --json
flowmpeg setup --json
```

Both reports include a top-level `schema_version` for scripts that validate
their expected object shape.

If a browser form is easier than terminal options, start the local interface:

```console
flowmpeg ui
```

It opens on a free loopback port and includes forms for setup, doctor, media
inspection, editing, and delivery commands. Start with **Check FFmpeg** in the
Quick start area. The report appears in the local job panel.

If the machine has no desktop browser, print the address without opening one:

```console
flowmpeg ui --no-browser --port 8123
```

Open the printed address on that same computer. The server does not accept a
LAN host. See the [local browser UI guide](ui.md) for file browsing, command
previews, job cancellation, and its local security model.

Require one group in CI when a job depends on it:

```console
flowmpeg doctor --require web-video
flowmpeg doctor --require audiogram --json
flowmpeg doctor --command resize
flowmpeg doctor --smoke-test
```

Without `--require`, limited optional groups do not change the exit code. A
requested group that is limited or unknown returns exit code 3. `--command`
accepts canonical names and shortcuts, checks the exact default path for that
command, and follows the same exit rule. It reports each required capability
separately. Use either `--require` or `--command`, not both.

`--smoke-test` performs work instead of reading capability lists alone. It
generates one 16 by 16 frame, encodes it as MPEG-4 in a temporary Matroska
file, asks FFprobe to verify the stream, and removes the temporary file. A
timeout, encode error, unexpected probe result, or unavailable core tool
returns exit code 3. It can be combined with one requirement check.

## Let Flowmpeg run the package manager

Installation is opt-in:

```console
flowmpeg setup --install
```

Flowmpeg prints every command first and asks:

```text
Run these package manager commands? [y/N]
```

For an unattended terminal, confirmation must be explicit:

```console
flowmpeg setup --install --yes
```

Each package manager command has a ten-minute limit by default. Set a shorter
or longer positive limit when needed:

```console
flowmpeg setup --install --yes --install-timeout 900
```

This action can install the `ffmpeg` package through an existing package
manager. It does not install a package manager, add a package repository,
download an archive itself, or change `PATH`. Commands run as argument lists
with `shell=False`.

| System | Detected manager | Package command |
| --- | --- | --- |
| Windows | WinGet | `winget install --id Gyan.FFmpeg -e --source winget` |
| Windows | Chocolatey | `choco install ffmpeg -y` |
| Windows | Scoop | `scoop install ffmpeg` |
| macOS | Homebrew | `brew install ffmpeg` |
| Debian or Ubuntu | APT | `apt-get update`, then `apt-get install -y ffmpeg` |
| Arch Linux | pacman | `pacman -S --needed --noconfirm ffmpeg` |
| Alpine Linux | apk | `apk add ffmpeg` |
| Linux with Homebrew | Homebrew | `brew install ffmpeg` |

Linux system managers are prefixed with `sudo` when it is available and the
current process is not root.

Flowmpeg does not configure RPM Fusion on Fedora or Packman on openSUSE. Codec
repository choices affect the whole system, so follow the distribution's own
instructions for those systems.

## Windows

The shortest checked path is:

```console
flowmpeg setup
flowmpeg setup --install
```

The WinGet command uses an exact package ID and source:

```console
winget install --id Gyan.FFmpeg -e --source winget
```

Microsoft documents `--id`, `-e`, and `--source` as the way to select an exact
package from one source in the
[WinGet install command reference](https://learn.microsoft.com/en-us/windows/package-manager/winget/install).

If WinGet reports success but the current terminal cannot find FFmpeg, close
the terminal, open a new one, and run:

```console
where ffmpeg
where ffprobe
flowmpeg doctor
```

For a manual install, use a Windows build linked from the
[official FFmpeg download page](https://ffmpeg.org/download.html). Add the
build's `bin` folder to `PATH`, not the parent archive folder.

## macOS

With Homebrew installed:

```console
brew install ffmpeg
flowmpeg doctor
```

The command comes from the
[Homebrew ffmpeg formula](https://formulae.brew.sh/formula/ffmpeg).

If the shell cannot see Homebrew after installation, follow Homebrew's printed
shell setup instruction, open a new terminal, and rerun `flowmpeg doctor`.

## Debian and Ubuntu

```console
sudo apt-get update
sudo apt-get install -y ffmpeg
flowmpeg doctor
```

The distribution package normally includes both `ffmpeg` and `ffprobe`.
Package versions depend on the selected distribution release and repositories.

## Arch Linux

```console
sudo pacman -S --needed ffmpeg
flowmpeg doctor
```

## Alpine Linux

```console
sudo apk add ffmpeg
flowmpeg doctor
```

## Containers and CI

Install FFmpeg in the image or job before installing Flowmpeg. A Debian-based
container can use:

```dockerfile
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install "git+https://github.com/Imanm02/flowmpeg.git"
```

Then fail the build early if required tools are absent:

```console
flowmpeg doctor --json
flowmpeg doctor --smoke-test --json
```

`doctor` returns exit code 3 when FFmpeg or FFprobe is unavailable. Missing
optional capabilities are reported as limited feature groups without changing
the exit code. Add `--command NAME` to require the default capability set of
one editing command.

## Use a custom executable path

Every editing command accepts custom FFmpeg and FFprobe paths:

```console
flowmpeg convert input.mov -o output.mp4 --ffmpeg C:\tools\ffmpeg\bin\ffmpeg.exe --ffprobe C:\tools\ffmpeg\bin\ffprobe.exe
```

Probe accepts `--ffprobe`:

```console
flowmpeg probe input.mp4 --ffprobe C:\tools\ffmpeg\bin\ffprobe.exe
```

Doctor can check both custom paths:

```console
flowmpeg doctor --ffmpeg C:\tools\ffmpeg\bin\ffmpeg.exe --ffprobe C:\tools\ffmpeg\bin\ffprobe.exe
```

Setup can perform the same read-only check:

```console
flowmpeg setup --ffmpeg C:\tools\ffmpeg\bin\ffmpeg.exe --ffprobe C:\tools\ffmpeg\bin\ffprobe.exe
```

Custom setup paths are for checking an existing installation. They cannot be
combined with `--install`, which installs the package manager's default tools.

Python plans accept the executable at run time:

```python
from flowmpeg import shortcuts as ff

ff.transcode("input.mov", "output.mp4").run(
    ffmpeg=r"C:\tools\ffmpeg\bin\ffmpeg.exe"
)
```

## Recover a blocked Windows launcher

If Windows reports an Application Control error for `flowmpeg.exe`, test the
module entry point through the Python installation that owns the package:

```console
python -m flowmpeg --version
python -m flowmpeg ui
python -m flowmpeg shrink input.mov -o small.mp4
```

Both entry points run the same interface. A normal package reinstall can
repair a stale launcher:

```console
python -m pip install --force-reinstall --no-deps "https://github.com/Imanm02/flowmpeg/releases/download/v0.2.0a3/flowmpeg-0.2.0a3-py3-none-any.whl"
```

If the pip-generated launcher remains blocked and uv is already installed,
try its installer with the same Python interpreter:

```console
uv pip install --python python --reinstall --no-deps "https://github.com/Imanm02/flowmpeg/releases/download/v0.2.0a3/flowmpeg-0.2.0a3-py3-none-any.whl"
```

If a device policy still blocks the launcher or Python itself, ask the device
administrator to approve the installation. Reinstalling does not change that
policy. The module form also works when the Scripts directory is missing from
`PATH`.

### Install user terminal commands

Releases since 0.2.0a2 include a script-based command for machines where the
generated `.exe` is repeatedly blocked. After installing Flowmpeg, run:

```console
python -m flowmpeg.windows_command install
```

Close and reopen the terminal app afterward, then run `flowmpeg --version`.
The helper writes `flowmpeg.cmd` and `flowmpeg.ps1` under
`%LOCALAPPDATA%\Flowmpeg\bin`, puts that folder first in the user's `PATH`,
and records the current Python executable in the
user environment variable `FLOWMPEG_PYTHON`. It does not change machine-wide
`PATH`, application-control settings, or certificate trust.

The command calls `python -m flowmpeg` through that recorded executable. Package
updates in the same Python installation do not replace this command. Rerun the
helper after moving or replacing Python. Quote file paths containing spaces
or shell punctuation just as with other terminal commands. Library and UI
processes continue to use argument lists without a shell.

An activated virtual environment, or `uv run`, can put its own Scripts folder
ahead of the user command and select that environment's generated `.exe`.
Use `python -m flowmpeg` inside such an environment when its launcher is
blocked. The managed user command uses the interpreter recorded in
`FLOWMPEG_PYTHON`; it does not switch interpreters when a virtual environment
is activated.

Remove the managed command with:

```console
python -m flowmpeg.windows_command uninstall
```

Removal keeps unrelated files and later `PATH` additions, and restores any
previous `FLOWMPEG_PYTHON` value unless it has since been changed manually.

## Understand executable statuses

| Status | Meaning | First check |
| --- | --- | --- |
| `ready` | The executable returned the requested tool's version | Run `flowmpeg doctor` |
| `missing` | The executable was not found on `PATH` | Open a new terminal or install FFmpeg |
| `permission-denied` | The path exists but cannot be executed | Check file and security permissions |
| `timeout` | The version command did not finish in time | Increase `--timeout` and test the executable directly |
| `failed` | The executable started and returned an error | Run its `-version` command directly |
| `unusable` | Startup failed, version identity was wrong, or output exceeded its limit | Check architecture, file integrity, and wrapper output |

Examples:

```console
flowmpeg setup --timeout 30
flowmpeg doctor --timeout 30
ffmpeg -version
ffprobe -version
```

### Check a deployment before uploading recordings

On a workstation that uses a launcher script or custom media-tool build, start
with read-only checks and then run a tiny encode:

```console
flowmpeg setup --timeout 5
flowmpeg doctor --timeout 5 --smoke-test
```

The five-second limit applies to each check, not the complete doctor report.
Version checks keep at most 128 KiB from each output pipe. Capability checks
keep at most 4 MiB of standard output and 128 KiB of diagnostics. A hung tool
or oversized listing produces a failed check instead of retaining unlimited
output. The UI's readiness check also rejects an empty response or a different
program, such as FFplay, even when it exits with code zero.

Launcher scripts should keep the media process in the foreground. Flowmpeg
owns ordinary descendants and can stop them when a check times out, even if
their launcher already exited. Deliberately detached POSIX sessions are
outside that ownership. These checks do not install packages or change device
security settings. The smoke test encodes only its temporary generated frame.

For an unattended lecture-ingest station, keep its diagnostic report as JSON:

```console
flowmpeg doctor --smoke-test --timeout 5 --require web-video --json
```

Each smoke-test stage keeps at most 64 KiB of standard output and 128 KiB of
diagnostics. Oversized output stops that stage and reports `encode-error` or
`probe-error`; truncated probe JSON is never parsed. Time limits still report
`encode-timeout` or `probe-timeout`. A failed smoke test returns exit code 3.
The temporary frame and container are removed on either success or failure,
so this check can run before importing real recordings without creating a
delivery file.

The [error guide](errors.md) covers Flowmpeg identifiers and FFmpeg failures.
