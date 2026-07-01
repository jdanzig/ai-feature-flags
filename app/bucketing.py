"""Deterministic sticky bucketing.

A user's bucket is a stable hash of (flag, user_id), so a user always sees the same variant
during a rollout. A permanent holdback slice always stays on control to measure long-term drift.
"""
from __future__ import annotations

import hashlib
from enum import Enum


class Variant(str, Enum):
    CONTROL = "control"
    TREATMENT = "treatment"
    HOLDBACK = "holdback"   # a slice pinned to control forever, tracked separately


def bucket_of(flag: str, user_id: str) -> float:
    """Stable value in [0, 100)."""
    h = hashlib.blake2b(f"{flag}:{user_id}".encode(), digest_size=8).digest()
    return int.from_bytes(h, "big") % 10_000 / 100.0


def assign(flag: str, user_id: str, ramp_pct: float, holdback_pct: float = 1.0) -> Variant:
    b = bucket_of(flag, user_id)
    if b < holdback_pct:
        return Variant.HOLDBACK
    if b < holdback_pct + ramp_pct:
        return Variant.TREATMENT
    return Variant.CONTROL
