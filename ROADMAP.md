# Flowmpeg roadmap

This file tracks verified bugs, current limits, and planned work. Items are
ordered by user impact. A checked item should point to shipped behavior, not
only a discussion or test placeholder.

## Verified bugs

### P1

- [x] Redact secret query values in displayed URLs, including signed URL keys.
- [x] Redact input and output values printed by `Plan.explain()`.
- [x] Redact completed destination paths before the CLI prints them.
- [x] Convert FFmpeg startup permission and operating-system failures into a
  typed Flowmpeg error instead of a traceback.
- [x] Convert FFprobe startup permission and operating-system failures into a
  typed Flowmpeg error instead of a traceback.
- [x] Reject `-` as a synchronous runner input or output because the runner
  reserves stdin and stdout.
- [x] Reject local output aliases such as relative paths, file URLs, hard
  links, and symbolic links in one plan.
- [x] Reject a local output that resolves to one of the plan inputs, including
  file URLs and filesystem links.
- [x] Make passthrough-audio video shortcuts work with silent input files
  without mapping a missing audio stream.
- [x] Guarantee even H.264 dimensions for compression, resize, crop, and grid
  outputs.
- [x] Accept integer audio speed factors without calling float-only methods.
- [x] Redact runner and probe errors before keeping a bounded tail.
- [x] Reject raw FFmpeg options that can replace Flowmpeg inputs, mappings,
  filter graphs, overwrite policy, or progress channels.
- [x] Parse FFprobe sample aspect ratios that use colon notation.
- [x] Verify that configured FFmpeg and FFprobe paths identify the requested
  programs.
- [x] Normalize Windows extended path prefixes before checking new output
  aliases.
- [x] Put a safe resource bound around two-pass edge-silence trimming.
- [x] Make doctor requirements cover every filter and output capability used by
  each public command.
- [x] Let audio-transforming timeline shortcuts detect a missing input audio
  stream without a separate probe or `--no-audio` choice.

### P2

- [x] Store the executable kind on missing and unusable binary errors so
  FFmpeg paths containing the word `probe` are classified correctly.
- [x] Keep `ExecutionError` messages short while retaining bounded stderr in
  the structured field.
- [x] Bound probe failure text shown by the CLI.
- [x] Prefer the causal FFmpeg line when choosing a short failure reason.
- [x] Distinguish missing capabilities from capability checks that failed or
  timed out.
- [x] Validate audio bitrate syntax before building a command.
- [x] Ignore audio bitrate controls when audio output is disabled.
- [x] Reject Boolean audio, video, and subtitle stream indexes.
- [x] Reject unordered filter option collections.
- [x] Reject duplicate filter option names.
- [x] Strengthen runtime validation for graph model values.
- [x] Reject optional filter inputs and optional filter outputs built through
  low-level model values.
- [x] Validate direct Python probe timeouts before starting FFprobe.
- [x] Add a package-manager timeout and map timeout failures to `FMG304`.
- [x] Treat end-of-file at the setup confirmation prompt as cancellation.
- [x] Let setup inspect custom FFmpeg and FFprobe executable paths.
- [x] Include tool return codes and bounded failure reasons in doctor JSON.
- [x] Reject nonfinite, Boolean, text, and oversized runner control values.
- [x] Reject malformed numeric and switch values in public audio and video
  recipes.
- [x] Treat dangling symbolic links as existing outputs during preflight.
- [x] Keep cleanup warnings from replacing the active job error.
- [x] Normalize null outputs according to the current operating system.
- [x] Reject unordered filter streams, arguments, and output kinds.
- [x] Test the dependency versions recorded in `uv.lock` in CI.
- [x] Stop the full FFmpeg process tree after a timeout or callback failure.
- [x] Bound or coalesce queued progress events when a callback is slow.
- [x] Make package-manager timeouts stop descendant processes.

## Product and discovery work

- [x] Add a central command catalog with category, alias, input, output, and
  capability metadata.
- [x] Add `flowmpeg commands` with category filtering.
- [x] Add machine-readable command catalog output.
- [x] Add category and search filters to `flowmpeg examples`.
- [x] Add `doctor --require GROUP` for scripts that depend on one feature
  group.
- [x] Add an optional doctor smoke test that encodes and probes a tiny generated
  input.
- [x] Stop the full doctor smoke-test process tree when a stage times out.
- [x] Keep Windows process-group flags valid under POSIX type checking.
- [x] Accept shortcut aliases in exact doctor command checks.
- [x] Add a one-line command that burns external subtitles into video frames.
- [x] Add VP9 and Opus WebM delivery shortcuts with explicit quality controls.
- [x] Support Opus output across extraction and filtered audio shortcuts.
- [x] Normalize mismatched video and audio formats before joining clips.
- [x] Add policy-based media audits with stable findings and JSON output.
- [x] Split doctor requirements by the exact encoders and muxers each command
  needs.
