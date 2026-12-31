# PSNR and SSIM quality reports

I added this report for checking how an encoded candidate differs from a known
reference. FFmpeg calculates the frame metrics; Flowmpeg validates the inputs,
parses the summaries, and returns typed values instead of leaving them inside
diagnostic text.

## Measure both metrics

Preflight uses the decoded dimensions after known quarter-turn autorotation.
A 64 by 48 master tagged with a 90 degree rotation can therefore be compared
with its physically upright 48 by 64 candidate when frames and timing match.
The report shows 48 by 64, not the master's stored dimensions:

```console
flowmpeg quality phone-rotated.mov phone-upright.mkv --duration 5 --json
```

This does not resize either input or make differently framed pictures match.
Unknown rotation retains the stored grid. Explicit arbitrary-angle rotation
must be normalized first. The report also checks sample aspect ratios and
records the compared frame span, as described below.

```console
flowmpeg quality reference.mov candidate.mp4
```

The default runs PSNR and SSIM in separate passes and prints one report:

```text
Visual quality report
Reference: reference.mov (video track 0)
Candidate: candidate.mp4 (video track 0)
Dimensions: 1920x1080
Window: full shared timeline
PSNR:
  average: 42.700 dB
  minimum: 40.100 dB
  maximum: 45.900 dB
  components: Y 42.100 dB, U 44.200 dB, V 43.300 dB
SSIM:
  all: 0.993000 (21.549 dB)
  components: Y 0.991000 (20.457 dB), U 0.995000 (23.010 dB)
Elapsed: 8.24s
```

The values are an example report shape, not a promised result for a codec or
quality setting.

## Read PSNR

PSNR is expressed in decibels. Higher values mean less pixel error against the
reference under the same alignment and dimensions.

```text
more pixel error                                      less pixel error
20 dB          30 dB          40 dB          50 dB          inf dB
                                                              ^
                                                     identical samples
```

`inf dB` means FFmpeg measured no pixel difference. It is preserved as Python
infinity and serialized as the JSON string `"inf"`.

There is no universal PSNR pass value. Grain, animation, screen recordings,
camera noise, scaling, and color conversion can change what one number means.
Compare candidates made for the same source and delivery goal.

Run only this pass when SSIM is not needed:

```console
flowmpeg quality reference.mov candidate.mp4 --metric psnr
```

## Read SSIM

SSIM measures structural similarity. A value of 1 means identical measured
structure; values closer to 1 indicate a closer match. Flowmpeg also reports
FFmpeg's decibel form in parentheses.

```text
example only
0.900              0.950              0.990              1.000
  |------------------|------------------|------------------|
less similar                                             identical
```

Run only SSIM with:

```console
flowmpeg quality reference.mov candidate.mp4 --metric ssim
```

PSNR and SSIM answer different questions. PSNR emphasizes sample error. SSIM
emphasizes local structure. Keep both when comparing encoding choices, then
inspect difficult scenes with a player.

## Compare a short window

A full feature-length comparison decodes both videos twice. Use a bounded
window while tuning settings:

```console
flowmpeg quality reference.mov candidate.mp4 --start 600 --duration 30
flowmpeg quality reference.mov candidate.mp4 --start 600 --duration 30 --metric ssim
```

The same start and duration are applied to both inputs. The timeout applies to
each FFmpeg metric pass:

```console
flowmpeg quality reference.mov candidate.mp4 --duration 60 --timeout 120
```

## Check the measured span, not only the requested window

`start` and `duration` describe the request. Each item in `comparisons` records
what reached that metric: its name, observed frame count, and first and last
frame presentation timestamps. The terminal prints these values too. Counters
are updated while FFmpeg runs; frame lists are not retained.

For a one-second, 10 FPS source, comparing `--start 0.2 --duration 0.4` normally
observes four frames at filter-output timestamps 0, 0.1, 0.2, and 0.3 seconds.
The endpoints are relative to the decoded comparison timeline after input
seeking, not absolute source timecodes. The last timestamp is the start of the
last compared frame, not its end. Do not interpret `last - first` as the full
display duration of those frames. Missing observations stay `null`; counts are
not inferred from duration multiplied by average FPS.

```console
flowmpeg quality reference.mov candidate.mp4 --start 60 --duration 10 --json
```

This is useful for spotting a shortened candidate or checking a VFR delivery.
PSNR and SSIM use separate passes and report their spans separately. The
framesync filters stop at the shared timeline, but can reuse reference frames
when input timing differs. A high score does not prove one-to-one frame
alignment or that every frame of both complete files was compared.

### Non-square pixels

The report includes each source's reported sample aspect ratio and the shared
decoded `sample_aspect_ratio`. Quarter-turn autorotation swaps the pixel-grid
dimensions and inverts the ratio before matching. Equivalent positive ratios,
such as 16:15 and 32:30, match without changing pixels. Different known ratios
are rejected, even if the stored dimensions match.

| Stored grid | Sample aspect ratio | Displayed shape |
|---|---|---|
| 96 by 64 | 4:3 | Equivalent to 128 by 64 square pixels |
| 96 by 64 | 1:1 | 96 by 64 square pixels |

Those two grids cannot establish the same display geometry. Normalize both
sources explicitly if the comparison should include a resampling step. For a
known 96 by 64 source with 4:3 pixels, a square-pixel reference can be built as:

```python
from flowmpeg import input, output

video = input("anamorphic.mkv").video().filter("scale", w=128, h=64).filter("setsar", sar=1)
reference = output(video, to="square-reference.mkv", args=("-c:v", "ffv1"))
print(reference.command())
```

