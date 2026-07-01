"""Rolling per-variant metric windows: quality, latency, cost, error rate."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass
class Sample:
    quality: float       # 0..1 (from the online judge)
    latency_ms: float
    cost_usd: float
    error: bool


@dataclass
class Aggregate:
    n: int
    quality: float
    latency_ms: float
    cost_usd: float
    error_rate: float


class RollingMetrics:
    def __init__(self, window: int = 200):
        self.window = window
        self._samples: deque[Sample] = deque(maxlen=window)

    def record(self, s: Sample) -> None:
        self._samples.append(s)

    def __len__(self) -> int:
        return len(self._samples)

    def aggregate(self) -> Aggregate:
        n = len(self._samples)
        if n == 0:
            return Aggregate(0, 0.0, 0.0, 0.0, 0.0)
        q = sum(s.quality for s in self._samples) / n
        lat = sum(s.latency_ms for s in self._samples) / n
        cost = sum(s.cost_usd for s in self._samples) / n
        err = sum(1 for s in self._samples if s.error) / n
        return Aggregate(n, q, lat, cost, err)
