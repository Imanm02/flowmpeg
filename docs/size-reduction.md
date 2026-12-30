# Reduce video file size

This is the Flowmpeg guide I wanted for phone videos, screen recordings, and
large MOV files that are too heavy to send. The common job is simple to say:
make the file much smaller while keeping it close enough that nobody notices
the difference in normal playback.

The honest target is same-looking, not mathematically identical. If FFmpeg
re-encodes the video with CRF, the file is lossy. The point is to spend bits
where the eye cares and stop spending bits where the source is bigger than the
delivery need.

## The one-liner I use first

```console
flowmpeg shrink IMG_9357.MOV -o IMG_9357.mp4
```

That creates a small MP4 using:

| Setting | Default | Why |
| --- | --- | --- |
| Video codec | HEVC | Usually smaller than H.264 at the same visible quality |
| Max height | 720 | Good for chat apps, notes, and quick sharing |
| Frame rate | 30 fps | Cuts 60 fps phone footage in half |
| CRF | 28 | A sane starting point for size reduction |
| Audio | AAC 96k | Safer MP4 playback than Opus |

Use a dry run when you want to see the FFmpeg command without creating the
file:

```console
flowmpeg shrink IMG_9357.MOV -o IMG_9357.mp4 --dry-run
```

## Phone footage: colour, rotation, and timing

I check a phone recording before choosing its delivery settings:

```console
flowmpeg probe phone.mov
flowmpeg probe phone.mov --json
```

For HDR, inspect `pix_fmt`, `color_primaries`, and `color_transfer` in the video
stream. PQ uses `smpte2084`; HLG uses `arib-std-b67`. The shrink shortcut requests
8-bit `yuv420p` and does not promise HDR preservation or HDR-to-SDR tone mapping.
Keep the original until the result has been checked on the intended display.

The typed JSON uses `pixel_format` for FFprobe's `pix_fmt`. The normal report
shows these details without a JSON reader. For a PQ phone clip whose stored
frame needs rotation, its video section can look like this:

```text
  video #0: hevc, 1920x1080
    Pixel format: yuv420p10le
    Colour: bt2020 primaries, smpte2084 transfer, bt2020nc matrix
    Colour range: tv
    Rotation: -90 degrees
```

These are reported tags, not a colour-quality measurement. Width and height
describe the stored frame, not the rotated display. Missing colour fields
stay `null` in JSON; they do not prove SDR. Rotation comes from display-matrix
side data, with the legacy `rotate` tag as a fallback. The numeric sign is kept
as reported by FFprobe, and a missing rotation remains `null`, not a guessed
zero. Use `--raw` when inspecting side data or metadata outside the typed fields.

To keep the encoded picture data while changing the container:

```console
flowmpeg remux hdr.mov -o hdr-copy.mp4
```

Stream copy does not lower the picture bitrate. For a smaller PQ export, an
explicit 10-bit plan is available when the source probe confirms BT.2020/PQ:

```python
from flowmpeg import input, output

source = input("pq-phone.mov")
plan = output(
    source.video().filter("scale", w=-2, h=720),
    source.audio(optional=True),
    to="pq-small.mp4",
    args=(
        "-c:v", "libx265", "-crf", "28", "-pix_fmt", "yuv420p10le",
        "-color_primaries", "bt2020", "-color_trc", "smpte2084",
        "-colorspace", "bt2020nc", "-tag:v", "hvc1", "-c:a", "aac",
    ),
)
print(plan.command())
plan.run()
```

That example assumes PQ input. HLG needs its matching transfer setting.
Re-encoding static mastering metadata or dynamic HDR metadata needs a separate
policy; this example does not claim Dolby Vision or HDR10+ preservation.

The phone-media regression tests generate short fixtures without storing
camera files in the repository:

| Case | What is verified |
|---|---|
| PQ and HLG | Ten-bit format and colour signalling survive stream copy and explicit ten-bit encoding |
| PQ static metadata | Mastering display and content light metadata survive stream copy |
| Stream copy | Decoded frame hashes match the source |
| 90, 180, 270 degree rotation | Corner colours move to the expected positions, rotation is applied once, and size caps use the displayed orientation |
| Variable frame rate | Keeping FPS retains presentation timestamps; requesting 30 FPS produces regular intervals |

