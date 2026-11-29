from __future__ import annotations
from types import SimpleNamespace
import numpy as np
from .config import models, require_model, runtime_environment

class Separator:
    def __init__(self, device: str = "cpu"):
        runtime_environment()
        import torch
        from clearvoice.models.mossformer2_ss.mossformer2 import MossFormer2_SS_16K
        if device not in ("cpu", "mps"):
            raise ValueError("Only CPU baseline and explicit MPS validation are supported")
        if device == "mps" and not torch.backends.mps.is_available():
            raise RuntimeError("MPS is unavailable")
        self.torch, self.device = torch, device
        path = require_model(models()["separation"])
        args = SimpleNamespace(encoder_embedding_dim=512, mossformer_sequence_dim=512,
                               num_mossformer_layer=24, encoder_kernel_size=16, num_spks=2)
        self.model = MossFormer2_SS_16K(args).model
        checkpoint = torch.load(path / "last_best_checkpoint.pt", map_location="cpu", weights_only=True)
        state = checkpoint.get("model", checkpoint.get("state_dict", checkpoint))
        # ClearVoice checkpoints may include a DataParallel prefix.
        state = {k.removeprefix("module."): v for k, v in state.items()}
        self.model.load_state_dict(state, strict=True)
        self.model.to(device).eval()
        if any(p.device.type != device for p in self.model.parameters()):
            raise RuntimeError("Separation parameters are not on the requested device")

    def separate(self, samples: np.ndarray) -> np.ndarray:
        torch = self.torch
        x = np.ascontiguousarray(samples, dtype=np.float32)
        if x.ndim != 1 or len(x) < 1600 or not np.isfinite(x).all():
            raise ValueError("Expected finite mono audio of at least 100 ms")
        if np.max(np.abs(x)) < 1e-7:
            return np.zeros((2, len(x)), dtype=np.float32)
        with torch.inference_mode():
            outputs = self.model(torch.from_numpy(x)[None].to(self.device))
            if self.device == "mps":
                torch.mps.synchronize()
            out = np.stack([v[0].detach().cpu().numpy() for v in outputs])
        if out.shape != (2, len(x)) or not np.isfinite(out).all():
            raise RuntimeError("Invalid separated audio")
        # Match the official decoder's RMS normalization, preserving silence.
        rms = np.sqrt(np.mean(x ** 2))
        levels = np.sqrt(np.mean(out ** 2, axis=1, keepdims=True))
        return out * (rms / np.maximum(levels, 1e-8))
