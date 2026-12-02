from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Caption:
    t0: float
    t1: float
    english: str
    chinese: str
    latency_ms: int = 0
