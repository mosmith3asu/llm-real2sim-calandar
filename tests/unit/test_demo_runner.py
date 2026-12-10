"""``wbcal demo`` orchestration against a fake command runner (no camera, Claude or Google)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from pathlib import Path

import pytest

from tests.extract_helpers import (
    CONFIG,
    FAST,
    RULES,
    STRONG,
    TODAY,
    good_reading,
    mostly_uncertain,
    tiny_image,
)
from wbcal.config import load_settings
from wbcal.demo import Demo, DemoOptions
from wbcal.demo.runner import request_summary
from wbcal.extract import ClaudeExtractor
from wbcal.extract.fakes import ScriptedTransport, fake_message
from wbcal.extract.trace import load_trace

REPO = Path(__file__).resolve().parents[2]
NOW = dt.datetime(2026, 11, 5, 12, tzinfo=dt.UTC)


class Answers:
    """Takes every default, like ``--yes``; records what was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def confirm(self, question: str, default: bool) -> bool:
        self.asked.append(question)
        return default

    def pause(self, message: str) -> None:
        self.asked.append(message)

    def say(self, message: str) -> None:
        pass


def _option(args: Sequence[str], name: str) -> str:
    return args[list(args).index(name) + 1]


class FakeWbcal:
    """Plays the ``wbcal`` commands: makes the files each one would make."""

    def __init__(self, state: Path) -> None:
        self.state = state
        self.calls: list[list[str]] = []
        self.calendar = ["2026-11-03 (all day)  Book club"]

    def _trace(self, folder: Path, escalate: bool) -> None:
        fast = mostly_uncertain(good_reading()) if escalate else good_reading()
        transport = ScriptedTransport(
            {FAST: fake_message(fast), STRONG: fake_message(good_reading(), model=STRONG)}
        )
        image = tiny_image(seed=len(self.calls))
        at = NOW + dt.timedelta(seconds=len(self.calls))
        ClaudeExtractor(transport, CONFIG, RULES, clock=lambda: at, trace_dir=folder).extract(
            image, TODAY
        )
        images = self.state / "images"
        images.mkdir(parents=True, exist_ok=True)
        (images / f"{image.sha256}.jpg").write_bytes(image.data)

    def __call__(self, args: Sequence[str], log: Path | None) -> int:
        args = list(args)
        self.calls.append(args)
        if log is not None:
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("$ " + " ".join(args) + "\n")
        if args[0] == "systemctl":
            return 3  # inactive
        command = args[2]
        if command == "capture":
            target = Path(args[3])
            if "--seconds" in args:
                target.mkdir(parents=True, exist_ok=True)
                (target / "000000.jpg").write_bytes(tiny_image().data)
            else:
                target.write_bytes(tiny_image().data)
        elif command in {"calibrate", "overlay"}:
            Path(_option(args, "--out")).write_bytes(b"png")
        elif command == "detect":
            for name in ("--out", "--csv", "--plot"):
                Path(_option(args, name)).write_bytes(b"x")
        elif command == "run" and "--dry-run" not in args:
            source = _option(args, "--source") if "--source" in args else ""
            self._trace(self.state / "readings", escalate=source.endswith("04-messy"))
            self.calendar.append(f"2026-11-1{len(self.calendar)} (all day)  New {len(self.calls)}")
        elif command == "extract":
            self._trace(Path(_option(args, "--save")), escalate=False)
        return 0

    def snapshot(self, _settings: object, path: Path) -> list[str]:
        path.write_text("\n".join(self.calendar) + "\n")
        return list(self.calendar)


@pytest.fixture
def env(tmp_path: Path) -> Path:
    path = tmp_path / ".env"
    path.write_text(
        f"WBCAL_TIMEZONE=UTC\nWBCAL_STATE_DIR={tmp_path / 'state'}\n"
        "WBCAL_MIN_SECONDS_BETWEEN_CALLS=120\n"
    )
    return path


def _demo(tmp_path: Path, env: Path, **kw: object) -> tuple[Demo, FakeWbcal, Answers]:
    fake = FakeWbcal(tmp_path / "state")
    answers = Answers()
    options = DemoOptions(out=tmp_path / "out", env_file=env, repo=REPO, seconds=5, **kw)  # type: ignore[arg-type]
    demo = Demo(options, answers, runner=fake, wbcal=("py", "-m"), calendar_snapshot=fake.snapshot)
    return demo, fake, answers