These are synthetic signal and timing tests. They do not replace visual checks
of real camera footage. The VFR tests inspect frame timestamps directly, rather
than inferring timing from a container's duration or average frame-rate field.

## Explicit HDR compression

Keep static HDR in ten-bit HEVC, or make an SDR copy for an older player:

```console
flowmpeg hdr hdr-phone.mov --policy preserve -o hdr-small.mp4
flowmpeg hdr hdr-phone.mov --policy sdr --crf 24 -o sdr-small.mp4
flowmpeg hdr hdr-phone.mov --policy sdr --max-height 1080 --crf 22 -o sdr-1080.mp4 --json
flowmpeg hdr hdr-phone.mov --policy preserve -o hdr-small.mp4 --dry-run
flowmpeg doctor --command shrink-hdr
```

`--policy` is required in the terminal and UI form. `doctor` checks the
requirements for both policies; the workflow itself checks only the selected
path. Use `--preset` for encoder speed and optional `--fps` to choose a new
frame rate. Dry runs describe preflight and staging without opening media.

The equivalent Python workflows are:

```python
from flowmpeg import shrink_hdr

keep_hdr = shrink_hdr("hdr-phone.mov", "hdr-small.mp4", policy="preserve")
make_sdr = shrink_hdr("hdr-phone.mov", "sdr-small.mp4", policy="sdr", crf=24)
print(keep_hdr.explain())
print(make_sdr.explain())
```

Call either workflow's `run()` method to encode. Both require known BT.2020
primaries, PQ or HLG transfer, a BT.2020 nonconstant matrix, and reported colour
range. Missing tags stop the job; no input transfer is guessed. The first video
and optional first audio track are selected. Height is capped at 720 by default,
frame timing is kept unless FPS is set, and audio uses AAC 96k.

| Policy | Output | Static metadata |
|---|---|---|
| `preserve` | Ten-bit HEVC with matching PQ or HLG tags | Sampled mastering-display and content-light values are passed to x265 |
| `sdr` | Eight-bit BT.709 H.264 using Hable tone mapping | Frame side data is removed after conversion |

