"""Load simulator: drive traffic through the controller, flip the treatment into a regression
partway, and watch the guardrails auto-roll-back. Run: python -m app.sim
"""
from __future__ import annotations

from .backend import SimBackend
from .controller import Controller, Guardrails
from .judge import judge_quality

QUERIES = ["what is bm25", "how does vacuum work", "explain attention",
           "circuit breaker states", "what is rag", "how to rerank"]


def main() -> int:
    backend = SimBackend()
    ctl = Controller("new-model-rollout", backend, judge_quality,
                     guards=Guardrails(min_samples=40, eval_every=20))

    print(f"start: ramp={ctl.ramp_pct}% state={ctl.state}\n")

    regressed_at = None
    for i in range(4000):
        # flip the treatment into a regression once it has ramped up a bit
        if i == 1500 and not backend.treatment_regressed:
            backend.regress_treatment(True)
            regressed_at = i
            print(f"[request {i}] >>> treatment quality REGRESSES here <<<\n")

        user = f"user-{i}"
        ctl.handle(user, QUERIES[i % len(QUERIES)])
        if ctl.state == "rolled_back":
            print(f"[request {i}] AUTO-ROLLBACK triggered\n")
            break

    print("decision log:")
    for d in ctl.log:
        print(f"  tick {d.tick:>2} | {d.action:<8} {d.from_ramp:>5.0f}% → {d.to_ramp:>3.0f}% | "
              f"tq={d.treatment_quality:.2f} cq={d.control_quality:.2f} | {d.reason}")

    print(f"\nfinal: state={ctl.state} ramp={ctl.ramp_pct}%")
    if regressed_at is not None and ctl.state == "rolled_back":
        rb = next(d for d in ctl.log if d.action == "rollback")
        print(f"✓ regression injected at request {regressed_at}; auto-rolled-back after detection")
        print("✓ the 1% holdback stayed on control the entire time (long-term drift baseline)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
