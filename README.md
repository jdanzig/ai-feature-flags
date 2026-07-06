# AI Feature Flags

Progressive delivery for LLM configs: roll a new model/prompt out behind a flag on live traffic,
score quality online with a validated judge, and **automatically roll back** the moment it
regresses — before it reaches everyone.

> 🎯 **Project purpose (measured, see Results):** *"A feature-flag rollout system for LLM configs
> whose online judge and calibrated change detector caught a genuinely regressing prompt change in
> 5/5 real-traffic rollouts after only 12 exposed requests each — while identical-variant A/A
> rollouts ramped to 100% with zero false alarms."*

The system behind the flag is a **real growth-analytics assistant** (Claude Haiku). Needs
`ANTHROPIC_API_KEY` (in `.env`) for the real experiments; an offline simulator demos the control
loop with no key.

---

## The change nobody would catch in review

Control is the assistant's full prompt. Treatment is the same prompt with one edit an engineer
would actually ship: *"answer in one short sentence — save tokens."* It looks harmless, and it
really is **6× cheaper** ($0.0002 vs $0.0012 per request, measured). Nothing in this repo scripts
a failure — whether the terse config is *worse* is discovered by the monitor, on live answers,
per rollout.

It is worse: the judge scores its answers **0.59 vs control's 0.84**. Terse answers to
growth-analytics questions drop exactly the caveats that make the answers safe to act on.

```
request → sticky bucket by user (+1% permanent holdback) → control | treatment
                          │
             variant's real LLM config answers
                          │
      pinned online judge scores the answer (validated instrument)
                          │
   every 6 treatment samples → guardrails: CUSUM on quality (calibrated),
   windowed quality gap, latency ×, cost ×, error rate — all vs control
                          │
   healthy → advance ramp 10→50→100   |   any breach → AUTO-ROLLBACK (freeze at 0%)
```

## Results (`make experiment` — 8 real rollouts, 1,284 live requests, ~$3)

![Rollout outcomes](docs/rollout_runs.png)

```
regression runs (treatment = terse prompt):   5/5 rolled back
  detection latency: 12, 12, 12, 12, 12 treatment requests
  (= the min_samples floor — the guardrail fires at the earliest evaluation it's allowed to)

A/A runs (treatment = identical config):      3/3 ramped to 100%
  false alarms: 0
```

Both halves matter. Detection without the A/A null is easy — just make the detector twitchy. The
claim this system earns is the pair: **fast enough to stop a real regression at 12 exposed
requests, quiet enough to ship an innocent change to 100%.**

## The judge is a validated instrument, not vibes

The online judge (pinned model + versioned rubric, `FF_JUDGE_MODEL`) is validated against 14
hand-labeled answers before it's trusted to trigger rollbacks (`make judge-validate`):

```
judge claude-haiku-4-5 prompt=v3: MAE 0.096, pass/fail agreement 86%
```

It took three rubric versions to get there (v1: 79%, MAE 0.17 — it scored confident-wrong answers
0.4 and over-punished terse-correct ones). The residual bias is known and disclosed: it still
occasionally bins a bare-but-correct formula as wrong — a bias *toward* catching the terse
treatment, and one the A/A runs prove doesn't fire on healthy traffic. A judge error **raises** —
a silent fallback score would feed the change detector a flat line during an outage.

## Calibrating the change detector on measured noise

The first full suite was humbling: **the A/A runs false-alarmed 3/3.** The CUSUM parameters had
been tuned on the simulator's clean signal; the real judge's scores on healthy answers bounce
(0.9 mostly, 0.7 sometimes, 0.4 occasionally) and the accumulated "evidence" tripped the alarm on
identical variants. The fix was measurement, not knob-fiddling:

1. Collected the judge's real score distribution per arm (160 scored live answers →
   `eval/score_distributions.json`: full prompt mean 0.846, terse 0.536).
2. Bootstrap-simulated CUSUM over resampled healthy streams for a (k, h) grid → picked
   k=0.15, h=0.9: **0.03% false-alarm rate per 60 samples, p90 detection delay 11 samples** —
   still under the min_samples floor.
3. Two structural fixes the A/A runs exposed: don't feed the detector until the control
   reference is stable (early noisy reference latched false alarms), and the load generator was
   re-asking each sticky user the same questions every cycle — a question the judge scores low
   *even on control* became a repeating fixed effect on one arm. Real traffic doesn't do that;
   the driver now shuffles.

Rerun after calibration: 5/5 detected, 0/3 false alarms. The intermediate reports are committed
(`eval/experiment_report_v1_simtuned.json`, `_v2_recalibrated.json`) — the failure is part of
the result.

## Quick start

```bash
git clone <this-repo> && cd ai-feature-flags
make install        # uv venv + deps (Python 3.12)
make test           # 11 offline unit tests — no key
make sim            # offline demo of the control loop (scripted regression) — no key
cp .env.example .env   # paste your Anthropic key
make judge-validate # certify the judge against the labeled answers
make experiment     # the real thing: 5 regression + 3 A/A rollouts (~20 min, ~$3)
make run            # feature-flag proxy API on :8000 (real LLM mode when key present)
```

## API

| Route | Purpose |
|---|---|
| `POST /infer` | `{user_id, query}` → routes to a variant, returns answer + variant + ramp state |
| `GET /status` | ramp %, state, per-variant quality/latency/cost/error, full decision log |
| `POST /admin/regress` | sim-only demo hook |

## Design notes

- **Detection latency = the min_samples floor, by design.** For an egregious regression the CUSUM
  has already alarmed before the guardrail is allowed to act; exposure is bounded by how much
  evidence you demand (12 here), not by detector speed. That's the real product knob: statistical
  confidence vs blast radius.
- **Layered guardrails**: CUSUM catches fast/big quality shifts; the windowed mean-gap catches
  slow sustained ones; latency ×, cost ×, and error-rate deltas catch non-quality regressions.
- **Sticky bucketing + 1% permanent holdback** — users never flip variants mid-rollout, and the
  holdback slice stays on control forever as a long-term drift baseline.
- **Rollback is terminal (freeze at 0%)** — un-freezing is a human decision, on purpose.
- **Monitoring continues at 100%** — a post-launch regression still rolls back.

## Layout

```
app/    llm (client+pricing) · prompts (FULL vs TERSE) · backend (LLM/HTTP/sim) · judge (pinned,
        validated) · bucketing · cusum · metrics · controller · experiment (the harness) · api · sim
data/   questions.json (80-question growth-analytics traffic pool)
eval/   judge_labels.json · judge_validation.json · score_distributions.json ·
        experiment_report_v1_simtuned.json · _v2_recalibrated.json  (the calibration story)
experiment_report.json · docs/rollout_runs.png · scripts/plot_runs.py
tests/  11 offline unit tests (bucketing, CUSUM, controller, judge failure paths)
```
