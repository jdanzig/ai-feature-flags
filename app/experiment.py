"""The measurement harness: drive real traffic through the rollout controller and measure it.

Two experiment shapes, both with REAL model calls end to end (answers + judge):

  regression run  control = FULL prompt, treatment = TERSE prompt (the token-saving change an
                  engineer would actually ship). Nothing is scripted — if the monitor rolls back,
                  it's because the judge measured real answers getting worse.
                  Metric: DETECTION LATENCY = treatment requests served before rollback
                  (= how many users the bad config reached).

  A/A run         treatment IS control (identical config). The monitor must ramp to 100% with
                  zero rollbacks — the false-alarm test. A monitor that trips on noise gets
                  turned off by the team; this run is what makes the guardrails trustworthy.

Traffic is a bundled pool of growth-analytics questions; users are synthetic ids so sticky
bucketing behaves like production. Backend + judge calls for a wave of requests run concurrently
(the control loop itself stays ordered — waves align with `eval_every`).
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor

from .backend import LLMBackend
from .bucketing import Variant
from .controller import Controller, Guardrails
from .judge import LLMJudge
from .prompts import FULL, TERSE

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.getenv("FF_TARGET_MODEL", "claude-haiku-4-5-20251001")

# Real-traffic guardrail config: smaller windows than the sim so a run is affordable, but the
# same structure. eval_every == wave size, so ramp decisions land between waves.
REAL_GUARDS = Guardrails(quality_drop=0.10, latency_mult=2.5, cost_mult=2.5,
                         error_increase=0.10, min_samples=12, eval_every=6)
REAL_RAMP = (10.0, 50.0, 100.0)


def load_questions() -> list[str]:
    with open(os.path.join(HERE, "data", "questions.json"), encoding="utf-8") as f:
        return json.load(f)


def _drive(ctrl: Controller, questions: list[str], max_requests: int, seed: str,
           workers: int = 12) -> dict:
    """Stream requests through the controller in waves until rollback, or budget exhausted."""
    import random

    judge = ctrl.judge
    backend = ctrl.backend
    wave = ctrl.guards.eval_every
    served = 0
    # reshuffle the pool each cycle — otherwise sticky users re-ask the exact same questions
    # every cycle and a question the judge happens to score low becomes a repeating fixed
    # effect on one arm (a load-generator artifact real traffic doesn't have)
    rng = random.Random(seed)
    order = list(range(len(questions)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while served < max_requests and ctrl.state != "rolled_back":
            batch = []
            for i in range(wave):
                n = served + i
                if n % len(questions) == 0:
                    rng.shuffle(order)
                user = f"{seed}-user-{n % 97}"          # 97 recurring users → sticky buckets
                batch.append((user, questions[order[n % len(questions)]], ctrl.route(user)))

            def call(item):
                _, query, variant = item
                reply = backend.infer(variant, query)
                return variant, reply, judge(reply, query)

            for variant, reply, quality in pool.map(call, batch):
                ctrl.record(variant, reply, quality)
            served += wave

    treat = ctrl.metrics[Variant.TREATMENT].aggregate()
    control = ctrl.metrics[Variant.CONTROL].aggregate()
    return {
        "state": ctrl.state, "ramp_pct": ctrl.ramp_pct, "requests_served": served,
        "treatment_requests": ctrl.treatment_count,
        "treatment_quality": round(treat.quality, 3), "control_quality": round(control.quality, 3),
        "treatment_cost_usd": round(treat.cost_usd, 5), "control_cost_usd": round(control.cost_usd, 5),
        "decisions": [vars(d) for d in ctrl.log],
    }


def run_once(kind: str, questions: list[str], seed: str, max_requests: int = 260) -> dict:
    """kind: 'regression' (treatment = terse prompt) or 'aa' (treatment identical to control)."""
    treatment_prompt = TERSE if kind == "regression" else FULL
    backend = LLMBackend(control=(MODEL, FULL), treatment=(MODEL, treatment_prompt))
    ctrl = Controller(flag=f"assistant-prompt-{seed}", backend=backend, judge=LLMJudge(),
                      ramp_schedule=REAL_RAMP, guards=REAL_GUARDS)
    out = _drive(ctrl, questions, max_requests, seed)
    out["kind"] = kind
    out["detected"] = out["state"] == "rolled_back"
    # detection latency = treatment users exposed before the rollback fired
    out["detection_latency"] = out["treatment_requests"] if out["detected"] else None
    return out


def run_suite(n_regression: int = 5, n_aa: int = 3) -> dict:
    questions = load_questions()
    runs = []
    for i in range(n_regression):
        r = run_once("regression", questions, seed=f"reg{i}")
        print(f"regression run {i}: state={r['state']} after {r['requests_served']} requests, "
              f"detection_latency={r['detection_latency']} "
              f"(tq={r['treatment_quality']} cq={r['control_quality']})", flush=True)
        runs.append(r)
    for i in range(n_aa):
        r = run_once("aa", questions, seed=f"aa{i}")
        print(f"A/A run {i}: state={r['state']} ramp={r['ramp_pct']}% after "
              f"{r['requests_served']} requests "
              f"(tq={r['treatment_quality']} cq={r['control_quality']})", flush=True)
        runs.append(r)

    reg = [r for r in runs if r["kind"] == "regression"]
    aa = [r for r in runs if r["kind"] == "aa"]
    lat = [r["detection_latency"] for r in reg if r["detected"]]
    summary = {
        "regression_runs": len(reg),
        "regressions_detected": sum(r["detected"] for r in reg),
        "detection_latency_treatment_requests": lat,
        "aa_runs": len(aa),
        "aa_false_alarms": sum(r["detected"] for r in aa),
        "aa_reached_full": sum(r["state"] == "full" for r in aa),
        "total_cost_usd": None,   # filled by caller from run data if wanted
    }
    return {"summary": summary, "runs": runs}


if __name__ == "__main__":
    result = run_suite()
    with open(os.path.join(HERE, "experiment_report.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result["summary"], indent=1))
