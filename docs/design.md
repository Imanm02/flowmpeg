# Design notes

Flowmpeg separates description, compilation, inspection, and execution. That
boundary keeps most behavior testable without an FFmpeg process.

## Layers

```text
Installed command
        |
Path-to-path shortcuts
        |
Clip methods and recipes
        |
Typed stream graph
        |
Pure command compiler
        |
Probe and process runner
        |
FFprobe and FFmpeg
```

`InputNode` and `FilterNode` values are frozen dataclasses. A stream is a typed
reference to one node output. Combining streams merges their graphs by internal
node identity, while labels are assigned later from topological order.

The recipe layer does not own a second graph format. Audio mixing, overlays,
and clip operations all expand into the same filter nodes exposed by the
low-level API.

Shortcuts are a thin path-level layer. They return ordinary `Plan` objects and
do not probe inputs, start processes, or introduce another graph format.

The installed command parses terminal arguments, calls those same shortcuts,
and either prints or runs the returned plan. It does not maintain a second set
of media operations. `probe` and `doctor` are direct read-only commands because
their result is information rather than an output plan.

## Compiler rules

- Compilation returns an immutable `CompiledCommand`.
- Global arguments appear before inputs.
- Input arguments appear immediately before their matching `-i`.
- Output maps and arguments appear before their destination.
- Filter labels are based on stream kind and traversal order.
- Every filtered output must have one consumer.
- Filter values escape FFmpeg option and graph separators.
- Compilation performs no filesystem writes and starts no process.

Input streams may be mapped directly. Filter outputs that need fanout must pass
through `split` or `asplit`, which keeps the cost visible in the graph.

## Inspection and secrets

`Plan.raw_argv()` exposes the exact command tokens. It is intended for process
execution and advanced debugging. `Plan.command()` formats a redacted copy for
display. URL user information and known secret-bearing header values are hidden
from command displays and captured errors.

## Process runner

The synchronous runner reserves stdout for `-progress pipe:1` and drains stderr
on another thread. A separate callback thread delivers progress. Pending
events coalesce to the latest record when a callback is slow; callbacks must
not assume they run on a GUI's main thread. Callback exceptions reach the
caller after process cleanup. Stderr storage is bounded, timeout cleanup first
terminates the child, and a later kill is used when the grace period expires.

Both readers must finish before success is reported. An unexpected progress
parser or stream-read error stops and reaps the running child, closes pipes,
and propagates the original error. A failure after the child exits also
prevents a successful result.

Malformed numeric protocol fields are different from reader failures. They
become `None` in the typed report while their text stays in `raw`. An invalid
record state is discarded, and the next valid record can still be reported.
For example, a custom monitor can handle unavailable speed without inventing
a zero value:

```python
from flowmpeg.progress import ProgressParser

parser = ProgressParser(expected_duration=120)
parser.feed_line("out_time_us=30000000")
parser.feed_line("speed=N/A")
reading = parser.feed_line("progress=continue")
if reading is not None:
    print(reading.percent, reading.speed)
```

The output is `25.0 None`. Nonfinite rates and timestamps outside Python's
duration range do not crash the reader. A usable `out_time` clock can supply
the time when `out_time_us` is invalid. Direct parser duration estimates must
be positive and finite, matching the runner's control validation.

The runner also bounds input before retaining diagnostic or raw progress
text. Limits count decoded characters, not encoded file bytes:

| Resource | Limit |
|---|---:|
| One stdout or stderr line, excluding its terminator | 16,384 characters |
| Distinct fields in one progress record, including its terminator | 256 |
| Received key/value text in one progress record, including repeated keys | 65,536 characters |
| Default retained redacted stderr tail | 128,000 characters |

Reads request at most one line plus a two-character terminator, even if a
process never sends a newline. A limit violation raises `ProtocolLimitError`,
stops the child, and reaches the caller. Records are never reported as valid
after truncation. Completed records reset the raw-field budget, so a long
recording is not limited to a fixed number of progress updates.

For a custom media executable that emits an unusually long log line, this
means a typed failure instead of retaining the entire line in memory. Inspect
its logging format or metadata; increasing the encoder timeout does not
increase these memory bounds. The terminal reports the failure as `FMG600`.

Raw media pipes are outside this runner's first contract. They need a separate
transport design so progress, logs, and media bytes cannot collide.

### Launchers and inherited pipes

Media processes keep an ownership record until their readers finish. On
Windows, the child is created suspended, assigned to a private
[job object](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects),
then resumed. Descendants inherit the job; closing its last handle terminates
remaining members. Assignment failure stops the suspended child rather than
running it without ownership. No security policy or machine setting changes.