The conversion uses linear-light floating-point processing as required by
[FFmpeg tonemap](https://ffmpeg.org/ffmpeg-filters.html#tonemap). Static HDR
numbers must be represented exactly in the units accepted by
[x265](https://x265.readthedocs.io/en/master/cli.html#cmdoption-master-display).
The required filters and encoders are checked before an encode starts. A
missing `zscale` or `tonemap` produces an explanation instead of a fallback.

These workflows support static HDR only. The metadata probe reads an interval
of up to 64 packets, not the entire movie. Detected dynamic HDR and changing
static metadata are rejected. Metadata appearing later cannot be certified by
that sample, so do not use this as a Dolby Vision or HDR10+ retention workflow.
Keep the camera original. Tone mapping is a delivery choice, not a claim of
matching every display's HDR rendering.

### Inspect metadata across the full video

For a long camera recording, I use the full scan when checking only the first
packets is not enough:

```console
flowmpeg scan-hdr phone.mov --timeout 1800 --json
flowmpeg hdr phone.mov --policy preserve --full-scan --timeout 3600 -o hdr-share.mp4 --json
flowmpeg hdr phone.mov --policy sdr --full-scan --timeout 3600 -o sdr-share.mp4 --json
```

`scan-hdr` decodes the selected video track to its end and reports the number
of decoded frames, observed metadata types, detected dynamic metadata, and
changing static values. It does not encode or write a media file. Use `--track
1` for the second video stream. This is a local-file inspection; a timeout,
cancellation, unreadable source, or incomplete probe fails instead of returning
a partial report as complete.

`hdr --full-scan` performs that scan before encoding. It rejects detected
dynamic metadata and changing static values before starting an encoder, then
uses consistent static values for the selected policy. Its JSON result includes
`metadata_scan: "full"` and `scanned_frames`; the normal sample mode reports
`metadata_scan: "sample"` and `scanned_frames: null`. A full scan shares the
workflow timeout with probing and encoding. It is not limited to the normal
10 second per-probe timeout, and it may take as long as decoding the video.

The scan retains counters and a small metadata set, not a frame list. Completed
XML elements are removed as they are read; lines, queue size, nesting depth,
and the number of distinct metadata types are bounded. `Ctrl+C` stops FFprobe's
process tree. Python's `scan_hdr_metadata()` also accepts a `cancelled` callback.

This is a report of side data exposed by the installed FFprobe decoder, not
a certificate that a file contains no unsupported bitstream metadata. Missing
dynamic metadata is reported as none observed, not proof that Dolby Vision or
HDR10+ can be preserved. Keep the original and inspect the intended player.
See the [FFprobe writer documentation](https://ffmpeg.org/ffprobe.html#Writers)
for the underlying structured output.

Both workflows stage their candidate beside the destination. An existing
destination remains intact after encoding failure or cancellation, even when
overwrite was allowed. The same hard-link publication rule as `fit-size`
applies when overwrite is off.

## Your exact tiny MOV command

Your FFmpeg command:

```console
ffmpeg -i "IMG_9357.MOV" -r 30 -vf "scale=-2:720" -c:v libx265 -crf 28 -c:a libopus -b:a 32K -strict experimental -max_muxing_queue_size 1024 "IMG_9357.mp4"
```

The Flowmpeg version is:

```console
flowmpeg shrink "IMG_9357.MOV" --codec hevc --max-height 720 --fps 30 --crf 28 --audio-codec opus --audio-bitrate 32k -o "IMG_9357.mp4"
```

Expected output:

| Output part | Result |
| --- | --- |
| Container | MP4 |
| Video | HEVC, CRF 28 |
| Size | Height capped at 720 pixels, width kept proportional and even |
| Timing | 30 fps |
| Audio | Opus at 32k |
| Extra muxing guard | `-max_muxing_queue_size 1024` |

Opus at 32k is very small, but not every MP4 player likes Opus. For a safer
MP4 that opens in more places, keep AAC:

```console
flowmpeg shrink "IMG_9357.MOV" --codec hevc --max-height 720 --fps 30 --crf 28 --audio-codec aac --audio-bitrate 64k -o "IMG_9357-small.mp4"
```

## What each control really does

| Control | More shrink | More quality | Notes |
| --- | --- | --- | --- |
| `--max-height` | Use 540 or 720 | Use 1080 or keep size | Scaling usually saves more than tiny CRF changes |
| `--fps` | Use 24 or 30 | Use 60 or `--keep-fps` | 60 fps to 30 fps can halve video frames |
| `--crf` | Raise it | Lower it | 23 is better quality, 30 is smaller, 34 is aggressive |
| `--codec` | `hevc` | `h264` for older devices | HEVC is smaller, H.264 plays almost everywhere |
| `--audio-bitrate` | 32k or 64k | 96k or 128k | Speech can go lower than music |
| `--encoder-preset` | `slow` for smaller files | `fast` for faster exports | Preset changes encode time, not the CRF meaning |

I usually change only one knob at a time. If the output is too large, I lower
the frame size first. If the output looks rough, I lower CRF before changing
the codec.

## Pixel and frame impact

Width and height limits never enlarge a smaller source. For example, a
640 by 360 clip stays 640 by 360 when both limits are 1280 by 720. Dimensions
are rounded down to even values for the selected MP4 encoder.

These are rough shape numbers before codec decisions:

| Source shape | Pixels per frame | Compared with 4K |
| --- | ---: | ---: |
| 3840 by 2160 | 8.29 million | Baseline |
| 1920 by 1080 | 2.07 million | About 75 percent fewer pixels |
| 1280 by 720 | 0.92 million | About 89 percent fewer pixels |
| 960 by 540 | 0.52 million | About 94 percent fewer pixels |

Frame rate has the same kind of effect:

```text
60 fps  ##############################
30 fps  ###############
24 fps  ############
```

That is why the phone-video recipe uses 720p and 30 fps. It attacks the two
largest parts of many camera files before the encoder even starts deciding how
many bits each frame deserves.

## Ready commands for phone videos

Small MP4 with Flowmpeg defaults:

```console
flowmpeg shrink IMG_9357.MOV -o IMG_9357-small.mp4
```

Same idea, but safer audio for more players:

```console
flowmpeg shrink IMG_9357.MOV --audio-codec aac --audio-bitrate 64k -o IMG_9357-aac.mp4
```

Tiny audio, close to your original command:

```console
flowmpeg shrink IMG_9357.MOV --audio-codec opus --audio-bitrate 32k -o IMG_9357-tiny-audio.mp4
```

Better quality 720p:

```console
flowmpeg shrink IMG_9357.MOV --crf 24 --max-height 720 --audio-bitrate 96k -o IMG_9357-better.mp4
```

More aggressive 720p:

```console
flowmpeg shrink IMG_9357.MOV --crf 32 --max-height 720 --audio-bitrate 64k -o IMG_9357-smaller.mp4
```

Very small 540p for chat:

```console
flowmpeg shrink IMG_9357.MOV --max-height 540 --crf 32 --audio-codec opus --audio-bitrate 32k -o IMG_9357-chat.mp4
```

Keep 1080p but use HEVC and 30 fps:

```console
flowmpeg shrink IMG_9357.MOV --max-height 1080 --fps 30 --crf 28 -o IMG_9357-1080.mp4
```

Keep source dimensions and only re-encode:

```console
flowmpeg shrink IMG_9357.MOV --keep-size --keep-fps --crf 28 -o IMG_9357-hevc.mp4
```

Keep source size but reduce 60 fps to 30 fps:

```console
flowmpeg shrink IMG_9357.MOV --keep-size --fps 30 --crf 28 -o IMG_9357-30fps.mp4
```

Keep timing but make a smaller frame:

```console
flowmpeg shrink IMG_9357.MOV --keep-fps --max-height 720 --crf 28 -o IMG_9357-720-keep-fps.mp4
```

## Compatibility presets

HEVC is great when the receiver uses a newer phone, browser, or operating
system:

```console
flowmpeg shrink clip.mov --codec hevc --crf 28 --max-height 720 -o clip-hevc.mp4
```

H.264 is safer for older devices, uploads, support desks, and projectors:

```console
flowmpeg shrink clip.mov --codec h264 --crf 27 --max-height 720 --audio-codec aac --audio-bitrate 96k -o clip-h264.mp4
```

If a website accepts WebM, VP9 can be a good delivery choice:

```console
flowmpeg webm clip.mov --crf 34 --audio-bitrate 64k -o clip.webm
```

If file size matters more than encode time and WebM is accepted, try AV1:

```console
flowmpeg av1 clip.mov --crf 38 --speed 8 --audio-bitrate 64k -o clip-av1.webm
```

## Audio choices

For speech notes:

```console
flowmpeg shrink meeting.mov --audio-codec opus --audio-bitrate 32k -o meeting-small.mp4
```

For normal phone video:

```console
flowmpeg shrink family.mov --audio-codec aac --audio-bitrate 96k -o family-small.mp4
```

For music clips:

```console
flowmpeg shrink rehearsal.mov --audio-codec aac --audio-bitrate 128k -o rehearsal-small.mp4
```

For silent video:

```console
flowmpeg shrink screen.mov --no-audio -o screen-small.mp4
```

To extract just the audio as a tiny Opus file:

```console
flowmpeg audio lecture.mov --codec opus --bitrate 32k -o lecture.opus
```

## Screen recordings

Most screen recordings have flat regions, sharp text, and sometimes a high
frame rate. Try H.264 first if the file must open everywhere:

```console
flowmpeg shrink screen-recording.mov --codec h264 --max-height 1080 --fps 30 --crf 26 --audio-bitrate 64k -o screen-share.mp4
```

For a smaller personal archive:

```console
flowmpeg shrink screen-recording.mov --codec hevc --max-height 1080 --fps 30 --crf 28 --audio-bitrate 64k -o screen-archive.mp4
```

For a tiny bug report attachment:

```console
flowmpeg shrink screen-recording.mov --codec h264 --max-height 720 --fps 15 --crf 30 --no-audio -o screen-bug.mp4
```

## Archive copies

If the source matters, do not throw away too much on the first pass. Start with
1080p or keep the original size:

```console
flowmpeg shrink camera.mov --codec hevc --max-height 1080 --fps 30 --crf 24 --audio-bitrate 128k -o camera-archive.mp4
```

```console
flowmpeg shrink camera.mov --keep-size --keep-fps --codec hevc --crf 24 --audio-bitrate 128k -o camera-archive-full.mp4
```

If the goal is only to change the container without saving size, remux instead:

```console
flowmpeg remux camera.mp4 -o camera.mkv
```

## Quick before and after checks

Check that the output has audio and video:

```console
flowmpeg audit IMG_9357.mp4 --expect av
```

Check the delivery shape:

```console
flowmpeg audit IMG_9357.mp4 --expect av --width 1280 --height 720
```

Compare source and output file size, duration, codecs, and dimensions:

```console
flowmpeg compare IMG_9357.MOV IMG_9357.mp4
```

PSNR and SSIM require the same dimensions in both files. The default shrink
changes dimensions for large inputs, so a direct quality comparison will be
rejected. To compare an encode at the original size and frame rate, make a
separate candidate:

```console
flowmpeg shrink IMG_9357.MOV --keep-size --keep-fps -o IMG_9357-quality.mp4
flowmpeg quality IMG_9357.MOV IMG_9357-quality.mp4 --duration 30
```

This measures the full-size encode, not the 720p export. For a resized export,
prepare a reference with matching dimensions and timing first, as described in
the [quality guide](quality.md). Inspect the resized result in a player too.

Probe exact stream details:

```console
flowmpeg probe IMG_9357.mp4
```

## A ready command for upload limits

For a 25 MB upload limit, this command performs two H.264 passes and checks the
actual file size before publishing it:

```console
flowmpeg fit-size meeting.mov --target-mb 25 -o meeting-small.mp4
flowmpeg fit-size meeting.mov --target-mb 25 -o meeting-small.mp4 --dry-run
flowmpeg fit-size lecture.mov --target-mb 100 --max-height 1080 --audio-kbps 128 -o lecture-upload.mp4 --json
flowmpeg fit-size silent.mov --target-mb 10 --no-audio -o silent-upload.mp4
```

`--target-mb` uses decimal MB: 25 means 25,000,000 bytes, not 25 MiB. For a
strict platform cap, leave a little margin, such as `--target-mb 24` for a
25 MB upload. The UI includes the same form under video tasks. JSON reports
`actual_bytes` and the allocated `budget`. A size limit does not guarantee
acceptable visual quality, so check the result before sending it. This does
not preserve HDR; tagged PQ and HLG inputs are rejected before either pass.

## Check settings before a long encode

I preview a delivery job before leaving it running. `fit-size` and `hdr` need
source measurements before they can produce final FFmpeg arguments, but their
dry runs still show every chosen encoding setting and execution control.
They do not start FFmpeg, run FFprobe, or create a candidate.

For a meeting upload below a 25 MB platform limit:

```console
flowmpeg fit-size meeting.mov --target-mb 24 --max-height 1080 --fps 24 --audio-kbps 64 --timeout 1800 --dry-run -o meeting-upload.mp4
```

Selected lines from the preview:

```text
Target: at most 24000000 bytes
Video: first video track, H.264 (libx264), yuv420p
Rate control: two-pass bitrate, preset medium; CRF is not used
Geometry: cap height at 1080 px, no upscaling, even dimensions
Frame rate: 24 fps (fps filter)
Audio: first audio track if present, AAC 64 kbit/s
Budget reserve: max(5% of target, 65536 bytes)
Pending probe: video duration, audio duration/presence, video bitrate, final argv
Overwrite: no
Workflow timeout: 1800 s
```

The target is a checked byte limit, not a promise that this budget will look
good. Remove `--dry-run` to encode, then inspect the result. The 1,800 second
timeout covers the complete workflow, not a fresh allowance for each pass.
No audio is invented when a recording is silent.

Compare HDR delivery policies before choosing one:

```console
flowmpeg hdr phone.mov --policy preserve --max-height 1080 --crf 24 --preset slow -o hdr-share.mp4 --dry-run
flowmpeg hdr phone.mov --policy sdr --max-height 1080 --crf 24 --preset slow -o older-player.mp4 --dry-run
```

| Setting | Preserve preview | SDR preview |
|---|---|---|
| Encoder | `libx265` | `libx264` |
| Pixel format | `yuv420p10le` | `yuv420p` |
| Colour | Source PQ or HLG in BT.2020 | BT.709 limited range |
| Tone map | None | Hable, with `desat=2` and `npl=100` |
| Static HDR metadata | Pass sampled values to x265 | Remove after conversion |
| Frame rate without `--fps` | Source timing, no FPS filter | Source timing, no FPS filter |

The workflow still needs to verify input tags, audio presence, static metadata,
and installed capabilities before encoding. A dry run does not certify the
input as static HDR or prove that a required encoder exists. `--preset slow`
trades encoding time for compression work; it does not change the selected CRF.

For a silent product demo, make the audio decision explicit:

```console
flowmpeg fit-size demo.mov --target-mb 9 --max-height 720 --fps 30 --no-audio -o demo-share.mp4 --dry-run
```

Its preview reports `Audio: disabled`, so the eventual video budget does not
reserve an audio bitrate. In the UI, enable **Dry run** in the command form
and select **Run locally** to put this description in a job card. **Preview
command** copies the Flowmpeg command itself; it does not inspect the media.

Compression dry runs are text previews. `--json` applies to a completed result,
not to this preflight description. Python callers can use `workflow.explain()`
for the encoding choices; CLI previews also include binary paths, probe and
workflow timeouts, and progress controls.

## A byte limit from Python

CRF is a quality setting, not a byte limit. For an upload limit, the Python
workflow builds two H.264 passes after probing the selected stream durations:

```python
from flowmpeg import shrink_to_size

job = shrink_to_size("meeting.mov", "meeting-small.mp4", target_bytes=25_000_000)
print(job.explain())
```

Call `job.run()` to encode. The result includes `actual_bytes`, a `budget`
with video and audio bitrates and durations, and the published encoding result.
This is a local-file workflow. Parent output directories must exist. It selects
the first video and, when present, the first audio track, producing 30 FPS
H.264 and AAC. The budget reserves five percent or 64 KiB, whichever is larger,
for container overhead. Video rate must stay at or above 32 kbit/s.

The budget uses each selected track's duration: `duration` is the video estimate
and `audio_duration` is the audio estimate, or zero when audio is disabled.
If audio duration is unknown, the container duration is used when positive;
otherwise the video estimate is used. Only the selected first audio track
uses budget, not an unselected alternate language. Older manually constructed
Python budgets may leave `audio_duration` as `None`.

These are estimates used to allocate bitrate, not end times for the encode.
Some VFR containers underreport their final presentation timestamp, and an
audio track can outlast the video track. Both selected streams are processed
to their ends. A short estimate can therefore produce an oversized candidate,
which is rejected instead of cutting the tail.

For example, a 24 MB target reserves 1.2 MB for container overhead. If video
lasts 120 seconds and audio lasts 180 seconds at 96 kbit/s, the estimated audio
cost is 2.16 MB, leaving a video bitrate of 1,376,000 bit/s. An equal-length
audio assumption would allocate 1,424,000 bit/s to video and underbudget the
extra minute of audio. These figures explain the allocation, not measured
output size or visible quality.

No special switch is needed for that case:

```console
flowmpeg probe long-audio.mov --json
flowmpeg fit-size long-audio.mov --target-mb 24 -o long-audio-upload.mp4 --json
flowmpeg compare long-audio.mov long-audio-upload.mp4 --json
```

`--expected-duration` changes the progress estimate only. It does not replace
the probed duration used by the size budget, add an end time, or trim either
stream. Python callers can pass `expected_duration` to either workflow's
`run()` method. An explicit estimate is used for both size-encoding passes;
without it, pass one uses the video estimate and pass two uses the longer of
the selected video and audio estimates. Progress starts again for the second
pass. HDR capability checks share the workflow timeout instead of each
receiving a new full time allowance.

Capability listings also check cancellation while their process is running,
not only between the filter and encoder lists. Each listing is limited to
4 MiB of stdout and 128 KiB of stderr. Exceeding either bound stops the check
with `AnalysisLimitError`; it is not treated as a complete capability list.

For a desktop phone-import screen, connect its Cancel button to a token and
run the synchronous workflow outside the UI thread:

```python
from flowmpeg import CancellationToken, shrink_hdr

token = CancellationToken()
delivery = shrink_hdr("phone.mov", "delivery.mp4", policy="sdr")
delivery.run(timeout=300, probe_timeout=None, cancelled=token.is_cancelled)
```

Calling `token.cancel()` from that button also interrupts a quiet capability
listing. The five-minute whole-job deadline still applies with per-probe
timeouts disabled. A cancelled capability check starts no encode and publishes
no candidate.

If the duration is unknown, the budget is too small, or the source is tagged
PQ or HLG HDR, the workflow stops with an explanation. Convert HDR to SDR
explicitly first. If the measured candidate is too large, `TargetSizeError`
reports `requested_bytes` and `actual_bytes`, and no candidate is published.
Temporary pass logs and candidates are removed after failure or cancellation.
`overwrite=True` permits replacement only after a successful size check;
the old destination stays intact if encoding fails. Without overwrite,
publication uses an exclusive hard link and may fail on a filesystem that
does not support hard links. No fallback silently replaces an existing file.

## Pick by goal

| Goal | Command |
| --- | --- |
| Send to a friend | `flowmpeg shrink input.mov -o output.mp4` |
| Keep more detail | `flowmpeg shrink input.mov --crf 24 --max-height 1080 -o output.mp4` |
| Make it tiny | `flowmpeg shrink input.mov --max-height 540 --crf 32 --audio-codec opus --audio-bitrate 32k -o output.mp4` |
| Older devices | `flowmpeg shrink input.mov --codec h264 --audio-codec aac -o output.mp4` |
| No audio | `flowmpeg shrink input.mov --no-audio -o output.mp4` |
| Keep original size | `flowmpeg shrink input.mov --keep-size --keep-fps -o output.mp4` |
| Shrink a folder | `flowmpeg shrink-batch "clips/*.MOV" -o small-clips` |
| Shrink folders recursively | `flowmpeg shrink-batch clips -o small-clips --recursive` |

## Copy-paste command matrix

These are the commands I would try first before tuning anything.

| Job | Single file | Whole folder or pattern |
| --- | --- | --- |
| Normal share copy | `flowmpeg shrink input.mov -o output.mp4` | `flowmpeg shrink-batch "clips/*.MOV" -o small-clips` |
| Tiny chat copy | `flowmpeg shrink input.mov --max-height 540 --fps 24 --crf 34 --audio-codec opus --audio-bitrate 32k -o output.mp4` | `flowmpeg shrink-batch "clips/*.MOV" --max-height 540 --fps 24 --crf 34 --audio-codec opus --audio-bitrate 32k -o chat-clips` |
| Safer older-device copy | `flowmpeg shrink input.mov --codec h264 --audio-codec aac --crf 27 -o output.mp4` | `flowmpeg shrink-batch "clips/*.MOV" --codec h264 --audio-codec aac --crf 27 -o safe-clips` |
| Better 1080p copy | `flowmpeg shrink input.mov --max-height 1080 --crf 24 --audio-bitrate 128k -o output.mp4` | `flowmpeg shrink-batch "clips/*.MOV" --max-height 1080 --crf 24 --audio-bitrate 128k -o archive-clips` |
| Screen recording | `flowmpeg shrink screen.mov --codec h264 --max-height 1080 --fps 30 --crf 26 --audio-bitrate 64k -o screen.mp4` | `flowmpeg shrink-batch "screens/*.mov" --codec h264 --max-height 1080 --fps 30 --crf 26 --audio-bitrate 64k -o small-screens` |
| Silent screen recording | `flowmpeg shrink screen.mov --codec h264 --max-height 720 --fps 15 --crf 30 --no-audio -o screen.mp4` | `flowmpeg shrink-batch "screens/*.mov" --codec h264 --max-height 720 --fps 15 --crf 30 --no-audio -o tiny-screens` |
| Keep source shape | `flowmpeg shrink input.mov --keep-size --keep-fps --crf 28 -o output.mp4` | `flowmpeg shrink-batch "masters/*.MOV" --keep-size --keep-fps --crf 28 -o master-copies` |
| Speech notes | `flowmpeg shrink note.mov --audio-codec opus --audio-bitrate 32k -o note.mp4` | `flowmpeg shrink-batch "notes/*.MOV" --audio-codec opus --audio-bitrate 32k -o small-notes` |

For an unknown folder, I would start here:

```console
flowmpeg doctor --require size-video
flowmpeg shrink-batch "clips/*" -o small-clips --dry-run --json
flowmpeg shrink-batch "clips/*" -o small-clips
```

For a folder that must play almost anywhere:

```console
flowmpeg shrink-batch "clips/*" --codec h264 --audio-codec aac --crf 27 -o safe-clips
```

For a folder where size matters more than compatibility:

```console
flowmpeg shrink-batch "clips/*" --max-height 540 --fps 24 --crf 34 --audio-codec opus --audio-bitrate 32k -o tiny-clips
```

## Shrink many files

Use a dedicated output folder for repeat runs. A nested output folder is
excluded from directory and wildcard discovery, so earlier exports are not
compressed again as new inputs:

```console
flowmpeg shrink-batch clips -o clips/small --recursive --dry-run --json
flowmpeg shrink-batch clips -o clips/small --recursive
```

An existing final output is still protected unless `--overwrite` is explicit.
See [batch discovery rules](batch-jobs.md#convert-folders) for the exact-file
and same-folder cases.

Use `shrink-batch` when a folder or quoted pattern needs the same settings on
every supported local video:

```console
flowmpeg shrink-batch "clips/*.MOV" -o small-clips
```

Expected output names use `-small` by default:

| Source | Output |
| --- | --- |
| `IMG_9357.MOV` | `small-clips/IMG_9357-small.mp4` |
| `screen.mov` | `small-clips/screen-small.mp4` |
| `meeting.mkv` | `small-clips/meeting-small.mp4` |

Preview every FFmpeg command without creating files:

```console
flowmpeg shrink-batch "clips/*.MOV" -o small-clips --dry-run
flowmpeg shrink-batch "clips/*.MOV" -o small-clips --dry-run --json
```

Shrink every video under a folder:

```console
flowmpeg shrink-batch clips -o small-clips --recursive
```

Use tiny audio for speech-heavy folders:

```console
flowmpeg shrink-batch "meetings/*.MOV" --audio-codec opus --audio-bitrate 32k -o small-meetings
```

Use H.264 and AAC for the safest batch:

```console
flowmpeg shrink-batch "client/*.MOV" --codec h264 --audio-codec aac --crf 27 -o client-small
```

Use a higher quality archive batch:

```console
flowmpeg shrink-batch "camera/*.MOV" --max-height 1080 --crf 24 --audio-bitrate 128k -o camera-archive
```

Keep the original frame size and frame rate while changing codec:

`--keep-fps` explicitly selects timestamp passthrough. It does not rely on a
muxer's automatic sync mode, which can duplicate VFR frames on older FFmpeg
releases. The HDR workflow does the same when `--fps` is omitted.

```console
flowmpeg shrink-batch "masters/*.MOV" --keep-size --keep-fps --crf 24 -o masters-hevc
```

Let later files continue after one bad source:

```console
flowmpeg shrink-batch clips -o small-clips --continue-on-error
```

If you need a one-off command that `shrink-batch` does not expose yet,
PowerShell can still call `shrink` once per file:

```powershell
Get-ChildItem . -Filter *.MOV | ForEach-Object {
    flowmpeg shrink $_.FullName -o "$($_.BaseName)-small.mp4"
}
```

And Bash can do the same:

```bash
for file in *.MOV; do
  flowmpeg shrink "$file" -o "${file%.*}-small.mp4"
done
```

## Python shortcut

```python
from flowmpeg import shortcuts as ff

ff.shrink_video(
    "IMG_9357.MOV",
    "IMG_9357.mp4",
    codec="hevc",
    max_height=720,
    fps=30,
    crf=28,
    audio_codec="opus",
    audio_bitrate="32k",
).run()
```

Build the plan first if an app needs to show the exact command:

```python
from flowmpeg import shortcuts as ff

plan = ff.shrink_video(
    "IMG_9357.MOV",
    "IMG_9357.mp4",
    codec="hevc",
    max_height=720,
    fps=30,
    crf=28,
)

print(plan.command())
print(plan.explain())
```

## Tool checks and install help

Flowmpeg is the front door. FFmpeg and FFprobe are still the media engine. Check
them before a long shrink job:

```console
flowmpeg setup
flowmpeg doctor --require size-video
flowmpeg shrink IMG_9357.MOV -o IMG_9357.mp4 --dry-run
```

If the tools are missing and a supported package manager is available,
Flowmpeg can print the install command. Installation only runs when requested:

```console
flowmpeg setup --install
```

Common failures:

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `libx265` missing | FFmpeg build lacks HEVC encoder | Use `--codec h264` or install a fuller FFmpeg build |
| Output will not open | Receiver dislikes HEVC or Opus in MP4 | Use `--codec h264 --audio-codec aac` |
| File still too large | Resolution or CRF is still generous | Try `--max-height 540` or raise `--crf` |
| Video looks rough | CRF too high or frame too small | Lower `--crf` or use `--max-height 1080` |
| Destination exists | Flowmpeg protects outputs | Add `--overwrite` after checking the old file |
