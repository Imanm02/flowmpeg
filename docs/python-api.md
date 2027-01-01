# Python API index

I keep task examples in the [shortcut guide](shortcuts.md) and
[graph lab](graph-lab.md). Use this index when you know a Python name
and need its definition, types, or implementation. Each export links
to its source file. Only names in `__all__` are listed; internal
helpers are not part of this index.

This file is generated from the public exports and their docstrings.
Run `python scripts/python_api.py --check` to check it, or `--write`
after changing a public export. Generation does not run FFmpeg.

## Choose an entry point

| Task | Entry point | Next guide |
|---|---|---|
| Build one edit without executing it | `shortcuts` | [One-line Python](shortcuts.md) |
| Combine video and audio streams | `media`, `Clip` | [Graph lab](graph-lab.md) |
| Build a custom filter graph | `input`, `apply_filter`, `output` | [Design](design.md) |
| Inspect commands before execution | `Plan.command`, `Plan.explain`, `Plan.compile` | [Examples](examples.md) |
| Execute with progress or cancellation | `Plan.run`, `CancellationToken` | [Batch jobs](batch-jobs.md) |
| Inspect a recording or a deliverable | `probe`, `audit_media`, `measure_quality` | [Analysis](analysis.md) |
| Meet a byte limit | `shrink_to_size` | [Size reduction](size-reduction.md) |
| Package segments or numbered images | `hls_package`, `dash_package`, `frame_sequence` | [Streaming](streaming.md) |
| Handle failures by type | `FlowmpegError` and subclasses | [Errors](errors.md) |

A shortcut returns a `Plan`; creating or compiling that plan does not
start a media process. `Plan.run()` starts execution and may
probe optional audio. Analysis functions such as `probe()` execute
immediately. Staged builders return workflow objects; call their
`.run()` method to create files. Check each source signature for
arguments and return types rather than assuming every export is a plan.

## Root exports

Import these names from `flowmpeg`.

### flowmpeg.__init__

| Export | Kind | Purpose |
|---|---|---|
| [`__version__`](../src/flowmpeg/__init__.py) | Constant | Installed package version. |

### flowmpeg.artifacts

| Export | Kind | Purpose |
|---|---|---|
| [`ArtifactKind`](../src/flowmpeg/artifacts.py) | Type alias | See the accepted types in the source definition. |
| [`ArtifactSet`](../src/flowmpeg/artifacts.py) | Class | Completed manifest and media files owned by one workflow. |
| [`dash_package`](../src/flowmpeg/artifacts.py) | Function | Build an owned MPEG-DASH workflow. |
| [`frame_sequence`](../src/flowmpeg/artifacts.py) | Function | Build an owned numbered-image extraction workflow. |
| [`FrameSet`](../src/flowmpeg/artifacts.py) | Class | Completed numbered images owned by one frame workflow. |
| [`FrameWorkflow`](../src/flowmpeg/artifacts.py) | Class | A staged numbered-image extraction with directory ownership. |
| [`hls_package`](../src/flowmpeg/artifacts.py) | Function | Build an owned HLS video-on-demand workflow. |
| [`ImageFormat`](../src/flowmpeg/artifacts.py) | Type alias | See the accepted types in the source definition. |
| [`SegmentWorkflow`](../src/flowmpeg/artifacts.py) | Class | One staged HLS or DASH package with explicit directory ownership. |
| [`VideoRendition`](../src/flowmpeg/artifacts.py) | Class | One named video representation with size caps and a target bitrate. |

### flowmpeg.audit

| Export | Kind | Purpose |
|---|---|---|
| [`AUDIT_CODES`](../src/flowmpeg/audit.py) | Constant | Stable media audit finding identifiers. |
| [`audit_media`](../src/flowmpeg/audit.py) | Function | Check a typed probe result against a requested stream shape. |
| [`AuditConstraints`](../src/flowmpeg/audit.py) | Class | Optional delivery values that an audit must match. |
| [`AuditFinding`](../src/flowmpeg/audit.py) | Class | One stable media audit result. |
| [`AuditSummary`](../src/flowmpeg/audit.py) | Class | Small media shape used by terminal and JSON reports. |
| [`MediaAudit`](../src/flowmpeg/audit.py) | Class | Summary and findings for one probed input. |

