# Delivery playbooks

I use these sequences when the job has a destination and a constraint, not
just an encoder setting. Each sequence keeps the input and writes a new copy.
Create parent output folders before running the commands. Editing commands
support `--dry-run`; probing and auditing read media but do not encode it.

## A meeting recording under a 25 MB upload cap

**Input:** an SDR `meeting.mov` whose first video and first audio tracks are the
ones the recipient needs. **Output:** `meeting-upload.mp4`, H.264 with AAC when
audio exists, at most 24,000,000 bytes on success. The extra megabyte is a
margin below the platform's stated 25 MB cap.

```console
flowmpeg probe meeting.mov --json
flowmpeg fit-size meeting.mov --target-mb 24 -o meeting-upload.mp4 --dry-run
flowmpeg fit-size meeting.mov --target-mb 24 -o meeting-upload.mp4 --json
flowmpeg audit meeting-upload.mp4 --expect av --video-codec h264 --audio-codec aac
flowmpeg compare meeting.mov meeting-upload.mp4 --json
```

The default is a height cap of 720 and 30 FPS. `fit-size` probes duration,
reserves container overhead and audio bitrate, then runs two video passes.
It measures the staged file before publication. An unknown duration, an
impossible bitrate budget, or an oversized candidate stops the workflow.
If the input is silent, use `--no-audio` and audit for `video`, not `av`.
Neither an upload cap nor a smaller file establishes the visible quality.
Default publication requires filesystem hard-link support. An unsupported
volume produces a failure, not a fallback that replaces an existing file.

## A JSON delivery receipt from Python

The repository includes [upload_copy.py](../examples/upload_copy.py). Install
Flowmpeg first, then run the example from the repository root:

```console
python examples/upload_copy.py meeting.mov --target-mb 24 -o meeting-upload.mp4 --dry-run
python examples/upload_copy.py meeting.mov --target-mb 24 -o meeting-upload.mp4
```

The first call prints a JSON plan with `status` set to `planned`,
`target_bytes` set to `24000000`, and `published` set to `false`. It does not
read input media or print invented measurements. The second call prints
measured delivery data after success:

| JSON field | Meaning |
|---|---|
| `source_bytes` | Input file size read before the workflow starts |
| `actual_bytes` | Measured candidate size that was published |
| `within_limit` | Whether the measured candidate met the byte cap |
| `size_change_bytes` | Output bytes minus input bytes, which can be positive |
| `size_change_percent` | Byte change relative to the input, not a quality score |
| `budget` | Selected video/audio durations, allocated bitrates, and reserved overhead |
| `quality_note` | Reminder to inspect the result and keep the original |

Typed workflow failures also produce JSON with an error type and message.
An oversized candidate has status `rejected` and `published: false`. Existing
outputs require `--overwrite`; an input cannot be its own output. The example
also accepts `--no-audio` and a workflow timeout in seconds.

The example names its estimates `video_duration_seconds` and
`audio_duration_seconds`. The CLI's budget keeps the video estimate in
`duration` and adds `audio_duration`. Audio and video need not have equal
lengths; the allocator reserves audio bytes for its own estimated timeline.

The underlying Python workflow can be inspected without starting an encode:

```python
from flowmpeg import shrink_to_size

delivery = shrink_to_size("meeting.mov", "meeting-upload.mp4", target_bytes=24_000_000)
print(delivery.explain())
```

## An HDR phone clip for an SDR-only recipient

**Input:** `phone-hdr.mov`, tagged with BT.2020 primaries and PQ or HLG transfer.
**Output:** an SDR intermediate, followed by a size-checked upload copy only
if the intermediate is still too large.

```console
flowmpeg probe phone-hdr.mov --json
flowmpeg hdr phone-hdr.mov --policy sdr --crf 24 --max-height 1080 -o phone-sdr.mp4 --dry-run
flowmpeg hdr phone-hdr.mov --policy sdr --crf 24 --max-height 1080 -o phone-sdr.mp4
flowmpeg compare phone-hdr.mov phone-sdr.mp4 --json
flowmpeg fit-size phone-sdr.mp4 --target-mb 24 --max-height 1080 -o phone-upload.mp4
flowmpeg probe phone-upload.mp4 --json
```

The SDR conversion produces BT.709 H.264, not merely an eight-bit copy of HDR
pixels. Run the final size encode only when needed: it is a second lossy
encode, and it sets 30 FPS unless another FPS is selected. Keep the HDR
original and the SDR intermediate for later revisions.

This workflow supports static HDR. Its metadata probe samples up to 64 packets,
not every frame. Missing colour tags stop conversion; detected dynamic HDR is
rejected. Do not treat this sequence as Dolby Vision or HDR10+ preservation.
For an HDR-capable recipient without a strict byte cap, the alternative is:

