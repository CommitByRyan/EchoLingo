from __future__ import annotations

from math import gcd
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly


def load_wav(path: str | Path, target_sr: int = 16000) -> np.ndarray:
    sample_rate, data = wavfile.read(str(path))
    samples = np.asarray(data)
    if samples.ndim == 2:
        samples = samples.mean(axis=1)

    if samples.dtype == np.int16:
        samples = samples.astype(np.float32) / 32768.0
    elif samples.dtype == np.int32:
        samples = samples.astype(np.float32) / 2147483648.0
    elif samples.dtype == np.uint8:
        samples = (samples.astype(np.float32) - 128.0) / 128.0
    else:
        samples = samples.astype(np.float32)

    samples = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)
    if sample_rate != target_sr:
        divisor = gcd(int(sample_rate), int(target_sr))
        up = int(target_sr) // divisor
        down = int(sample_rate) // divisor
        samples = resample_poly(samples, up, down).astype(np.float32)
    return samples
