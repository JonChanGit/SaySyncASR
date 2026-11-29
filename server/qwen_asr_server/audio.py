from __future__ import annotations
import numpy as np
from scipy.signal import resample_poly
from math import gcd

SAMPLE_RATE = 16000

def pcm16(data: bytes) -> np.ndarray:
    if not data or len(data) % 2:
        raise ValueError("PCM must contain complete int16 samples")
    if len(data) > SAMPLE_RATE * 2:
        raise ValueError("At most 1 second of PCM per message")
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0

def resample(samples: np.ndarray, rate: int) -> np.ndarray:
    if rate <= 0:
        raise ValueError("Invalid sample rate")
    x = np.asarray(samples, dtype=np.float32)
    if x.ndim == 2:
        x = x.mean(axis=1)
    if x.ndim != 1 or not len(x) or not np.isfinite(x).all():
        raise ValueError("Invalid audio")
    d = gcd(rate, SAMPLE_RATE)
    return resample_poly(x, SAMPLE_RATE // d, rate // d).astype(np.float32) if rate != SAMPLE_RATE else x

def si_sdr(reference: np.ndarray, estimate: np.ndarray) -> float:
    r = np.asarray(reference, dtype=np.float64)
    e = np.asarray(estimate, dtype=np.float64)
    r, e = r - r.mean(), e - e.mean()
    target = r * (np.dot(e, r) / (np.dot(r,r) + 1e-12))
    return float(10 * np.log10((np.dot(target,target) + 1e-12) / (np.sum((e-target)**2) + 1e-12)))
