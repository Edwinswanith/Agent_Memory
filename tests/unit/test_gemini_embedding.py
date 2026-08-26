from __future__ import annotations

import json
from types import TracebackType
from urllib.request import Request

import pytest

import agent_context_engine.memory.gemini as gemini_module
from agent_context_engine import GeminiEmbeddingProvider


class _Response:
    def __init__(self, values: list[float]) -> None:
        self._values = values

    def __enter__(self) -> _Response:
        return self

    def __exit__(
        self,
        error_type: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        del error_type, error, traceback

    def read(self) -> bytes:
        return json.dumps({"embedding": {"values": self._values}}).encode()


def test_gemini_provider_uses_asymmetric_prompts_without_leaking_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[Request] = []

    def respond(request: Request, *, timeout: float) -> _Response:
        assert timeout == 7.0
        requests.append(request)
        return _Response([1.0, 0.0, 0.0, 0.0])

    monkeypatch.setattr(gemini_module, "urlopen", respond)
    provider = GeminiEmbeddingProvider("secret-test-key", dimensions=4, timeout_seconds=7)

    assert provider.embed_document("Ada avoids peanuts") == (1.0, 0.0, 0.0, 0.0)
    assert provider.embed_query("food restrictions") == (1.0, 0.0, 0.0, 0.0)

    payloads = [json.loads(request.data or b"{}") for request in requests]
    texts = [payload["content"]["parts"][0]["text"] for payload in payloads]
    assert texts == [
        "title: none | text: Ada avoids peanuts",
        "task: question answering | query: food restrictions",
    ]
    assert all("secret-test-key" not in repr(request) for request in requests)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"api_key": ""}, "api_key"),
        ({"api_key": "key", "model": "../bad"}, "model"),
        ({"api_key": "key", "dimensions": 0}, "dimensions"),
    ],
)
def test_gemini_provider_rejects_invalid_configuration(
    kwargs: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        GeminiEmbeddingProvider(**kwargs)  # type: ignore[arg-type]
