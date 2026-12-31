# Local browser interface

The Flowmpeg UI gives every installed command a form in the browser. The work
still runs through the local `flowmpeg` command, so media does not need to be
uploaded to another service.

I use the UI when I want to see the available fields, browse to local files,
and review the final command before starting FFmpeg.

## Start it

Install Flowmpeg, open CMD, PowerShell, or a terminal, then run:

```console
flowmpeg ui
```

Flowmpeg chooses a free local port and opens the default browser. The terminal
prints the exact address, for example:

```text
Flowmpeg UI: http://127.0.0.1:49152/
```

Keep that terminal open while using the page. Press `Ctrl+C` in the terminal
when the work is finished.

The aliases `flowmpeg app` and `flowmpeg gui` open the same interface.

Use a fixed port when a bookmark or local firewall rule needs one:

```console
flowmpeg ui --port 8123
```

Start the server without opening a browser window:

```console
flowmpeg ui --no-browser
```

Then copy the printed local address into a browser on the same computer.

## Screenshots from a local run

Home view with readiness and starter actions:

![Flowmpeg UI home](assets/ui-home.jpg)

Command form with built-in one-line examples:

![Flowmpeg UI command form](assets/ui-command.jpg)

Completed local demo-media job:

![Flowmpeg UI job output](assets/ui-job.jpg)

## First run

1. Select **Check FFmpeg** in Quick start.
2. Select **Run locally**.
3. Read the job card on the right.

A ready installation reports paths for FFmpeg and FFprobe, followed by the
available command feature groups. If either program is missing, select
**Set up FFmpeg**. The setup form checks the machine without changing it by
default. Enabling its install choice shows a confirmation before a package
manager can run.

## How the page is arranged

```text
+----------------------+----------------------------+----------------------+
| Search and commands  | Selected command form      | Local job activity   |
|                      |                            |                      |
| category filters     | inputs and options         | queued               |
| favorites            | advanced settings          | running              |
| all command cards    | command preview            | result and output    |
+----------------------+----------------------------+----------------------+
```

On a narrow screen the three areas stack vertically. The command form is made
from the same parser and catalog used by the terminal. New terminal commands
therefore have one source of argument names, defaults, choices, and help text.

The category counts show the current command surface. Search matches command
names, aliases, descriptions, categories, and tags. For example, searching
`podcast`, `privacy`, or `subtitle` narrows the list to related work.

For result-based examples, use the [UI recipe book](ui-recipes.md). It pairs
inputs, commands, expected outputs, and the reason each job is useful.

## A normal editing job

To create a 20 second clip:

1. Select **Trim** from Quick start or search for `trim`.
2. Browse to `input.mp4` in **Source**.
3. Enter `10` for **Start** and `20` for **Duration**.
4. Choose `clip.mp4` for **Output**.
5. Select **Preview command**.
6. Review the command, then select **Run locally**.

The preview is equivalent to:

```console
flowmpeg trim input.mp4 --start 10 --duration 20 --output clip.mp4
```

Paths containing spaces or shell characters remain individual arguments. The
UI starts Python with an argument list and does not pass a joined string to a
shell.

## Real jobs by domain

Each row shows what to select, a useful set of form values, and the expected
artifact or report.

| Result | Command | Main values | Expected output |
|---|---|---|---|
| Smaller delivery video | Compress video | source, CRF 24, width 1280, output | MP4 with H.264 video and AAC audio |
| Vertical social clip | Social video | source, target vertical, output | 1080 by 1920 MP4 |
| Exact audio track | Extract audio | source, output `voice.mp3` | Audio-only MP3 |
| Speech cleanup | Podcast voice | recording, output | Filtered WAV or encoded audio file |
| Music under speech | Duck music | video, music, output | MP4 with sidechain ducking |
| Corner logo | Watermark | video, image, position, output | MP4 with the image overlaid |
| Four-camera view | Grid | four source lines, output | Tiled MP4 |
| Open captions | Burn subtitles | video, subtitle file, output | Caption text rendered into frames |
| Review image | Contact sheet | source, rows, columns, output | One JPG contact sheet |
| Animated preview | Make GIF | source, start, duration, output | Palette-generated GIF |
| Streaming folder | HLS | source, segment duration, output folder | Owned playlist and segment set |
| Frame review set | Extract frames | source, interval or FPS, output folder | Owned numbered images |
| Quiet ranges | Find silence | source, threshold, minimum duration | Text or JSON time intervals |
| Delivery policy | Audit media | source and expected limits | Findings with stable codes |
| Codec support | Doctor | optional command name | Local capability report |
| Folder conversion | Batch transcode | input pattern, output folder | Ordered converted files |