### flowmpeg.batch

| Export | Kind | Purpose |
|---|---|---|
| [`BatchEntry`](../src/flowmpeg/batch.py) | Type alias | See the accepted types in the source definition. |
| [`BatchItemResult`](../src/flowmpeg/batch.py) | Class | The final state of one named batch job. |
| [`BatchJob`](../src/flowmpeg/batch.py) | Class | One named plan and its execution limits. |
| [`BatchResult`](../src/flowmpeg/batch.py) | Class | Ordered results for one batch execution. |
| [`BatchStatus`](../src/flowmpeg/batch.py) | Type alias | See the accepted types in the source definition. |
| [`BatchWorkspace`](../src/flowmpeg/batch.py) | Class | A temporary directory removed when its context exits. |
| [`CancellationToken`](../src/flowmpeg/batch.py) | Class | A thread-safe cancellation signal shared by related jobs. |
| [`run_batch`](../src/flowmpeg/batch.py) | Function | Run plans in order and return one result for every job. |
| [`WorkflowJob`](../src/flowmpeg/batch.py) | Class | A named staged media workflow with per-job execution controls. |

### flowmpeg.black

| Export | Kind | Purpose |
|---|---|---|
| [`BlackInterval`](../src/flowmpeg/black.py) | Class | One continuous black picture range in seconds. |
| [`BlackReport`](../src/flowmpeg/black.py) | Class | Black intervals and the options used to find them. |
| [`detect_black`](../src/flowmpeg/black.py) | Function | Find black ranges in one video track without writing an output. |

### flowmpeg.clip

| Export | Kind | Purpose |
|---|---|---|
| [`Clip`](../src/flowmpeg/clip.py) | Class | Video and audio streams that belong to one logical clip. |
| [`concat_clips`](../src/flowmpeg/clip.py) | Function | Join clips whose stream formats already match. |
| [`media`](../src/flowmpeg/clip.py) | Function | Create a paired clip from selected streams of one input. |
| [`replace_audio`](../src/flowmpeg/clip.py) | Function | Return a clip with the supplied audio stream. |

### flowmpeg.comparison

| Export | Kind | Purpose |
|---|---|---|
| [`compare_media`](../src/flowmpeg/comparison.py) | Function | Probe two media inputs and return measured changes. |
| [`compare_media_info`](../src/flowmpeg/comparison.py) | Function | Compare two already-probed media values. |
| [`MediaComparison`](../src/flowmpeg/comparison.py) | Class | Measured changes between two probed media inputs. |
| [`MediaSummary`](../src/flowmpeg/comparison.py) | Class | Selected values for one probed media input. |

### flowmpeg.compression

| Export | Kind | Purpose |
|---|---|---|
| [`CompressionResult`](../src/flowmpeg/compression.py) | Class | Measured candidate size and the published encoding result. |
| [`shrink_to_size`](../src/flowmpeg/compression.py) | Function | Build a target-size workflow without reading media. |
| [`SizeBudget`](../src/flowmpeg/compression.py) | Class | Bitrate allocation, with duration kept as the video timeline estimate. |
| [`TargetSizeError`](../src/flowmpeg/compression.py) | Class | A completed candidate exceeded its requested byte limit. |
| [`TargetSizeWorkflow`](../src/flowmpeg/compression.py) | Class | Two-pass H.264 encoding with a checked final byte limit. |

### flowmpeg.crop_detection

| Export | Kind | Purpose |
|---|---|---|
| [`CropCandidate`](../src/flowmpeg/crop_detection.py) | Class | One crop rectangle and the number of matching frame samples. |
| [`CropReport`](../src/flowmpeg/crop_detection.py) | Class | Ranked crop candidates and the scan options that produced them. |
| [`detect_crop`](../src/flowmpeg/crop_detection.py) | Function | Rank crop rectangles without writing an output file. |

### flowmpeg.demo

| Export | Kind | Purpose |
|---|---|---|
| [`DemoMediaResult`](../src/flowmpeg/demo.py) | Class | Files created for one local demo workspace. |
| [`generate_demo_media`](../src/flowmpeg/demo.py) | Function | Create a small set of inputs for local examples. |

