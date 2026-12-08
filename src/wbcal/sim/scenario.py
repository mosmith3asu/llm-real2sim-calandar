"""Simulation scenarios: a scripted story of board edits, misreads and calendar edits.

A simulation YAML drives the whole pipeline graph with no camera, no network and no cost.
Two kinds exist:

**Step scenarios** script each reading::

    name: add_edit_erase
    today: 2026-11-03
    grid: {first_sunday: 2026-11-01, rows: 5}
    board:
      - {title: Dentist, date: 2026-11-04, time: "2:30"}
    steps:
      - note: first read
        expect: {outcome: applied, titles: [Dentist]}
      - add: [{title: Book club, date: 2026-11-12}]
        expect: {contains: [Book club]}
      - change: [{title: Dentist, date: 2026-11-04, time: "3:30"}]
      - erase: [Book club]
      - user: {rename: {Dentist: "Dentist (Dr Lee)"}}   # someone edits it in Google
      - fast: {blank: true}                             # how the fast model misreads the photo

Each step changes the board, optionally changes the calendar the way a person would in Google
Calendar, then reads the board once. The fast and strong model tiers answer with the board's
truth unless the step says how they misread it. ``expect`` is checked after the read.

**Scene scenarios** point at a synthetic camera scene (``scene:``, a Phase 2 scenario file). Its
frames go through the change detector, every detection is read, and the calendar must match
the board at the end.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from wbcal.config import Sensitivity
from wbcal.contract import Legibility
from wbcal.pipeline.state import Outcome


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BoardItem(_Model):
    """One item written on the board (or, under ``unowned``, an event the user made)."""

    title: str
    date: dt.date
    end: dt.date | None = Field(default=None, description="Last day of a multi-day bar.")
    time: str | None = None
    end_time: str | None = None
    color: str = "blue"
    medium: str | None = None
    legibility: Legibility = Legibility.CLEAR
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)
    crossed_out: bool = False


class Grid(_Model):
    """The dates on the board: a Sunday-first grid of whole weeks."""

    first_sunday: dt.date
    rows: int = Field(default=5, ge=1, le=12)

    @model_validator(mode="after")
    def _sunday(self) -> Grid:
        if self.first_sunday.weekday() != 6:
            msg = f"first_sunday {self.first_sunday} is not a Sunday"
            raise ValueError(msg)
        return self

    def dates(self) -> list[dt.date]:
        return [self.first_sunday + dt.timedelta(days=i) for i in range(self.rows * 7)]


class Misread(_Model):
    """How one model tier misreads the photo in a step. Empty: it reads the truth."""

    blank: bool = Field(default=False, description="Sees the grid but no events at all.")
    drop: list[str] = Field(default_factory=list, description="Titles it misses.")
    uncertain: dict[str, str] = Field(
        default_factory=dict,
        description="Title -> what it reads instead, marked uncertain ('' keeps the title).",
    )
    unreadable: list[str] = Field(default_factory=list, description="Titles it cannot read.")
    refuse: bool = Field(default=False, description="The call ends with stop_reason=refusal.")


class UserAction(_Model):
    """What a person does in Google Calendar before the read."""

    rename: dict[str, str] = Field(default_factory=dict, description="Event title -> new title.")
    delete: list[str] = Field(default_factory=list, description="Titles of events to delete.")


class Expect(_Model):
    """Checked after a step's read (or after a scene)."""

    outcome: Outcome | None = None
    titles: list[str] | None = Field(
        default=None, description="Exactly these whiteboard event titles, in any order."
    )
    contains: list[str] = Field(default_factory=list)
    absent: list[str] = Field(default_factory=list)
    matches_board: bool = Field(
        default=False,
        description="Whiteboard events on the board's dates equal what the board says.",
    )
    tier: Literal["fast", "strong"] | None = None
    escalated: bool | None = None
    reads: int | None = Field(default=None, description="Scenes: board reads by the detector.")


class Step(_Model):
    note: str = ""
    grid: Grid | None = Field(default=None, description="The board now shows these dates.")
    add: list[BoardItem] = Field(default_factory=list)
    erase: list[str] = Field(default_factory=list, description="Titles wiped off the board.")
    change: list[BoardItem] = Field(
        default_factory=list, description="Replace the board item with the same title."
    )
    user: UserAction | None = None
    fast: Misread | None = None
    strong: Misread | None = None
    expect: Expect = Field(default_factory=Expect)


class Simulation(_Model):
    name: str
    description: str = ""
    today: dt.date
    confirm_deletes_above: int = Field(default=5, ge=0)
    # Step scenarios
    grid: Grid | None = None
    board: list[BoardItem] = Field(default_factory=list)
    unowned: list[BoardItem] = Field(
        default_factory=list, description="Events the user already has on the calendar."
    )
    steps: list[Step] = Field(default_factory=list)
    # Scene scenarios
    scene: Path | None = Field(default=None, description="Scene YAML, relative to this file.")
    sensitivity: Sensitivity = Sensitivity.MEDIUM
    expect: Expect = Field(default_factory=Expect)

    @model_validator(mode="after")
    def _one_kind(self) -> Simulation:
        if (self.scene is None) == (self.grid is None):
            msg = "a simulation needs either 'scene' or 'grid' (with 'board' and 'steps')"
            raise ValueError(msg)
        if self.grid is not None and not self.steps:
            msg = "a step simulation needs at least one step"
            raise ValueError(msg)
        return self

    @classmethod
    def load(cls, path: Path) -> Simulation:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        sim = cls.model_validate(data)
        if sim.scene is not None and not sim.scene.is_absolute():
            sim = sim.model_copy(update={"scene": (path.parent / sim.scene).resolve()})
        return sim
