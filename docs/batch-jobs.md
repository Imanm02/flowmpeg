# Batch jobs from CMD, PowerShell, and Bash

## Save a repeatable batch

I keep repeated jobs in a JSON file so I can review their inputs and settings
before running them again. Save this as `jobs.json` beside the input files:

```json
{
  "schema_version": 1,
  "jobs": [
    {
      "name": "Small phone video",
      "command": ["shrink", "phone.mov", "--max-height", "720", "-o", "phone-small.mp4"],
      "timeout": 600
    },
    {
      "name": "Interview audio",
      "command": ["audio", "interview.mp4", "-o", "interview.mp3"]
    }
  ]
}
```

```console
flowmpeg manifest jobs.json --dry-run --json
flowmpeg manifest jobs.json
flowmpeg manifest jobs.json --continue-on-error --json
```

Each `command` is a list of terminal arguments without the word `flowmpeg`.
Relative media paths are resolved beside the manifest, even when the terminal
is in a different directory. All jobs are validated before the first encode.
Dry runs build commands without reading media or creating outputs.

FFmpeg's `file:` prefix follows the same directory rule. The ready
[archive-copy manifest](../examples/batches/archival-copies.json) reads
`-camera.mkv` beside the JSON file, not beside the terminal. This prefix is
useful when a filename starts with a dash. Copy the example beside that file:

```console
flowmpeg manifest archival-copies.json --dry-run --json
flowmpeg manifest archival-copies.json
```

Its output is `camera-archive.mkv` in the same folder. Remuxing copies the
encoded tracks without another lossy encode; it is not a size-reduction
preset. `file:camera-archive.mkv` and `camera-archive.mkv` are also recognized
as the same destination during the duplicate-output check. Absolute `file:`
paths and remote HTTPS sources keep their original locations. This is
FFmpeg's literal file protocol, not a browser URL with percent-encoded names.

Supported commands are `transcode`, `shrink-video`, `trim`, `resize`,
`extract-audio`, `remux`, `compress-audio`, `normalize-loudness`, `shrink-to-size`,
and `shrink-hdr`, including
their aliases. Setup, browser startup, and nested manifests are not job types.
`doctor --command run-manifest` checks the default capabilities for all of
these operations. Check an individual operation when using fewer formats.

Version 1 accepts only `schema_version` and `jobs` at the root. Each job accepts
`name`, `command`, and optional positive `timeout` in seconds. Names must be
unique. Unknown fields, duplicate JSON keys, more than 1000 jobs, and files
larger than 1 MiB are rejected. Parent output directories must already exist.

Every job needs a distinct output destination, even with `--overwrite`. Paths
such as `small.mp4` and `./small.mp4` refer to the same output and are rejected
before any job starts. Existing hard links and resolved symlink aliases are
checked too. For two versions of one input, use names such as
`phone-chat.mp4` and `phone-archive.mp4`. A later job can still read an earlier
job's output; only repeated output destinations are rejected. This is a
preflight check, not a lock against filesystem changes during execution.

Set execution flags on the outer command. Existing files require an explicit
`flowmpeg manifest jobs.json --overwrite`. The outer `--timeout` overrides
job timeouts. Failed jobs use the same ordered result and cancellation rules
as native folder batches. A manifest is a local text file; keep credentials
out of it and review files received from someone else before execution.

Python callers can load the same validated plans with
`flowmpeg.load_batch_manifest("jobs.json")`, then pass them to `run_batch`.

### Save measured delivery workflows

I keep an HDR-to-SDR delivery and its size-checked upload as two ordered jobs.
The ready manifest is [phone-delivery.json](../examples/batches/phone-delivery.json).
Copy it beside a camera file named `phone-hdr.mov`, or edit that input name:

```console
flowmpeg manifest phone-delivery.json --dry-run --json
flowmpeg manifest phone-delivery.json --json
```

The first job makes `phone-sdr.mp4` after a full metadata scan. The second reads
that intermediate and publishes `phone-upload.mp4` only if it meets the
24,000,000 byte limit. This is two lossy encodes; run the second stage only
when a size cap is required, and keep the original. Both outputs need distinct
names. A failed first job skips the dependent second job by default.

For independent attachments, [upload-deliveries.json](../examples/batches/upload-deliveries.json)
uses a 24 MB meeting target and a silent, 15 FPS support demo under 9 MB:

```console
flowmpeg manifest upload-deliveries.json --dry-run
flowmpeg manifest upload-deliveries.json --continue-on-error --json
```