### flowmpeg.errors

| Export | Kind | Purpose |
|---|---|---|
| [`AnalysisLimitError`](../src/flowmpeg/errors.py) | Class | Raised before an analysis report exceeds its resource contract. |
| [`BinaryNotFoundError`](../src/flowmpeg/errors.py) | Class | Raised when FFmpeg or FFprobe cannot be found. |
| [`BinaryUnusableError`](../src/flowmpeg/errors.py) | Class | Raised when FFmpeg or FFprobe exists but cannot be started. |
| [`CompilationError`](../src/flowmpeg/errors.py) | Class | Raised when a media graph cannot be compiled. |
| [`ExecutionError`](../src/flowmpeg/errors.py) | Class | Raised when FFmpeg exits with an error. |
| [`FlowmpegError`](../src/flowmpeg/errors.py) | Class | Base class for Flowmpeg errors. |
| [`GraphError`](../src/flowmpeg/errors.py) | Class | Raised when a media graph is invalid. |
| [`JobCancelledError`](../src/flowmpeg/errors.py) | Class | Raised when an FFmpeg process is cancelled. |
| [`JobTimeoutError`](../src/flowmpeg/errors.py) | Class | Raised when an FFmpeg process exceeds its timeout. |
| [`OutputExistsError`](../src/flowmpeg/errors.py) | Class | Raised when an output exists and overwrite is disabled. |
| [`ProbeError`](../src/flowmpeg/errors.py) | Class | Raised when FFprobe cannot inspect an input. |
| [`ProtocolLimitError`](../src/flowmpeg/errors.py) | Class | Raised when process text exceeds the runner's resource contract. |

### flowmpeg.hdr

| Export | Kind | Purpose |
|---|---|---|
| [`HdrPolicy`](../src/flowmpeg/hdr.py) | Type alias | See the accepted types in the source definition. |
| [`HdrResult`](../src/flowmpeg/hdr.py) | Class | Published file size and the chosen HDR policy. |
| [`HdrWorkflow`](../src/flowmpeg/hdr.py) | Class | Shrink known BT.2020 PQ or HLG with an explicit colour policy. |
| [`shrink_hdr`](../src/flowmpeg/hdr.py) | Function | Build an explicit HDR workflow without reading input files. |

### flowmpeg.hdr_scan

| Export | Kind | Purpose |
|---|---|---|
| [`HdrMetadataReport`](../src/flowmpeg/hdr_scan.py) | Class | Observed metadata from every decoded frame and the selected stream. |
| [`scan_hdr_metadata`](../src/flowmpeg/hdr_scan.py) | Function | Scan the entire selected video, retaining only counts and metadata values. |

### flowmpeg.loudness

| Export | Kind | Purpose |
|---|---|---|
| [`LoudnessMeasurement`](../src/flowmpeg/loudness.py) | Class | Measured loudness values and the requested normalization target. |
| [`measure_loudness`](../src/flowmpeg/loudness.py) | Function | Measure one audio track without writing an output file. |

### flowmpeg.manifests

| Export | Kind | Purpose |
|---|---|---|
| [`load_batch_manifest`](../src/flowmpeg/manifests.py) | Function | Validate a version-one manifest and build plans without starting tools. |

### flowmpeg.model

| Export | Kind | Purpose |
|---|---|---|
| [`expr`](../src/flowmpeg/model.py) | Function | Mark a string as an FFmpeg expression. |
| [`Expression`](../src/flowmpeg/model.py) | Class | An FFmpeg expression supplied as a filter value. |
| [`MediaGraph`](../src/flowmpeg/model.py) | Class | An immutable collection of connected input and filter nodes. |
| [`StreamKind`](../src/flowmpeg/model.py) | Class | Kinds of streams that can move through a media graph. |

### flowmpeg.plan

| Export | Kind | Purpose |
|---|---|---|
| [`output`](../src/flowmpeg/plan.py) | Function | Create a single-output plan without running FFmpeg. |
| [`OutputSpec`](../src/flowmpeg/plan.py) | Class | Mapped streams and options for one output destination. |
| [`Plan`](../src/flowmpeg/plan.py) | Class | A media graph and the FFmpeg outputs it should produce. |

