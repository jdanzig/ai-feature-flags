"""Anthropic Messages client. Returns text + usage + wall latency so the flag system can
record real latency/cost per request. Drops `temperature` and retries on models that reject
it as deprecated (Opus 4.8 does; Haiku doesn't)."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

URL = "https://api.anthropic.com/v1/messages"

# $/MTok (input, output) — for turning usage into real request cost
PRICES = {
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    "claude-opus-4-8": (5.00, 25.00),
}


@dataclass
class LLMResult:
    text: str
    latency_ms: float
    cost_usd: float
    error: bool


def complete(model: str, user: str, system: str | None = None, max_tokens: int = 512,
             temperature: float | None = 0.0) -> LLMResult:
    import httpx

    body: dict = {"model": model, "max_tokens": max_tokens,
                  "messages": [{"role": "user", "content": user}]}
    if system:
        body["system"] = system
    if temperature is not None:
        body["temperature"] = temperature
    headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"}

    t0 = time.perf_counter()
    for _ in range(2):
        try:
            r = httpx.post(URL, headers=headers, json=body, timeout=90)
        except httpx.HTTPError:
            return LLMResult("", (time.perf_counter() - t0) * 1000, 0.0, True)
        if r.status_code == 400 and "temperature" in r.text and "deprecated" in r.text:
            body.pop("temperature", None)
            continue
        if r.status_code != 200:
            return LLMResult("", (time.perf_counter() - t0) * 1000, 0.0, True)
        d = r.json()
        text = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text").strip()
        pin, pout = PRICES.get(model, (1.0, 5.0))
        u = d.get("usage", {})
        cost = (u.get("input_tokens", 0) * pin + u.get("output_tokens", 0) * pout) / 1e6
        return LLMResult(text, (time.perf_counter() - t0) * 1000, cost, False)
    return LLMResult("", (time.perf_counter() - t0) * 1000, 0.0, True)
