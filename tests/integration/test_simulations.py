"""End-to-end simulations (implementation plan, Phase 4 "done when").

Every scenario in tests/data/simulations runs the real LangGraph pipeline, the two-tier
extractor logic (with scripted Claude answers), the diff engine, the guard and the calendar MCP
server over an in-memory calendar. Scene scenarios also run the change detector on synthetic
camera frames.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.factories import CONFIG
from wbcal.cli import app
from wbcal.sim import Simulation, SimulationReport, run_simulation

pytestmark = pytest.mark.integration

SIMULATIONS = Path(__file__).resolve().parents[1] / "data" / "simulations"
FILES = sorted(SIMULATIONS.glob("*.yaml"))


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_simulation_passes(path: Path) -> None:
    report = run_simulation(Simulation.load(path), rules=CONFIG)
    assert report.passed, "\n".join(report.failures)


def test_the_plans_done_when_scenarios_exist() -> None:
    names = {p.stem for p in FILES}
    assert {
        "add_edit_erase",
        "unreadable",
        "uncertain_then_clear",
        "mass_delete",
        "month_rollover",
        "user_edit_in_google",
        "escalation",
    } <= names
    assert any(Simulation.load(p).scene is not None for p in FILES)


def test_without_mcp_gives_the_same_calendar() -> None:
    sim = Simulation.load(SIMULATIONS / "user_edit_in_google.yaml")
    via_mcp = run_simulation(sim, rules=CONFIG)
    direct = run_simulation(sim, rules=CONFIG, via_mcp=False)
    assert direct.passed

    def shape(report: SimulationReport) -> list[tuple[object, ...]]:
        # Descriptions differ only by run ID.
        return [
            (e.fields.title, e.fields.start, e.fields.end, dict(e.private)) for e in report.calendar
        ]

    assert shape(via_mcp) == shape(direct)


def test_a_wrong_expectation_fails(tmp_path: Path) -> None:
    text = (SIMULATIONS / "add_edit_erase.yaml").read_text()
    broken = tmp_path / "broken.yaml"
    broken.write_text(text.replace("outcome: no_change", "outcome: held"))
    report = run_simulation(Simulation.load(broken), rules=CONFIG)
    assert not report.passed
    assert any("outcome no_change != expected held" in f for f in report.failures)


def test_cli_simulate(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app,
        ["simulate", str(SIMULATIONS / "mass_delete.yaml"), "--checkpoint", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    assert "PASS  mass_delete" in result.output
    assert "held" in result.output
    assert (tmp_path / "mass_delete.sqlite").is_file()


def test_cli_simulate_reports_failures(tmp_path: Path) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text(
        (SIMULATIONS / "unreadable.yaml").read_text().replace("escalated: false", "escalated: true")
    )
    result = CliRunner().invoke(app, ["simulate", str(broken), "-q", "--direct"])
    assert result.exit_code == 1
    assert "FAIL  unreadable" in result.output
