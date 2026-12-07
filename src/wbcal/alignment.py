"""The date-alignment check (docs/extraction.md, section 4).

Claude anchors each written day number to a real date. This module checks those anchors against
the real calendar without any ground truth: every anchored date must fall on the weekday of its
column, and dates must step by one day per column along a row. It also checks that each event
sits on an anchored date. Problems are reported, not raised: the extractor re-asks once with
:meth:`AlignmentReport.feedback`, and anything still misaligned is tagged ``[?]`` by
:mod:`wbcal.rules` instead of being dropped.
"""

from __future__ import annotations

import datetime as dt
import itertools
from collections import defaultdict
from dataclasses import dataclass, field

from wbcal.contract import CellRef, DateAnchor, Weekday, WhiteboardReading


@dataclass(frozen=True)
class AlignmentReport:
    """Result of checking one reading."""

    mismatches: tuple[str, ...] = ()
    bad_dates: frozenset[dt.date] = field(default_factory=frozenset)
    bad_events: frozenset[int] = field(default_factory=frozenset)
    """Indexes into ``reading.events`` of items whose date could not be trusted."""

    @property
    def ok(self) -> bool:
        return not self.mismatches

    def feedback(self) -> str:
        """Text for the one retry with feedback, listing each mismatch on its own line."""
        lines = ["The date alignment did not check out against the real calendar:"]
        lines += [f"- {m}" for m in self.mismatches]
        return "\n".join(lines)


def check_alignment(reading: WhiteboardReading) -> AlignmentReport:
    """Check the anchors and event dates of ``reading`` against the real calendar."""
    layout = reading.layout
    mismatches: list[str] = []
    bad_dates: set[dt.date] = set()
    bad_cells: set[tuple[int, int]] = set()

    def flag(anchor: DateAnchor, message: str) -> None:
        mismatches.append(message)
        bad_dates.add(anchor.date)
        bad_cells.add((anchor.row, anchor.column))

    if len(layout.column_weekdays) != layout.columns:
        mismatches.append(
            f"layout has {layout.columns} columns but {len(layout.column_weekdays)} column weekdays"
        )

    seen: dict[dt.date, DateAnchor] = {}
    by_row: dict[int, list[DateAnchor]] = defaultdict(list)
    for anchor in reading.anchors:
        where = f"row {anchor.row}, column {anchor.column}"
        by_row[anchor.row].append(anchor)
        if anchor.date.day != anchor.day_number:
            flag(
                anchor,
                f"{where}: day number {anchor.day_number} was resolved to {anchor.date}",
            )
        if anchor.column > len(layout.column_weekdays) or anchor.row > layout.rows:
            flag(anchor, f"{where}: cell is outside the {layout.rows}x{layout.columns} grid")
        else:
            expected = layout.column_weekdays[anchor.column - 1]
            actual = Weekday.of(anchor.date)
            if actual is not expected:
                flag(
                    anchor,
                    f"{where}: {anchor.date} is a {actual.value.title()}, "
                    f"but the column is {expected.value.title()}",
                )
        if anchor.date in seen:
            other = seen[anchor.date]
            flag(
                anchor,
                f"{anchor.date} is anchored twice: {where} and row {other.row}, "
                f"column {other.column}",
            )
            flag(other, f"{anchor.date} is anchored twice (see above)")
        seen[anchor.date] = anchor

    for row, anchors in sorted(by_row.items()):
        ordered = sorted(anchors, key=lambda a: a.column)
        for left, right in itertools.pairwise(ordered):
            step = (right.date - left.date).days
            if step != right.column - left.column:
                flag(
                    right,
                    f"row {row}: column {left.column} is {left.date} but column "
                    f"{right.column} is {right.date}",
                )

    cell_dates = {(a.row, a.column): a.date for a in reading.anchors}
    anchored = set(cell_dates.values())
    bad_events: set[int] = set()
    for index, event in enumerate(reading.events):
        problem = _event_problem(event.start_date, event.anchors, cell_dates, anchored)
        if problem is not None:
            bad_events.add(index)
            mismatches.append(f"event {index} ({event.title or 'unreadable'}): {problem}")
        elif (
            event.start_date in bad_dates
            or event.end_date in bad_dates
            or any((c.row, c.column) in bad_cells for c in event.anchors)
        ):
            bad_events.add(index)

    return AlignmentReport(
        mismatches=tuple(mismatches),
        bad_dates=frozenset(bad_dates),
        bad_events=frozenset(bad_events),
    )


def _event_problem(
    start_date: dt.date,
    cells: list[CellRef],
    cell_dates: dict[tuple[int, int], dt.date],
    anchored: set[dt.date],
) -> str | None:
    if start_date not in anchored:
        return f"start date {start_date} is not one of the anchored dates"
    keys = [(c.row, c.column) for c in cells]
    known = [k for k in keys if k in cell_dates]
    if not known:
        return None  # no cell given; the anchored start date is enough
    first = min(cell_dates[k] for k in known)
    if first != start_date:
        return f"start date {start_date} does not match its first cell's date {first}"
    return None
