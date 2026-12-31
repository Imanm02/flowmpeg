# Graph lab without running FFmpeg

I use these examples when I need a layout that is more specific than a
shortcut. Every block builds and compiles a plan. None of them reads an input
or starts FFmpeg.

## Keep an odd-sized lossless crop

For lossless inspection, crops can keep odd dimensions and coordinates even
when the input uses subsampled colour. The default is pixel-exact:

```python
from flowmpeg import input, output
from flowmpeg.recipes.video import crop_video

detail = crop_video(input("capture.mkv").video(), width=31, height=33, x=1, y=1)
plan = output(detail, to="detail.mkv", args=("-c:v", "ffv1"))
print(plan.command())
```

This plan keeps a 31 by 33 rectangle beginning at pixel (1, 1). Setting
`exact=False` opts into FFmpeg's chroma-grid rounding, which can produce a
30 by 32 crop on yuv420p. Exact cropping does not remove an encoder's format
restrictions: the web-video shortcuts still require even output dimensions.
Use a lossless format such as FFV1 when inspecting odd-sized details.
Exact describes the rectangle geometry; it does not restore colour detail
missing from a subsampled input. Convert to a 4:4:4 format before cropping if
your analysis needs full-resolution chroma.

## Keep a fixed blur rectangle on its requested pixels

For an interview review, a rectangle may start on an odd pixel coordinate:

```console
flowmpeg blur-region interview.mp4 --x 101 --y 73 --width 151 --height 99 --radius 12 -o private.mp4
```

The mask starts at (101, 73) and covers 151 by 99 pixels. Flowmpeg converts the
composition to full-resolution chroma before splitting, cropping, and applying
the blur. This prevents the overlay from rounding the rectangle to the input's
subsampled chroma grid. The final MP4 still uses yuv420p for player support;
lossy encoding can change pixels outside the mask too.

The requested radius must be at most half the smaller side, rounded down.
For normal regions, the effective filter radius is capped strictly below
that half-side boundary to support the pinned FFmpeg patch releases. The
[FFmpeg 7.1.6 radius check](https://github.com/FFmpeg/FFmpeg/blob/n7.1.6/libavfilter/boxblur.c)
rejects equality at that boundary.

When a region has a two-pixel side, Flowmpeg first doubles the cropped grid
with nearest-neighbor scaling, applies the blur, then reduces it to the
requested size with area scaling. A 2 by 2 rectangle with `--radius 1` therefore
has a nonzero blur without asking FFmpeg to process an invalid kernel. That
small region is a geometry check, not a useful mask for hiding a person's
identity.

The rectangle must fit within the source frame and stays fixed for the whole
clip. It does not track a moving face. Leave a margin and watch the complete
result before sharing. Blur alone is not a guarantee of anonymity.

## Put a logo over scaled video

```python
from flowmpeg import input, output
from flowmpeg.recipes.video import named_overlay_position, overlay_video, scale

source = input("lesson.mp4")
background = scale(source.video(), width=1280)
logo = scale(input("logo.png").video(), width=160)
x, y = named_overlay_position("top-right", padding=20)
video = overlay_video(background, logo, x=x, y=y)
plan = output(video, source.audio(), to="lesson-branded.mp4")

print(plan.command())
```

The graph maps filtered video and the original first audio stream.

## Make two outputs from one filtered stream

```python
from flowmpeg import input, output
from flowmpeg.recipes.video import scale

video = scale(input("camera.mp4").video(), width=1280)
preview_video, archive_video = video.split()
plan = output(preview_video, to="preview.mp4", args=("-c:v", "libx264"))
plan = plan.add_output(
    archive_video,
    to="archive.mkv",
    args=("-c:v", "ffv1"),
)

print(plan.explain())
print(plan.command())
```

`split` is required because one filter output cannot feed two consumers.

## Build a side-by-side review file

```python
from flowmpeg import input, output, stack_video
from flowmpeg.recipes.video import scale

before = scale(input("before.mp4").video(), width=640, height=360)
after = scale(input("after.mp4").video(), width=640, height=360)
review = stack_video(before, after, columns=2, shortest=True)
plan = output(review, to="review.mp4", args=("-c:v", "libx264"))

print(plan.filter_graph())
```

The first input appears on the left because stream order is preserved.

## Mix voice and music with explicit gain

```python
from flowmpeg import input, output
from flowmpeg.recipes.audio import mix_audio, volume

voice = input("voice.wav").audio()
music = volume(input("music.wav").audio(), db=-18)
mixed = mix_audio(voice, music, weights=(1, 0.8), duration="first")
plan = output(mixed, to="program.wav", args=("-c:a", "pcm_s16le"))

print(plan.command())
```

The music gain happens before the two inputs reach `amix`.

## Keep optional audio on a direct mapping

```python
from flowmpeg import input, output
from flowmpeg.recipes.video import scale

source = input("maybe-silent.mp4")
video = scale(source.video(), width=854)
audio = source.audio(optional=True)
plan = output(
    video,
    audio,
    to="delivery.mp4",
    args=("-c:v", "libx264", "-c:a", "aac"),
)

print(plan.command())
```

Optional streams can be mapped directly. They cannot feed an audio filter,
because a filter input must exist when FFmpeg builds the graph.

## Put a literal review label on a clip

Pass text as ordinary Python strings. Flowmpeg quotes option values through
FFmpeg's option and filter-graph parsers; do not pre-escape punctuation:

```python
from flowmpeg import input, output

video = input("lesson.mp4").video().filter(
    "drawtext",
    text="Review at 09:30: Editor's cut [one]",
    expansion="none",
    fontcolor="white",
    fontsize=32,
    x=24,
    y=24,
)
plan = output(video, to="review-label.mp4", args=("-c:v", "libx264"))
print(plan.command())
```

The output has the label at the top left and no audio, because this graph
maps only video. It needs an FFmpeg build with `drawtext` and an available
font. `expansion="none"` disables drawtext's own percent expansion, which is
separate from graph quoting. Colons, apostrophes, backslashes, and edge
whitespace reach the filter unchanged.

Subtitle filenames follow the same rule. For a client review folder:

```console
flowmpeg burn-subtitles lesson.mp4 "Client [review], one/Editor's captions.srt" -o lesson-captioned.mp4
```

Input: a video and its existing SRT file. Output: video with visible captions,
with the source's first audio track when present. This command requires the
libass-backed subtitles filter. Quotes in the terminal command group a path
containing spaces; the Python API takes the path without shell quotes.
