import numpy as np
import pytest
from qwen_asr_server.audio import pcm16, resample, si_sdr

def test_pcm_extremes_and_frame_boundaries():
    values = np.array([-32768, -1, 0, 32767], dtype="<i2")
    assert np.allclose(pcm16(values.tobytes()), values.astype(np.float32)/32768)
    with pytest.raises(ValueError): pcm16(b"x")
    with pytest.raises(ValueError): pcm16(bytes(32002))

def test_resampling_preserves_duration_and_rejects_alias():
    t=np.arange(48000)/48000
    low=resample(np.sin(2*np.pi*1000*t).astype(np.float32),48000)
    high=resample(np.sin(2*np.pi*12000*t).astype(np.float32),48000)
    assert len(low)==16000
    assert np.sqrt(np.mean(low[100:-100]**2)) > 0.6
    assert np.sqrt(np.mean(high[100:-100]**2)) < 0.02

def test_signal_metric_is_gain_invariant():
    rng=np.random.default_rng(1)
    ref=rng.normal(size=16000)
    assert si_sdr(ref,ref*3)>100
    assert si_sdr(ref,rng.normal(size=len(ref)))<0