### flowmpeg.probe

| Export | Kind | Purpose |
|---|---|---|
| [`AudioStreamInfo`](../src/flowmpeg/probe.py) | Class | Audio-specific stream information. |
| [`FormatInfo`](../src/flowmpeg/probe.py) | Class | Container-level media information. |
| [`MediaInfo`](../src/flowmpeg/probe.py) | Class | Typed container and stream information from FFprobe. |
| [`probe`](../src/flowmpeg/probe.py) | Function | Inspect a media source with FFprobe and return typed information. |
| [`probe_raw`](../src/flowmpeg/probe.py) | Function | Return FFprobe JSON, optionally sampling a bounded video packet interval. |
| [`Rational`](../src/flowmpeg/probe.py) | Class | An exact ratio reported by FFprobe. |
| [`StreamInfo`](../src/flowmpeg/probe.py) | Class | Fields shared by every probed stream. |
| [`SubtitleStreamInfo`](../src/flowmpeg/probe.py) | Class | Subtitle-specific stream information. |
| [`VideoStreamInfo`](../src/flowmpeg/probe.py) | Class | Video-specific stream information. |

### flowmpeg.progress

| Export | Kind | Purpose |
|---|---|---|
| [`Progress`](../src/flowmpeg/progress.py) | Class | One complete progress record emitted by FFmpeg. |

### flowmpeg.quality

| Export | Kind | Purpose |
|---|---|---|
| [`measure_quality`](../src/flowmpeg/quality.py) | Function | Measure visual similarity without writing an output file. |
| [`PsnrScore`](../src/flowmpeg/quality.py) | Class | Peak signal-to-noise ratio values in decibels. |
| [`QualityComponent`](../src/flowmpeg/quality.py) | Class | One color or luma component reported by a quality filter. |
| [`QualityMetric`](../src/flowmpeg/quality.py) | Type alias | See the accepted types in the source definition. |
| [`QualityReport`](../src/flowmpeg/quality.py) | Class | Quality measurements between one reference and one candidate video. |
| [`QualitySpan`](../src/flowmpeg/quality.py) | Class | Observed output frame count and presentation-time endpoints for one metric. |
| [`SsimScore`](../src/flowmpeg/quality.py) | Class | Structural similarity values and their decibel form. |
| [`VmafScore`](../src/flowmpeg/quality.py) | Class | Video Multi-Method Assessment Fusion score. |

### flowmpeg.recipes.audio

| Export | Kind | Purpose |
|---|---|---|
| [`change_audio_speed`](../src/flowmpeg/recipes/audio.py) | Function | Change audio tempo using compatible atempo stages. |
| [`delay_audio`](../src/flowmpeg/recipes/audio.py) | Function | Delay every channel by the given number of seconds. |
| [`duck_audio`](../src/flowmpeg/recipes/audio.py) | Function | Lower program audio under a sidechain, then mix both streams. |
| [`fade_audio`](../src/flowmpeg/recipes/audio.py) | Function | Apply an audio fade at a specific time. |
| [`mix_audio`](../src/flowmpeg/recipes/audio.py) | Function | Mix audio streams into one output with explicit duration behavior. |
| [`normalize_loudness`](../src/flowmpeg/recipes/audio.py) | Function | Apply one-pass EBU R128 loudness normalization. |
| [`normalize_loudness_measured`](../src/flowmpeg/recipes/audio.py) | Function | Apply an EBU R128 second pass from measured first-pass values. |
| [`trim_audio`](../src/flowmpeg/recipes/audio.py) | Function | Trim audio and reset its timestamps to zero. |
| [`volume`](../src/flowmpeg/recipes/audio.py) | Function | Change audio volume by a linear factor or decibel amount. |

### flowmpeg.recipes.video

