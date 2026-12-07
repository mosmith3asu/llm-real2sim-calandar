"""Synthetic camera scenes: a timeline of edits, passers-by and lighting changes.

A scenario YAML describes what happens in front of a synthetic board::

    name: add_event
    board_seed: 5
    duration: 150
    events:
      - {at: 10, walk: {seconds: 5}}                       # someone walks past
      - {at: 40, write: {seconds: 12, edit: {add: text}}}  # someone adds an event
      - {at: 100, lights: {level: 0.6, seconds: 2}}        # lights dim

:class:`SyntheticSceneSource` turns it into frames, so the change detector and its presets can
be tested without a camera. Each ``write`` is one real edit; the board changes halfway through
it, while the writer still covers that spot, and the edit is complete when they step away.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
import numpy.typing as npt
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from wbcal.contract import WhiteboardReading
from wbcal.synth.board import (
    BoardDesign,
    ItemKind,
    PhotoStyle,
    design_board,
    extra_item,
    photo_style,
    render_board,
    render_photo,
    truth_reading,
)
from wbcal.vision.board import BoardRegion, RegionSource
from wbcal.vision.frames import Frame, ImageArray

WALK_IN_SECONDS = 2.0
NOISE_BANK = 5


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Edit(_Model):
    """One change to the board. Exactly one of ``add`` or ``erase``."""

    add: Literal["text", "sticky", "mark"] | None = None
    text: str | None = Field(default=None, description="Text for the new item; random if empty.")
    erase: int | None = Field(default=None, ge=0, description="Index of the event item to erase.")

    @model_validator(mode="after")
    def _one_action(self) -> Edit:
        if (self.add is None) == (self.erase is None):
            msg = "an edit needs exactly one of 'add' or 'erase'"
            raise ValueError(msg)
        return self


class Walk(_Model):
    seconds: float = Field(default=5.0, gt=0)
    leftward: bool = False


class Write(_Model):
    seconds: float = Field(default=10.0, gt=0, description="Time spent standing at the board.")
    edit: Edit | None = Field(default=None, description="None: someone stands there and leaves.")
    still: bool = Field(default=False, description="Stand perfectly still instead of writing.")


class Lights(_Model):
    level: float = Field(gt=0, le=2.0, description="Brightness relative to the start (1.0).")
    seconds: float = Field(default=1.0, ge=0)
    gradient: float = Field(
        default=0.0, ge=-0.8, le=0.8, description="Extra left-to-right falloff, like sun."
    )


class SceneEvent(_Model):
    at: float = Field(ge=0)
    walk: Walk | None = None
    write: Write | None = None
    lights: Lights | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> SceneEvent:
        if sum(x is not None for x in (self.walk, self.write, self.lights)) != 1:
            msg = "each scene event needs exactly one of 'walk', 'write' or 'lights'"
            raise ValueError(msg)
        return self


class Scenario(_Model):
    """A scripted timeline in front of one synthetic board."""

    name: str
    description: str = ""
    board_seed: int = 0
    size: tuple[int, int] = (640, 480)
    fps: float = Field(default=2.0, gt=0)
    duration: float = Field(gt=0)
    noise_sigma: float = Field(default=2.0, ge=0)
    may_miss: list[str] = Field(
        default_factory=list, description="Sensitivity presets allowed to miss these edits."
    )
    events: list[SceneEvent] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> Scenario:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls.model_validate(data)


@dataclass(frozen=True, slots=True)
class EditMark:
    """When an edit happens and when it is complete (the writer has stepped away)."""

    applied_at: float
    complete_at: float


@dataclass(frozen=True, slots=True)
class _Person:
    start: float
    end: float
    x0: float
    """Centre x at ``start`` (photo pixels)."""
    x1: float
    """Centre x while standing (``write``) or at ``end`` (``walk``)."""
    standing: bool
    still: bool
    target_y: float


class SyntheticSceneSource:
    """Frames for a :class:`Scenario`, rendered on the fly (cheap: boards are cached)."""

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario
        design = design_board(scenario.board_seed)
        base_style = photo_style(scenario.board_seed, scenario.size, board_size=design.size)
        self.style: PhotoStyle = dc_replace(base_style, noise_sigma=0.0)
        self._people: list[_Person] = []
        self._lights: list[tuple[float, Lights]] = []
        self.edits: list[EditMark] = []
        # Board states: (time it starts, visible item indices)
        visible = set(range(len(design.items)))
        states: list[tuple[float, frozenset[int]]] = [(0.0, frozenset(visible))]
        pw = scenario.size[0]
        matrix = self._surface_matrix(design)
        for n, event in enumerate(sorted(scenario.events, key=lambda e: e.at)):
            if event.walk:
                w = event.walk
                left, right = -0.15 * pw, 1.15 * pw
                x0, x1 = (right, left) if w.leftward else (left, right)
                self._people.append(
                    _Person(event.at, event.at + w.seconds, x0, x1, False, False, 0.0)
                )
            elif event.lights:
                self._lights.append((event.at, event.lights))
            elif event.write:
                wr = event.write
                target = (pw * 0.5, scenario.size[1] * 0.5)
                if wr.edit is not None:
                    item_index: int
                    if wr.edit.add is not None:
                        new = extra_item(
                            design,
                            scenario.board_seed * 1000 + n,
                            ItemKind(wr.edit.add),
                            wr.edit.text,
                        )
                        design = dc_replace(design, items=(*design.items, new))
                        item_index = len(design.items) - 1
                        visible.add(item_index)
                    else:
                        events = [
                            i
                            for i, it in enumerate(design.items)
                            if it.kind.is_event and i in visible
                        ]
                        if not events:
                            msg = f"scenario {scenario.name}: nothing left to erase at t={event.at}"
                            raise ValueError(msg)
                        item_index = events[min(wr.edit.erase or 0, len(events) - 1)]
                        visible.discard(item_index)
                    x0b, y0b, x1b, y1b = design.items[item_index].extent
                    pt = cv2.perspectiveTransform(
                        np.array([[[(x0b + x1b) / 2, (y0b + y1b) / 2]]], dtype=np.float32), matrix
                    )[0, 0]
                    target = (float(pt[0]), float(pt[1]))
                    stand_start = event.at + WALK_IN_SECONDS
                    applied = stand_start + wr.seconds / 2
                    states.append((applied, frozenset(visible)))
                    self.edits.append(EditMark(applied, stand_start + wr.seconds + WALK_IN_SECONDS))
                self._people.append(
                    _Person(
                        event.at,
                        event.at + wr.seconds + 2 * WALK_IN_SECONDS,
                        -0.15 * pw,
                        target[0],
                        True,
                        wr.still,
                        target[1],
                    )
                )
        self.design: BoardDesign = design
        self._states = states
        self._photos: dict[frozenset[int], npt.NDArray[np.float32]] = {}
        self._noise_bank: list[npt.NDArray[np.float32]] | None = None

    def _surface_matrix(self, design: BoardDesign) -> npt.NDArray[np.float64]:
        w, h = design.size
        src = np.array([(0, 0), (w, 0), (w, h), (0, h)], dtype=np.float32)
        return np.asarray(
            cv2.getPerspectiveTransform(src, np.array(self.style.corners, dtype=np.float32)),
            dtype=np.float64,
        )

    @property
    def region(self) -> BoardRegion:
        """The board's true position in every frame."""
        c = self.style.corners
        return BoardRegion(corners=(c[0], c[1], c[2], c[3]), source=RegionSource.DETECTED)

    def visible_at(self, t: float) -> frozenset[int]:
        current = self._states[0][1]
        for start, items in self._states:
            if start <= t:
                current = items
        return current

    def reading_at(self, t: float) -> WhiteboardReading:
        """What a perfect reader sees on the board at time ``t`` (ignoring people)."""
        return truth_reading(self.design, self.visible_at(t))

    def _photo(self, visible: frozenset[int]) -> npt.NDArray[np.float32]:
        if visible not in self._photos:
            board = render_board(self.design, visible)
            self._photos[visible] = render_photo(board, self.style).astype(np.float32)
        return self._photos[visible]

    def _light(self, t: float) -> tuple[float, float]:
        level, gradient = 1.0, 0.0
        for at, lights in self._lights:
            if t < at:
                break
            ramp = 1.0 if lights.seconds == 0 else min(1.0, (t - at) / lights.seconds)
            level = level + (lights.level - level) * ramp
            gradient = gradient + (lights.gradient - gradient) * ramp
        return level, gradient

    def _draw_person(self, img: npt.NDArray[np.float32], person: _Person, t: float) -> None:
        pw, ph = self.scenario.size
        if person.standing:
            walk_in = person.start + WALK_IN_SECONDS
            walk_out = person.end - WALK_IN_SECONDS
            if t < walk_in:
                x = person.x0 + (person.x1 - person.x0) * (t - person.start) / WALK_IN_SECONDS
            elif t > walk_out:
                x = person.x1 + (1.15 * pw - person.x1) * (t - walk_out) / WALK_IN_SECONDS
            else:
                x = person.x1 if person.still else person.x1 + 0.015 * pw * math.sin(t * 2.7)
        else:
            x = person.x0 + (person.x1 - person.x0) * (t - person.start) / (
                person.end - person.start
            )
        body_w, body_h = 0.11 * pw, 0.55 * ph
        mask = np.zeros((ph, pw), dtype=np.float32)
        cv2.ellipse(
            mask,
            (round(x), round(ph - body_h * 0.45)),
            (round(body_w), round(body_h * 0.6)),
            0,
            0,
            360,
            1.0,
            -1,
        )
        head_y = ph - body_h * 1.05
        cv2.circle(mask, (round(x), round(head_y)), round(0.045 * pw), 1.0, -1)
        if (
            person.standing
            and not person.still
            and person.start + WALK_IN_SECONDS <= t <= person.end - WALK_IN_SECONDS
        ):
            hand_x = x + 0.12 * pw + 0.02 * pw * math.sin(t * 5.1)
            hand_y = person.target_y + 0.02 * ph * math.cos(t * 4.3)
            cv2.line(
                mask,
                (round(x), round(ph - body_h * 0.8)),
                (round(hand_x), round(hand_y)),
                1.0,
                max(3, round(0.03 * pw)),
            )
        soft = np.asarray(cv2.GaussianBlur(mask, (0, 0), 2.0), dtype=np.float32)[..., None]
        shade = np.array((55.0, 48.0, 62.0), dtype=np.float32)
        img *= 1.0 - soft
        img += soft * shade

    def frame_at(self, t: float, index: int = 0) -> ImageArray:
        img = self._photo(self.visible_at(t)).copy()
        for person in self._people:
            if person.start <= t <= person.end:
                self._draw_person(img, person, t)
        level, gradient = self._light(t)
        if level != 1.0 or gradient != 0.0:
            pw = self.scenario.size[0]
            ramp = 1.0 - gradient * np.linspace(0.0, 1.0, pw, dtype=np.float32)
            img *= (level * ramp)[None, :, None]
        if self.scenario.noise_sigma > 0:
            img += self._noise(index)
        return np.clip(img, 0, 255).astype(np.uint8)

    def _noise(self, index: int) -> npt.NDArray[np.float32]:
        """Sensor noise. A small bank of fields, rolled per frame, is much cheaper than fresh
        noise for every frame and still never repeats between neighbouring frames."""
        if self._noise_bank is None:
            rng = np.random.default_rng(self.scenario.board_seed)
            w, h = self.scenario.size
            self._noise_bank = [
                rng.normal(0.0, self.scenario.noise_sigma, (h, w, 3)).astype(np.float32)
                for _ in range(NOISE_BANK)
            ]
        field = self._noise_bank[index % NOISE_BANK]
        return np.roll(field, shift=(index // NOISE_BANK) * 7, axis=1)

    def frames(self) -> Iterator[Frame]:
        step = 1.0 / self.scenario.fps
        count = int(self.scenario.duration * self.scenario.fps) + 1
        for index in range(count):
            t = index * step
            yield Frame(image=self.frame_at(t, index), timestamp=t, index=index)
