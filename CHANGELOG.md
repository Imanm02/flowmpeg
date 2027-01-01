# Changelog

## Unreleased

- Keep direct runner deadlines and cancellation valid across fast process exits
- Preserve active job errors when batch, measured, or artifact cleanup fails
- Reject linked artifact roots and changed output locations before publication
- Normalize odd HLS and DASH dimensions with measured display-aspect checks
- Ignore stale UI job lists after clearing history or changing job state
- Keep delayed submission errors with their unchanged command form
- Block page-wide command shortcuts while a local dialog is open
- Add a generated Python export index and an inspect-first README example
- Compare peer library designs and record the next API quality targets
- Opt in to bounded local UI preferences that survive browser origins
- Own descendant processes after launcher exit and avoid blocking pipe cleanup
- Bound probe streams, JSON nesting, and integer parsing before retaining metadata
- Bound capability listings and cancel them during reads
- Select fit, crop, or stretch per grid cell in Python, CLI, and UI
- Honor odd crop dimensions and coordinates with an explicit alignment option
- Discard obsolete preview results and errors after UI form changes
- Preserve native filename bytes in bounded UI history without invalid UTF-8
- Parse short flushed analysis lines before the child exits
- Keep audiogram waveforms inside compact output canvases
- Cancel running probes and distinguish shared deadline expiry from probe limits
- Restore omitted preset fields from defaults instead of retaining previous edits
- Fit grid sources by displayed shape instead of stretching or inheriting pixel ratios
- Resolve relative file-protocol paths beside saved batch manifests
- Retry temporary source-download failures in CI without bypassing validation
- Exercise keyboard, preset, folder, and submission flows in a real browser
- Keep submission cancellation active across command changes and pending responses
- Choose high automatic UI ports to avoid browser-blocked low port ranges
- Save two-pass loudness jobs with first-pass data and stage-specific failures
- Stage loudness outputs and share time limits across both passes
- Declare batch prerequisites and report skipped dependents without using stale files
- Bound process lines and raw progress records before allocating retained logs
- Share ordinary plan deadlines across audio probes and encoding
- Tolerate invalid progress fields and propagate reader errors after child cleanup
- Share streaming workflow deadlines across probing, encoding, and publication
- Return valid UI JSON for Unicode names and undecodable POSIX filename bytes
- Reject deeply nested UI requests with a validation response before decoding
- Keep new UI folders inside the displayed parent across Windows drive forms
- Preserve display aspect ratios in fitted, cropped, and blurred canvas outputs
- Reject overflowing runner numbers and unsupported cleanup waits before startup
- Preserve punctuation and whitespace through both filter parsing layers
- Restrict crop analysis and skipped warm-up frames to the requested time range

## 0.2.0a3

- Prevent encoder lookahead from extending short still-image audio videos
- Keep reversed edge-silence scans from returning empty audio on FFmpeg 5.1
- Bound privacy blur radii against each actual plane's strict size limit
- Select explicit timestamp passthrough when compression keeps source frame timing
- Test four pinned FFmpeg release series with checksum-verified source builds
- Restrict CI jobs to public repositories to avoid metered private runs
- Run staged size and HDR workflows in saved batches with per-job measurements
- Add ready HDR delivery and independent upload batch manifests
- Report observed quality frame counts, timestamp spans, and sample aspect ratios
- Reject mismatched non-square-pixel quality inputs instead of guessing geometry
- Add full-file HDR metadata inspection and an opt-in pre-encode full scan
- Parse both attribute and key/value FFprobe XML side-data representations
- Parse analysis events incrementally with bounded lines, queues, logs, and results
- Support cancellation callbacks for detection and loudness analysis
- Budget target-size audio and video over separate estimated timelines
- Report audio duration and use per-pass progress estimates for unequal tracks
- Show compression settings and execution controls before source-dependent probing
- Bound live UI submissions and job retention, including cancelled queue entries
- Keep cancellation responses valid when a job record is cleared concurrently
- Limit local HTTP request reads and reject incomplete or ambiguous bodies
- Bound UI directory discovery before sorting or inspecting child metadata
- Compare autorotated pixel-grid dimensions when validating quality inputs
- Add delivery playbooks and a runnable upload-copy example with measured JSON data
- Keep UI path and list values from being parsed as executable or overwrite options
- Skip automatic audio probes when a plan has already been cancelled
- Keep temporary workspace paths contained across Windows anchors and cwd changes
- Keep subtitle insertion and metadata cleanup working on silent video
- Refuse corrupt artifact markers before replacing a directory or starting FFmpeg
- Honor compression progress estimates and share the HDR preflight deadline
- Return validation errors for oversized numeric controls in manifests and the UI
- Clean up FFmpeg analysis children after interruption and preserve the main error
- Keep the first and partial-interval samples in sheets and frame extraction
- Stop UI children cancelled during process startup and clean up failed readers
- Resolve runtime path checks and audio fallback probes against the process cwd
- Reject foreign UI Host and Origin headers before exposing tokens or local data
- Keep full VFR video and longer audio tails in target-size workflows