- [x] Infer progress duration for start and end trims.
- [x] Infer doubled progress duration for boomerang outputs.
- [x] Add a documentation landing page organized by task.
- [x] Add a generated project statistics report from source metadata.
- [x] Test that generated statistics remain current.
- [x] Parse documented terminal options, not only command names.
- [x] Build safe graph examples without starting FFmpeg.
- [x] Execute CMD, PowerShell, and Bash loop examples in documentation tests.
- [x] Add built-in examples for every editing, inspection, and help command.
- [x] Keep built-in example categories aligned with the command catalog.
- [x] Add creator, podcast, privacy, archive, copy, inspect, and silent-input
  tags to commands and examples.
- [x] Generate the CLI command map from the command catalog.
- [x] Add effects and metadata to the documentation task index.
- [x] Add a before-and-after media comparison command with JSON output.
- [x] Expand demo media with a second clip, silent video, logo, music, and image
  sequence inputs.
- [x] Run join, grid, watermark, social, GIF, contact sheet, crossfade, and
  metadata cleanup in the demo lab.
- [x] Document that exit code 3 also covers an unmet doctor requirement.
- [x] Add an encode, copy, and filter behavior matrix.
- [x] Add a stream retention and track-selection matrix.
- [x] Add a social frame dimension and fill-mode comparison.
- [x] Add a plan lifecycle and failure-path diagram.
- [x] Add a podcast voice-chain diagram.
- [x] Add a fixed-region privacy blur coordinate diagram.
- [x] Add probe-first examples for secondary tracks.
- [x] Add CMD, PowerShell, and Bash batch examples.
- [x] Add a generated demo-media script based on FFmpeg test sources.
- [x] Add an education workflow from trim through selectable captions.
- [x] Add a podcast workflow from voice cleanup through tags and audiogram.
- [x] Add a tape review workflow with deinterlacing and review images.
- [x] Add a creator workflow for product demos and derived previews.
- [x] Add stream-copy metadata tagging for mixed media files.
- [x] Add an HEVC MP4 shortcut with exact doctor checks.
- [x] Add sample-rate and channel-layout audio conversion.
- [x] Add selective stream-copy container remuxing.
- [x] Add typed EBU R128 loudness measurement reports.
- [x] Add direct audio-track trimming with end or duration.
- [x] Add bounded decibel gain for selected audio tracks.
- [x] Add matched audio edge fades with duration checks.
- [x] Add bounded audio synchronization delays.
- [x] Add normalized end-to-end audio joins.
- [x] Add AV1 and Opus WebM delivery output.
- [x] Add exact-duration media looping with silent input fallback.
- [x] Add pitch-preserving audio tempo changes.

## Local browser interface

- [x] Add `flowmpeg ui` with `app` and `gui` aliases.
- [x] Generate browser forms from the public command parser and catalog.
- [x] Cover every canonical command in the generated form schema.
- [x] Compile submitted fields into argument tuples without a shell.
- [x] Preview quoted one-line commands without starting a process.
- [x] Bind the server only to IPv4 or IPv6 loopback addresses.
- [x] Require a random launch token for state-changing requests.
- [x] Bound request bodies and retained process output.
- [x] List local path metadata without serving file contents.
- [x] Support file, folder, multi-file, and output path roles.
- [x] Restrict new folders to direct children of the displayed folder.
- [x] Queue local jobs and report stable job states.
- [x] Cancel queued jobs and running process trees.
- [x] Confirm overwrite and package installation actions.
- [x] Store named presets and favorites in browser-local storage.
- [x] Add command search, category filters, and quick-start tasks.
- [x] Add light, dark, and system theme choices.
- [x] Add keyboard controls and reduced-motion styling.
- [x] Package HTML, CSS, and JavaScript in the Python wheel.
- [x] Add source-backed UI form and UI test counts.
- [x] Exercise setup checks through a real browser and local server.

## Current limits

- Shortcuts select explicit first streams unless a track option says otherwise.
- Timeline shortcuts inspect audio streams at run time and use a video-only
  fallback when a source is silent.
- Fixed-region blur does not track a moving face, plate, or screen area.
- Compression quality settings do not guarantee a smaller file than every
  possible input. Measure the result before choosing a delivery setting.
- HDR workflows support static PQ and HLG. The default metadata sample does
  not certify every frame. Full-file scans inspect what the decoder exposes;
  neither mode promises Dolby Vision or HDR10+ metadata preservation.
- Target-size encoding can reject an oversized candidate. Without overwrite,
  staged publication requires a filesystem with hard-link support.
- `add-subtitles` creates a selectable MP4 text track. `burn-subtitles` renders
  external text into video frames through FFmpeg's libass-backed filter.
