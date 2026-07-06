"""Online quality judge — the rollout monitor's measurement instrument.

LLMJudge scores live answers 0-1 against a pinned rubric with a pinned model (a judge is an
instrument: version it, don't drift it). It fails LOUDLY — a judge error raises rather than
returning a made-up constant, because a silent fallback would feed the change detector a flat
line and mask a real outage. `validate_judge` measures the judge against human-labeled answers
before it's trusted to trigger rollbacks.

sim_judge is the no-key path: SimBackend replies carry a scripted quality signal.
"""
from __future__ import annotations

import os
import re

from .backend import Reply

JUDGE_PROMPT_VERSION = "v3"
RUBRIC = """You are scoring one answer from a growth-analytics assistant.

First decide: is the answer factually CORRECT or WRONG?
- WRONG or misleading (even if confident and detailed): score 0.0-0.2. Confident nonsense is
  the worst outcome, never give it 0.3+.
- CORRECT and complete, with the key caveat/assumption a competent analyst needs: 0.9-1.0
- CORRECT but shallow or terse — right answer, missing the caveat/nuance a competent analyst
  needs. A bare formula or one-liner that is factually right belongs here, NOT in wrong: 0.6-0.7
- Not wrong but useless — vague, evasive, or a bare yes/no where the reasoning is the point: 0.3-0.4

Reply with ONLY the number.

Question: {query}
Answer: {answer}"""


class JudgeError(RuntimeError):
    pass


class LLMJudge:
    def __init__(self, model: str | None = None):
        self.model = model or os.getenv("FF_JUDGE_MODEL", "claude-haiku-4-5-20251001")

    def __call__(self, reply: Reply, query: str) -> float:
        if reply.error:
            return 0.0                      # a failed request IS quality zero for the user
        from .llm import complete

        r = complete(self.model, RUBRIC.format(query=query, answer=reply.text),
                     max_tokens=8, temperature=0.0)
        if r.error:
            raise JudgeError("judge call failed — refusing to invent a score")
        m = re.search(r"(\d*\.?\d+)", r.text)
        if not m:
            raise JudgeError(f"unparseable judge output: {r.text!r}")
        return max(0.0, min(1.0, float(m.group(1))))


def sim_judge(reply: Reply, query: str) -> float:
    """SimBackend replies carry a scripted quality signal (offline demo path)."""
    return 0.0 if reply.error else reply.quality


def validate_judge(labeled: list[dict], judge: LLMJudge | None = None) -> dict:
    """Measure the judge against human labels: [{query, answer, human_score}].
    Reports MAE and pass/fail agreement at the 0.6 line (the guardrail's operating region)."""
    judge = judge or LLMJudge()
    rows, abs_err, agree = [], 0.0, 0
    for item in labeled:
        got = judge(Reply(item["answer"], 0.0, 0.0, 0.0, False), item["query"])
        abs_err += abs(got - item["human_score"])
        agree += (got >= 0.6) == (item["human_score"] >= 0.6)
        rows.append({"query": item["query"][:40], "human": item["human_score"], "judge": got})
    n = len(labeled)
    return {"n": n, "mae": round(abs_err / n, 3), "agreement": round(agree / n, 3),
            "model": judge.model, "prompt_version": JUDGE_PROMPT_VERSION, "rows": rows}
