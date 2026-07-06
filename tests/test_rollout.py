import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.backend import SimBackend
from app.bucketing import Variant, assign, bucket_of
from app.controller import Controller, Guardrails
from app.cusum import CusumDetector
from app.judge import LLMJudge, sim_judge


# --- bucketing ---

def test_bucketing_is_sticky():
    a = assign("f", "user-42", ramp_pct=50)
    b = assign("f", "user-42", ramp_pct=50)
    assert a == b


def test_holdback_slice_never_treatment():
    # find a user in the holdback slice (<1%) and confirm it's never treatment
    holdback_user = next(u for u in (f"u{i}" for i in range(100000))
                         if bucket_of("f", u) < 1.0)
    assert assign("f", holdback_user, ramp_pct=100) == Variant.HOLDBACK


def test_ramp_increases_treatment_share():
    users = [f"user-{i}" for i in range(2000)]
    share = lambda pct: sum(assign("f", u, pct) == Variant.TREATMENT for u in users)
    assert share(5) < share(50) < share(100)


# --- cusum ---

def test_cusum_stable_no_alarm():
    d = CusumDetector(reference=0.9)
    assert not any(d.update(0.9 + (i % 3 - 1) * 0.02) for i in range(50))


def test_cusum_detects_sustained_drop():
    d = CusumDetector(reference=0.9)
    fired = any(d.update(0.5) for _ in range(5))
    assert fired


def test_cusum_drains_on_recovery():
    d = CusumDetector(reference=0.9, h=0.5)
    d.update(0.6)                      # small bump
    for _ in range(5):
        d.update(0.95)                 # recovery
    assert d.s == 0.0


# --- controller ---

_QUERIES = ["what is bm25", "how does vacuum work", "explain attention",
            "circuit breaker states", "what is rag", "how to rerank"]


def _drive(ctl, n, start=0):
    # varied queries so quality has realistic variance (a single repeated query is degenerate)
    for i in range(start, start + n):
        ctl.handle(f"user-{i}", _QUERIES[i % len(_QUERIES)])


def test_healthy_treatment_ramps_to_full():
    ctl = Controller("f", SimBackend(), sim_judge,
                     guards=Guardrails(min_samples=30, eval_every=15))
    _drive(ctl, 3000)
    assert ctl.state == "full"
    assert ctl.ramp_pct == 100.0


def test_regression_triggers_rollback():
    backend = SimBackend()
    ctl = Controller("f", backend, sim_judge,
                     guards=Guardrails(min_samples=30, eval_every=15))
    _drive(ctl, 2500)                  # ramp up healthy
    assert ctl.state in ("full", "ramping")
    backend.regress_treatment(True)
    _drive(ctl, 1500, start=2500)      # now it should roll back
    assert ctl.state == "rolled_back"
    assert ctl.ramp_pct == 0.0
    assert any(d.action == "rollback" for d in ctl.log)


def test_rolled_back_routes_no_treatment():
    backend = SimBackend()
    ctl = Controller("f", backend, sim_judge,
                     guards=Guardrails(min_samples=30, eval_every=15))
    _drive(ctl, 2000)
    backend.regress_treatment(True)
    _drive(ctl, 2000, start=2000)
    # after rollback, no user is routed to treatment
    routed = {ctl.handle(f"late-{i}", "q")["variant"] for i in range(200)}
    assert "treatment" not in routed


# --- judge (offline: parsing + failure behavior, no API calls) ---

def test_judge_error_reply_scores_zero():
    from app.backend import Reply
    j = LLMJudge()
    assert j(Reply("", 0, 0, 0, error=True), "q") == 0.0


def test_route_record_split_matches_handle():
    # the wave driver's route()+record() path must behave like handle()
    backend = SimBackend()
    ctl = Controller("f", backend, sim_judge,
                     guards=Guardrails(min_samples=30, eval_every=15))
    for i in range(600):
        user = f"user-{i}"
        v = ctl.route(user)
        reply = backend.infer(v, _QUERIES[i % len(_QUERIES)])
        ctl.record(v, reply, sim_judge(reply, ""))
    assert ctl.treatment_count > 0
    assert ctl.state in ("ramping", "full")
