"""Feature-flag proxy API. Routes /infer to control/treatment and auto-manages the rollout."""
from __future__ import annotations

import os

from fastapi import FastAPI
from pydantic import BaseModel

from .backend import HttpBackend, SimBackend
from .controller import Controller
from .judge import judge_quality

app = FastAPI(title="AI Feature Flags", version="1.0.0")

_ctrl_url = os.getenv("TARGET_CONTROL_URL")
_treat_url = os.getenv("TARGET_TREATMENT_URL")
backend = (HttpBackend(_ctrl_url, _treat_url) if _ctrl_url and _treat_url else SimBackend())
controller = Controller(os.getenv("FF_FLAG", "new-model-rollout"), backend, judge_quality)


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
    """Demo hook: force the treatment backend to regress so you can watch auto-rollback."""
    if isinstance(backend, SimBackend):
        backend.regress_treatment(req.on)
        return {"treatment_regressed": req.on}
    return {"error": "only supported with the SimBackend"}