POSIX systems retain the new session's process-group identifier even after
the group leader exits. Cancellation signals that group, not a rediscovered
launcher PID. Windows cancellation terminates the job; POSIX cleanup first
signals termination and then kills remaining members. Job/group ownership is
released on success as well as failure, including for descendants that closed
their inherited output pipes.

For a camera-import application using an FFmpeg launcher:

```python
from flowmpeg import CancellationToken, shortcuts as ff

token = CancellationToken()
plan = ff.trim("camera.mov", "review.mp4", duration=30)
plan.run(ffmpeg="camera-ffmpeg-launcher", timeout=300, cancelled=token.is_cancelled)
```

If the launcher exits first and its encoder keeps the diagnostic pipes open,
the timeout or token still stops the owned encoder. Probe, HDR capability,
analysis, and UI job processes use the same ownership mechanism. Readers
close their own pipes; the caller does not wait indefinitely for a pipe lock.

This is process lifecycle management, not a sandbox for hostile programs.
A POSIX child that deliberately creates a different session can escape its
original group. Wrappers must not daemonize or deliberately detach their
workers. Use a normal foreground FFmpeg executable unless a launcher is
needed, and do not depend on cancelled output bytes being usable.

`Plan.run(cwd=...)` interprets relative media paths in that process directory.
Input/output alias checks, existing-output checks, and automatic audio probes
use the same directory as FFmpeg. This does not change Python's own working
directory or rewrite the command arguments. An overwrite request still cannot
replace a source through an absolute/relative path alias.

```python
from flowmpeg import shortcuts

plan = shortcuts.trim("input.mp4", "clip.mp4", duration=10)
print(plan.compile(cwd="recordings").display())
```

Running `plan.run(cwd="recordings")` reads `recordings/input.mp4` and writes
`recordings/clip.mp4`. The directory must exist. Compiling with the same `cwd`
lets an application validate filesystem aliases before it starts the process.

Cancellation is checked before and between automatic audio probes. A plan
cancelled before startup does not inspect its media or launch FFmpeg. An
in-progress probe also checks the cancellation predicate while waiting, even
when its own timeout is disabled. Cancellation stops and reaps that probe
before the encoder can start. The predicate must be callable; exceptions
raised by application code keep their original type after cleanup.

An ordinary plan shares one `timeout` budget across validation, every automatic
audio probe, and encoding. Each probe is limited to the smaller of
`probe_timeout` and the remaining budget. An exhausted probe budget prevents
the encoder from starting. `RunResult.elapsed` includes those audio checks.
With `timeout=None`, the whole-job deadline is disabled but the default
ten-second per-probe limit still applies.

For two camera clips that may be silent:

```python
from flowmpeg import shortcuts as ff

plan = ff.join_normalized(("camera-one.mp4", "camera-two.mp4"), "review.mp4")
plan.run(timeout=300, probe_timeout=5)
```

If both probes consume four seconds, encoding has about 292 seconds left,
not another 300 seconds. A silent input selects the video-only fallback and
ends further audio probing. This time limit does not change the output's
duration, and ordinary plans do not roll back output bytes after cancellation.

## Probe model

The common `probe()` path converts FFprobe JSON into frozen container and stream
objects. Missing and `N/A` fields become `None`. Exact ratios remain rational
values. `probe_raw()` remains available for packets, frames, or fields that do
not belong in the common model.

Both inspection functions accept `cancelled=token.is_cancelled`. All calls use
bounded concurrent pipe reads, including calls without a predicate. A local probe timeout
raises `ProbeError`. When probing spends the remaining shared plan, size, or
HDR workflow deadline, that workflow raises `JobTimeoutError` instead. A
shorter per-probe limit remains a `ProbeError`, so callers can distinguish a
slow inspection from an exhausted delivery budget.

Inspection retains at most 8 MiB of stdout and 128 KiB of stderr, measured as
received bytes. A limit violation stops the child and raises `ProbeError`.
No truncated JSON is parsed. Before decoding JSON, a quote-aware pass rejects
nesting deeper than 64 containers; integer literals are limited to 1,024
digits on every supported Python version. Braces inside escaped metadata
strings do not count toward nesting. A large single-line tag can be valid
within the total byte budget; the analysis reader's per-line limit is not
imposed on FFprobe JSON.

## Workflow boundary

Measured loudness normalization uses `LoudnessWorkflow`. It owns an analysis
pass and the `Plan` built from that measurement. Building the workflow starts
nothing. Callers can inspect the first command, run only the measurement, build
the exact second plan, or run both passes.

`TargetSizeWorkflow` owns two video passes, bitrate estimates, and checked
publication. `HdrWorkflow` owns source inspection, colour-policy checks, and a
staged candidate. Async execution can share the compiled command and result
models instead of introducing another builder.

Generated wrappers for every FFmpeg filter are not part of the current design.
Typed helpers will be added for common operations, while `filter()` remains the
escape hatch for the rest of FFmpeg.