Run that plan, then compare a candidate with the same normalized grid and
timing. These dimensions are an illustrative fixture, not a universal tape
conversion recipe. Unknown or zero SAR remains unknown. An unknown ratio can
be compared with another unknown or a known square-pixel source, but the
shared ratio is still `null`. An unknown ratio beside known non-square pixels
is rejected rather than guessed. These are pixel metrics, not a display or
HDR perceptual-equivalence certificate.

## Select video tracks

Track numbers are indexes within each file's video streams:

```console
flowmpeg quality reference.mkv candidate.mkv --reference-track 1 --candidate-track 0
```

Probe both files before choosing secondary tracks:

```console
flowmpeg probe reference.mkv
flowmpeg probe candidate.mkv
```

The selected tracks must have known matching dimensions. Flowmpeg refuses a
1920 by 1080 reference and a 1280 by 720 candidate instead of scaling one
silently. Resize through an explicit, inspectable command when scaling is part
of the intended comparison.

## Use JSON in a release check

```console
flowmpeg quality reference.mov candidate.mp4 --json
flowmpeg quality reference.mov candidate.mp4 --metric ssim --json
```

The report includes:

| Field | Meaning |
|---|---|
| `reference`, `candidate` | Compared sources |
| `reference_track`, `candidate_track` | Selected video-only indexes |
| `width`, `height` | Validated shared dimensions |
| `start`, `duration` | Requested comparison window |
| `psnr.average_db` | Average PSNR across measured frames |
| `psnr.minimum_db`, `maximum_db` | Lowest and highest frame summaries |
| `ssim.all` | Combined SSIM value |
| `ssim.db` | Combined SSIM in decibels |
| `vmaf.score` | Optional VMAF score when that metric was requested |
| `components` | Luma and chroma, or RGB values when FFmpeg reports them |
| `elapsed` | Probe and measurement wall time |
| `schema_version` | CLI JSON schema version |

A small policy script can read the JSON and apply thresholds chosen for one
project. Keep the raw scores in build artifacts so a later threshold change
does not erase the measured history.

## Check the installed filters

```console
flowmpeg doctor --command quality
flowmpeg doctor --require quality-analysis
```

Both checks require the PSNR and SSIM filters. The command also needs FFprobe
to validate tracks and dimensions.

## Run optional VMAF

VMAF is available only when FFmpeg was built with `libvmaf`. Check that
capability separately:

```console
flowmpeg doctor --require vmaf-analysis
flowmpeg quality reference.mov candidate.mp4 --metric vmaf
flowmpeg quality reference.mov candidate.mp4 --metric vmaf --json
```

Higher VMAF scores indicate a closer perceptual match under the model selected
by the installed filter. Flowmpeg reports the pooled score from FFmpeg without
claiming one universal pass threshold.

```text
VMAF:
  score: 98.714706
```

VMAF is not included by `--metric all` because that default must work on
ordinary FFmpeg builds. Request it explicitly after the capability check. A
missing filter returns the normal `FMG612` filter error.

## Use the Python API

```python
import flowmpeg

report = flowmpeg.measure_quality(
    "reference.mov",
    "candidate.mp4",
    start=120,
    duration=20,
    timeout=60,
)

if report.psnr is not None:
    print(report.psnr.average_db)
if report.ssim is not None:
    print(report.ssim.all)
```

Use `metric="psnr"`, `metric="ssim"`, or `metric="vmaf"` to run one pass.
Component values preserve the names FFmpeg reports, such as Y, U, V or R, G,
B.

```python
import flowmpeg

vmaf_report = flowmpeg.measure_quality(
    "reference.mov",
    "candidate.mp4",
    metric="vmaf",
)
if vmaf_report.vmaf is not None:
    print(vmaf_report.vmaf.score)
```

### Cancel a slow inspection

A delivery checker can connect its Stop button to the same cancellation token
used by both metadata probes and the metric passes. This matters when a camera
file on a network share is slow to inspect, before PSNR or SSIM has started:

```python
from threading import Event

from flowmpeg import JobCancelledError, measure_quality

stop = Event()
# In the application, the Stop button calls stop.set().
try:
    report = measure_quality(
        "camera-master.mov",
        "upload.mp4",
        duration=30,
        probe_timeout=15,
        timeout=60,
        cancelled=stop.is_set,
    )
    if report.ssim is not None:
        print(report.ssim.all)
except JobCancelledError:
    print("Quality check stopped")
```

Run the comparison in a worker so the button can remain responsive. A token
set before the call starts launches no tools. Setting it during either probe
stops that probe's process tree and prevents the metric passes from starting.
`probe_timeout` still limits each metadata inspection; `timeout` still limits
each FFmpeg metric pass, not the entire comparison.

## Pair quality with media comparison

`quality` decodes frames and compares their pixels or structure. `compare`
probes file-level facts such as codec, size, duration, dimensions, and stream
counts.

```console
flowmpeg compare reference.mov candidate.mp4
flowmpeg quality reference.mov candidate.mp4
```

| Question | Command |
|---|---|
| Did file size or codec change? | `compare` |
| Did duration or stream count change? | `compare` |
| How much pixel error was measured? | `quality` PSNR |
| How close was measured structure? | `quality` SSIM |

## Measurement boundaries

The report assumes corresponding timestamps contain corresponding pictures.
Edits that shift time, remove frames, change speed, or alter cuts need explicit
alignment before measurement. Audio is not measured. A high score does not
prove that text is readable, faces look natural, or a delivery file meets a
business requirement.

VMAF support remains dependent on the installed FFmpeg build and its model.
Flowmpeg does not download model files or replace the filter's configured
default model.
