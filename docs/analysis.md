# Media analysis

Flowmpeg analysis commands answer questions before an edit starts. They do not
write media files. I use them to find cut points, check delivery files, and
choose settings from measured input instead of guessing.

Stopping a local analysis with `Ctrl+C`, a timeout, or an unexpected read error
requests process-tree cleanup and closes its pipes. A cleanup warning does not
replace the original failure. Event reports are parsed as diagnostics arrive,
not from a complete log retained until the process exits.

## Long recordings and resource limits

The reader keeps at most 128,000 characters of redacted diagnostics, a queue
of sixteen 4,096-character chunks, and a partial line of at most 16,384
characters. Silence, black, and scene reports retain at most 100,000 events.
Crop detection counts repetitions but keeps at most 100,000 distinct
rectangles. Loudness and quality summaries are read from the bounded tail.
Long unbroken lines or too many results raise `AnalysisLimitError`; a partial
report is not presented as a complete one. These limits apply to Python and
terminal calls, including UI jobs that use the terminal handlers.

For a long interview, use a deadline suitable for the machine:

```console
flowmpeg find-silence interview.wav --noise-db -45 --minimum 0.8 --timeout 1800 --json
flowmpeg scenes lecture.mp4 --threshold 0.5 --timeout 1800 --json
```

Early events remain in those reports even after their diagnostic lines have
left the log tail. For a source that produces too many scene candidates, raise
the threshold rather than accepting a truncated list. Crop inspection can use
a short, chosen sample:

```console
flowmpeg crop-report tape.mp4 --start 300 --duration 45 --timeout 120 --json
```

`Ctrl+C` stops the analysis process tree. Python detection and loudness calls
also accept a `cancelled` callback, checked before startup and while reading.
The bounded queue applies backpressure rather than dropping diagnostic events.

Short flushed lines are delivered to the internal parser before FFmpeg exits;
the reader does not wait for another 4,096 characters to arrive. A line split
across reads, including a split UTF-8 character, is assembled before its
callback. A final line without a newline is delivered once at EOF. Stdout and
stderr are read separately, so their relative ordering is not guaranteed.
Public scanning commands still return one complete report after a successful
analysis, not a stream of partial JSON documents.

For a lecture recording with blank pauses between slides:

```console
flowmpeg find-black lecture.mp4 --minimum-duration 2 --picture-ratio 0.99 --timeout 1800 --json
```

Output is a report, not an edited video. One item in its `intervals` list could
be:

```json
{"start": 120.0, "end": 124.5, "duration": 4.5}
```

That item describes a 4.5-second candidate review range. An empty list means
no interval met these thresholds, not that the recording passed a visual
quality check. Dark scenes can also meet a black-picture threshold; inspect
the candidates before cutting them out.

## Choose the report

For a camera-import batch with untrusted or damaged metadata, `probe` uses an
8 MiB JSON budget and a 128 KiB diagnostic budget. A process that keeps
printing past either budget is stopped, even without a timeout. Deep JSON
and oversized integer literals produce `ProbeError` instead of a recursion
failure or partial media information. For example:

```console
flowmpeg probe camera.mov --timeout 15 --json
```

Success returns the normal report. A resource-limit failure is an inspection
failure, not evidence that the clip has no streams. Keep the original file
and inspect its metadata with a trusted local tool before retrying a batch.

| Question | Command | Result |
|---|---|---|
| What streams and codecs are present? | `probe` | Typed container and stream fields |
| Does the file have the streams I expect? | `audit` | Stable findings and a pass decision |
| What changed after an edit? | `compare` | Before and after media values |
| How loud is an audio track? | `loudness` | EBU R128 measurements |
| Where are the quiet gaps? | `find-silence` | Start, end, and duration intervals |
| Where is the picture black? | `find-black` | Black picture intervals |
| Where does the picture change sharply? | `scenes` | Timecodes and scene scores |
| What border crop is stable? | `crop-report` | Ranked crop rectangles |
| What HDR metadata appears later in a video? | `scan-hdr` | Full decoded-frame metadata summary |
| Can this machine run a command? | `doctor --command NAME` | Exact capability checks |

