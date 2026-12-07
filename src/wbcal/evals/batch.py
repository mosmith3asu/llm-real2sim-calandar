"""Record first reads through the Message Batches API (half price; evals only, never live).

Batch requests use exactly the same parameters as live ones, so a batched response is stored
under the same fixture key and the eval run then replays it. Only the first read of each board
goes through the batch: the alignment retry and escalations depend on that read, so they are
made live afterwards (and recorded too).
"""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Callable, Sequence
from typing import Any, cast

from anthropic import Anthropic
from anthropic.types.messages.batch_create_params import Request

from wbcal.budget import BudgetLedger, LedgerEntry, Purpose, TokenUsage, cost_of
from wbcal.extract.request import ClaudeRequest
from wbcal.extract.transport import FixtureStore, TransportResult
from wbcal.log import get_logger

log = get_logger(__name__)


def record_batch(
    requests: Sequence[ClaudeRequest],
    client: Anthropic,
    store: FixtureStore,
    *,
    ledger: BudgetLedger | None = None,
    poll_seconds: float = 30.0,
    run_id: str = "",
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Send every request not already recorded as one batch; return how many were recorded."""
    todo = {r.key: r for r in requests if not store.has(r.key)}
    if not todo:
        return 0
    batch = client.messages.batches.create(
        requests=[
            Request(custom_id=key, params=cast(Any, request.params()))
            for key, request in todo.items()
        ]
    )
    log.info("batch_submitted", batch_id=batch.id, requests=len(todo))
    while batch.processing_status != "ended":
        sleep(poll_seconds)
        batch = client.messages.batches.retrieve(batch.id)
        log.info("batch_progress", batch_id=batch.id, counts=batch.request_counts.to_dict())
    recorded = 0
    for item in client.messages.batches.results(batch.id):
        request = todo.get(item.custom_id)
        if request is None:
            continue
        if item.result.type != "succeeded":
            log.warning("batch_item_failed", key=item.custom_id[:12], type=item.result.type)
            continue
        message = item.result.message
        store.save(request, TransportResult(message=message, latency_s=0.0, batch=True))
        recorded += 1
        if ledger is not None:
            usage = TokenUsage.of(message.usage)
            ledger.record(
                LedgerEntry(
                    at=dt.datetime.now(dt.UTC),
                    model=request.model,
                    purpose=Purpose.EVAL,
                    cost_usd=cost_of(usage, request.model, batch=True),
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_write_tokens=usage.cache_write_tokens,
                    cache_read_tokens=usage.cache_read_tokens,
                    run_id=run_id,
                )
            )
    return recorded
