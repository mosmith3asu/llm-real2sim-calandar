"""The ``wbcal`` command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from wbcal import __version__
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