The manifests in the repository resolve media beside their own location.
Copy them to a media folder or edit their paths before encoding. Inspect the
preview first; the example files do not include camera recordings.

Ordinary plan jobs still have a finalized command in dry-run JSON. Measured
jobs instead have `command: null` and an `explanation`, since source-dependent
bitrates and metadata have not been probed yet. Dry runs do not invent them.
The per-job timeout includes all probes, scans, passes, and publication checks
for that workflow. An outer `--timeout` overrides every per-job value, not the
total batch wall-clock time.

| Result field | Measured workflow meaning |
|---|---|
| `actual_bytes` | Published bytes after success, or rejected candidate bytes for a size failure |
| `target_bytes` | Size-workflow cap when known |
| `hdr_policy` | HDR policy after a successful HDR job |
| `published` | `true` after success, `false` for known pre-publication cancellation or size rejection, otherwise `null` when not established |
| `error_type` | Typed reason for failure, such as `TargetSizeError` |

The candidate stays in the workflow's owned temporary folder until publication.
Rejection cleans that folder and leaves an existing destination unchanged.
Completed earlier outputs remain after a later failure. There is no automatic
retry, resume, or rollback of the whole batch.

Python callers can mix `BatchJob(name, plan)` with `WorkflowJob(name, workflow)`
in `run_batch`. Both support per-job timeouts, progress estimates, and shared
`CancellationToken` handling. Measured jobs use the workflow's default progress
interval, stderr limit, and termination grace; nondefault values for those
three advanced batch controls are rejected when measured jobs are present.

## Convert folders

Python integrations can use `BatchWorkspace` for owned temporary files. Its
root stays absolute even if Python's working directory changes later. Paths
must be portable relative paths: parent traversal, Windows drive-relative or
rooted forms, and existing links that leave the workspace are rejected before
parent directories are created. This is a filesystem preflight check, not a
lock against another process changing paths after validation.

I wrote the native batch command for the common case where a directory of
local videos needs the same web MP4 conversion. It works the same way in CMD,
PowerShell, and Bash because Flowmpeg performs file discovery itself.

Shell loops are still useful for operations such as thumbnails, social
reframing, and audio extraction. Those recipes follow the native command.

For the compression examples, run the broad web-video check first:

```console
flowmpeg doctor --require web-video
flowmpeg doctor --command batch
```

The first check covers a family of delivery commands. The second resolves the
`batch` alias and checks the exact default H.264, AAC, and MP4 requirements.
Treat the results as preflight signals, then run one representative file
before the directory job.

Run one representative file with `--dry-run` before processing the directory:

```console
flowmpeg compress sample.mp4 --crf 30 --dry-run -o small/sample.mp4
```

## Convert a folder in one line

Pass a directory to convert its supported video files without descending into
subdirectories:

```console
flowmpeg batch recordings -o converted
```

Quote a wildcard in CMD so Flowmpeg, rather than the shell, expands it:

```console
flowmpeg batch "recordings/*.mov" -o converted
```

The canonical command and both aliases mean the same thing:

```console
flowmpeg batch-transcode recordings -o converted
flowmpeg batch-convert recordings -o converted
```

Use `shrink-batch` when the same folder needs smaller HEVC MP4 files with
size-reduction controls:

```console
flowmpeg shrink-batch "recordings/*.MOV" -o small-recordings
flowmpeg shrink-batch recordings -o small-recordings --recursive
```

A dedicated output subfolder can live inside the source folder:

```console
flowmpeg shrink-batch recordings -o recordings/small --recursive --dry-run --json
flowmpeg shrink-batch recordings -o recordings/small --recursive
```

Directory and wildcard discovery skip an output directory nested beneath the
discovery root, including files under its subdirectories. A later run will
not create `-small-small` copies from that output tree. Existing destinations
still need `--overwrite` to be replaced. This rule also applies to `batch`.
An exact input filename remains explicit, so it can refer to a prior export.
When source and output directories are the same, discovery does not skip the
whole source directory; use separate folders to keep reruns predictable.

The default shrink batch output name adds `-small`, so `recording.mov` becomes
`small-recordings/recording-small.mp4`. The same command accepts `--codec`,
`--crf`, `--max-height`, `--fps`, `--audio-codec`, and `--audio-bitrate`:

```console
flowmpeg shrink-batch "recordings/*.MOV" --max-height 720 --fps 30 --crf 28 -o small-recordings
flowmpeg shrink-batch "meetings/*.MOV" --audio-codec opus --audio-bitrate 32k -o small-meetings
flowmpeg shrink-batch "client/*.MOV" --codec h264 --audio-codec aac --crf 27 -o client-small
```

Flowmpeg recognizes common local video suffixes including MP4, MOV, MKV,
WebM, AVI, MPEG, MTS, and M2TS. An exact file path is accepted even when its
suffix is outside that discovery list.

### Search subdirectories

```console
flowmpeg batch recordings -o converted --recursive
flowmpeg batch "recordings/**/*.mov" -o converted --recursive
```

Directory entries are sorted by path. Repeated paths are removed, so the same
file is not encoded twice when two input patterns overlap.

### Control output names

The default output name is the source stem plus `.mp4`. Add text to every
stem when the result should be easy to distinguish:

```console
flowmpeg batch recordings -o converted --name-suffix=-web
```

| Source | Default output | With `--name-suffix=-web` |
|---|---|---|
| `intro.mov` | `converted/intro.mp4` | `converted/intro-web.mp4` |
| `lesson.mkv` | `converted/lesson.mp4` | `converted/lesson-web.mp4` |
| `silent.webm` | `converted/silent.mp4` | `converted/silent-web.mp4` |

If two sources would create the same output path, the command stops before
starting FFmpeg. For example, `camera/clip.mov` and `phone/clip.mkv` both map
to `converted/clip.mp4`.

### Preview every FFmpeg command

```console
flowmpeg batch recordings -o converted --dry-run
flowmpeg batch recordings -o converted --dry-run --json
```

Dry runs discover and validate the inputs but do not create the output
directory. JSON contains an ordered `jobs` array with each name, destination,
and redacted command.

### Handle silent inputs and time limits

```console
flowmpeg batch captures -o converted --no-audio
flowmpeg batch recordings -o converted --timeout 300
```

The timeout applies to each file, not to the batch total. The default audio
mode checks each source at run time and uses a video-only plan when the source
has no audio. `--no-audio` skips that check and always creates silent output.

### Choose the failure policy

The default stops after the first failure:

```text
COMPLETED intro.mov
FAILED    broken.mov
SKIPPED   lesson.mov
SKIPPED   outro.mov
```

Use this when later outputs depend on every earlier file succeeding:

```console
flowmpeg batch recordings -o converted
```

Use `--continue-on-error` when each file is independent:

```console
flowmpeg batch recordings -o converted --continue-on-error
```

```text
COMPLETED intro.mov
FAILED    broken.mov
COMPLETED lesson.mov
COMPLETED outro.mov
```

Successful final outputs remain in the selected output directory. Flowmpeg
does not delete completed work because another source fails later.

### Protect existing outputs

Without `--overwrite`, Flowmpeg checks every planned output before the first
job starts. One existing destination stops the whole batch with exit code 4:

```console
flowmpeg batch recordings -o converted
```

Replace those final files only when they are known rebuilds:

```console
flowmpeg batch recordings -o converted --overwrite
```

### Read the result as data

```console
flowmpeg batch recordings -o converted --continue-on-error --json
```

An example result shape is:

```json
{
  "counts": {
    "cancelled": 0,
    "completed": 18,
    "failed": 1,
    "skipped": 0
  },
  "elapsed": 94.8,
  "ok": false,
  "schema_version": 1
}
```

The real object also contains an ordered `items` array. Each item has a name,
state, elapsed time, output paths, and an error type when it failed.

```text
Example batch, 19 files
completed  ##################  18
failed     #                   1
cancelled                      0
skipped                        0
```

These numbers show the report layout. Actual counts and times come from the
current run.

### Exit codes

| Result | Exit code |
|---|---:|
| Every job completed | 0 |
| Invalid source, pattern, or duplicate output | 2 |
| FFmpeg or FFprobe is unavailable | 3 |
| A final output already exists | 4 |
| FFmpeg failed | 6 |
| A job exceeded its timeout | 7 |
| The batch was cancelled or interrupted | 130 |

## Keep failed prerequisites from producing stale deliveries

Jobs can declare `depends_on` using exact earlier job names. Dependencies do
not reorder the manifest: put prerequisites first. Unknown names, repeated
names, self-dependencies, and forward references fail before any job starts.
Cycles therefore cannot enter execution. Existing version-one manifests
without this field keep their ordered behavior.

The ready [conference review manifest](../examples/batches/conference-review.json)
has this structure:

```text
Camera master ---> Upload copy
              ---> Review excerpt
Independent slides
```

Put `camera.mov` and `slides.mov` beside a copy of the manifest, then preview
and run it:

```console
flowmpeg manifest conference-review.json --dry-run --json
flowmpeg manifest conference-review.json --continue-on-error --json
```

| Job | Requires | If Camera master fails |
|---|---|---|
| Camera master | Nothing | Failed |
| Upload copy | Camera master | Skipped, no size measurement or encode |
| Review excerpt | Camera master | Skipped, no trim encode |
| Independent slides | Nothing | Still runs with `--continue-on-error` |

A skipped dependent reports `error_type: "DependencyFailed"` and a `blocked_by`
list. A dependent of that skipped job points to its immediate prerequisite,
so the result list preserves the causal chain. An old `camera-master.mp4`
does not count as a successful prerequisite. The current run must complete
the named producer. The batch still exits with the first real failure code.
Without `--continue-on-error`, the first failure stops all remaining jobs,
including independent ones.

Python uses immutable dependency tuples:

```python
from flowmpeg import BatchJob, run_batch, shortcuts as ff

jobs = (
    BatchJob("Master", ff.transcode("camera.mov", "master.mp4")),
    BatchJob("Poster", ff.thumbnail("master.mp4", "poster.jpg", at=15), depends_on=("Master",)),
    BatchJob("Slides", ff.transcode("slides.mov", "slides-review.mp4")),
)
result = run_batch(jobs, continue_on_error=True)
for item in result.items:
    print(item.name, item.status, item.blocked_by)
```

`WorkflowJob` accepts the same field for HDR, size-checked, and loudness stages. A
dependency is an execution rule, not a filesystem access restriction. Paths
still follow the manifest's existing relative-path rules.

## Save measured podcast deliveries

Copy the ready [podcast delivery manifest](../examples/batches/podcast-delivery.json)
beside `interview.wav` and `intro.wav`:

```console
flowmpeg manifest podcast-delivery.json --dry-run --json
flowmpeg manifest podcast-delivery.json --continue-on-error --json
```

The interview is measured and normalized to the chosen minus 18 LUFS target,
then encoded as WAV. A dependent job converts that completed WAV to a lossless
FLAC archive. The intro is independent, so it can still run if the interview
fails. This is a starting delivery choice, not a rule for every podcast host.

Put `measurement_timeout` on the job, outside its command list. It caps the
analysis pass within that job's shared `timeout` budget. Both passes run;
`--analyze-only` is not accepted inside a saved workflow job. Dry runs do not
measure input and cannot invent the measured second-pass command.

Results retain first-pass values in `loudness`, the actual published byte
count in `actual_bytes`, and one of these `failed_stage` values on failure:

| Stage | Meaning |
|---|---|
| preflight | Destination and workflow checks |
| measurement | First-pass analysis, including a deadline reached there |
| encoding | Building and running the measured second pass |
| publication | Final cancellation, deadline, destination, and file publication checks |

For example, selected fields from a second-pass failure look like:

```json
{
  "name": "Interview loudness",
  "status": "failed",
  "error_type": "ExecutionError",
  "failed_stage": "encoding",
  "published": false,
  "loudness": {"integrated_lufs": -24.0}
}
```

The full `loudness` object also includes true peak, loudness range, threshold,
offset, source, selected track, and target values. Before analysis succeeds it
is `null`. A silent input may lack finite measurements; that is a validation
failure, not a successful zero-LUFS normalization.

Workflow execution encodes into a temporary sibling workspace and publishes
only a nonempty successful candidate. A failed or cancelled encode keeps an
existing destination. Publication failures can report `published: null` when
the final state cannot be confirmed. Without overwrite, publication requires
filesystem hard-link support. The destination's parent must already exist.
The lower-level `workflow.plan(measurement)` remains an ordinary plan and does
not provide staged publication on its own.

Direct workflow callers can use `run(on_stage=callback, cancelled=predicate)`.
Stage callbacks run on the calling thread. Measurement is reported first
without values, then with its completed values, before encoding begins.
Progress callbacks retain the runner's separate callback-thread behavior.

Python can submit the same measured job:

```python
from flowmpeg import WorkflowJob, normalize_loudness_two_pass, run_batch

workflow = normalize_loudness_two_pass("interview.wav", "interview-normalized.wav", target_integrated=-18)
result = run_batch((WorkflowJob("Interview", workflow, timeout=1800, measurement_timeout=600),))
for item in result.items:
    print(item.name, item.status, item.failed_stage)
    if item.loudness is not None:
        print(item.loudness.integrated_lufs)
```

