# 0004: Event identity and edit tracking live on the event itself

- Status: accepted
- Date: 2026-12-07

## Context
The diff engine has to answer three questions on every reading without asking a model:
which calendar event belongs to which board item, has the board item changed since the app
last wrote it, and did the user change or delete the event in Google (spec S3: their edits win
until the board changes). Storing everything in a local database would make the Pi's SQLite
file the only record of what the app owns; losing it would orphan every event.

## Decision
Each event the app writes carries three private extended properties:

- `wbcal = "1"`: ownership (spec S4). Nothing without it is ever changed.
- `wbcal_key`: the item's stable identity, `sha1(normalize(title) | start_date)` (unreadable
  items: date, marker colour and written time). A second item with the same key in one
  reading (same title, different colour, R3) gets `#2`, `#3`, ...
- `wbcal_hash`: a fingerprint of what the board said when the event was last written: the
  normalized title, the `[?]`/`[!]` tag and the timing. Not the description, which records the
  model, run ID and confidence and changes on every read.

Matching is by key first, then by the most similar title on the same start date
(`rapidfuzz` ratio of at least 85), so a `[?]` read that later reads clearly is an update.

If the hashes match, the event is left alone, whatever the user did to it. If they differ,
the board changed and the event is rewritten. The only thing the event itself cannot tell us is
that the user deleted it, so the app keeps a small local `last_written` map
(key, event ID, hash, date). A board item whose event is missing but whose hash matches
`last_written` was deleted by the user and is not re-created until the item changes.

## Consequences
- Ownership and change detection survive a lost local state file; only "the user deleted this"
  is forgotten, and the worst case is one re-created event.
- Re-reading an unchanged board is a no-op even though confidences and run IDs differ.
- Case-only title changes on the board ("Mud run" to "Mud Run") are not propagated.
- An item that goes from unreadable to readable is a delete plus a create, because an
  unreadable item has no title to match on.
