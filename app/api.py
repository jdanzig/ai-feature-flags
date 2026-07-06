"""Feature-flag proxy API. Routes /infer to control/treatment and auto-manages the rollout.

Backend picked by environment:
  ANTHROPIC_API_KEY set                  → LLMBackend (real assistant: FULL vs TERSE prompt)
                                           + LLMJudge scoring every response
  TARGET_CONTROL_URL/TARGET_TREATMENT_URL → HttpBackend (your two endpoints) + LLMJudge
  neither                                → SimBackend + scripted judge (offline demo)
"""
from __future__ import annotations

import os

from fastapi import FastAPI
from pydantic import BaseModel

from .backend import HttpBackend, LLMBackend, SimBackend
from .controller import Controller
from .judge import LLMJudge, sim_judge
from .prompts import FULL, TERSE

app = FastAPI(title="AI Feature Flags", version="2.0.0")

_ctrl_url = os.getenv("TARGET_CONTROL_URL")
_treat_url = os.getenv("TARGET_TREATMENT_URL")
_model = os.getenv("FF_TARGET_MODEL", "claude-haiku-4-5-20251001")

if _ctrl_url and _treat_url:
    backend, judge = HttpBackend(_ctrl_url, _treat_url), LLMJudge()
elif os.getenv("ANTHROPIC_API_KEY"):
    backend, judge = LLMBackend(control=(_model, FULL), treatment=(_model, TERSE)), LLMJudge()
else:
    backend, judge = SimBackend(), sim_judge

controller = Controller(os.getenv("FF_FLAG", "assistant-prompt-rollout"), backend, judge)


class InferRequest(BaseModel):
    user_id: str
    query: str


class RegressRequest(BaseModel):
    on: bool = True


@app.get("/health")
def health():
    return {"status": "ok", "backend": type(backend).__name__}


@app.post("/infer")
def infer(req: InferRequest):
    return controller.handle(req.user_id, req.query)


@app.get("/status")
def status():
    return controller.status()


@app.post("/admin/regress")
def regress(req: RegressRequest):
    """Demo hook (SimBackend only): force the sim treatment to regress and watch rollback."""
    if isinstance(backend, SimBackend):
        backend.regress_treatment(req.on)
        return {"treatment_regressed": req.on}
    return {"error": "only supported with the SimBackend"}