| Export | Kind | Purpose |
|---|---|---|
| [`change_video_speed`](../src/flowmpeg/recipes/video.py) | Function | Change video speed and reset its starting timestamp. |
| [`crop_video`](../src/flowmpeg/recipes/video.py) | Function | Crop video to fixed dimensions with optional coordinates. |
| [`overlay_video`](../src/flowmpeg/recipes/video.py) | Function | Place one video stream over another. |
| [`rotate_video`](../src/flowmpeg/recipes/video.py) | Function | Rotate displayed video by a clockwise quarter-turn amount. |
| [`scale`](../src/flowmpeg/recipes/video.py) | Function | Scale video while preserving aspect ratio when one side is omitted. |
| [`stack_video`](../src/flowmpeg/recipes/video.py) | Function | Arrange video streams in a grid with an FFmpeg xstack filter. |
| [`trim_video`](../src/flowmpeg/recipes/video.py) | Function | Trim video and reset its timestamps to zero. |

### flowmpeg.runner

| Export | Kind | Purpose |
|---|---|---|
| [`run`](../src/flowmpeg/runner.py) | Function | Run a plan and report machine-readable FFmpeg progress. |
| [`RunResult`](../src/flowmpeg/runner.py) | Class | The outcome of a completed FFmpeg process. |

### flowmpeg.scenes

| Export | Kind | Purpose |
|---|---|---|
| [`detect_scenes`](../src/flowmpeg/scenes.py) | Function | Find scene-change candidates without writing an output file. |
| [`SceneChange`](../src/flowmpeg/scenes.py) | Class | One scene-change candidate with a time and normalized score. |
| [`SceneReport`](../src/flowmpeg/scenes.py) | Class | Scene-change candidates and the threshold used to find them. |

### flowmpeg.shortcuts

| Export | Kind | Purpose |
|---|---|---|
| [`shortcuts`](../src/flowmpeg/shortcuts.py) | Module | One-call plan builders; see the [shortcut guide](shortcuts.md). |

### flowmpeg.silence

| Export | Kind | Purpose |
|---|---|---|
| [`detect_silence`](../src/flowmpeg/silence.py) | Function | Find silent ranges in one audio track without writing an output. |
| [`SilenceInterval`](../src/flowmpeg/silence.py) | Class | One continuous silent range in seconds. |
| [`SilenceReport`](../src/flowmpeg/silence.py) | Class | Silence intervals and the options used to find them. |

### flowmpeg.streams

| Export | Kind | Purpose |
|---|---|---|
| [`apply_filter`](../src/flowmpeg/streams.py) | Function | Connect one or more streams to an FFmpeg filter node. |
| [`AudioStream`](../src/flowmpeg/streams.py) | Class | An audio stream connection. |
| [`input`](../src/flowmpeg/streams.py) | Function | Create an input node without reading the source. |
| [`MediaInput`](../src/flowmpeg/streams.py) | Class | An input node with typed stream selectors. |
| [`SubtitleStream`](../src/flowmpeg/streams.py) | Class | A subtitle stream connection. |
| [`VideoStream`](../src/flowmpeg/streams.py) | Class | A video stream connection. |

### flowmpeg.workflows

| Export | Kind | Purpose |
|---|---|---|
| [`LoudnessStage`](../src/flowmpeg/workflows.py) | Type alias | See the accepted types in the source definition. |
| [`LoudnessWorkflow`](../src/flowmpeg/workflows.py) | Class | A measured EBU R128 normalization followed by one encoding pass. |
| [`LoudnessWorkflowResult`](../src/flowmpeg/workflows.py) | Class | First-pass measurements and the completed encoding result. |
| [`normalize_loudness_two_pass`](../src/flowmpeg/workflows.py) | Function | Build a measured loudness workflow without starting either pass. |

## Shortcut exports

Import the module with `from flowmpeg import shortcuts as ff`,
then call `ff.NAME(...)`. See the [shortcut guide](shortcuts.md)
for arguments and copyable examples.

