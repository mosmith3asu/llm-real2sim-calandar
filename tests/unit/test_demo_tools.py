"""Debug output for the demo video: reading traces, tier comparison, overlays, detector plots."""

from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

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
from wbcal.cli import app
from wbcal.extract import ClaudeExtractor, Tier
from wbcal.extract.compare import format_tiers
from wbcal.extract.fakes import ScriptedTransport, fake_message
from wbcal.extract.trace import TRACE_FORMAT, load_reading, load_trace
from wbcal.rules import ReadContext, render_reading
from wbcal.vision.overlay import GridBox, draw_reading
from wbcal.vision.plot import Sample, plot_decisions

NOW = dt.datetime(2026, 11, 5, 12, tzinfo=dt.UTC)
runner = CliRunner()


def _escalating(tmp_path: Path | None = None) -> ClaudeExtractor:
    transport = ScriptedTransport(
        {
            FAST: fake_message(mostly_uncertain(good_reading())),
            STRONG: fake_message(good_reading(), model=STRONG),
        }
    )
    return ClaudeExtractor(transport, CONFIG, RULES, clock=lambda: NOW, trace_dir=tmp_path)


def test_escalation_keeps_the_fast_reading() -> None:
    result = _escalating().extract(tiny_image(), TODAY)
    assert result.tier is Tier.STRONG
    assert result.fast_reading == mostly_uncertain(good_reading())


def test_trace_records_request_and_both_readings(tmp_path: Path) -> None:
    extractor = _escalating(tmp_path)
    image = tiny_image()
    extractor.extract(image, TODAY)
    files = list(tmp_path.glob("*.json"))
    assert files == [extractor.last_trace]
    trace = load_trace(files[0])
    assert trace.data["format"] == TRACE_FORMAT
    assert trace.data["kind"] == "extract"
    assert trace.image_sha256 == image.sha256
    request = trace.data["request"]
    assert request["prompt_version"] == CONFIG.prompt_version
    assert request["after_cache"][0]["text"].startswith(f"Today is {TODAY.isoformat()}")
    assert request["after_cache"][1]["type"] == "image"
    calls = trace.data["response"]["calls"]
    assert [c["model"] for c in calls] == [FAST, STRONG]
    assert trace.data["response"]["escalation_reasons"]
    assert trace.reading == good_reading()
    assert trace.fast_reading == mostly_uncertain(good_reading())
    assert trace.cost_usd == pytest.approx(sum(c["cost_usd"] for c in calls), abs=1e-5)
    # No credentials or image bytes end up in the file.
    text = files[0].read_text()
    assert "api_key" not in text.lower()
    assert len(text) < 50_000


def test_traces_of_the_same_photo_in_one_second_do_not_overwrite(tmp_path: Path) -> None:
    _escalating(tmp_path).extract(tiny_image(), TODAY)
    _escalating(tmp_path).extract(tiny_image(), TODAY)
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_cache_hits_write_no_trace(tmp_path: Path) -> None:
    extractor = _escalating(tmp_path)
    extractor.extract(tiny_image(), TODAY)
    extractor.extract(tiny_image(), TODAY)
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_load_reading_accepts_plain_extract_json(tmp_path: Path) -> None:
    path = tmp_path / "reading.json"
    path.write_text(good_reading().model_dump_json())
    reading, fast = load_reading(path)
    assert reading == good_reading()
    assert fast is None
    with pytest.raises(ValueError, match="not a wbcal reading trace"):
        load_trace(path)


def test_show_tiers_lines_up_fast_and_strong() -> None:
    text = format_tiers(_escalating().extract(tiny_image(), TODAY))
    lines = text.splitlines()
    assert lines[0].startswith("FAST ($") and "STRONG ($" in lines[0]
    assert any("[?]" in line and " * " in line for line in lines)
    assert "Escalated because:" in text


