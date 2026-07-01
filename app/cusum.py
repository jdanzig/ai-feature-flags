"""One-sided CUSUM change detector.

Catches a sustained downward shift in quality faster than a fixed threshold and without
overreacting to single-sample noise: accumulate how far each sample falls below the reference
minus a slack `k`; alarm when the running sum exceeds `h`.
"""
from __future__ import annotations


class CusumDetector:
    def __init__(self, reference: float, k: float = 0.02, h: float = 0.25):
        self.reference = reference   # expected quality (e.g., control's mean)
        self.k = k                   # slack — ignore drops smaller than this
        self.h = h                   # alarm threshold on the cumulative sum
        self.s = 0.0

    def update(self, quality: float) -> bool:
        # deviation below reference, beyond slack; clamp at 0 so recovery drains the sum
        deviation = (self.reference - quality) - self.k
        self.s = max(0.0, self.s + deviation)
        return self.s > self.h

    def reset(self, reference: float | None = None) -> None:
        if reference is not None:
            self.reference = reference
        self.s = 0.0
