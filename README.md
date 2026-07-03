# AI Feature Flags

Progressive-delivery for LLM configs: roll a new model/prompt out behind a flag, monitor quality
on live traffic, and **automatically roll back** the moment it regresses — before it reaches
everyone.

> 🎯 **Project purpose:** *"AI feature flags with live quality monitoring and
> automatic rollback for safe model rollouts to production traffic."*

Runs **fully offline** (built-in backend simulator). Point it at any two real HTTP endpoints
(control vs treatment) with `TARGET_CONTROL_URL` / `TARGET_TREATMENT_URL`.

---

## How it works

```
request → sticky bucket by user (+1% permanent holdback) → control | treatment | holdback
                                       │
                          call that variant's backend
                                       │
                    online judge samples quality; record quality/latency/cost/error
                                       │
                     every N treatment samples → evaluate guardrails
        ┌──────────────────────────────┴───────────────────────────────┐
   healthy → advance ramp 5→25→50→100          any breach → AUTO-ROLLBACK to control (freeze)
                                               • quality  (CUSUM change detection)
                                               • latency  (× control)
                                               • cost     (× control)
                                               • error rate (vs control)
```

## Quick start

```bash
make install
make test        # 9 unit tests (bucketing, CUSUM, controller)
make sim         # ramp to 100%, inject a regression, watch auto-rollback
make run         # feature-flag proxy API on :8000
```

`make sim` output (abridged):

```
start: ramp=5.0% state=ramping
[request 1500] >>> treatment quality REGRESSES here <<<
[request 1501] AUTO-ROLLBACK triggered

decision log:
  tick  2 | ramp       5% →  25% | tq=0.91 cq=0.91 | healthy — advancing
  tick  3 | ramp      25% →  50% | tq=0.91 cq=0.91 | healthy — advancing
  tick  4 | full      50% → 100% | tq=0.91 cq=0.91 | healthy — advancing
  tick 26 | rollback 100% →   0% | tq=0.90 cq=0.91 | quality regression (CUSUM alarm=True)

final: state=rolled_back ramp=0.0%
```

Note the rollback fires while the *windowed mean* is still 0.90 — **CUSUM detects the shift from
the first bad samples, faster than the average moves.** That's the point of change detection.

## API

| Route | Purpose |
|---|---|
| `POST /infer` | `{user_id, query}` → routes to a variant, returns answer + variant + ramp state |
| `GET /status` | ramp %, state, per-variant metrics, full decision log |
| `POST /admin/regress` | demo hook: force the sim treatment to regress and watch rollback |

## Design choices

- **Sticky bucketing:** a user's variant is a stable hash of `(flag, user_id)` — consistent
  experience during a rollout.
- **1% permanent holdback:** always stays on control, so you can measure long-term drift even at
  100% rollout (it never gets swept into treatment).
- **CUSUM, not a fixed threshold:** accumulates sustained downward shift beyond a slack `k`, so it
  catches real regressions fast without firing on single-sample noise. `k` is tuned to tolerate a
  normal quality gap between two healthy variants (a too-tight slack false-alarms — this was a real
  bug caught in testing).
- **Multi-metric rollback:** quality *and* latency *and* cost *and* error rate — any breach vs the
  control baseline rolls back. A change that keeps quality but doubles cost still gets caught.
- **Monitoring continues at 100%:** a regression *after* full rollout still triggers rollback —
  the controller doesn't stop watching once it reaches 100% (also a bug caught in testing).

## Layout

```
app/  bucketing (sticky + holdback) · metrics (rolling windows) · cusum · backend (sim + http)
      judge (online quality) · controller (ramp + rollback) · api · sim (load generator)
tests/ bucketing · cusum · controller rollout
```