def test_show_tiers_without_escalation_says_so() -> None:
    transport = ScriptedTransport({FAST: fake_message(good_reading())})
    result = ClaudeExtractor(transport, CONFIG, RULES, clock=lambda: NOW).extract(
        tiny_image(), TODAY
    )
    assert "not escalated" in format_tiers(result)


def test_overlay_draws_on_a_copy_with_a_legend() -> None:
    reading = good_reading()
    rendered = render_reading(reading, RULES, ReadContext("", ""))
    image = np.full((400, 700, 3), 255, dtype=np.uint8)
    out = draw_reading(image, reading, rendered, grid_box=GridBox(10, 40, 680, 350))
    assert out.shape[1] == 700 and out.shape[0] > 400
    assert (image == 255).all()  # the input is untouched
    assert (out[:400] != 255).any()


def test_overlay_cli_draws_trace_and_fast_reading(tmp_path: Path) -> None:
    extractor = _escalating(tmp_path)
    extractor.extract(tiny_image(), TODAY)
    trace = extractor.last_trace
    assert trace is not None
    photo = tmp_path / "board.jpg"
    photo.write_bytes(tiny_image().data)
    env = tmp_path / ".env"
    env.write_text("WBCAL_TIMEZONE=UTC\n")
    for extra, name in (([], "final.png"), (["--fast"], "fast.png")):
        result = runner.invoke(
            app,
            [
                "overlay",
                str(photo),
                str(trace),
                "--out",
                str(tmp_path / name),
                "--env-file",
                str(env),
                *extra,
            ],
        )
        assert result.exit_code == 0, result.output
        assert (tmp_path / name).is_file()


def test_overlay_cli_refuses_fast_without_escalation(tmp_path: Path) -> None:
    path = tmp_path / "reading.json"
    path.write_text(good_reading().model_dump_json())
    photo = tmp_path / "board.jpg"
    photo.write_bytes(tiny_image().data)
    result = runner.invoke(
        app, ["overlay", str(photo), str(path), "--out", str(tmp_path / "x.png"), "--fast"]
    )
    assert result.exit_code == 1
    assert "not escalated" in result.output


def test_plot_handles_no_frames_and_a_read() -> None:
    assert plot_decisions([], 0.001).shape == (600, 1600, 3)
    samples = [Sample(float(t), 0.002 if t > 5 else 0.0, 0.0, 0.0, t == 8) for t in range(10)]
    img = plot_decisions(samples, 0.001, size=(800, 300))
    assert img.shape == (300, 800, 3)
    assert (img != 255).any()


SHORT_SCENE = """\
name: short
board_seed: 3
duration: 40
fps: 1
events:
  - {at: 8, write: {seconds: 3, edit: {add: text, text: "Book club"}}}
"""


def test_detect_writes_csv_plot_and_large_panels(tmp_path: Path) -> None:
    scene = tmp_path / "short.yaml"
    scene.write_text(SHORT_SCENE)
    result = runner.invoke(
        app,
        [
            "detect",
            "--source",
            str(scene),
            "--csv",
            str(tmp_path / "d.csv"),
            "--plot",
            str(tmp_path / "d.png"),
            "--out",
            str(tmp_path / "d.avi"),
            "--panel-height",
            "200",
        ],
    )
    assert result.exit_code == 0, result.output
    with (tmp_path / "d.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 41  # 0 s to 40 s inclusive
    assert {"t_s", "reason", "fire", "changed_pct"} <= set(rows[0])
    assert sum(r["fire"] == "1" for r in rows) == int(result.output.split(" board read")[0][-1])
    assert (tmp_path / "d.png").is_file()
    assert (tmp_path / "d.avi").stat().st_size > 0


def test_extract_trace_has_json_safe_dates(tmp_path: Path) -> None:
    extractor = _escalating(tmp_path)
    extractor.extract(tiny_image(), TODAY)
    assert extractor.last_trace is not None
    data = json.loads(extractor.last_trace.read_text())
    assert (
        data["response"]["rendered"]["window"][0]
        == min(a.date for a in good_reading().anchors).isoformat()
    )
