"""How a :class:`ClaudeRequest` reaches a model, or a recording of one.

- :class:`SDKTransport` calls the real API through the Anthropic SDK (streamed).
- :class:`FixtureStore` keeps raw responses on disk, keyed by :attr:`ClaudeRequest.key`.
- :class:`ReplayTransport` answers from the store and never touches the network. CI uses it.
- :class:`RecordingTransport` calls another transport and saves what came back
  (``wbcal eval --record``).

Responses are stored raw (the API's ``Message`` JSON, no headers), so replay goes through the
same ``stop_reason`` checks and SDK parsing as a live call. The request itself is stored only as a
summary (model, effort, prompt and image hashes): no image data and no credentials.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import anthropic
from anthropic import Anthropic
from anthropic.types import Message

from wbcal.extract.base import ExtractionError
from wbcal.extract.request import ClaudeRequest


class ApiCallError(ExtractionError):
    """The API call itself failed (after the SDK's own retries)."""


@dataclass(frozen=True)
class TransportResult:
    message: Message
    latency_s: float
    batch: bool = False
    """True if the response came from the Message Batches API (billed at half price)."""
    replayed: bool = False


class Transport(Protocol):
    def send(self, request: ClaudeRequest) -> TransportResult: ...


class SDKTransport:
    """The real API. The SDK retries transient errors itself; there is no loop here."""

    def __init__(self, client: Anthropic | None = None) -> None:
        self.client = client if client is not None else Anthropic()

    def send(self, request: ClaudeRequest) -> TransportResult:
        started = time.monotonic()
        try:
            with self.client.messages.stream(**request.params()) as stream:
                message = stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            msg = "Claude credentials were rejected; run `ant auth login` or check the API key"
            raise ApiCallError(msg) from exc
        except anthropic.PermissionDeniedError as exc:
            raise ApiCallError(f"the credentials may not use {request.model}") from exc
        except anthropic.NotFoundError as exc:
            raise ApiCallError(f"model {request.model!r} was not found") from exc
        except anthropic.BadRequestError as exc:
            raise ApiCallError(f"the API rejected the request: {exc.message}") from exc
        except anthropic.RateLimitError as exc:
            raise ApiCallError("still rate limited after the SDK's retries") from exc
        except anthropic.APIStatusError as exc:
            raise ApiCallError(f"API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ApiCallError("could not reach the Claude API") from exc
        return TransportResult(message=message, latency_s=time.monotonic() - started)


class FixtureMissingError(LookupError):
    """No recorded response for this request. Re-record with ``wbcal eval --record``."""


class FixtureStore:
    """A folder of recorded responses: ``<key>.json`` per request."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def has(self, key: str) -> bool:
        return self.path(key).is_file()

    def load(self, key: str) -> TransportResult:
        path = self.path(key)
        if not path.is_file():
            msg = f"no recorded response {key[:12]} in {self.root}"
            raise FixtureMissingError(msg)
        data = json.loads(path.read_text(encoding="utf-8"))
        return TransportResult(
            message=Message.model_validate(data["response"]),
            latency_s=float(data.get("latency_s", 0.0)),
            batch=bool(data.get("batch", False)),
            replayed=True,
        )

    def save(self, request: ClaudeRequest, result: TransportResult) -> Path:
        record: dict[str, Any] = {
            "recorded_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "request": request.describe(),
            "latency_s": round(result.latency_s, 3),
            "batch": result.batch,
            "response": result.message.to_dict(mode="json"),
        }
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.path(request.key)
        path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return path


class ReplayTransport:
    """Answers only from recordings. Raises :class:`FixtureMissingError` for anything else."""

    def __init__(self, store: FixtureStore) -> None:
        self.store = store

    def send(self, request: ClaudeRequest) -> TransportResult:
        return self.store.load(request.key)


class RecordingTransport:
    """Replays what is already recorded and records the rest through ``inner``."""

    def __init__(self, inner: Transport, store: FixtureStore, *, overwrite: bool = False) -> None:
        self.inner = inner
        self.store = store
        self.overwrite = overwrite

    def send(self, request: ClaudeRequest) -> TransportResult:
        if not self.overwrite and self.store.has(request.key):
            return self.store.load(request.key)
        result = self.inner.send(request)
        self.store.save(request, result)
        return result