```console
flowmpeg hdr phone-hdr.mov --policy preserve -o phone-hdr-small.mp4
```

That keeps supported static HDR in ten-bit HEVC but does not promise a maximum
file size. See the [HDR policy details](size-reduction.md#explicit-hdr-compression).

## A silent support demo with a small attachment limit

**Input:** `support-demo.mov`, a menu walkthrough whose audio is unnecessary.
**Output:** `support-demo-upload.mp4`, a video-only H.264 file under 9 MB.

```console
flowmpeg fit-size support-demo.mov --target-mb 9 --fps 15 --no-audio -o support-demo-upload.mp4
flowmpeg audit support-demo-upload.mp4 --expect video --video-codec h264
flowmpeg probe support-demo-upload.mp4 --json
```

Fifteen FPS is a deliberate reduction in motion detail. Check scrolling,
pointer motion, and small text before sending. The audit requires video; use
the probe report to confirm that no audio stream remains. For gameplay or
other quick motion, keep a higher FPS and accept a different size or quality
tradeoff. Omitting audio means its bitrate is not taken from the video budget.

## An interview with a second language and sidecar captions

**Input:** `interview.mkv`. Suppose probing shows this illustrative layout:

| Global stream index | Type and language | Per-type selection |
|---:|---|---|
| 0 | Video | Video track 0 |
| 1 | French audio | Audio track 0 |
| 2 | English audio | Audio track 1 |
| 3 | French text subtitles | Subtitle track 0 |
| 4 | English text subtitles | Subtitle track 1 |

```console
flowmpeg probe interview.mkv --json
flowmpeg remux interview.mkv --audio-track 1 -o interview-english.mkv
flowmpeg subtitles interview.mkv --track 1 -o interview-english.srt
flowmpeg fit-size interview-english.mkv --target-mb 24 -o interview-upload.mp4
```

`--audio-track 1` and subtitle `--track 1` select the second track of their
respective type, not global stream index 1. The remux copies selected encoded
streams without changing picture bitrate; the size encode then converts the
selected first video and audio tracks to H.264 and AAC. Other audio tracks and
embedded subtitles are not retained by `fit-size`.

**Output:** `interview-upload.mp4` plus `interview-english.srt`. Upload the SRT
as a separate caption file when the destination supports it. Text subtitle
extraction is not OCR for image-based subtitles. If captions must always be
visible, burn them into a separate intermediate before the final size encode:

```console
flowmpeg burn-captions interview-english.mkv interview-english.srt -o interview-captioned.mp4
flowmpeg fit-size interview-captioned.mp4 --target-mb 24 -o interview-captioned-upload.mp4
```

Burning captions and the later size encode are two lossy video encodes.
Attaching or burning captions after the final size check changes the file and
invalidates that earlier byte measurement. The `captions` shortcut also
re-encodes video; it is not a lossless attachment step. Inspect small caption
text at the output dimensions.

## Repeat a review delivery without hand-editing shell loops

**Input:** `meeting.mov` and an existing `ready` folder beside a manifest named
`delivery-jobs.json`. **Output:** a small chat copy and a separate MP3 for review.

```json
{
  "schema_version": 1,
  "jobs": [
    {
      "name": "Chat copy",
      "command": ["shrink", "meeting.mov", "--max-height", "540", "--crf", "30", "-o", "ready/meeting-chat.mp4"]
    },
    {
      "name": "Review audio",
      "command": ["audio", "meeting.mov", "--codec", "mp3", "--bitrate", "128k", "-o", "ready/meeting-review.mp3"]
    }
  ]
}
```

```console
flowmpeg manifest delivery-jobs.json --dry-run --json
flowmpeg manifest delivery-jobs.json --json
```

Paths resolve beside the manifest, not wherever the shell happens to be.
Jobs run in order, and completed outputs remain if a later job fails.
Destinations must be distinct, and existing files are protected by default.
This CRF chat copy has no promised byte cap. Version-one manifests also accept
`fit-size` and `hdr` when a measured delivery is needed. See the ready
[HDR delivery manifest](../examples/batches/phone-delivery.json) and the
[measured batch guide](batch-jobs.md#save-measured-delivery-workflows).

## Hand off a local UI session without restarting old work

Start the forms with `flowmpeg ui`. Finished cards are kept in bounded local
history. A later launch can show those records, but it never replays a command.
An unfinished encode appears as `interrupted`; inspect any output and make a
new, deliberate submission when retrying.

Use `flowmpeg ui --no-history` on a shared computer when records should stay
in memory, or `flowmpeg ui --history-file review-history.json` for a separate
local history file. These commands start a server; they are not media dry runs.
**Clear finished** removes saved job records, not output media files. Existing
history is not erased just by selecting `--no-history`. Local paths remain
visible in history, so avoid private text in filenames and keep the history
file in an appropriate user directory. See [local history](ui.md#local-history).