def test_full_run_files_every_segment(tmp_path: Path, env: Path) -> None:
    demo, fake, answers = _demo(tmp_path, env)
    index = demo.run()
    out = tmp_path / "out"
    text = index.read_text()
    for name in ("01-architecture", "02-board-finding", "03-change-detection", "04-extraction",
                 "05-escalation", "06-diff-sync", "07-guards-evals"):  # fmt: skip
        assert f"## {name}" in text, name
    assert "## Problems" not in text
    # The demo settings copy keeps the user's values and adds the overrides.
    demo_env = tmp_path / ".env.demo"
    settings = load_settings(demo_env)
    assert settings.min_seconds_between_calls == 0
    assert settings.save_readings
    assert settings.timezone == "UTC"
    # Replays use the camera's frame interval and stop after the take's reads.
    runs = [c for c in fake.calls if c[2:3] == ["run"] and "--source" in c]
    assert runs and all(_option(c, "--interval") == "0.5" for c in runs)
    assert all(_option(c, "--env-file") == str(demo_env) for c in runs)
    assert any("--dry-run" in c for c in runs)
    # The wipe take deletes most of the calendar, so it is off unless asked for.
    assert not (out / "takes" / "06-wipe").exists()
    assert any("06-wipe" in q for q in answers.asked)
    # Segment 4: the photo, the request and the reading, drawn as an overlay.
    traces = list((out / "04-extraction" / "01-add").glob("*/request.txt"))
    assert traces
    folder = traces[0].parent
    for name in ("sent_to_claude.jpg", "reading.json", "trace.json", "overlay.png"):
        assert (folder / name).is_file(), name
    assert "Today is 2026-11-05" in traces[0].read_text()
    # Segment 5: the messy take escalated, so both tiers are side by side with both overlays.
    side = out / "05-escalation" / "04-messy" / "tiers_side_by_side.txt"
    assert "STRONG" in side.read_text()
    assert list((out / "05-escalation" / "04-messy").glob("*/overlay_fast.png"))
    # Segment 6: before, after and the difference.
    diff = (out / "06-diff-sync" / "01-add" / "calendar_diff.txt").read_text()
    assert diff.startswith("+ ")
    assert "$" in text and "Claude spend" in text


def test_offline_detection_only(tmp_path: Path, env: Path) -> None:
    demo, fake, _ = _demo(tmp_path, env, offline=True, segments=frozenset({3}))
    demo.run()
    commands = {c[2] for c in fake.calls if c[0] == "py"}
    assert commands == {"capture", "detect", "tune"}
    takes = sorted(p.name for p in (tmp_path / "out" / "03-change-detection").iterdir())
    assert takes == ["01-add", "02-change", "03-erase", "04-messy", "05-occlude"]


def test_reused_takes_are_not_recorded_again(tmp_path: Path, env: Path) -> None:
    takes = tmp_path / "old"
    (takes / "01-add").mkdir(parents=True)
    (takes / "01-add" / "000000.jpg").write_bytes(tiny_image().data)
    demo, fake, _ = _demo(tmp_path, env, offline=True, segments=frozenset({3}), takes_dir=takes)
    demo.run()
    assert not [c for c in fake.calls if c[0] == "py" and c[2] == "capture"]
    assert (tmp_path / "out" / "03-change-detection" / "01-add").is_dir()
    assert not (tmp_path / "out" / "03-change-detection" / "02-change").exists()


def test_failed_steps_are_listed_in_the_index(tmp_path: Path, env: Path) -> None:
    demo, fake, _ = _demo(tmp_path, env, offline=True, segments=frozenset({2}))

    def failing(args: Sequence[str], log: Path | None) -> int:
        fake(args, log)
        return 2 if "calibrate" in args else 0

    demo.runner = failing
    text = demo.run().read_text()
    assert "## Problems" in text
    assert "calibrate" in text


def test_request_summary_reads_a_trace(tmp_path: Path) -> None:
    FakeWbcal(tmp_path)._trace(tmp_path / "r", escalate=True)
    trace = load_trace(next((tmp_path / "r").glob("*.json")))
    text = request_summary(trace.data)
    assert "claude-haiku-5-5" in text and "claude-opus-5-5" in text
    assert "Escalated: True" in text


def test_cli_demo_architecture_only(
    tmp_path: Path, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from wbcal.cli import app

    monkeypatch.chdir(REPO)
    monkeypatch.setattr("shutil.which", lambda _name: None)  # no systemd service to stop
    out = tmp_path / "material"
    result = CliRunner().invoke(
        app,
        ["demo", "--out", str(out), "--segment", "1", "--offline", "-y", "--env-file", str(env)],
    )
    assert result.exit_code == 0, result.output
    index = (out / "README.md").read_text()
    assert "01-architecture/readme_diagram_1.mmd" in index
    adrs = (out / "01-architecture" / "adrs.txt").read_text()
    assert adrs.startswith("0001-llm-reads-code-decides.md: ")
    assert "template" not in adrs
    assert (tmp_path / ".env.demo").is_file()