| Export | Kind | Purpose |
|---|---|---|
| [`add_music`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that mixes background music under source audio. |
| [`add_subtitles`](../src/flowmpeg/shortcuts.py) | Function | Add one selectable text subtitle track to an MP4. |
| [`adjust_colors`](../src/flowmpeg/shortcuts.py) | Function | Adjust brightness, contrast, saturation, and gamma together. |
| [`AudioCodec`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`AudioLayout`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`AudioReplacementCodec`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`blur_region`](../src/flowmpeg/shortcuts.py) | Function | Blur one fixed rectangle, such as a face or plate. |
| [`blurred_background`](../src/flowmpeg/shortcuts.py) | Function | Place video over a blurred copy fitted to a canvas. |
| [`boomerang`](../src/flowmpeg/shortcuts.py) | Function | Play a bounded clip forward and then backward. |
| [`burn_subtitles`](../src/flowmpeg/shortcuts.py) | Function | Render one external subtitle track into every video frame. |
| [`change_audio_speed_file`](../src/flowmpeg/shortcuts.py) | Function | Change one audio track's tempo without changing pitch. |
| [`change_speed`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that changes paired video and audio speed. |
| [`compress_audio`](../src/flowmpeg/shortcuts.py) | Function | Even out level changes with an audio compressor. |
| [`compress_video`](../src/flowmpeg/shortcuts.py) | Function | Create a smaller H.264 MP4 with explicit quality controls. |
| [`contact_sheet`](../src/flowmpeg/shortcuts.py) | Function | Sample from time zero into one fixed-size contact sheet. |
| [`crop`](../src/flowmpeg/shortcuts.py) | Function | Build a fixed-size video crop plan. |
| [`crossfade_audio`](../src/flowmpeg/shortcuts.py) | Function | Join two audio files with a crossfade between them. |
| [`CrossfadeCurve`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`deinterlace`](../src/flowmpeg/shortcuts.py) | Function | Deinterlace video with bwdif or yadif. |
| [`DeinterlaceMode`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`delay_audio_file`](../src/flowmpeg/shortcuts.py) | Function | Insert silence before one selected audio track. |
| [`denoise_audio`](../src/flowmpeg/shortcuts.py) | Function | Reduce steady background noise on one audio track. |
| [`duck_music`](../src/flowmpeg/shortcuts.py) | Function | Lower background music while source speech is active. |
| [`EncoderPreset`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`extract_audio`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that maps one audio track to a new file. |
| [`extract_subtitles`](../src/flowmpeg/shortcuts.py) | Function | Extract one text subtitle track as SRT, WebVTT, or ASS. |
| [`fade_audio_edges`](../src/flowmpeg/shortcuts.py) | Function | Apply optional fades at both edges of one audio track. |
| [`fade_edges`](../src/flowmpeg/shortcuts.py) | Function | Trim a clip and apply matched fades at both edges. |
| [`fit_canvas`](../src/flowmpeg/shortcuts.py) | Function | Fit video inside a fixed canvas without stretching it. |
| [`flip_video`](../src/flowmpeg/shortcuts.py) | Function | Mirror video on one axis or both axes. |
| [`FlipDirection`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`freeze_end`](../src/flowmpeg/shortcuts.py) | Function | Hold the final video frame and pad audio with silence. |
| [`grid`](../src/flowmpeg/shortcuts.py) | Function | Build a fixed-cell video grid without audio. |
| [`image_sequence_video`](../src/flowmpeg/shortcuts.py) | Function | Turn a numbered image pattern into a fixed-size MP4. |
| [`join_audio_files`](../src/flowmpeg/shortcuts.py) | Function | Normalize and join audio files end to end. |
| [`join_matching`](../src/flowmpeg/shortcuts.py) | Function | Build a concat plan for files with matching decoded formats. |
| [`join_normalized`](../src/flowmpeg/shortcuts.py) | Function | Normalize clip formats before joining their timelines. |
| [`loop_video`](../src/flowmpeg/shortcuts.py) | Function | Repeat a media input until an exact output duration. |
| [`make_gif`](../src/flowmpeg/shortcuts.py) | Function | Build a palette-based animated GIF plan. |
| [`mix_audio_files`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that mixes the first track from several audio files. |
| [`mono_audio`](../src/flowmpeg/shortcuts.py) | Function | Downmix one selected audio track to mono. |
| [`mute_section`](../src/flowmpeg/shortcuts.py) | Function | Mute one time range while leaving the rest of the audio intact. |
| [`NamedPosition`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`normalize_loudness`](../src/flowmpeg/shortcuts.py) | Function | Build a one-pass EBU R128 audio normalization plan. |
| [`normalize_loudness_measured`](../src/flowmpeg/shortcuts.py) | Function | Build the encoding pass from a loudness measurement. |
| [`Pathish`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`picture_in_picture`](../src/flowmpeg/shortcuts.py) | Function | Overlay a video inset while keeping the main audio. |
| [`podcast_audiogram`](../src/flowmpeg/shortcuts.py) | Function | Create a cover video with an animated audio waveform. |
| [`podcast_voice`](../src/flowmpeg/shortcuts.py) | Function | Build a speech chain with filters that can be turned off. |
| [`reframe`](../src/flowmpeg/shortcuts.py) | Function | Fill a fixed frame by scaling and taking a centered crop. |
| [`remove_audio`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that copies video and drops every other stream. |
| [`remove_subtitles`](../src/flowmpeg/shortcuts.py) | Function | Create an MP4 with only the first video and optional first audio. |
| [`remux_media`](../src/flowmpeg/shortcuts.py) | Function | Copy selected streams into another media container. |
| [`replace_audio`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that replaces a video's original audio track. |
| [`ReplacementDuration`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`resample_audio`](../src/flowmpeg/shortcuts.py) | Function | Set the sample rate and channel layout of one audio track. |
| [`resize`](../src/flowmpeg/shortcuts.py) | Function | Build an aspect-preserving resize plan. |
| [`reverse_clip`](../src/flowmpeg/shortcuts.py) | Function | Reverse a bounded clip of at most 60 seconds. |
| [`rotate`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that rotates displayed video by a quarter turn. |
| [`set_audio_volume`](../src/flowmpeg/shortcuts.py) | Function | Apply a fixed decibel gain to one audio track. |
| [`set_frame_rate`](../src/flowmpeg/shortcuts.py) | Function | Convert video to a constant output frame rate. |
| [`sharpen`](../src/flowmpeg/shortcuts.py) | Function | Apply a bounded luma sharpening filter. |
| [`shrink_video`](../src/flowmpeg/shortcuts.py) | Function | Create a small MP4 with explicit scale, frame rate, and codec controls. |
| [`ShrinkAudioCodec`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`ShrinkVideoCodec`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`social_video`](../src/flowmpeg/shortcuts.py) | Function | Prepare a video for one of four common social frame sizes. |
| [`SocialFill`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`SocialTarget`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`spectrum_image`](../src/flowmpeg/shortcuts.py) | Function | Render one audio track as a frequency spectrum image. |
| [`SpectrumColor`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`SpectrumMode`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`still_image_video`](../src/flowmpeg/shortcuts.py) | Function | Create a video from one image and an audio track. |
| [`strip_metadata`](../src/flowmpeg/shortcuts.py) | Function | Copy selected first streams without metadata or chapters. |
| [`tag_audio`](../src/flowmpeg/shortcuts.py) | Function | Copy one audio track and set supplied metadata fields. |
| [`tag_media`](../src/flowmpeg/shortcuts.py) | Function | Copy selected media streams and set container metadata. |
| [`thumbnail`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that writes one image from a video timestamp. |
| [`transcode`](../src/flowmpeg/shortcuts.py) | Function | Build a web video transcode plan. |
| [`transcode_av1`](../src/flowmpeg/shortcuts.py) | Function | Encode AV1 video and optional Opus audio in WebM. |
| [`transcode_hevc`](../src/flowmpeg/shortcuts.py) | Function | Encode HEVC video and optional AAC audio in MP4. |
| [`transcode_webm`](../src/flowmpeg/shortcuts.py) | Function | Encode VP9 video and optional Opus audio in WebM. |
| [`trim`](../src/flowmpeg/shortcuts.py) | Function | Build an accurate paired video and audio trim plan. |
| [`trim_audio_file`](../src/flowmpeg/shortcuts.py) | Function | Cut one audio track and reset its timeline. |
| [`trim_silence`](../src/flowmpeg/shortcuts.py) | Function | Remove edge silence within an explicit source-duration bound. |
| [`VideoPreset`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
| [`watermark`](../src/flowmpeg/shortcuts.py) | Function | Build a plan that places a still image over a video. |
| [`waveform_image`](../src/flowmpeg/shortcuts.py) | Function | Render one audio track as a waveform image. |
| [`WaveformScale`](../src/flowmpeg/shortcuts.py) | Type alias | See the accepted types in the source definition. |
