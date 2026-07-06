"""Render the experiment results: per-run outcome strip + treatment-vs-control quality.

Reads experiment_report.json (written by `python -m app.experiment`), writes docs/rollout_runs.png.
Left: every run's outcome — regressions must roll back (red), A/A must reach 100% (green).
Right: the judged quality gap the monitor acted on.
"""
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
report = json.load(open(os.path.join(HERE, "experiment_report.json")))
runs = report["runs"]

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.2), dpi=130,
                               gridspec_kw={"width_ratios": [1.3, 1]})

# --- left: outcome per run ---
labels, exposure, colors = [], [], []
for r in runs:
    if r["kind"] == "regression":
        labels.append(f"regression {r['detection_latency'] if r['detected'] else '—'}")
        exposure.append(r["treatment_requests"])
        colors.append("#E53935" if r["detected"] else "#9E9E9E")
    else:
        labels.append("A/A → " + ("100%" if r["state"] == "full" else r["state"]))
        exposure.append(r["treatment_requests"])
        colors.append("#4CAF50" if r["state"] == "full" else "#FF9800")

y = range(len(runs))
ax1.barh(y, exposure, color=colors, height=0.62)
ax1.set_yticks(y, [f"run {i}  ({r['kind']})" for i, r in enumerate(runs)])
ax1.invert_yaxis()
ax1.set_xlabel("treatment requests served")
ax1.set_title("Rollback fired (red) vs ramped to 100% (green)")
for yi, (n, r) in enumerate(zip(exposure, runs)):
    tag = (f"rolled back after {n}" if r["kind"] == "regression" and r["detected"]
           else ("reached 100%" if r["state"] == "full" else r["state"]))
    ax1.text(n + 1, yi, tag, va="center", fontsize=9)
ax1.set_xlim(0, max(exposure) * 1.45)
ax1.spines[["top", "right"]].set_visible(False)

# --- right: the quality gap the monitor saw ---
reg = [r for r in runs if r["kind"] == "regression"]
aa = [r for r in runs if r["kind"] == "aa"]
groups = [("regression\nruns", reg), ("A/A\nruns", aa)]
x = [0, 1]
w = 0.32
cq = [sum(r["control_quality"] for r in g) / len(g) for _, g in groups]
tq = [sum(r["treatment_quality"] for r in g) / len(g) for _, g in groups]
ax2.bar([i - w / 2 for i in x], cq, w, label="control (full prompt)", color="#1E88E5")
ax2.bar([i + w / 2 for i in x], tq, w, label="treatment", color="#FB8C00")
for i in x:
    ax2.text(i - w / 2, cq[i] + 0.02, f"{cq[i]:.2f}", ha="center", fontsize=9, fontweight="bold")
    ax2.text(i + w / 2, tq[i] + 0.02, f"{tq[i]:.2f}", ha="center", fontsize=9, fontweight="bold")
ax2.set_xticks(x, [g for g, _ in groups])
ax2.set_ylim(0, 1.1)
ax2.set_ylabel("mean judged quality")
ax2.set_title("The gap the monitor acted on")
ax2.legend(fontsize=8, loc="lower right")
ax2.spines[["top", "right"]].set_visible(False)

fig.tight_layout()
out = os.path.join(HERE, "docs", "rollout_runs.png")
os.makedirs(os.path.dirname(out), exist_ok=True)
fig.savefig(out)
print("wrote", out)
