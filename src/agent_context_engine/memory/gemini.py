"""Gemini embedding adapter implemented with the Python standard library."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any
from urllib.request import Request, urlopen

_MODEL_PATTERN = re.compile(r"[A-Za-z0-9._-]+\Z")


class GeminiEmbeddingProvider:
    """Create asymmetric retrieval vectors with the Gemini embedContent API."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-embedding-2",
        dimensions: int = 768,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("api_key must not be empty")
        if not isinstance(model, str) or _MODEL_PATTERN.fullmatch(model) is None:
            raise ValueError("model contains unsupported characters")
        if not isinstance(dimensions, int) or isinstance(dimensions, bool) or dimensions <= 0:
            raise ValueError("dimensions must be a positive integer")
        if not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._api_key = api_key
        self.model_id = model
        self.dimensions = dimensions
        self._timeout_seconds = float(timeout_seconds)

    def embed_document(self, text: str) -> Sequence[float]:
        """Embed stored evidence using Gemini's asymmetric document format."""

        if self.model_id == "gemini-embedding-001":
            return self._embed(text, task_type="RETRIEVAL_DOCUMENT")
        return self._embed(f"title: none | text: {text}")

    def embed_query(self, text: str) -> Sequence[float]:
        """Embed a question using Gemini's asymmetric question-answering format."""

        if self.model_id == "gemini-embedding-001":
            return self._embed(text, task_type="QUESTION_ANSWERING")
        return self._embed(f"task: question answering | query: {text}")

    def _embed(self, text: str, *, task_type: str | None = None) -> tuple[float, ...]:
        payload: dict[str, object] = {
            "content": {"parts": [{"text": text}]},
            "output_dimensionality": self.dimensions,
        }
        if task_type is not None:
            payload["taskType"] = task_type
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_id}:embedContent",
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
            method="POST",
        )
        with urlopen(request, timeout=self._timeout_seconds) as response:  # nosec B310
            response_payload: Any = json.loads(response.read())
        try:
            values = response_payload["embedding"]["values"]
        except (KeyError, TypeError):
            raise ValueError("Gemini returned an invalid embedding response") from None
        if not isinstance(values, list) or len(values) != self.dimensions:
            raise ValueError("Gemini returned an unexpected embedding dimension")
        try:
            return tuple(float(value) for value in values)
        except (TypeError, ValueError):
            raise ValueError("Gemini returned non-numeric embedding values") from None
