from __future__ import annotations

from typing import Protocol

import numpy as np


class ASREngine(Protocol):
    def transcribe(self, audio: np.ndarray, sample_rate: int) -> str:
        ...

    def close(self) -> None:
        ...
