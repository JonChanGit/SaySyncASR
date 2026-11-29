from __future__ import annotations
import numpy as np
from .config import models, require_model, runtime_environment

class ASR:
    def __init__(self):
        runtime_environment()
        import mlx.core as mx
        from mlx_audio.stt import load
        self.mx = mx
        self.model = load(str(require_model(models()["asr"])))
        # Validate real tensors, not just repository naming.
        from mlx.utils import tree_flatten
        params = tree_flatten(self.model.parameters())
        if not any(t.dtype == mx.bfloat16 for _, t in params):
            raise RuntimeError("ASR weights are not BF16")
        if any("scales" in name for name, _ in params):
            raise RuntimeError("Unexpected quantized ASR weights")

    def transcribe(self, samples: np.ndarray) -> str:
        result = self.model.generate(np.ascontiguousarray(samples, dtype=np.float32),
                                     language=None, max_tokens=512, temperature=0.0, verbose=False)
        self.mx.synchronize()
        return result.text
