"""Online quality judge (sampled). Offline uses the signal the SimBackend already carries; with
an HTTP backend + ANTHROPIC_API_KEY it scores the response text; otherwise a cheap heuristic.
"""
from __future__ import annotations

import os

from .backend import Reply


def judge_quality(reply: Reply, query: str) -> float:
    if reply.error:
        return 0.0
    if reply.quality > 0:                 # SimBackend provides a ground-truth quality signal
        return reply.quality

    key = os.getenv("ANTHROPIC_API_KEY")
    if key and reply.text:
        try:
            import httpx

            prompt = (f"Rate the answer quality 0.0-1.0. Reply with only the number.\n\n"
                      f"Question: {query}\nAnswer: {reply.text}")
            r = httpx.post("https://api.anthropic.com/v1/messages",
                           headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                           json={"model": os.getenv("FF_JUDGE_MODEL", "claude-haiku-4-5-20251001"),
                                 "max_tokens": 8, "messages": [{"role": "user", "content": prompt}]},
                           timeout=20)
            r.raise_for_status()
            text = "".join(b.get("text", "") for b in r.json()["content"]
                           if b.get("type") == "text")
            return max(0.0, min(1.0, float(text.strip().split()[0])))
        except Exception:
            pass
    # heuristic fallback
    return 0.7 if reply.text else 0.0