- Metadata removal copies selected first streams. It does not claim to remove
  every private byte from every container format.
- Reverse video and reverse audio filters buffer decoded media in memory.
- HLS, DASH, and extracted frames own dedicated marked directories. Other
  future multi-file outputs need the same contract before becoming shortcuts.
- Native batches run one FFmpeg process at a time. They do not schedule several
  encoders in parallel. Completed final outputs remain after a later failure.
- The browser UI saves bounded local job history. Unfinished records become
  interrupted after a restart and are never resumed automatically.
- UI preferences use one browser profile by default. An explicit local
  preferences file can share them across ports and profiles. Presets can also
  be exported to and imported from a local JSON file.
- The path picker is an in-page local browser, not an operating-system file
  dialog.

## Completed workflows

- [x] Exclude nested batch output folders from automatic source discovery.
- [x] Expose phone-video colour signalling and rotation in typed probe reports.
- [x] Reject saved batch output aliases before any job starts.
- [x] Turn FFmpeg silence detection into typed intervals and terminal JSON.
- [x] Report black video intervals with configurable picture and time levels.
- [x] Report scene-change timecodes for chapter and thumbnail candidates.
- [x] Suggest crop rectangles from measured border data.
- [x] Check delivery constraints such as duration, dimensions, and codecs.
- [x] Add measured two-pass loudness normalization as a workflow.
- [x] Define owned artifact sets for HLS and DASH outputs.
- [x] Define batch cancellation and temporary-file cleanup rules.
- [x] Define owned artifact sets for extracted frame directories.
- [x] Add saved batch manifests with schema validation.
- [x] Measure reference quality with PSNR and SSIM.
- [x] Add optional VMAF measurement when the filter is available.
- [x] Model adaptive streaming ladders with several renditions.

## Alpha 0.2.0a2 work

These four tasks are complete in the published alpha. The current limits
remain part of the public contract. See the [release checks](docs/release-checks.md)
for the tested snapshot and artifact hashes.

- [x] Add explicit HDR compression policies. Typed probe reports now expose
  colour signalling, but `shrink` still requests eight-bit output. Define
  separate choices for keeping HDR and converting to SDR, check the required
  filters and encoders, and test PQ and HLG with real encodes. State which
  static metadata is retained and reject unsupported dynamic metadata choices.
  Missing colour tags must not silently select an assumed conversion.
- [x] Add target-file-size encoding. Budget audio, video, and container
  overhead from a known duration. Keep pass logs in an owned temporary
  workspace, test cancellation cleanup, and report both requested and measured
  sizes. Report failure when a limit cannot be met instead of treating a CRF
  value as a size guarantee.
- [x] Save local UI job history across restarts. Bound stored records, redact
  paths and logs with the existing rules, and make history removable. On
  startup, mark unfinished work as interrupted; do not rerun an encode or an
  installation automatically. Keep this local without a hosted service.
- [x] Prepare the next alpha release from a tested `main` snapshot.
  Review API compatibility and known limits, build a wheel and source archive,
  and test fresh installations on Windows, macOS, and Linux. Include the
  Python-backed Windows command in the installed-package checks. Publish new
  immutable assets with checksums rather than replacing an earlier release.

## Follow-up review

Confirmed bugs from the next review pass:

- [x] Use probed duration for size estimates, not as an encode end time.
  Keep VFR tails and audio tracks that extend beyond the video track.
- [x] Validate runtime input/output aliases and existing outputs against the
  actual process working directory, and use that directory for audio probes.
- [x] Check local HTTP Host and Origin values before serving UI tokens or APIs.
- [x] Honor cancellation when the UI process handle is still being handed off.
- [x] Apply expected-duration controls to compression progress without changing
  the bitrate budget or clipping media.
- [x] Share the HDR workflow deadline across capability lookups instead of
  granting each subprocess a fresh copy of the remaining time.
- [x] Keep first frames when contact-sheet or frame-extraction intervals exceed
  the length of a nonempty clip.
- [x] Stop and reap analysis processes after interruption or unexpected errors.
- [x] Reject overflowing JSON numeric controls with normal validation errors.
- [x] Reject corrupt artifact ownership markers without starting an encoder.
- [x] Make selectable subtitle and metadata exports keep working without audio.
- [x] Reject Windows rooted and drive-relative paths in temporary workspaces.
- [x] Check cancellation before and between automatic audio probes.
- [x] Prevent UI field values from becoming CLI options that bypass confirmation.
- [x] Compare quality inputs after known quarter-turn autorotation instead of
  rejecting matching decoded frames based on stored dimensions alone.

Useful next work, separate from those bugs:

### Media delivery

- [x] Offer a full-file HDR metadata scan for users who need more than the
  bounded sample. Keep memory bounded and support cancellation and timeouts.