## Input and output browsing

Select **Browse** beside a path field to open the local path picker. It lists
names, folder status, size, and modification time. It does not read media file
contents.

For large folders, discovery stops after the first 1,000 entries returned by
the filesystem, plus one entry to detect truncation. Only that subset is
inspected and sorted, with folders first. It is not the first 1,000 names in
alphabetical order across the whole directory. Unreadable children are skipped.
When the picker reports a partial listing, type an exact path into the command
field to select an item outside the displayed subset. No media is deleted or
changed by browsing.

- Input fields select an existing file or folder.
- Multi-input fields can collect several selected paths.
- Output file fields let you choose a folder and enter a new filename.
- Output folder fields can create one direct child folder.

Folder creation rejects empty names, parent traversal, path separators,
Windows drive-qualified names, and an existing destination. This keeps the
action inside the folder currently shown by the picker.

For example, browse to `D:/Camera` and enter `Review 2026` as the new folder
name. The result is `D:/Camera/Review 2026`. Do not enter `C:Review 2026` or
`C:/Review 2026`; both are rejected, not interpreted as another destination.
Select a different parent in the picker before creating a folder on another
drive. Ordinary dotted and non-ASCII folder names remain valid.

URLs can still be typed into input fields when the selected command accepts a
network source. Flowmpeg passes that URL to FFmpeg only when the job runs.

Non-ASCII filenames, such as `café.mov`, stay intact when the picker sends
them to a command form. JSON responses may spell that name as
`caf\u00e9.mov`; decoding the response restores the same name, not a renamed
file. On POSIX filesystems that permit them, directories can also contain
filename bytes that are not valid UTF-8. The listing retains those paths using
escaped JSON strings
instead of failing the whole request. Such names may not render as readable
text in a browser. Browsing never renames them or changes their file bytes.

