"""The ``wbcal`` command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from wbcal import __version__
from wbcal.config import Sensitivity, load_settings
from wbcal.doctor import Status, run_checks, worst

app = typer.Typer(
    name="wbcal",
    help="Keep Google Calendar in sync with a hand-drawn whiteboard calendar.",
    no_args_is_help=True,
    add_completion=False,
)

_SYMBOL = {Status.OK: "[ok]  ", Status.WARN: "[warn]", Status.FAIL: "[FAIL]"}


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"wbcal {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """Keep Google Calendar in sync with a hand-drawn whiteboard calendar."""


@app.command()
def doctor(
    env_file: Annotated[Path, typer.Option("--env-file", help="Settings file to check.")] = Path(
        ".env"
    ),
    strict: Annotated[
        bool, typer.Option("--strict", help="Exit non-zero on warnings too.")
    ] = False,
) -> None:
    """Check Python, configuration and credentials. Makes no network calls."""
    checks = run_checks(env_file)
    for check in checks:
        typer.echo(f"{_SYMBOL[check.status]} {check.name}: {check.detail}")
        if check.hint and check.status is not Status.OK:
            typer.echo(f"         -> {check.hint}")
    overall = worst(checks)
    summary = {
        Status.OK: "All checks passed.",
        Status.WARN: "Ready for offline work; fix the warnings before a live run.",
        Status.FAIL: "Some checks failed; fix them before running wbcal.",
    }[overall]
    typer.echo(summary)
    if overall is Status.FAIL or (strict and overall is Status.WARN):
        raise typer.Exit(code=1)


# ---------------------------------------------------------------- Phase 2: vision


def _parse_size(text: str) -> tuple[int, int]:
    width, sep, height = text.lower().partition("x")
    if not sep or not width.isdigit() or not height.isdigit():
        msg = f"expected WIDTHxHEIGHT, got {text!r}"
        raise typer.BadParameter(msg)
    return int(width), int(height)


def _parse_crop(text: str | None) -> tuple[int, int, int, int] | None:
    if text is None:
        return None
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        msg = f"expected x,y,w,h, got {text!r}"
        raise typer.BadParameter(msg)
    x, y, w, h = (int(p) for p in parts)
    return (x, y, w, h)


@app.command()
def synth(
    out: Annotated[Path, typer.Option("--out", help="Folder to write board_NNN/ folders into.")],
    count: Annotated[int, typer.Option("--count", min=1, help="Number of boards.")] = 50,
    seed: Annotated[int, typer.Option("--seed", min=0, help="Seed of the first board.")] = 0,
    size: Annotated[str, typer.Option("--size", help="Photo size, WIDTHxHEIGHT.")] = "1280x960",
) -> None:
    """Render seeded synthetic whiteboard photos with their ground truth. Offline and free."""
    from wbcal.synth.dataset import write_dataset

    truths = write_dataset(out, count, seed, _parse_size(size))
    formats: dict[str, int] = {}
    for truth in truths:
        formats[truth.format] = formats.get(truth.format, 0) + 1
    events = sum(len(t.reading.events) for t in truths)
    mix = ", ".join(f"{n} {name}" for name, n in sorted(formats.items()))
    typer.echo(f"Wrote {len(truths)} boards ({mix}) with {events} events to {out}")


@app.command()
def calibrate(
    image: Annotated[Path, typer.Argument(help="A photo from the camera, as it is mounted.")],
    out: Annotated[
        Path | None, typer.Option("--out", help="Write a preview with the board outlined.")
    ] = None,
    crop: Annotated[
        str | None, typer.Option("--crop", help="Check a manual crop x,y,w,h instead.")
    ] = None,
) -> None:
    """Find the board in a photo and suggest WBCAL_BOARD_CROP. No markers needed."""
    import cv2

    from wbcal.vision.board import BoardRegion, draw_region, find_board
    from wbcal.vision.frames import FrameSourceError, read_image

    try:
        frame = read_image(image)
    except FrameSourceError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    manual = _parse_crop(crop)
    region = BoardRegion.from_crop(manual) if manual else find_board(frame)
    height, width = frame.shape[:2]
    if region is None:
        typer.echo(
            "No board found: it may blend into the wall behind it. The whole frame will be used.\n"
            "To crop by hand, read x,y,w,h off the photo in any image viewer and check it with\n"
            f"  wbcal calibrate {image} --crop x,y,w,h --out preview.jpg"
        )
        region = BoardRegion.full_frame(width, height)
    else:
        x, y, w, h = region.bounding_crop()
        share = w * h / (width * height)
        typer.echo(f"Board {region.source.value}: {share:.0%} of the frame.")
        typer.echo(f"Add this line to .env to pin it: WBCAL_BOARD_CROP={x},{y},{w},{h}")
    if out is not None:
        cv2.imwrite(str(out), draw_region(frame, region))
        typer.echo(f"Preview written to {out}")


SourceOption = Annotated[
    str,
    typer.Option(
        "--source",
        help="Video file, folder of photos, scenario .yaml, or webcam[:N].",
    ),
]


@app.command()
def detect(
    source: SourceOption,
    sensitivity: Annotated[
        Sensitivity | None, typer.Option("--sensitivity", help="Preset; default from settings.")
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Write a debug video: frame | board crop | change mask."),
    ] = None,
    changes_only: Annotated[
        bool, typer.Option("--changes-only", help="Print only frames where the verdict changes.")
    ] = False,
    interval: Annotated[
        float, typer.Option("--interval", help="Seconds between photos in a folder.")
    ] = 1.0,
    every_nth: Annotated[
        int, typer.Option("--every-nth", min=1, help="Use every Nth video frame.")
    ] = 1,
    env_file: Annotated[Path, typer.Option("--env-file")] = Path(".env"),
) -> None:
    """Run the change detector on a recording and show its decision for each frame. Offline."""
    from dataclasses import replace

    from wbcal.sources import open_source
    from wbcal.vision.board import resolve_region
    from wbcal.vision.debug import MosaicWriter, mosaic
    from wbcal.vision.detector import ChangeDetector, params_from_settings
    from wbcal.vision.frames import FrameSourceError

    settings = load_settings(env_file)
    if sensitivity is not None:
        settings = settings.model_copy(update={"sensitivity": sensitivity})
    params = params_from_settings(settings)
    src = open_source(source, interval=interval, every_nth=every_nth)
    detector: ChangeDetector | None = None
    writer = MosaicWriter(out, fps=2.0) if out else None
    reads = 0
    last_reason = None
    try:
        for frame in src.frames():
            if detector is None:
                region = resolve_region(frame.image, settings.board_crop)
                detector = ChangeDetector(params, region)
                typer.echo(f"Board region: {region.source.value}; params: {replace(params)}")
            decision = detector.update(frame)
            reads += decision.fire
            if not changes_only or decision.fire or decision.reason != last_reason:
                typer.echo(("READ  " if decision.fire else "      ") + decision.summary())
            last_reason = decision.reason
            if writer is not None:
                writer.write(mosaic(frame.image, detector.region or region, decision))
    except FrameSourceError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        if writer is not None:
            writer.close()
    typer.echo(f"{reads} board read(s) would have been sent to Claude.")
    if out is not None:
        typer.echo(f"Debug video written to {out}")


@app.command()
def tune(
    source: SourceOption,
    edits: Annotated[
        str | None,
        typer.Option(
            "--edits",
            help="Comma-separated times (s) when real edits finished, to count misses. "
            "Scenario files supply their own.",
        ),
    ] = None,
    interval: Annotated[float, typer.Option("--interval")] = 1.0,
    every_nth: Annotated[int, typer.Option("--every-nth", min=1)] = 1,
    env_file: Annotated[Path, typer.Option("--env-file")] = Path(".env"),
) -> None:
    """Replay a recording at every sensitivity preset: calls made vs. edits missed. Offline."""
    from wbcal.sources import open_source
    from wbcal.synth.scene import SyntheticSceneSource
    from wbcal.vision.board import resolve_region
    from wbcal.vision.frames import FrameSourceError
    from wbcal.vision.tune import format_report, preset_table, replay

    settings = load_settings(env_file)
    src = open_source(source, interval=interval, every_nth=every_nth)
    if edits:
        try:
            edit_times = [float(t) for t in edits.split(",")]
        except ValueError as exc:
            msg = f"expected comma-separated seconds, got {edits!r}"
            raise typer.BadParameter(msg) from exc
    elif isinstance(src, SyntheticSceneSource):
        edit_times = [e.applied_at for e in src.edits]
    else:
        edit_times = []
    try:
        results = replay(
            src.frames(),
            preset_table(),
            lambda img: resolve_region(img, settings.board_crop),
            edit_times,
        )
    except FrameSourceError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(format_report(results, edit_times))
    if not edit_times:
        typer.echo("No edit times given (--edits), so misses can't be counted.")


@app.command()
def scene(
    scenario: Annotated[Path, typer.Argument(help="Scenario YAML.")],
    out: Annotated[Path, typer.Option("--out", help="Video file to write (.mp4 or .avi).")],
) -> None:
    """Render a synthetic scenario to a video, e.g. to try `wbcal detect` on it."""
    from wbcal.synth.scene import Scenario, SyntheticSceneSource
    from wbcal.vision.debug import MosaicWriter

    sc = Scenario.load(scenario)
    src = SyntheticSceneSource(sc)
    with MosaicWriter(out, fps=sc.fps) as writer:
        for frame in src.frames():
            writer.write(frame.image)
    edits = ", ".join(f"{e.applied_at:.0f}s" for e in src.edits) or "none"
    typer.echo(f"Wrote {out} ({sc.duration:.0f}s at {sc.fps:g} fps). Edits at: {edits}")