## 0.2.0a2

- Added fresh-wheel installation checks to the Windows, macOS, and Linux CI jobs
- Report compression workspace failures with typed errors and validate timeouts
- Added bounded local UI history with interrupted recovery and a no-history mode
- Bounded URL scheme matching so long diagnostic logs do not stall redaction
- Added `hdr` terminal and UI policy selection with capability preflight
- Added explicit static HDR preservation and HDR-to-SDR Python workflows
- Added `fit-size` terminal and UI controls with decimal MB limits and JSON reports
- Added a staged two-pass Python workflow with a measured output byte limit
- Exclude nested batch output folders from directory and wildcard discovery
- Added colour signalling and rotation to Python, JSON, and terminal probe reports
- Treat nonfinite probe numbers as unknown instead of crashing or emitting NaN
- Reject colliding saved batch outputs before any job starts
- Added a managed Windows CMD command that uses the installed Python module
- Updated pytest, mypy, Ruff, and the uv setup action
- Added real-media tests for PQ, HLG, static HDR metadata, rotation, and VFR

## 0.2.0a1 (2026-11-13)

First tagged alpha snapshot. Public APIs may change before a stable release.

### Added

- HEVC and H.264 size reduction with folder batches and a ready-command guide
- Validated saved JSON batches with relative paths and execution controls
- Named HLS and DASH renditions with size caps and target video bitrates

- Immutable media graph with typed audio, video, and subtitle streams
- Pure FFmpeg argv and `filter_complex` compilation
- Redacted command display with explicit raw argv access
- Typed FFprobe parsing for common container and stream fields
- Synchronous execution with progress, timeouts, and bounded stderr capture
- Audio mixing, fades, delay, gain, and sidechain ducking recipes
- Video trim, scale, overlay, grid, and concat recipes
- Paired clip operations and a web MP4 output preset
- Python 3.10 through 3.14 test coverage
- A task-based guide with input and output examples
- Path-to-path shortcuts with input and output examples
- Installed `flowmpeg` and `python -m flowmpeg` command entry points
- Short command aliases for common terminal jobs
- CLI dry runs, explanations, progress, timeouts, and overwrite control
- Terminal `probe` and `doctor` reports with JSON output
- Waveform, spectrum, contact sheet, and still-image video shortcuts
- Canvas fitting, picture in picture, fades, blur, ducking, and reverse shortcuts
- Video compression, social reframing, deinterlacing, and privacy blur shortcuts
- Voice cleanup, silence trimming, mono, and crossfade shortcuts
- Subtitle, image sequence, audiogram, and metadata shortcuts
- Read-only setup checks and confirmed package manager installation
- Stable CLI error identifiers with focused failure output
- Installation, error, and real-world workflow guides
- Measured two-pass loudness normalization with an inspectable workflow
- Owned HLS and DASH packages with staged replacement
- Cancellable named batches and local video folder conversion
- Owned JPG and PNG frame sequences with staged replacement
- Typed PSNR and SSIM reference quality reports
- Optional VMAF measurement through installed libvmaf filters
- A local browser interface generated from the command parser and catalog
- Searchable command forms with category filters and quick-start tasks
- Local path browsing with file metadata and controlled folder creation
- Exact command previews built from argument tuples without a shell
- Queued local jobs with output, cancellation, and bounded log storage
- Confirmation before overwrite or package installation actions
- Browser-local favorites, named presets, and theme choices
- Loopback-only serving with per-launch request tokens
- Packaged UI assets checked in source tests and built wheels

### Fixed

- Shrink size caps no longer enlarge smaller inputs
- Batch shrink honors keep-size for both width and height limits
- The size guide compares quality only for matching dimensions and timing
- HLS rejects subsecond segment targets and incomplete adaptive master playlists

### Maintenance

- Updated build, lint, type-checker, and CI setup dependencies
- Pull requests run one CI matrix instead of duplicate push and PR matrices