- [x] Define saved batch jobs for measured workflows such as `fit-size` and
  `hdr`, including staged results and per-job failure reporting.
- [x] Budget mixed-duration audio and video tracks separately to reduce
  avoidable oversized candidates without clipping either track.
- [x] Report sample aspect ratios and the compared frame/time span alongside
  quality scores, with explicit rules for non-square pixels.
- [x] Show all known compression settings in workflow dry runs, even when
  source-dependent argv cannot be finalized until probing.

### Resource bounds

- [x] Parse analysis diagnostics incrementally with explicit resource limits,
  rather than accumulating all stderr before interpreting events.
- [x] Bound live UI job retention and queue length, not only disk history.
  Keep cancelled work items counted until drained and evict terminal cards.
- [x] Bound directory discovery before sorting and stat calls. Inspect at most
  1,000 children and explain partial listings in the picker.
- [x] Limit HTTP header/body read time so incomplete local clients cannot
  retain server threads indefinitely, even by sending bytes slowly.

### Release coverage

- [x] Exercise supported FFmpeg versions in a dedicated integration matrix,
  instead of depending on one runner's package version.
- [x] Publish the reviewed fixes in a follow-up alpha after the release gates;
  keep earlier tagged assets unchanged. See the
  [0.2.0a3 release checks](docs/release-checks.md).

## Post-alpha 0.2.0a3 review

### Confirmed bugs

- [x] Restrict crop detection to the requested input time window, including
  filter warm-up frames, instead of counting excluded opening frames.
- [x] Preserve non-square-pixel display geometry when fitting or filling a
  canvas, normalizing joined clips, or making contact sheets.
- [x] Escape literal filter values through both FFmpeg parser layers, without
  losing colons, apostrophes, backslashes, or edge whitespace.
- [x] Reject Windows drive-qualified UI folder names before filesystem access.
- [x] Bound JSON nesting and return validation errors for deep UI requests.
- [x] Keep UI JSON responses valid for escaped Unicode and POSIX filenames
  containing undecodable bytes.
- [x] Check cancellation before adaptive-stream audio probing and share the
  workflow timeout between that probe and encoding.
- [x] Reject integer controls that overflow floating-point runner operations
  and cleanup waits beyond the platform limit before starting a subprocess.
- [x] Tolerate malformed progress fields and propagate reader errors instead
  of reporting success after a progress thread has failed.

### Verification

