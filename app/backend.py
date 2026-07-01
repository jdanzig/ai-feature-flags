"""Variant backends the flag system sits in front of.

SimBackend is the offline default: a control variant with stable quality, and a treatment
variant that can be flipped into a regression to demonstrate auto-rollback. HttpBackend points
at any two external HTTP endpoints (control vs treatment) via URLs.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .bucketing import Variant


@dataclass
class Reply:
    text: str
    quality: float
    latency_ms: float
    cost_usd: float
    error: bool


def _jitter(seed: str, lo: float, hi: float) -> float:
    h = int.from_bytes(hashlib.blake2b(seed.encode(), digest_size=4).digest(), "big")
    return lo + (h % 1000) / 1000.0 * (hi - lo)


class SimBackend:
    def __init__(self):
        self.treatment_regressed = False

    def regress_treatment(self, on: bool = True) -> None:
        self.treatment_regressed = on

    def infer(self, variant: Variant, query: str) -> Reply:
        seed = f"{variant}:{query}"
        if variant == Variant.TREATMENT and self.treatment_regressed:
            # worse quality, higher latency, more errors, pricier model
            return Reply(text=f"[t2] {query[::-1]}", quality=_jitter(seed, 0.35, 0.6),
                         latency_ms=_jitter(seed, 400, 900),
                         cost_usd=_jitter(seed, 0.004, 0.008),
                         error=_jitter(seed + "e", 0, 1) < 0.08)
        # healthy control, and healthy treatment before regression
        return Reply(text=f"answer to {query}", quality=_jitter(seed, 0.82, 0.95),
                     latency_ms=_jitter(seed, 150, 320),
                     cost_usd=_jitter(seed, 0.001, 0.003),
                     error=_jitter(seed + "e", 0, 1) < 0.01)


class HttpBackend:
    """Routes control/treatment to real endpoints. quality is filled in by the online judge."""

    def __init__(self, control_url: str, treatment_url: str):
        self.urls = {Variant.CONTROL: control_url, Variant.HOLDBACK: control_url,
                     Variant.TREATMENT: treatment_url}

    def infer(self, variant: Variant, query: str) -> Reply:
        import time

        import httpx

        t0 = time.time()
        try:
            r = httpx.post(self.urls[variant], json={"question": query}, timeout=60)
            latency = (time.time() - t0) * 1000
            r.raise_for_status()
            data = r.json()
            return Reply(text=data.get("answer", ""), quality=0.0, latency_ms=latency,
                         cost_usd=float(data.get("cost_usd", 0.0)), error=False)
        except Exception:
            return Reply(text="", quality=0.0, latency_ms=(time.time() - t0) * 1000,
                         cost_usd=0.0, error=True)
