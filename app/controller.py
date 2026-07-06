"""Progressive-rollout controller with automatic multi-metric rollback.

Routes each request to a variant (sticky bucketing + 1% holdback), records quality/latency/cost/
error into rolling windows, and every `eval_every` treatment samples decides whether to advance
the ramp (5→25→50→100) or roll back. Rollback fires if ANY guardrail breaches:
  quality (CUSUM change detection), latency, cost, or error rate — each vs the control baseline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .backend import Reply
from .bucketing import Variant, assign
from .cusum import CusumDetector
from .metrics import RollingMetrics, Sample


@dataclass
class Guardrails:
    quality_drop: float = 0.10       # abs quality below control
    latency_mult: float = 1.5        # treatment latency vs control
    cost_mult: float = 1.5
    error_increase: float = 0.05     # abs error-rate increase vs control
    min_samples: int = 40            # per-variant before acting
    eval_every: int = 20
    # CUSUM calibration — set from the judge's MEASURED score distribution (bootstrap over
    # eval/score_distributions.json), not hope. k (slack) must absorb a normal single-sample dip
    # (a healthy answer judged 0.6-0.7 vs a ~0.85 reference) or identical variants false-alarm;
    # h is the accumulated-evidence bar. At k=0.15/h=0.9: bootstrap false-alarm 0.03%/60 samples,
    # p90 detection delay 11 samples on the real terse-prompt score distribution.
    cusum_k: float = 0.15
    cusum_h: float = 0.9


@dataclass
class Decision:
    tick: int
    action: str                      # ramp | rollback | hold | full
    from_ramp: float
    to_ramp: float
    reason: str
    treatment_quality: float
    control_quality: float


@dataclass
class Controller:
    flag: str
    backend: object
    judge: Callable[[Reply, str], float]
    ramp_schedule: tuple[float, ...] = (5.0, 25.0, 50.0, 100.0)
    holdback_pct: float = 1.0
    guards: Guardrails = field(default_factory=Guardrails)

    def __post_init__(self):
        self.ramp_idx = 0
        self.ramp_pct = self.ramp_schedule[0]
        self.state = "ramping"           # ramping | full | rolled_back
        self.metrics = {v: RollingMetrics() for v in Variant}
        self.cusum = CusumDetector(reference=0.9, k=self.guards.cusum_k, h=self.guards.cusum_h)
        self._cusum_alarm = False
        self.treatment_count = 0
        self.tick = 0
        self.log: list[Decision] = []

    # --- request path ---
    def route(self, user_id: str) -> Variant:
        return assign(self.flag, user_id, self.ramp_pct if self.state != "rolled_back" else 0.0,
                      self.holdback_pct)

    def record(self, variant: Variant, reply: Reply, quality: float) -> None:
        """Ingest one judged result. Split from route() so callers can run the backend/judge
        calls concurrently and feed results back in — the control loop itself stays ordered."""
        self.metrics[variant].record(
            Sample(quality, reply.latency_ms, reply.cost_usd, reply.error))
        if variant == Variant.TREATMENT:
            self.treatment_count += 1
            ctrl = self.metrics[Variant.CONTROL].aggregate()
            # don't feed the change detector until the control reference is stable — early
            # samples against a noisy reference latch false alarms
            if ctrl.n >= self.guards.min_samples:
                self.cusum.reference = ctrl.quality
                if self.cusum.update(quality):
                    self._cusum_alarm = True
            if self.treatment_count % self.guards.eval_every == 0:
                self.evaluate()

    def handle(self, user_id: str, query: str) -> dict:
        variant = self.route(user_id)
        reply: Reply = self.backend.infer(variant, query)
        quality = self.judge(reply, query)
        self.record(variant, reply, quality)
        return {"variant": variant.value, "text": reply.text, "quality": round(quality, 3),
                "ramp_pct": self.ramp_pct, "state": self.state}

    # --- control loop ---
    def evaluate(self) -> None:
        # keep monitoring at full rollout too — a regression after launch must still roll back;
        # only a completed rollback stops evaluation.
        if self.state == "rolled_back":
            return
        self.tick += 1
        ctrl = self.metrics[Variant.CONTROL].aggregate()
        treat = self.metrics[Variant.TREATMENT].aggregate()
        if treat.n < self.guards.min_samples or ctrl.n < self.guards.min_samples:
            return

        reasons: list[str] = []
        if self._cusum_alarm or treat.quality < ctrl.quality - self.guards.quality_drop:
            reasons.append(f"quality regression (treatment {treat.quality:.2f} vs "
                           f"control {ctrl.quality:.2f}, CUSUM alarm={self._cusum_alarm})")
        if ctrl.latency_ms and treat.latency_ms > ctrl.latency_ms * self.guards.latency_mult:
            reasons.append(f"latency spike ({treat.latency_ms:.0f}ms vs {ctrl.latency_ms:.0f}ms)")
        if ctrl.cost_usd and treat.cost_usd > ctrl.cost_usd * self.guards.cost_mult:
            reasons.append(f"cost spike ({treat.cost_usd:.4f} vs {ctrl.cost_usd:.4f})")
        if treat.error_rate > ctrl.error_rate + self.guards.error_increase:
            reasons.append(f"error-rate spike ({treat.error_rate:.2f} vs {ctrl.error_rate:.2f})")

        if reasons:
            self._rollback("; ".join(reasons), treat.quality, ctrl.quality)
        elif self.state == "ramping":
            self._advance(treat.quality, ctrl.quality)

    def _advance(self, tq: float, cq: float) -> None:
        prev = self.ramp_pct
        if self.ramp_idx < len(self.ramp_schedule) - 1:
            self.ramp_idx += 1
            self.ramp_pct = self.ramp_schedule[self.ramp_idx]
            action = "full" if self.ramp_pct >= 100 else "ramp"
            if self.ramp_pct >= 100:
                self.state = "full"
            self.log.append(Decision(self.tick, action, prev, self.ramp_pct,
                                     "healthy — advancing", tq, cq))

    def _rollback(self, reason: str, tq: float, cq: float) -> None:
        prev = self.ramp_pct
        self.ramp_pct = 0.0
        self.state = "rolled_back"
        self.log.append(Decision(self.tick, "rollback", prev, 0.0, reason, tq, cq))

    def status(self) -> dict:
        return {"flag": self.flag, "state": self.state, "ramp_pct": self.ramp_pct,
                "treatment_samples": self.treatment_count,
                "metrics": {v.value: vars(self.metrics[v].aggregate()) for v in Variant},
                "decisions": [vars(d) for d in self.log]}
