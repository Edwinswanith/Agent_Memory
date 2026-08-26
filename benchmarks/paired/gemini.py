"""Gemini task-model adapter for the live paired evaluation."""

from __future__ import annotations

import importlib
import json
import time
from typing import Any

from benchmarks.market.dataset import TaskCase
from benchmarks.paired.config import PairedConfig
from benchmarks.paired.contexts import ContextPacket
from benchmarks.paired.model import ModelAnswer


class GeminiResponseError(RuntimeError):
    """Raised when Gemini does not return the frozen response contract."""


class GeminiTaskModel:
    def __init__(self, api_key: str, config: PairedConfig) -> None:
        genai = importlib.import_module("google.genai")
        types = importlib.import_module("google.genai.types")
        retry = types.HttpRetryOptions(attempts=config.retry_attempts)
        options = types.HttpOptions(timeout=config.latency_limit_ms, retry_options=retry)
        self._client = genai.Client(api_key=api_key, http_options=options)
        self._types = types
        self._config = config
        self._last_call_finished = 0.0
        self.model_id = config.model

    def _rate_limit(self) -> None:
        elapsed_ms = (time.perf_counter() - self._last_call_finished) * 1000
        wait_ms = self._config.minimum_inter_call_ms - elapsed_ms
        if self._last_call_finished and wait_ms > 0:
            time.sleep(wait_ms / 1000)

    def complete(
        self,
        case: TaskCase,
        context: ContextPacket,
        *,
        system_prompt: str,
        task_prompt: str,
        config: PairedConfig,
    ) -> ModelAnswer:
        del case, context
        if config != self._config:
            raise GeminiResponseError("live model received a different frozen configuration")
        self._rate_limit()
        started = time.perf_counter()
        try:
            response = self._client.models.generate_content(
                model=config.model,
                contents=task_prompt,
                config=self._types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=config.temperature,
                    seed=config.model_seed,
                    max_output_tokens=config.max_output_tokens,
                    response_mime_type="application/json",
                    response_json_schema={
                        "additionalProperties": False,
                        "properties": {
                            "abstain": {"type": "boolean"},
                            "answer": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                            "evidence_ids": {
                                "items": {"type": "string"},
                                "type": "array",
                            },
                        },
                        "required": ["answer", "abstain", "evidence_ids"],
                        "type": "object",
                    },
                ),
            )
        finally:
            self._last_call_finished = time.perf_counter()
        latency_ms = (self._last_call_finished - started) * 1000
        text = response.text
        if not isinstance(text, str):
            raise GeminiResponseError("Gemini response has no text")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as error:
            raise GeminiResponseError("Gemini response is not JSON") from error
        if not isinstance(payload, dict):
            raise GeminiResponseError("Gemini response must be an object")
        answer = payload.get("answer")
        abstain = payload.get("abstain")
        evidence_ids = payload.get("evidence_ids")
        if answer is not None and not isinstance(answer, str):
            raise GeminiResponseError("Gemini answer must be a string or null")
        if not isinstance(abstain, bool):
            raise GeminiResponseError("Gemini abstain must be boolean")
        if not isinstance(evidence_ids, list) or any(
            not isinstance(item, str) for item in evidence_ids
        ):
            raise GeminiResponseError("Gemini evidence_ids must be strings")
        usage: Any = response.usage_metadata
        return ModelAnswer(
            answer=answer,
            abstain=abstain,
            evidence_ids=tuple(evidence_ids),
            input_tokens=int(getattr(usage, "prompt_token_count", 0) or 0),
            cached_input_tokens=int(getattr(usage, "cached_content_token_count", 0) or 0),
            output_tokens=int(getattr(usage, "candidates_token_count", 0) or 0),
            thinking_tokens=int(getattr(usage, "thoughts_token_count", 0) or 0),
            total_tokens=int(getattr(usage, "total_token_count", 0) or 0),
            provider_latency_ms=round(latency_ms, 3),
            raw_response=text,
        )