Multi-input fields keep leading and trailing spaces, tabs, and nonbreaking
spaces in each path. Enter one literal path per line without shell quotes or
indentation; completely empty lines are ignored. The picker, preset, preview,
and job submission retain the same values. Literal newlines inside a filename
cannot be represented by this line-based field; use the Python list API for
those names. See the [archive filename example](ui-recipes.md#keep-exact-archive-filenames).

## Preview before running

**Preview command** validates the form and returns the exact Flowmpeg command.
It does not start a process. Validation messages appear beside the related
field when possible.

Editing a field, loading a preset, or switching commands invalidates the
previous preview and disables **Copy command**. You can request a new preview
immediately, even if the old request has not returned. A late result or error
from that old form cannot replace the current result or mark its fields.

For example, preview **Remove Audio** for `lecture-one.mov`, then change the
input to `lecture-two.mov` while the preview is being built. The panel asks
you to preview again. Only a valid preview for the current fields enables
copying. If the newer form has an error, an older successful response cannot
hide it. Obsolete preview requests may finish in the background; they are
read-only and never queue a media job.

The preview has several uses:

- Confirm paths and option values.
- Copy a one-line command for CMD or PowerShell.
- Compare two sets of form choices.
- Learn the terminal form of an operation.

Passwords and token-shaped URL parts use the same diagnostic redaction rules
as terminal dry runs. Do not put private values into output filenames or other
ordinary arguments.

## Jobs and cancellation

**Run locally** queues one process. The default UI runs one media process at a
time so two encoders do not compete for the same machine by accident. Each job
card shows one of these states:

| State | Meaning |
|---|---|
| queued | Waiting for the earlier job |
| running | The local command has started |
| succeeded | The command returned exit code 0 |
| failed | The command returned a nonzero exit code |
| cancelled | Cancellation was requested |
| interrupted | Saved work was unfinished when the previous server stopped; it was not restarted |

Select **Cancel job** to stop a queued job or the running process tree. The
latest command output is kept in the job card. Output storage is bounded so a
long FFmpeg log cannot grow the browser session without limit.

If the form still says **Starting...**, use **Cancel submission**. Flowmpeg
keeps the request open so it can receive the job identifier and send the
cancellation to that exact job. It does not abandon an accepted job by merely
aborting the browser request. Changing commands during this wait cannot start
a second submission. Cancellation takes effect once the server's response
arrives; work that has already finished cannot be undone.

Cancellation also covers process startup. If the child handle becomes
available after cancellation was requested, that child is stopped and reaped
before the job finishes. A pipe-read failure also cleans up a running child;
the card is not merely marked failed while the encoder keeps working.

**Clear finished** removes completed and interrupted job records from memory
and saved history. It does not delete output media files.

The session accepts at most 20 unfinished submissions, including the running
job. A full queue returns HTTP 429 and shows a message next to the form; it
does not start another process. Wait for earlier work to finish before trying
again. A cancelled queued entry never starts its command, but counts against
the limit until the worker drains it. Clearing its card cannot bypass this
bound.

At most 100 job records are kept in memory, including active jobs. When a new
submission needs room, the oldest finished records are removed from both the
session and saved history. Running and queued jobs are never removed to make
room for old results. Browser polling also removes evicted cards. Copy an
important command or log before it ages out; output media files are unaffected.

### Local history

Terminal launches save job history by default. Up to the newest 100 public snapshots
are retained in a JSON file, capped at 4 MiB. Stored command text is limited to
4,000 UTF-8 bytes and each saved log tail to 16,000 bytes. Credentials covered
by the existing URL and header rules are redacted before truncation. Local
filenames and arbitrary private text in a media tag are not automatically
anonymized. Do not put secrets in filenames.

History also supports POSIX filenames containing bytes that are not valid
UTF-8. These names are preserved through escaped JSON instead of disabling
history after a successful job. Python represents those bytes with surrogate
code points; each counts as three bytes in the text budget. Truncation keeps
whole code points, but an overlong command or log still retains only its tail.
The JSON file's 4 MiB bound is separate. Escaping non-ASCII text can make fewer
old records fit, so the oldest whole records are dropped until it fits.

For example, a Linux capture named with a raw `0xff` filename byte is saved
using a JSON escape such as `\udcff`. Reloading keeps that filename value, not
a replacement question mark. This is a storage rule, not a rename operation.
Existing version-one history with literal Unicode remains readable. Restored
records remain display-only and never start a job by themselves.

Locations are `%LOCALAPPDATA%/Flowmpeg/ui-history.json` on Windows,
`~/Library/Application Support/Flowmpeg/ui-history.json` on macOS, and
`$XDG_STATE_HOME/Flowmpeg/ui-history.json` on Linux, defaulting to
`~/.local/state/Flowmpeg/ui-history.json` when that variable is unset.

```console
flowmpeg ui --no-history
flowmpeg ui --history-file local-jobs.json
```

`--no-history` neither reads nor writes the history file. It does not erase
previous history. Finished output is saved when a job ends; a crash can leave
a record without its latest log. Queued and running records are loaded as
`interrupted`, with no executable arguments attached. There is no automatic
resume, retry, encode, or package installation after a restart.

Only one server may write a history file. A second server, corrupt file, or
storage error produces a terminal warning and an in-page notice; jobs continue
in memory. Existing corrupt content is left untouched. Use a different
`--history-file` for another server. The small `.lock` file can remain after
shutdown; its operating-system lock is released when the process exits.

Closing the tab does not stop the local server. Stop it with `Ctrl+C` in the
terminal. The server then requests cancellation for active jobs before it
releases the port.

## Existing files and system changes

Flowmpeg protects outputs by default. If **Overwrite** is enabled, the UI asks
for confirmation because the selected destination may be replaced.

The setup command asks for a separate confirmation when package installation
is enabled. The confirmation names the system package manager action.

These prompts are extra checks. Review the preview and output path before
starting a job.

## Favorites and presets

**Save favorite** pins a command near the top of the command list.

**Save preset** stores the current fields under a name for the selected
command. Loading that preset restores the form values. **Delete preset**
removes the selected saved entry.

Loading starts from the command's initial defaults, then applies the saved
values. A blank optional field does not keep a value from your last edit.
Explicit zero, false, empty lists, and **Clear** selections are restored too.
The Advanced panel stays open if you had opened it.

Adding or importing a preset first checks the complete proposed collection
against the local preference-storage validator. The same 100-preset and
64 KiB encoded-document limits apply in browser-only mode. Imports also check
the incoming list before merging by identifier, and refuse files larger than
1 MiB before reading them. One invalid entry rejects the whole import and
leaves existing presets and form values unchanged. If preferences change while
validation is pending, the UI asks you to retry instead of overwriting them.
The [review preset example](ui-recipes.md#import-review-presets-without-losing-saved-choices)
includes copyable JSON and explains field and size limits. Validation does not
inspect media or start a job.

For repeated lecture extraction, choose **Extract Frames**, leave **Duration**
blank, and save a preset named `Whole lecture`. Set **Duration** to `10` for a
short trial. Loading `Whole lecture` clears that trial limit, so its preview
has no `--duration` argument. Check the saved input and output paths before
running the full extraction.

Favorites, presets, and theme choice are stored in the browser's local
storage. They stay on that browser profile and are not written to project
files. Private browsing or cleared site data removes them.

If a browser-storage write fails, changes still work in the current tab and
the status reports that they were not saved. Export presets before reloading
to keep those entries. A failed file-backed save does not switch silently to
browser storage.

Browser storage belongs to the exact address, including its port. A default
launch can choose a new port and therefore a different storage location. To
reuse the same presets across launches, keep the browser profile and address
the same and choose a fixed port:

```console
flowmpeg ui --port 8765
```

Use the address printed by that launch. `localhost` and `127.0.0.1` are
different browser storage origins even when they reach the same local server.
Export presets before changing ports or browser profiles, or opt into the
separate local preferences file below. Preferences are not job history.

### Keep preferences across ports and browser profiles

```console
flowmpeg ui --preferences-file private-ui.json
```

This explicitly enables a local JSON file for presets, favorites, and theme.
Start later sessions with the same file path. The automatic port can change,
and a fresh browser profile can restore the same choices. Without this flag,
Flowmpeg does not create a preferences file and keeps the browser-only behavior.

The command panel shows whether local storage is enabled and whether a save
has finished. Wait for **Preferences saved on this computer** before closing
the page. Changes are sent in order; a late response cannot label newer
unsaved changes as saved. The server does not import an existing browser's
private storage automatically. To migrate, export presets in that browser,
start the opted-in session, then import that JSON file through the UI.

For a repeated camera review, save a Grid preset, mark Grid as a favorite,
and select a theme. On the next launch with `--preferences-file private-ui.json`,
the preset and favorite are available even at a new port. Loading the preset
restores fields only; it never starts an encode or installation.

The file is capped at 64 KiB, with at most 100 presets and 256 favorites.
Updates replace the whole validated document atomically and use one writer
lock. Use one editing window at a time; simultaneous clients replace the
whole document rather than merging separate edits. Another server using that file, malformed content, or a read failure
disables the file backend with a visible notice; jobs still work. A failed
save leaves the previous file intact and reports that changes were not saved.
Unknown document or preset metadata fields, invalid values, nonfinite numbers, and oversized updates are
rejected rather than partially stored. The `.lock` file may remain after exit;
its OS lock is released when the server closes.
Saved command names and values may belong to another installed version;
loading a preset does not certify its media paths or options. Preview validates
the current form, and submitting a job validates its arguments again.

History and preferences must use different files. Preferences are plain local
text and may contain private paths or URLs. Do not store credentials in a
preset, and keep exports private. Delete or move the file only after stopping
its server if you want a fresh store. Loopback host/origin checks and the
per-launch write token remain required; enabling preferences does not expose
a LAN service or allow the browser to choose arbitrary server file paths.

A preset records values, not media. Moving a file can leave a saved path out
of date, so preview it again before running.

## Keyboard controls

| Key | Action |
|---|---|
| `/` | Focus command search when not editing a field |
| `Escape` | Clear search while search has focus |
| `Up` or `Down` | Move between focused command cards |
| `Ctrl+Enter` | Run the valid form, or request a preview if running is disabled |
| `Command+Enter` | Same action on macOS |

The page follows the browser's system color preference by default. The theme
menu can lock it to light or dark. Motion is reduced when the operating system
asks for reduced motion.

## Local security model

The HTTP server accepts only `localhost`, `127.0.0.1`, or `[::1]` with its
actual bound port in the Host header. It rejects missing, duplicate, malformed,
and foreign Host values before serving the launch token or local API data.
For state-changing requests, a provided Origin must match that local page's
authority. The launch token is still required. Non-browser clients may omit
Origin, but must send a valid local Host and the token for protected actions.
Custom hostnames and reverse-proxy origins are not supported.

The read-only `POST /api/preferences/validate` endpoint also requires the
session token and these host/origin checks. It validates supplied preference
data with no file access or job submission, even when file-backed storage is
disabled.

Headers and a POST body share a 10 second read deadline. Sending a few bytes
at a time does not restart that clock. Incomplete requests are closed and are
not submitted as jobs. A socket also has a 10 second inactivity timeout.
These are HTTP transfer limits, not encoding limits: a complete request can
start a long-running local job. The server rejects duplicate Content-Length
headers and Transfer-Encoding rather than guessing where a request ends.

Submitted JSON is capped at 1 MiB and 64 nested objects/arrays. A deeply
nested request receives HTTP 400 with a validation message, does not queue a
job, and does not stop the server. Brackets inside a filename or caption
string do not count as nesting. If a custom local client hits this limit,
correct its request structure rather than increasing the media job timeout.

List entries and path fields are values, not command fragments. A value that
starts with `-` is rejected before preview or job submission so it cannot
enable an option such as overwrite. For a literal local filename beginning
with a dash, use `./-clip.mov` or its absolute path. Dash-prefixed metadata
text stays a literal option value, and negative numeric controls remain valid.

Numeric form values must fit their declared finite-number contract. An
oversized JSON integer receives a structured validation response rather than
a server exception, and invalid job submissions do not queue a process.

The UI is intended for the computer that started it.

- The server accepts only `127.0.0.1`, `localhost`, or `::1`.
- Port `0`, the default, selects a free high loopback port. This avoids common
  browser-blocked low ports, including systems whose ephemeral ranges contain them.
- Each launch creates a random request token.
- State-changing API calls require that token.
- Command execution uses `shell=False` and a tuple of arguments.
- Request bodies and retained process output have size limits.
- Browser responses set a content security policy and frame protection.
- The path picker returns metadata, not file contents.

Flowmpeg does not expose an option to bind this UI to a LAN address. For work
on another computer, install and start Flowmpeg on that computer.

## Reproduce the browser interaction checks

The optional suite runs Chromium against a real loopback server and the
packaged HTML/JavaScript. It uses temporary browser profiles, local fixture
files, and a controlled job runner. It does not access your regular browser
profile, install media tools, or encode personal files. FFmpeg media tests
remain a separate suite.

Install the extra and test browser in a development environment:

```console
python -m pip install -e ".[dev,browser]"
python -m playwright install --only-shell chromium
```

Enable the tests explicitly in PowerShell:

```powershell
$env:FLOWMPEG_BROWSER_TESTS = "1"
python -m pytest -m browser tests/test_ui_browser.py
```

Or in Bash:

```bash
FLOWMPEG_BROWSER_TESTS=1 python -m pytest -m browser tests/test_ui_browser.py
```

The checks cover keyboard-only form editing and preview, one-key submission,
preset file import/export/reload, invalid preset feedback, folder creation
and drive-qualified-name rejection, delayed-response cancellation after a
command switch, and recovery from a rejected submission. They also exercise
omitted and explicit preset values, stale preview successes and errors,
out-of-order completion, and ownership of the newer request's buttons.
Browser checks fail
if explicitly enabled but the browser or dependency is missing; they are not
silently replaced by asset-text checks.

CI runs them in a separate public-repository-only job on a standard runner.
There is no hosted browser service, recording upload, or new artifact store.
The Python package still has no required runtime dependencies. Maintainers
can select an installed Playwright-supported browser channel through
`FLOWMPEG_BROWSER_CHANNEL`; the default is the installed Chromium test build.

## Troubleshooting

### The browser did not open

Copy the `Flowmpeg UI:` address from the terminal. Or start with:

```console
flowmpeg ui --no-browser --port 8123
```

Then open `http://127.0.0.1:8123/` on the same computer.

### The port is already in use

Omit `--port` to choose a free port:

```console
flowmpeg ui
```

Or select another fixed port:

```console
flowmpeg ui --port 8124
```

### FFmpeg is missing

Open **Set up FFmpeg**, run the check, and read the proposed command. The
[installation guide](installation.md) covers platform-specific choices and
custom executable paths.

### A command is disabled

The `ui` command is visible because the form catalog covers every installed
command, but it cannot start another UI from inside the current UI. Run a
second server from a terminal if a separate session is needed.

### A job failed

Read the job card from the bottom upward. The last lines usually contain the
FFmpeg error and Flowmpeg identifier. The [error guide](errors.md) maps stable
identifiers to recovery steps. Run the same operation with **Preview command**
and copy it to a terminal when a larger terminal window is easier to inspect.

### The chosen file no longer exists

Open **Browse** again or edit the path. Saved presets do not move files when a
folder is renamed.

## Terminal equivalents

The UI does not define a second command language. These pairs reach the same
Flowmpeg handlers:

```text
UI Check FFmpeg       -> flowmpeg doctor
UI Trim               -> flowmpeg trim ...
UI Extract audio      -> flowmpeg extract-audio ...
UI Batch transcode    -> flowmpeg batch-transcode ...
UI HLS                -> flowmpeg hls ...
UI Audit media        -> flowmpeg audit-media ...
```

That shared path keeps terminal help, browser forms, previews, doctor checks,
and command metadata tied to the same installed version.
