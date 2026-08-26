#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Custom langextract provider that routes inference through the local PolyLLM HTTP shim (127.0.0.1:8765 /chat). Lets OBSERVER's extract_entities.py run grounded extraction on PolyLLM's free provider pool (groq/cerebras/nvidia/gemini) instead of a paid OpenAI key. Registered for model_id "polyllm" / "polyllm-<tier>".
# @jarvis-warning: Loopback-only by design (no auth). The PolyLLM shim must be running (Scripts/start_http_shim.sh). Returns raw text (content) — langextract does its own fence-JSON parse, so keep json_mode False and let extract_entities pass fence_output=True. Do not add schema constraints here (provider pool has no controlled-generation guarantee).
# @jarvis-why: User has no funded OpenAI API quota (429 insufficient_quota) and langextract has no native Claude support; PolyLLM shim gives a free local OpenAI-style backend. langextract integration cycle 2026-05-30.
# @jarvis-verify: import this module before lx.extract; call extract_entities.py with --model polyllm-fast.
"""langextract provider → PolyLLM HTTP shim.

Model-id grammar:
  polyllm            → default tier (OBSERVER_EXTRACT_TIER or 'fast')
  polyllm-fast       → tier 'fast'    (groq llama-3.3-70b, …)
  polyllm-reasoning  → tier 'reasoning'
  ...any PolyLLM tier after the dash.

Endpoint override: POLYLLM_ENDPOINT (default http://127.0.0.1:8765).
"""
from __future__ import annotations

import dataclasses
import os
from typing import Any, Iterator, Sequence

import requests

from langextract.core import base_model
from langextract.core import exceptions
from langextract.core import schema
from langextract.core import types as core_types
from langextract.providers import router

_DEFAULT_ENDPOINT = "http://127.0.0.1:8765"
_DEFAULT_TIER = os.environ.get("OBSERVER_EXTRACT_TIER", "fast")
_DEFAULT_TIMEOUT = 120


@router.register(r"^polyllm", priority=20)
@dataclasses.dataclass(init=False)
class PolyLLMLanguageModel(base_model.BaseLanguageModel):
    """Routes langextract inference through the PolyLLM loopback shim."""

    model_id: str = "polyllm"
    tier: str | None = None
    endpoint: str = _DEFAULT_ENDPOINT
    temperature: float = 0.1
    max_tokens: int = 4096
    timeout: int = _DEFAULT_TIMEOUT

    def __init__(
        self,
        model_id: str = "polyllm",
        tier: str | None = None,
        endpoint: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        timeout: int = _DEFAULT_TIMEOUT,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            constraint=schema.Constraint(constraint_type=schema.ConstraintType.NONE)
        )
        self.model_id = model_id
        # tier precedence: explicit arg > "polyllm-<tier>" suffix > env default
        suffix = model_id.split("-", 1)[1] if "-" in model_id else None
        self.tier = tier or suffix or _DEFAULT_TIER
        self.endpoint = (endpoint or os.environ.get("POLYLLM_ENDPOINT") or _DEFAULT_ENDPOINT).rstrip("/")
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

    @classmethod
    def get_schema_class(cls) -> type[schema.BaseSchema] | None:
        return None  # no controlled-generation; rely on fence_output parsing

    def infer(
        self, batch_prompts: Sequence[str], **kwargs: Any
    ) -> Iterator[Sequence[core_types.ScoredOutput]]:
        temp = kwargs.get("temperature", self.temperature)
        max_tokens = kwargs.get("max_output_tokens") or kwargs.get("max_tokens") or self.max_tokens
        for prompt in batch_prompts:
            body = {
                "messages": [{"role": "user", "content": prompt}],
                "tier": self.tier,
                "json_mode": False,  # langextract parses its own fenced JSON
                "temperature": temp,
                "max_tokens": int(max_tokens),
                "caller": "observer-extract",
            }
            try:
                resp = requests.post(f"{self.endpoint}/chat", json=body, timeout=self.timeout)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:  # noqa: BLE001
                raise exceptions.InferenceRuntimeError(
                    f"PolyLLM shim error: {e}", original=e, provider="PolyLLM"
                ) from e
            if isinstance(data, dict) and data.get("error"):
                raise exceptions.InferenceRuntimeError(
                    f"PolyLLM no provider: {data.get('message', data['error'])}",
                    provider="PolyLLM",
                )
            output = (data or {}).get("content", "")
            yield [core_types.ScoredOutput(score=1.0, output=output)]
