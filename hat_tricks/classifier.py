"""The vision check behind a mid-selfie claim.

A claim says the thief took the hat while the victim was taking a selfie for
their own steal. One Claude call looks at the victim's photo, and at the
thief's photo when there is one, and answers yes, no or unclear.

The call is behind SelfieClassifier so the tests use a fake and never reach the
network. open_classifier returns None when no API key is set, and the report
route then leaves the claim pending.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any, Literal, Protocol

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 512
TIMEOUT_SECONDS = 20.0
MAX_RETRIES = 1
VERDICTS: tuple[str, ...] = ("yes", "no", "unclear")

PROMPT = (
    "These photos come from a hat-stealing game. The first photo is a selfie "
    "someone took of a hat they had just stolen. The claim is that while they "
    "were taking it, another player took the {hat_name} off their head. "
    "{thief_photo_line}"
    "Answer whether the first photo shows the {hat_name} being taken from the "
    'person taking the selfie: "yes" when something in the photo shows the '
    'hat being taken, such as a hand on the hat or the hat part way off, "no" '
    'when the photo shows nothing of the sort, and "unclear" when you cannot '
    "tell. Give a short reason."
)
THIEF_PHOTO_LINE = "The second photo is the other player's own photo of that hat. "

VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class SelfieVerdict:
    verdict: Literal["yes", "no", "unclear"]
    reason: str


class SelfieClassifier(Protocol):
    def classify(
        self, *, victim_photo: bytes, thief_photo: bytes | None, hat_name: str
    ) -> SelfieVerdict:
        """Whether the victim's selfie shows the hat being taken from them.

        Raises whatever the API raises, and ValueError when the answer cannot
        be read. The caller decides what a failure means.
        """
        ...


def _image_block(jpeg: bytes) -> dict[str, Any]:
    import base64

    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/jpeg",
            "data": base64.standard_b64encode(jpeg).decode("ascii"),
        },
    }


class AnthropicSelfieClassifier:
    """One Claude call through the Anthropic SDK.

    The client is built on first use, as the GCS stores build theirs, so that
    constructing this needs no network and no credentials check.
    """

    def __init__(self, api_key: str, *, client: Any | None = None) -> None:
        self._api_key = api_key
        self._client = client

    def _anthropic(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(
                api_key=self._api_key,
                timeout=TIMEOUT_SECONDS,
                max_retries=MAX_RETRIES,
            )
        return self._client

    def classify(
        self, *, victim_photo: bytes, thief_photo: bytes | None, hat_name: str
    ) -> SelfieVerdict:
        content: list[dict[str, Any]] = [_image_block(victim_photo)]
        if thief_photo is not None:
            content.append(_image_block(thief_photo))
        content.append(
            {
                "type": "text",
                "text": PROMPT.format(
                    hat_name=hat_name,
                    thief_photo_line=THIEF_PHOTO_LINE if thief_photo is not None else "",
                ),
            }
        )

        response = self._anthropic().messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            # No thinking: the answer is one of three words and a short reason,
            # and reasoning tokens would eat the small max_tokens.
            thinking={"type": "between_tools"},
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": VERDICT_SCHEMA},
            },
            messages=[{"role": "user", "content": content}],
        )
        return _read_verdict(response)


def _read_verdict(response: Any) -> SelfieVerdict:
    if getattr(response, "stop_reason", None) == "refusal":
        raise ValueError("the classifier declined to answer")
    text = next((block.text for block in response.content if block.type == "text"), None)
    if text is None:
        raise ValueError("the classifier answered with no text")
    answer = json.loads(text)
    verdict = answer.get("verdict")
    if verdict not in VERDICTS:
        raise ValueError(f"not a verdict: {verdict!r}")
    reason = answer.get("reason")
    return SelfieVerdict(verdict=verdict, reason=reason if isinstance(reason, str) else "")


def open_classifier(api_key: str | None) -> SelfieClassifier | None:
    """The classifier, or None when ANTHROPIC_API_KEY is not set."""
    if not api_key:
        return None
    return AnthropicSelfieClassifier(api_key)