The [review CI run](https://github.com/Imanm02/flowmpeg/actions/runs/52525339147)
passed all 12 jobs on code snapshot
`a7a7e257f1b89d5ea53f5fb415c18e209dfc2068`:

| Check | Result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 2,062 passed, three platform-related skips, 90.60 percent coverage |
| Linux, Python 3.10 through 3.14 | Unit and documentation checks passed |
| Windows, macOS, and Linux, Python 3.14 | Fresh-wheel checks passed |
| FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 116 integration cases with two optional-capability skips |

The source profiles omit libvmaf and libsvtav1. The local full suite exercised
those capabilities. Its three skips were two Windows symlink-permission cases
and a POSIX-only native filename test. The native filename fixture also skips
when a filesystem rejects invalid encoded names; JSON path preservation is
tested separately on every platform.

Typing passed with the locked mypy version. Local Windows application control
blocked its compiled extension, so an isolated source build ran the check;
no security policy changed. Formatting, content scans, generated references,
and the lockfile check passed.

Ready examples cover [crop sampling after opening titles](docs/analysis.md#scan-another-crop-range),
[tape display geometry](docs/shortcuts.md#fit-a-tape-capture-with-non-square-pixels),
[literal review labels and subtitle paths](docs/graph-lab.md#put-a-literal-review-label-on-a-clip),
and [cancellable adaptive deliveries](docs/streaming.md#bound-an-adaptive-delivery-job).
These fixes are development changes on `main`, not a replacement of the
published 0.2.0a3 wheel or source archive. Earlier release assets are unchanged.

### Useful next work

- [x] Add explicit saved-manifest dependencies so a failed prerequisite can
  skip dependent jobs with a causal report rather than a missing-file error.
  Keep independent jobs eligible for `--continue-on-error`.
- [x] Add automated real-browser interaction coverage for keyboard-only form
  editing, preset import, folder creation, and cancellation during submission.
  Keep this separate from the existing HTTP and asset tests.
- [x] Extend saved measured batches to two-pass loudness normalization, with
  its first-pass measurements and per-stage failure results.
- [x] Share one deadline across automatic-audio probes and encoding in
  ordinary plans, as measured workflows now do.
- [x] Bound runner protocol line reads and per-record raw fields. Queue and
  retained-log limits do not cap a line iterator's temporary allocation.

### Follow-up verification

All five follow-up items above are implemented on `main`. The
[follow-up CI run](https://github.com/Imanm02/flowmpeg/actions/runs/52537767422)
passed all 13 jobs on code snapshot
`570092d69e851e2ffd146c969945bb274333f3af`:

| Check | Result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 2,152 passed, three platform-related skips, 90.54 percent coverage |
| Real-browser interactions | Seven cases passed locally and in Linux CI |
| Linux, Python 3.10 through 3.14 | Unit and documentation checks passed |
| Windows, macOS, and Linux, Python 3.14 | Fresh-wheel checks passed |
| FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 119 integration cases with two optional-capability skips |

The local skips are the same two Windows symlink-permission cases and one
POSIX-only filename case described above. The source profiles still omit
libvmaf and libsvtav1. Typing passed for Windows and Linux targets, with the
same local source-build workaround for application control. No security
settings changed. Formatting, content scans, generated references, lockfile
validation, and an isolated local wheel install passed.

Ready examples cover [dependent conference deliveries](docs/batch-jobs.md#keep-failed-prerequisites-from-producing-stale-deliveries),
[measured podcast delivery](docs/batch-jobs.md#save-measured-podcast-deliveries),
[shared plan deadlines](docs/design.md#process-runner), and
[repeatable browser checks](docs/ui.md#reproduce-the-browser-interaction-checks).
The browser tests also found and fixed a duplicate-submission race and
automatic selection of browser-blocked low ports. A temporary CI source
download timeout led to bounded retries; certificate and checksum failures
remain strict. CI keeps its public-repository-only guard and adds no paid
service or artifact uploads.

These are development changes, not a new published release. The 0.2.0a3
release assets remain unchanged.

## Post-follow-up review

### Confirmed bugs

- [x] Resolve relative `file:` inputs and outputs beside their manifest, and
  detect aliases against plain output paths before running a job.
- [x] Preserve display geometry and square pixels in mixed-source grids.
- [x] Keep valid audiogram waveforms visible on small output canvases.
- [x] Reset omitted optional fields when restoring a saved UI preset.
- [x] Reject stale preview responses after edits or command changes.
- [x] Preserve surrogateescaped filenames in saved UI job history.
- [x] Observe cancellation while FFprobe is running, and report a spent
  shared deadline as a timeout rather than an unrelated probe failure.
- [x] Deliver flushed analysis lines before the subprocess exits.
- [x] Define pixel-exact crop behavior for odd rectangles in subsampled
  media instead of silently rounding the requested geometry.

### Useful next work

- [x] Cancel HDR capability-listing subprocesses while their output is read,
  rather than observing cancellation only between those listings.
- [x] Bound FFprobe JSON output and nesting before parsing metadata.
- [x] Keep ownership of inherited subprocess pipes after a launcher exits,
  so a surviving descendant cannot delay cancellation cleanup indefinitely.
- [x] Offer opt-in UI preferences that survive a new automatic port without
  weakening loopback origin checks or silently writing settings to disk.
- [x] Expose explicit grid fit, crop, and stretch policies while keeping
  display-preserving letterboxing as the default.

### Verification

The [post-follow-up CI run](https://github.com/Imanm02/flowmpeg/actions/runs/52602450727)
passed all 13 jobs on code snapshot
`6bd0b68c91d13f2978ad68e6452979e4830dbf65`:

| Check | Result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 2,326 passed, three platform-related skips, 90.60 percent coverage |
| Real-browser interactions | 25 cases passed locally and in Linux CI |
| Linux, Python 3.10 through 3.14 | Unit and documentation checks passed |
| Windows, macOS, and Linux, Python 3.14 | Fresh-wheel checks passed |
| FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 128 integration cases with two optional-capability skips |

Local skips remain the two Windows symlink-permission cases and one POSIX-only
filename case. The source profiles still omit libvmaf and libsvtav1; the local
full suite exercised those capabilities. Typing passed for Windows and Linux
targets using the existing isolated source build of mypy. No application-control
settings changed. Lint, formatting, expanded text scans, generated references,
lockfile validation, and an isolated local wheel install passed.

Ready examples cover [archive manifests with file-protocol paths](docs/batch-jobs.md#save-a-repeatable-batch),
[mixed tape and phone grids](docs/shortcuts.md#compare-a-tape-capture-with-a-vertical-phone-clip),
[tiny voice-note audiograms](docs/shortcuts.md#make-a-tiny-voice-note-preview),
[cancellable imports](docs/examples.md#let-a-cancel-button-stop-a-slow-inspection),
and [lecture black-range review](docs/analysis.md#long-recordings-and-resource-limits).
The [UI guide](docs/ui.md) explains preset restoration, stale-preview handling,
filename-safe history, and the fixed-port workaround for browser preferences.

Eight confirmed bugs in this review were fixed. At that snapshot, six items above remained open,
including pixel-exact crops and the longer-term process-ownership work. These
are development changes on `main`, not a new published release. Earlier alpha
assets are unchanged. This review added no paid service or CI job group.

### Six-item completion verification

All six remaining items in this review are implemented. The
[completion CI run](https://github.com/Imanm02/flowmpeg/actions/runs/52655396006)
passed all 13 jobs on code snapshot
`0c23be85ff7eee24c5a1b211c04777912ef57b07`:

| Check | Result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 2,377 passed, three platform-related skips, 90.17 percent coverage |
| Real-browser interactions | 26 cases passed locally and in Linux CI |
| Linux, Python 3.10 through 3.14 | Unit and documentation checks passed |
| Windows, macOS, and Linux, Python 3.14 | Fresh-wheel checks passed |
| FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 133 integration cases with two optional-capability skips |

Local skips remain the two Windows symlink-permission cases and one POSIX-only
filename case. The source profiles still omit libvmaf and libsvtav1. Typing
passed for Windows and Linux targets with the existing source-build workaround
for mypy. Local wheel checks used the module entry point because application
control blocks unsigned generated launchers; CI checked console launchers too.
No security policy was changed.

Examples now cover [odd-sized lossless crops](docs/graph-lab.md#keep-an-odd-sized-lossless-crop),
[grid cell policies](docs/shortcuts.md#choose-how-each-grid-cell-is-filled),
[cancellable capability checks](docs/size-reduction.md),
[bounded inspection](docs/design.md#probe-model),
[launcher ownership](docs/design.md#launchers-and-inherited-pipes), and
[cross-port preferences](docs/ui.md#keep-preferences-across-ports-and-browser-profiles).
The browser test saves a preset, favorite, and theme, then restores them with
a new automatic port and an empty browser profile. The process tests stop
children after their launcher has already exited, and verify that failed
Windows job assignment cannot run a child. A macOS cleanup failure found by
CI now reports an unconfirmed cleanup without replacing the original error.

There are no unchecked roadmap items at this snapshot. That is not a claim
that every FFmpeg operation or future bug is covered. These remain development
changes on `main`; published alpha assets are unchanged. Preferences are opt-in,
process ownership is not a security sandbox, and no paid service was added.

## Media and local-control review

Three reviewers checked media behavior, subprocess handling, and the CLI/UI.
Confirmed failures were reproduced before their fixes. The new tests include
real child processes, generated lossless frames, and delayed browser requests.

### Completed fixes

- [x] Cancel adaptive HLS/DASH audio inspection while FFprobe is running, and
  report an exhausted shared workflow budget as a timeout.
- [x] Forward quality-check cancellation to both metadata probes before any
  metric pass starts.
- [x] Reject artifact destinations containing their own input, including local
  `file:` paths, before a replacement can remove the source recording.
- [x] Share frame extraction's deadline across preparation and encoding, then
  recheck cancellation and time limits before publishing images or markers.
- [x] Bound CLI/UI version and capability reads, stop inherited-pipe holders
  on timeout, and reject wrong-tool or empty UI readiness responses.
- [x] Ignore stale directory listings and folder-creation refreshes after
  another navigation or a closed/reopened file picker.
- [x] Compose fixed blur regions at full chroma resolution so odd coordinates
  stay aligned instead of leaving an intended edge outside the mask.
- [x] Apply a nonzero radius to the smallest accepted blur rectangles, with
  real-media coverage at the radius boundary.
- [x] Keep theme, favorite, and preset controls usable when browser storage
  writes fail, and distinguish unsaved tab state from persisted preferences.
- [x] Include packaged JavaScript, HTML, and CSS in the default content scan,
  with regression checks for credentials and writing-policy violations.

### Follow-up tasks from this review

- [x] Preserve leading and trailing filename whitespace in multi-input UI
  fields. Line parsing must not trim a valid path selected by the picker.
- [x] Validate imported presets against the file-backed preference schema
  before replacing in-memory state. Nested values or oversized imports must
  not block later saves of otherwise valid favorites and theme changes.
- [x] Bound doctor smoke-test output in `_run_captured_process`. Keep existing
  timeout statuses, and reject oversized FFprobe JSON without parsing a
  truncated response. This helper is separate from live installer output.

### Examples

The guides cover [source recordings outside owned outputs](docs/streaming.md#replace-an-owned-package),
[cancellable image review](docs/frame-extraction.md#cancel-a-review-without-replacing-its-images),
[slow quality inspection](docs/quality.md#cancel-a-slow-inspection),
[deployment tool checks](docs/installation.md#check-a-deployment-before-uploading-recordings),
[exact blur boundaries](docs/graph-lab.md#keep-a-fixed-blur-rectangle-on-its-requested-pixels),
[slow-drive destination selection](docs/ui-recipes.md#choose-a-review-destination-on-a-slow-drive),
and [presets without browser storage](docs/ui-recipes.md#keep-a-review-preset-when-browser-storage-is-unavailable).

Follow-up examples cover [exact archive filenames](docs/ui-recipes.md#keep-exact-archive-filenames),
[a copyable review preset](docs/ui-recipes.md#import-review-presets-without-losing-saved-choices),
and [a bounded lecture-ingest check](docs/installation.md#check-a-deployment-before-uploading-recordings).

### Verification of this review

The [review CI run](https://github.com/Imanm02/flowmpeg/actions/runs/52979157220)
passed all 13 jobs on code snapshot
`f77abcfabc62a7fbce7aac3fe9fadb637db44f34`:

| Check | Result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 2,463 passed, three platform-related skips, 90.26 percent coverage |
| Real-browser interactions | 40 cases passed locally and in Linux CI |
| Linux, Python 3.10 through 3.14 | Unit and documentation checks passed |
| Windows, macOS, and Linux, Python 3.14 | Fresh-wheel checks passed |
| FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 140 integration cases with two optional-capability skips |

The first native pass exposed a stricter blur-radius check in the pinned patch
releases than in the older local binaries. The follow-up keeps the compatible
strict bound for normal regions and a nonzero working radius for two-pixel
regions. Those boundary cases remain enabled on all four source builds.

Local skips are the two Windows symlink-permission cases and one POSIX-only
filename case. Source profiles still omit libvmaf and libsvtav1; the local
suite exercised both. Typing passed for Windows and Linux targets with the
existing source-build workaround for mypy. Lint, formatting, content scans,
generated references, lockfile validation, and an isolated local wheel check
passed. Local wheel checks used the module entry point because application
control blocks unsigned generated launchers; CI checked console launchers too.
The real local doctor smoke test and the exact privacy-blur capability check
also passed.

These changes are on `main`, not a new release. The published alpha assets
remain unchanged. No paid service, CI job group, or device-security setting
was added or changed.

### Three-item completion verification

All three follow-up tasks above are implemented. The
[completion CI run](https://github.com/Imanm02/flowmpeg/actions/runs/52986772020)
passed all 13 jobs on code snapshot
`197761f8e222cbd91ed941b8bf8503fa271e51ba`:

| Check | Result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 2,517 passed, three platform-related skips, 90.44 percent coverage |
| Real-browser interactions | 61 cases passed locally and in Linux CI |
| Linux, Python 3.10 through 3.14 | Unit and documentation checks passed |
| Windows, macOS, and Linux, Python 3.14 | Fresh-wheel checks passed |
| FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 140 integration cases with two optional-capability skips |

Tests cover exact path values through picker selection, preview, preset
export/restore, and job submission. Preset checks reject malformed entries,
nonfinite numbers, count overflow, and Unicode-escaped byte overflow without
changing the old collection. Browser and file-backed modes both keep later
theme and favorite saves working. Delayed validation cannot replace a newer
preference change. The JSON recipe is validated and compiled by a test.

Smoke-test fixtures exercise both pipes in both stages at and above their
byte limits, timeout cleanup, and invalid probe JSON. A real local doctor
smoke test also passed. Lint, formatting, Windows/Linux typing, content scans,
generated references, lockfile checks, and an isolated local wheel install
passed. The existing source-build workaround for mypy and module-only local
wheel check remain in use; no application-control setting changed.

Local skips remain the two Windows symlink-permission cases and one
POSIX-only filename case. Source profiles omit libvmaf and libsvtav1; both ran
in the local full suite. All follow-up checkboxes are closed at this snapshot.
The documented current limits still apply. These are development changes on
`main`; published alpha assets are unchanged.

## Peer project and boundary review

Three reviewers checked media delivery, temporary/process cleanup, and local
UI behavior. Each bug below had a concrete reproduction before its fix. The
[peer project review](docs/project-comparison.md) compares the public entry
points and implementation boundaries of ffmpeg-python, python-ffmpeg,
ffmpeg-progress-yield, and PyAV. It does not claim measured performance parity
or identical feature coverage.

### Confirmed fixes

- [x] Recheck direct runner cancellation and deadlines when a process exits
  before the polling loop starts, including a late cleanup or wait boundary.
- [x] Preserve the active encoding or cancellation exception when temporary
  workspace cleanup fails. Report cleanup failure separately, and still fail
  when cleanup is the only error.
- [x] Preserve the original error when failed streaming or frame-stage cleanup
  is blocked, including a root replaced by a filesystem link. Warn about the
  leftover directory without removing the link's target.
- [x] Reject symbolic-link and Windows junction artifact roots before resolving
  them. Recheck the requested location before publication, and refuse recursive
  cleanup through a linked root.
- [x] Normalize odd stored dimensions for ordinary HLS and DASH packages,
  retaining display aspect through sample aspect metadata within codec limits.
- [x] Ignore old job-history responses after clear, cancel, or accepted-job
  updates. Keep newer jobs visible and prevent completed status regression.
- [x] Keep delayed submission field errors attached to their unchanged form,
  without applying them to a different command or revised values.
- [x] Keep run shortcuts from submitting behind an open local path picker.

### Documentation changes

- [x] Add a generated Python public-export index with source links and tests
  for complete export coverage, deterministic generation, and no media process
  execution during generation.
- [x] Put a short inspect-first size-reduction example near the top of the
  README. Explain output protection and the distinction between building and
  running a Python plan.
- [x] Record the peer comparison with primary links, explicit scope limits,
  and acceptance checks for the next quality targets.

Examples cover [short worker deadlines](docs/errors.md#keep-a-workers-deadline-even-for-a-short-job),
[workspace cleanup](docs/batch-jobs.md#keep-temporary-intermediates-separate),
[real streaming destinations](docs/streaming.md#how-directory-ownership-works),
[odd-sized screen captures](docs/streaming.md#package-an-odd-sized-screen-capture),
and [clearing review history](docs/ui-recipes.md#clear-old-review-jobs-while-a-new-encode-runs).

### Verification

All eight confirmed bugs in this review are fixed. The
[review CI run](https://github.com/Imanm02/flowmpeg/actions/runs/53083745792)
passed all 13 jobs on code and test snapshot
`cf9d3f98defb071f042652ad7906c29e0ad19c5b`:

| Check | Result |
|---|---|
| Local Windows, Python 3.12, FFmpeg 8.0.1 | 2,647 passed, 16 platform-related skips, 90.47 percent coverage |
| Real-browser interactions | 93 cases passed locally and in Linux CI |
| Linux, Python 3.10 through 3.14 | Unit and documentation checks passed |
| Windows, macOS, and Linux, Python 3.14 | Fresh-wheel checks passed |
| FFmpeg 5.1.11, 6.1.7, 7.1.6, 8.0.4 | Each exact source build passed 156 integration cases with two optional-capability skips |

The first native pass exposed a test dependency on FFprobe's optional DASH
input demuxer. The source profiles can write DASH but omit that XML-backed
reader. The corrected fixture validates the MPD and every referenced fragment,
then probes the unchanged init-plus-media MP4 payload. All new geometry cases
remain enabled, including tiny frames, non-square pixels, and the large odd
capture whose H.264 aspect metadata needs rounding. Test failures now include
the probe command and stderr instead of only an exit code.

Local skips are 15 directory/file symlink-permission cases and one POSIX-only
filename case. Windows junction cases ran without elevated privileges. The
source profiles still omit libvmaf and libsvtav1; the local suite exercised
both. Filesystem-link checks are not a lock against another local process
changing directories during a job.

Lint, formatting, Windows/Linux typing, content scans, generated references,
lockfile validation, and an isolated local wheel install passed. The local
wheel check used the module entry point because application control blocks
unsigned generated launchers; CI checked console launchers too. Typing used
the existing source-build workaround for mypy, without security-policy changes.
The local doctor check found all 96 capabilities, passed the HLS command
requirements, and completed its real encode/probe smoke test.

The README, task index, Python export index, peer comparison, error guide,
batch guide, streaming guide, frame guide, and UI recipes were reviewed or
updated. Examples cover exact inputs, expected outputs, failure behavior, and
what remains on disk. Three quality targets below remain open; they are not
claims about capabilities already shipped.

### Useful next work

- [ ] Extend the symbol index into a parameter-level Python reference. Check
  signatures and defaults against source without platform-dependent reprs,
  and document return types and execution controls alongside task examples.
- [ ] Design an async execution API with owned process-tree cancellation,
  bounded progress, shared deadlines, and staged-output rules. Cancelling an
  await must not leave an encoder running in a background thread.
- [ ] Add repeatable opt-in local resource measurements using generated media.
  Record tool versions, output bytes, elapsed time, and supported peak-memory
  data. Separate setup cost from encoding, without another hosted service or
  paid runner.

These are development changes on `main`, not a replacement of published alpha
assets. FFmpeg and FFprobe remain executable dependencies. No paid service,
CI job group, artifact upload, or device-security setting is added here.

## Release gates

- Every behavior change needs a focused regression test.
- FFmpeg-specific fixes need a real-media integration test when practical.
- Documentation command examples must use registered commands.
- New public commands must declare their category and capability needs.
- Commits must pass formatting, lint, typing, tests, and
  `python scripts/content_scan.py`.