Add `--json` when another program will read the result. Human reports favor
short values; JSON keeps named fields and a schema version.

## Inspect phone colour and orientation

```console
flowmpeg probe phone.mov
flowmpeg probe phone.mov --json
```

The video report includes pixel format, colour primaries, transfer, matrix,
range, and rotation when FFprobe reports them. Typed JSON and Python use
`pixel_format`, `color_primaries`, `color_transfer`, `color_space`,
`color_range`, and `rotation`. PQ transfer is `smpte2084`; HLG is
`arib-std-b67`. A ten-bit pixel format alone does not identify HDR. Unknown
fields remain `null` in JSON or `None` in Python.

```python
from flowmpeg import probe

for video in probe("phone.mov").video_streams:
    print(video.index, video.pixel_format, video.color_transfer, video.rotation)
```

Rotation retains FFprobe's reported degrees, preferring display-matrix side
data over a legacy `rotate` tag. It does not change the reported stored width
and height. Average frame rate alone does not establish constant or variable
frame timing. See the [phone compression checks](size-reduction.md#phone-footage-colour-rotation-and-timing)
before re-encoding HDR footage.

## Check a delivery contract

An audit can require more than the presence of audio and video. This one line
checks a 1080p H.264 and AAC delivery file with a one-minute limit:

```console
flowmpeg audit delivery.mp4 --expect av --max-duration 60 --width 1920 --height 1080 --video-codec h264 --audio-codec aac --sample-rate 48000 --channels 2
```

The report prints the active contract before the measured values:

```text
Media audit: pass
Source: delivery.mp4
Expectation: av
Failure threshold: error
Constraints: duration <= 60s, width = 1920, height = 1080, video codec = h264, audio codec = aac, sample rate = 48000 Hz, channels = 2
Container: QuickTime / MOV
Duration: 58.2 seconds
Size: 24.50 MiB
Streams: 1 video, 1 audio, 0 subtitle
Video: 1920x1080, 30 fps, h264
Audio: 48000 Hz, 2 channel(s), aac
Findings:
  none
```

Each mismatch has a stable finding code and error severity:

| Contract field | Finding | Example meaning |
|---|---|---|
| Minimum duration | `AUD203` | The program is shorter than required |
| Maximum duration | `AUD204` | The upload exceeds its time limit |
| Width | `AUD215` | The first video track has another width |
| Height | `AUD216` | The first video track has another height |
| Video codec | `AUD217` | The first video track uses another codec |
| Audio codec | `AUD224` | The first audio track uses another codec |
| Sample rate | `AUD225` | The first audio track uses another rate |
| Channels | `AUD226` | The first audio track has another channel count |

The codec values are FFprobe codec names such as `h264`, `hevc`, `aac`, or
`opus`. Matching ignores letter case. Width and height apply to the first video
track; audio constraints apply to the first audio track.

Use both duration bounds when a platform requires a range:

```console
flowmpeg check-media advertisement.mp4 --expect av --min-duration 14.5 --max-duration 15.5 --fail-on warning
```

Exit code 9 means the probed file did not meet the selected audit policy. This
makes the command usable as a release gate without parsing its prose output.

## Define an audit contract in Python

```python
from flowmpeg import AuditConstraints, audit_media, probe

contract = AuditConstraints(
    minimum_duration=10,
    maximum_duration=60,
    width=1920,
    height=1080,
    video_codec="h264",
    audio_codec="aac",
    sample_rate=48000,
    channels=2,
)

result = audit_media(probe("delivery.mp4"), expect="av", constraints=contract)
if not result.passes():
    for finding in result.findings:
        print(finding.code, finding.message)
```

The constraints are included in audit JSON, so a stored report records both
what was measured and what the file was expected to match.

## Find silence in one line

```console
flowmpeg find-silence interview.wav
```

With the defaults, a range must stay at or below -40 dB for at least half a
second. A result with two gaps looks like this:

```text
Silence report: 2 intervals
Source: interview.wav
Audio track: 0
Threshold: -40 dB
Minimum duration: 0.5s
Total silence: 2.970s
Longest silence: 2.250s

Intervals:
  1. 0.000s to 0.720s (0.720s)
  2. 5.250s to 7.500s (2.250s)
```

The same report can be pictured as a small timeline:

```text
time       0.00        0.72                 5.25        7.50
           |-----------|=====================|-----------|
level      silence              sound               silence
edit idea  trim lead-in                       review this gap
```

The report finds candidates. It does not remove them, because a pause may be
intentional speech timing or room tone that should stay.

## Match the threshold to the recording

```console
flowmpeg silence-report studio.wav --noise-db -50 --minimum-duration 0.3
flowmpeg find-silence meeting.wav --noise-db -35 --minimum 1.2
flowmpeg detect-silence field.wav --noise-db -28 --minimum-duration 2
```

| Recording | Starting threshold | Starting duration | Reason |
|---|---:|---:|---|
| Clean studio voice | -50 dB | 0.3 s | A low noise floor makes short pauses visible |
| Online meeting | -35 dB | 1.2 s | Fan noise may sit above a studio threshold |
| Outdoor recorder | -28 dB | 2.0 s | Longer ranges reduce false matches from speech dips |

These are starting points, not loudness rules. If speech appears in the
reported intervals, lower the threshold or require a longer duration. If no
gaps appear, raise the threshold in small steps.

## Inspect another audio track

Tracks use zero-based positions within the input's audio streams. Probe first,
then pass the position you want:

```console
flowmpeg probe interview.mkv
flowmpeg find-silence interview.mkv --track 1 --minimum 0.8
```

This is useful when track 0 is a mix and track 1 is an isolated microphone.
The command maps only the selected audio track and ignores video, subtitles,
and data streams during the scan.

## Read JSON from another program

```console
flowmpeg find-silence interview.wav --json
```

The report has stable field names:

```json
{
  "intervals": [
    {
      "duration": 0.72,
      "end": 0.72,
      "start": 0.0
    }
  ],
  "longest_silence": 0.72,
  "minimum_duration": 0.5,
  "noise_db": -40.0,
  "schema_version": 1,
  "source": "interview.wav",
  "total_silence": 0.72,
  "track": 0
}
```

PowerShell can select the longest gap in one line:

```powershell
flowmpeg find-silence interview.wav --json | ConvertFrom-Json | Select-Object longest_silence
```

## Use the Python report

```python
from flowmpeg import detect_silence

report = detect_silence(
    "interview.wav",
    noise_db=-42,
    minimum_duration=0.75,
    timeout=30,
)

for gap in report.intervals:
    print(gap.start, gap.end, gap.duration)

print(report.total_silence)
print(report.longest_silence)
```

`SilenceReport` and `SilenceInterval` are frozen dataclasses. The terminal JSON
comes from the same typed values used by Python callers.

## Failure behavior

The analysis uses the same process boundary as loudness measurement. It starts
FFmpeg without a shell, captures a bounded diagnostic tail on failure, and
stops the FFmpeg process tree on timeout.

```console
flowmpeg find-silence missing.wav
flowmpeg find-silence video-only.mp4
flowmpeg find-silence long-session.wav --timeout 20
```

Common outcomes are:

| Situation | Result |
|---|---|
| FFmpeg is missing | Exit code 3 and `FMG300` |
| The selected audio track is missing | Exit code 6 and bounded FFmpeg context |
| The scan exceeds `--timeout` | Exit code 7 and `FMG700` |
| No silence meets the settings | Success with zero intervals |

Run the exact capability check before depending on the command in a job:

```console
flowmpeg doctor --command find-silence
```

This checks for FFmpeg's `silencedetect` filter. It does not require a video
encoder or an output muxer because the command writes no media file.

## Find black picture ranges

```console
flowmpeg find-black tape.mp4
```

The default report requires 98 percent of pixels to be black for at least half
a second. Each pixel counts as black when its normalized level is at or below
0.1. A tape with black leader and a later gap could report:

```text
Black report: 2 intervals
Source: tape.mp4
Video track: 0
Picture ratio: 0.98
Pixel threshold: 0.1
Minimum duration: 0.5s
Total black: 2.900s
Longest black: 2.200s

Intervals:
  1. 0.000s to 0.700s (0.700s)
  2. 5.200s to 7.400s (2.200s)
```

```text
picture    black leader            program             black gap
           |----------|================================|----------|
time       0.00       0.70                              5.20       7.40
candidate  remove lead-in                              chapter break
```

Black ranges are editing candidates, not automatic cuts. A title card with a
black background can meet the detector settings even though it carries useful
text.

## Tune black detection

```console
flowmpeg black-report tape.mp4 --minimum 1.5
flowmpeg find-black faded-film.mp4 --picture-ratio 0.9 --pixel-threshold 0.16
flowmpeg detect-black multi-angle.mkv --track 1 --json
```

| Control | Lower value | Higher value |
|---|---|---|
| `--picture-ratio` | Allows more nonblack pixels | Requires more of the frame to be black |
| `--pixel-threshold` | Uses a darker pixel cutoff | Accepts brighter dark pixels |
| `--minimum-duration` | Reports shorter flashes | Keeps only longer ranges |

The two threshold options are normalized from 0 through 1. Start with the
defaults. For faded analog sources, raise the pixel threshold slightly and
check the returned intervals against the picture.

## Use black intervals in Python

```python
from flowmpeg import detect_black

report = detect_black(
    "tape.mp4",
    picture_ratio=0.95,
    pixel_threshold=0.12,
    minimum_duration=1,
    timeout=60,
)

for interval in report.intervals:
    print(interval.start, interval.end)

print(report.total_black)
```

Use the command-specific doctor check before adding this scan to an ingest
script:

```console
flowmpeg doctor --command find-black
```

The check requires FFmpeg's `blackdetect` filter. The scan maps one selected
video track and does not encode an output file.

## Find scene-change timecodes

```console
flowmpeg scenes interview.mp4
```

The scene score is normalized from 0 through 1. Higher scores mean a larger
visual difference from the preceding frame. The default threshold is 0.35:

```text
Scene report: 3 changes
Source: interview.mp4
Video track: 0
Threshold: 0.35
Strongest change: 48.200s (score 0.910)

Changes:
  1. 12.400s (score 0.430)
  2. 31.750s (score 0.620)
  3. 48.200s (score 0.910)
```

```text
time       0        12.40             31.75             48.20
           |==========|=================|=================|
candidate             cut               chapter           thumbnail
score                  0.43              0.62              0.91
```

The score is not a semantic understanding of the scene. A camera flash or a
hard exposure change can score highly, while a slow dissolve may not cross the
threshold.

## Choose a scene threshold

```console
flowmpeg scenes lecture.mp4 --threshold 0.5
flowmpeg find-scenes music-video.mp4 --threshold 0.2
flowmpeg scene-report multi-angle.mkv --track 1 --threshold 0.4 --json
```

| Goal | Starting threshold | Expected effect |
|---|---:|---|
| Major chapter boundaries | 0.5 | Fewer, stronger candidates |
| General shot changes | 0.35 | Balanced starting list |
| Fast montage review | 0.2 | More candidates, including smaller changes |

Lower the value when known cuts are missing. Raise it when flashes or camera
movement create too many candidates. The report always stays in timeline
order, and `strongest_change` points to the highest score.

## Use scene candidates in Python

```python
from flowmpeg import detect_scenes

report = detect_scenes("interview.mp4", threshold=0.4, timeout=60)

for change in report.changes:
    print(f"{change.time:.3f}s", change.score)

if report.strongest_change is not None:
    print(report.strongest_change.time)
```

Possible next steps include creating chapter candidates, choosing contact-sheet
frames, or reviewing a long recording around its strongest changes. Flowmpeg
reports measurements and leaves the editorial choice to the caller.

```console
flowmpeg doctor --command scenes
```

The exact check requires FFmpeg's `select` and `metadata` video filters.

## Suggest a border crop

```console
flowmpeg crop-report letterboxed.mp4
```

Crop detection samples the first 60 seconds by default. It groups equal
rectangles and recommends the one reported most often:

```text
Crop report: 578 samples, 2 candidates
Source: letterboxed.mp4
Video track: 0
Scan: from 0s for 60s
Limit: 24
Round to: 2
Recommended: crop=1920:800:0:140
Agreement: 96.9%

Candidates:
  1. crop=1920:800:0:140 (560 samples)
  2. crop=1920:802:0:138 (18 samples)
```

```text
input frame  1920 x 1080
+--------------------------------------------------+
|                140 px top border                 |
|--------------------------------------------------|
|                                                  |
|              kept picture, 1920 x 800            |
|                                                  |
|--------------------------------------------------|
|               140 px bottom border               |
+--------------------------------------------------+
recommendation: crop=1920:800:0:140
agreement:     560 / 578 samples
```

Agreement is the fraction of valid samples matching the first candidate. A
high value means the measured border was stable during the scan. It does not
prove that the removed pixels are editorially unimportant.

## Scan another crop range

Opening titles and end cards can have different borders from the main program.
Choose a representative range with `--start` and `--duration`:

```console
flowmpeg crop-report film.mp4 --start 300 --duration 45
flowmpeg detect-crop tape.mp4 --limit 32 --round 4 --skip-frames 5
flowmpeg suggest-crop multi-angle.mkv --track 1 --duration 20 --json
```

Only frames inside the selected input window reach crop detection. Skipped
warm-up frames are counted from that window, not from the start of the file.
This matters for recordings that open with letterboxed titles and switch to
full-frame camera footage:

```console
flowmpeg crop-report conference.mkv --start 120 --duration 20 --skip-frames 5 --json
```

For a 1920x1080 recording whose first 15 seconds contain 140-pixel top and
bottom bars, but whose selected camera segment fills the frame, the expected
recommendation is `crop=1920:1080:0:0`. The opening `1920:800` title rectangle
must not influence that result. A range beyond the last decoded frame returns
zero samples and no recommendation. There is no assumed fallback crop.

| Option | Purpose |
|---|---|
| `--limit` | Pixel level at or below which a border pixel counts as black |
| `--round` | Required divisibility for suggested width and height |
| `--skip-frames` | Initial filter samples ignored while detection settles |
| `--start` | Timeline position where the scan begins |
| `--duration` | Scan length, bounded to 60 seconds by default |

The human report shows at most ten candidates. JSON includes every distinct
rectangle found in the bounded scan.

## Apply a crop recommendation

The reported order is width, height, x, then y. Pass those values to the
existing crop command:

```console
flowmpeg crop letterboxed.mp4 --width 1920 --height 800 --x 0 --y 140 -o cropped.mp4
```

Inspect the plan first when the destination matters:

```console
flowmpeg crop letterboxed.mp4 --width 1920 --height 800 --x 0 --y 140 -o cropped.mp4 --dry-run --explain
```

Python exposes the ranked samples before an edit is built:

```python
from flowmpeg import detect_crop

report = detect_crop("letterboxed.mp4", start=300, duration=45, timeout=60)
candidate = report.recommended

if candidate is not None:
    print(candidate.filter_value)
    print(report.agreement)
```

Check filter availability with the same shortcut name:

```console
flowmpeg doctor --command crop-report
```