## Build a batch in Python

Named jobs can use any `Plan`, so one batch is not limited to the terminal
command's web MP4 conversion:

```python
import flowmpeg
from flowmpeg import shortcuts as ff

jobs = (
    flowmpeg.BatchJob("intro", ff.transcode("intro.mov", "web/intro.mp4")),
    flowmpeg.BatchJob("lesson", ff.resize("lesson.mp4", "web/lesson.mp4", width=1280)),
    flowmpeg.BatchJob("audio", ff.extract_audio("talk.mp4", "web/talk.mp3")),
)

result = flowmpeg.run_batch(jobs, continue_on_error=True)
for item in result.items:
    print(item.name, item.status, item.outputs)
```

The result always follows job order. Its counts separate completed, failed,
cancelled, and skipped jobs.

### Cancel a running group

`CancellationToken` is thread-safe. A UI, signal handler, or controller thread
can call `cancel()`. The active FFmpeg process tree is stopped, and jobs that
have not started are marked cancelled.

```python
import flowmpeg
from flowmpeg import shortcuts as ff

token = flowmpeg.CancellationToken()
jobs = (
    flowmpeg.BatchJob("one", ff.transcode("one.mov", "out/one.mp4")),
    flowmpeg.BatchJob("two", ff.transcode("two.mov", "out/two.mp4")),
)

token.cancel()
result = flowmpeg.run_batch(jobs, token=token)
print(result.cancelled)
```

The terminal command maps Ctrl+C to exit code 130 and uses the same process
tree cleanup in the runner.

### Keep temporary intermediates separate

Use `BatchWorkspace` for files that are not final deliverables. It creates a
unique directory and removes everything under it when the context exits,
including after an exception:

```python
import flowmpeg
from flowmpeg import shortcuts as ff

with flowmpeg.BatchWorkspace() as workspace:
    intermediate = workspace.allocate("stage/voice.wav")
    job = flowmpeg.BatchJob(
        "extract voice",
        ff.extract_audio("interview.mp4", intermediate, codec="wav"),
    )
    result = flowmpeg.run_batch((job,))
    print(result.ok)
```

Workspace paths reject absolute values and parent traversal. Final batch
outputs do not use this workspace automatically because deleting a completed
deliverable would be surprising.

If an editor or preview player still has an intermediate open, Windows can
refuse to remove it. When an encode has already failed or been cancelled,
Flowmpeg keeps that original exception and emits a `RuntimeWarning` about the
cleanup failure. Warning filters that turn warnings into errors do not replace
the original failure. Close the application holding the temporary file, then
call `workspace.cleanup()` again. Save `workspace.root` before leaving the
context if you need to inspect the files.

A cleanup failure after an otherwise successful `BatchWorkspace` context
still raises its filesystem error. Size-checked, HDR, and measured loudness
workflows follow the same original-error rule; a cleanup failure without an
earlier error raises `FlowmpegError`. A workflow may already have published
its final output at that point. Check the destination before retrying.

## Shell loops for other commands

The next patterns apply one non-batch Flowmpeg command to a folder. Every
editing command still protects an existing output, so a repeated loop stops
or reports files it would replace unless `--overwrite` is explicit.

## CMD

CMD uses one percent sign in an interactive prompt and two percent signs in a
`.bat` file.

### Compress every MP4 from an interactive prompt

```bat
(if not exist small mkdir small) & for %F in (*.mp4) do flowmpeg compress "%F" --crf 30 -o "small\%~nF.mp4"
```

**Input:** every `.mp4` in the current directory.

**Output:** one H.264 MP4 in `small` for each input. `interview.mp4` becomes
`small\interview.mp4`.

### Put the same job in a batch file

```bat
@if not exist small mkdir small
@for %%F in (*.mp4) do flowmpeg compress "%%F" --crf 30 -o "small\%%~nF.mp4" || exit /b 1
```

The `|| exit /b 1` part stops at the first failed edit. Remove that part when
later files should still be attempted.

### Extract audio from every MP4

```bat
(if not exist audio mkdir audio) & for %F in (*.mp4) do flowmpeg audio "%F" --codec mp3 --bitrate 192k -o "audio\%~nF.mp3"
```

