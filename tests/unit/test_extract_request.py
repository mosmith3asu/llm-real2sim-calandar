"""Request building, prompts, image preparation and the transports (all offline)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx2
import numpy as np
import pytest
from anthropic import Anthropic, DefaultHttpxClient
from PIL import Image

from tests.extract_helpers import FAST, TODAY, good_reading, tiny_image
from wbcal.contract import WhiteboardReading
from wbcal.extract.fakes import ScriptedTransport, fake_message
from wbcal.extract.image import MAX_LONG_EDGE, prepare_image
from wbcal.extract.request import ClaudeRequest, output_schema
from wbcal.extract.transport import (
    ApiCallError,
    FixtureMissingError,
    FixtureStore,
    RecordingTransport,
    ReplayTransport,
    SDKTransport,
)
from wbcal.prompts import DEFAULT_PROMPT, system_prompt


def request(**kw: object) -> ClaudeRequest:
    base: dict[str, object] = {
        "model": FAST,
        "effort": "medium",
        "image": tiny_image(),
        "today": TODAY,
        "timezone": "America/Phoenix",
    }
    base.update(kw)
    return ClaudeRequest(**base)  # type: ignore[arg-type]


def test_system_prompt_has_a_valid_worked_example() -> None:
    text = system_prompt(DEFAULT_PROMPT)
    assert "{example}" not in text
    start = text.index("```json\n") + len("```json\n")
    example = WhiteboardReading.model_validate_json(text[start : text.index("\n```", start)])
    assert example.events


def test_params_follow_the_api_rules() -> None:
    params = request().params()
    # Cached, byte-stable prefix first; the date and image come after it.
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert params["system"][0]["text"] == system_prompt()
    content = params["messages"][0]["content"]
    assert [block["type"] for block in content] == ["image", "text"]
    assert "Today is 2026-11-05 (Thursday)" in content[1]["text"]
    # Structured outputs and explicit effort; no sampling or thinking parameters.
    assert params["output_config"]["effort"] == "medium"
    assert params["output_config"]["format"] == {"type": "json_schema", "schema": output_schema()}
    for banned in ("temperature", "top_p", "top_k", "thinking", "budget_tokens"):
        assert banned not in params
    json.dumps(params)  # serialisable as sent


def test_feedback_goes_after_the_image() -> None:
    content = request(feedback="- row 1, column 1: wrong").params()["messages"][0]["content"]
    assert "row 1, column 1: wrong" in content[-1]["text"]


def test_request_key_is_stable_and_covers_what_changes_the_answer() -> None:
    base = request()
    assert base.key == request().key
    assert len(base.key) == 64  # also a valid Message Batches custom_id
    variants = [
        request(model="claude-opus-5-5"),
        request(effort="high"),
        request(image=tiny_image(seed=3)),
        request(today=TODAY.replace(day=6)),
        request(feedback="x"),
        request(sample=1),
    ]
    assert len({base.key, *(v.key for v in variants)}) == len(variants) + 1


def test_prepare_image_applies_exif_orientation_and_shrinks(tmp_path: Path) -> None:
    tall = Image.new("RGB", (3000, 2000), "white")
    exif = tall.getexif()
    exif[0x0112] = 6  # rotate 90 degrees on display
    path = tmp_path / "photo.jpg"
    tall.save(path, exif=exif)
    image = prepare_image(path, find_board=False)
    assert (image.width, image.height) == (round(2000 * MAX_LONG_EDGE / 3000), MAX_LONG_EDGE)
    with Image.open(io.BytesIO(image.data)) as decoded:
        assert decoded.format == "JPEG"
        assert decoded.size == (image.width, image.height)
    assert image.sha256 == prepare_image(path, find_board=False).sha256


def test_small_images_are_not_upscaled() -> None:
    frame = np.full((100, 200, 3), 255, dtype=np.uint8)
    image = prepare_image(frame, find_board=False)
    assert (image.width, image.height) == (200, 100)
    assert not image.cropped


def test_recording_then_replaying(tmp_path: Path) -> None:
    store = FixtureStore(tmp_path / "fixtures")
    live = ScriptedTransport({FAST: fake_message(good_reading())})
    recorder = RecordingTransport(live, store)
    req = request()
    first = recorder.send(req)
    again = recorder.send(req)
    assert len(live.requests) == 1
    assert not first.replayed
    assert again.replayed
    replayed = ReplayTransport(store).send(req)
    assert replayed.message.content == first.message.content
    with pytest.raises(FixtureMissingError):
        ReplayTransport(store).send(request(sample=1))


def test_fixture_files_hold_no_image_data_or_credentials(tmp_path: Path) -> None:
    store = FixtureStore(tmp_path)
    req = request()
    path = store.save(req, ScriptedTransport({FAST: fake_message(good_reading())}).send(req))
    text = path.read_text(encoding="utf-8")
    record = json.loads(text)
    assert record["request"]["image_sha256"] == req.image.sha256
    assert req.params()["messages"][0]["content"][0]["source"]["data"] not in text
    for secret in ("api_key", "x-api-key", "authorization", "sk-ant"):
        assert secret not in text.lower()


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (401, {"type": "authentication_error", "message": "bad key"}, "credentials"),
        (404, {"type": "not_found_error", "message": "no model"}, "was not found"),
        (400, {"type": "invalid_request_error", "message": "nope"}, "rejected the request"),
        (529, {"type": "overloaded_error", "message": "busy"}, "API error 529"),
    ],
)
def test_sdk_errors_become_extraction_errors(
    status: int, body: dict[str, str], message: str
) -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json={"type": "error", "error": body})

    client = Anthropic(
        api_key="test-key",  # pragma: allowlist secret
        max_retries=0,
        http_client=DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    with pytest.raises(ApiCallError, match=message):
        SDKTransport(client).send(request())


def _sse(events: list[dict[str, object]]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def test_sdk_transport_streams_the_request_as_built() -> None:
    sent: list[dict[str, object]] = []
    text = good_reading().model_dump_json()

    def handler(req: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(req.content))
        body = _sse(
            [
                {
                    "type": "message_start",
                    "message": {
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "model": FAST,
                        "content": [],
                        "stop_reason": None,
                        "stop_sequence": None,
                        "usage": {"input_tokens": 3000, "output_tokens": 1},
                    },
                },
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                },
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": text},
                },
                {"type": "content_block_stop", "index": 0},
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {"output_tokens": 900},
                },
                {"type": "message_stop"},
            ]
        )
        return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})

    client = Anthropic(
        api_key="test-key",  # pragma: allowlist secret
        max_retries=0,
        http_client=DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    result = SDKTransport(client).send(request())
    assert result.message.stop_reason == "end_turn"
    assert result.message.usage.output_tokens == 900
    body = sent[0]
    assert body["stream"] is True
    assert body["output_config"] == request().params()["output_config"]
    assert "temperature" not in body
