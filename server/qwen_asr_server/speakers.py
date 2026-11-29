from __future__ import annotations
import itertools
import numpy as np
from .config import models, require_model, runtime_environment

def unit(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    if not np.isfinite(x).all() or np.linalg.norm(x) < 1e-8:
        raise ValueError("Invalid speaker embedding")
    return x / np.linalg.norm(x)

class Embedder:
    def __init__(self):
        runtime_environment()
        import torch
        from speechbrain.lobes.features import Fbank
        from speechbrain.processing.features import InputNormalization
        from speechbrain.lobes.models.ECAPA_TDNN import ECAPA_TDNN
        self.torch = torch
        self.features = Fbank(n_mels=80).eval()
        self.normalize = InputNormalization(norm_type="sentence", std_norm=False)
        self.model = ECAPA_TDNN(input_size=80, channels=[1024,1024,1024,1024,3072],
                                kernel_sizes=[5,3,3,3,1], dilations=[1,2,3,4,1],
                                attention_channels=128, lin_neurons=192).eval()
        self.model.load_state_dict(torch.load(require_model(models()["embedding"]) / "embedding_model.ckpt",
                                             map_location="cpu", weights_only=True), strict=True)

    def embed(self, samples: np.ndarray) -> np.ndarray:
        if len(samples) < 16000:
            raise ValueError("At least 1 second of speech required for speaker matching")
        torch = self.torch
        with torch.inference_mode():
            x = torch.from_numpy(np.ascontiguousarray(samples, dtype=np.float32))[None]
            lengths = torch.ones(1)
            f = self.normalize(self.features(x), lengths)
            out = self.model(f, lengths).numpy().reshape(-1)
        return unit(out)

class SpeakerRegistry:
    """Ephemeral, session-local prototypes. Never learn from uncertain mixtures."""
    def __init__(self, threshold=0.65, margin=0.1):
        self.prototypes: dict[int, np.ndarray] = {}
        self.threshold, self.margin = threshold, margin

    def register(self, speaker: int, embedding: np.ndarray) -> None:
        if not 1 <= speaker <= 4:
            raise ValueError("Speaker ID must be 1..4")
        self.prototypes[speaker] = unit(embedding)

    def assign(self, embeddings: list[np.ndarray], candidates: list[int] | None = None) -> list[int | None]:
        ids = sorted(self.prototypes) if candidates is None else [i for i in candidates if i in self.prototypes]
        if len(ids) < len(embeddings):
            return [None] * len(embeddings)
        scores = np.array([[float(unit(e) @ self.prototypes[i]) for i in ids] for e in embeddings])
        options = sorted(((sum(scores[r, c] for r, c in enumerate(cols)), cols)
                          for cols in itertools.permutations(range(len(ids)), len(embeddings))), reverse=True)
        if not options or (len(options) > 1 and options[0][0] - options[1][0] < self.margin):
            return [None] * len(embeddings)
        return [ids[c] if scores[r,c] >= self.threshold else None for r,c in enumerate(options[0][1])]

    def clear(self):
        self.prototypes.clear()
