"""The mid-selfie classifier, against a fake Anthropic client.

No test here reaches the network: every call goes to FakeAnthropic, which
records the request and returns whatever the test set.
"""

import base64
import json
from typing import Any

import pytest

from hat_tricks.classifier import (
    MAX_TOKENS,
    MODEL,
    AnthropicSelfieClassifier,
    SelfieVerdict,
    open_classifier,
)

VICTIM = b"victim-jpeg"
THIEF = b"thief-jpeg"


class FakeBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


class FakeResponse:
    def __init__(self, content: list[Any], stop_reason: str = "end_turn") -> None:
        self.content = content
        self.stop_reason = stop_reason


class FakeMessages:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeAnthropic:
    def __init__(self, response: Any) -> None:
        self.messages = FakeMessages(response)


def answered(verdict: str, reason: str = "a hand is on the hat") -> FakeAnthropic:
    return FakeAnthropic(
        FakeResponse([FakeBlock(json.dumps({"verdict": verdict, "reason": reason}))])
    )


def classify(client: FakeAnthropic, thief_photo: bytes | None = THIEF) -> SelfieVerdict:
    classifier = AnthropicSelfieClassifier("test-key", client=client)
    return classifier.classify(victim_photo=VICTIM, thief_photo=thief_photo, hat_name="Wizard hat")


def test_reads_every_verdict() -> None:
    for verdict in ("yes", "no", "unclear"):
        client = answered(verdict)
        assert classify(client) == SelfieVerdict(verdict=verdict, reason="a hand is on the hat")


def test_sends_both_photos_and_the_hat_name() -> None:
    client = answered("yes")

    classify(client)

    request = client.messages.calls[0]
    assert request["model"] == MODEL
    assert request["max_tokens"] == MAX_TOKENS
    content = request["messages"][0]["content"]
    images = [block for block in content if block["type"] == "image"]
    assert [block["source"]["data"] for block in images] == [
        base64.standard_b64encode(VICTIM).decode("ascii"),
        base64.standard_b64encode(THIEF).decode("ascii"),
    ]
    assert all(block["source"]["media_type"] == "image/jpeg" for block in images)
    text = next(block["text"] for block in content if block["type"] == "text")
    assert "Wizard hat" in text
    schema = request["output_config"]["format"]["schema"]
    assert schema["properties"]["verdict"]["enum"] == ["yes", "no", "unclear"]


def test_sends_only_the_victim_photo_when_there_is_no_thief_photo() -> None:
    client = answered("no")

    classify(client, thief_photo=None)

    content = client.messages.calls[0]["messages"][0]["content"]
    assert len([block for block in content if block["type"] == "image"]) == 1


def test_refuses_an_answer_it_cannot_read() -> None:
    for client in (
        FakeAnthropic(FakeResponse([FakeBlock("not json")])),
        FakeAnthropic(FakeResponse([FakeBlock(json.dumps({"verdict": "maybe"}))])),
        FakeAnthropic(FakeResponse([])),
        FakeAnthropic(FakeResponse([FakeBlock("{}")], stop_reason="refusal")),
    ):
        with pytest.raises(ValueError):
            classify(client)


def test_passes_an_api_failure_to_the_caller() -> None:
    with pytest.raises(RuntimeError):
        classify(FakeAnthropic(RuntimeError("network")))


def test_there_is_no_classifier_without_an_api_key() -> None:
    assert open_classifier(None) is None
    assert open_classifier("") is None
    assert isinstance(open_classifier("sk-test"), AnthropicSelfieClassifier)