**Output:** `audio\name.mp3` for each source. Video is not included.
Use `doctor --require audio-files` as a broad audio-format preflight.

### Speed up a folder of silent captures

```bat
(if not exist fast mkdir fast) & for %F in (*.mp4) do flowmpeg speed "%F" --factor 4 --no-audio -o "fast\%~nF.mp4"
```

`--no-audio` matters here because speed changes normally filter both video and
audio timing.

### Make review sheets

```bat
(if not exist sheets mkdir sheets) & for %F in (*.mp4) do flowmpeg sheet "%F" --columns 5 --rows 3 --interval 10 -o "sheets\%~nF.jpg"
```

Each JPEG has 15 cells and up to 15 sampled frames. A short source can leave
cells empty. Use `doctor --require analysis-images` as a broad image-output
preflight.

## PowerShell

PowerShell exposes the full input path and base filename as properties, which
avoids manual string slicing.

### Compress a directory

```powershell
New-Item -ItemType Directory -Force small | Out-Null
Get-ChildItem -File *.mp4 | ForEach-Object { flowmpeg compress $_.FullName --crf 30 -o (Join-Path "small" ($_.BaseName + ".mp4")); if ($LASTEXITCODE -ne 0) { throw "Flowmpeg failed for $($_.FullName)" } }
```

### Reframe every clip for vertical delivery

```powershell
New-Item -ItemType Directory -Force vertical | Out-Null
Get-ChildItem -File *.mp4 | ForEach-Object { flowmpeg social $_.FullName --target vertical --fill blur -o (Join-Path "vertical" ($_.BaseName + ".mp4")); if ($LASTEXITCODE -ne 0) { throw "Flowmpeg failed for $($_.FullName)" } }
```

**Output:** 1080 by 1920 MP4 files with the full source shown over a blurred
background.

### Continue after a failed file and record its name

```powershell
Get-ChildItem -File *.mp4 | ForEach-Object { flowmpeg thumb $_.FullName --at 5 -o (Join-Path "thumbs" ($_.BaseName + ".jpg")); if ($LASTEXITCODE -ne 0) { $_.Name | Add-Content failed-files.txt } }
```

Create `thumbs` first. A failed source name is appended to
`failed-files.txt`; successful files produce one JPEG.

### Read the command catalog as data

```powershell
(flowmpeg commands --json | ConvertFrom-Json).commands | Where-Object category -eq audio | Select-Object name, aliases, summary
```

This prints only audio commands from the installed catalog. It does not start
FFmpeg. The top-level object contains `schema_version` and `commands` fields.

## Bash

Quote every expansion so spaces in filenames remain one argument.

### Compress all MP4 files and stop on failure

```bash
mkdir -p small && (shopt -s nullglob; for file in ./*.mp4; do flowmpeg compress "$file" --crf 30 -o "small/$(basename "${file%.mp4}").mp4" || exit $?; done)
```

### Create square social copies

```bash
mkdir -p square && (shopt -s nullglob; for file in ./*.mp4; do name=$(basename "${file%.mp4}"); flowmpeg social "$file" --target square --fill fit -o "square/$name.mp4" || exit $?; done)
```

The result keeps the complete image inside a 1080 by 1080 frame and pads the
remaining area.

### Extract one thumbnail per source

```bash
mkdir -p thumbs && (shopt -s nullglob; for file in ./*.mp4; do name=$(basename "${file%.mp4}"); flowmpeg thumb "$file" --at 5 -o "thumbs/$name.jpg" || printf '%s\n' "$file" >> failed-files.txt; done)
```

This version continues after a failure and records the input path.

## Safer batch choices

| Situation | Choice | Reason |
|---|---|---|
| First run on unfamiliar media | Add `--dry-run` to one file | Inspect maps and filters before processing |
| Destination may already contain work | Keep the default | Existing outputs remain untouched |
| Outputs are disposable rebuilds | Add `--overwrite` | Each destination may be replaced |
| Input videos have no audio | Add `--no-audio` | Audio filters must not request a missing track |
| Files may use different tracks | Run `flowmpeg probe` first | Default shortcuts select the first matching stream |
| A required encoder may be absent | Run `doctor --require GROUP` | Get a broad preflight result before the loop |

Native batches and these shell loops run one FFmpeg process at a time. This
keeps ordering stable and prevents several encoders from competing for the
same CPU and disk at once. Native batches add state reporting, cancellation,
and temporary workspaces; shell loops keep the failure behavior of their
chosen shell.
