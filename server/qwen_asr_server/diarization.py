from __future__ import annotations
import numpy as np
from dataclasses import replace
from .config import models, require_model, runtime_environment

class Diarizer:
    def __init__(self):
        runtime_environment()
        from mlx_audio.vad import load
        self.model = load(str(require_model(models()["diarization"])))
        self.reset()

    def reset(self):
        self.state = self.model.init_streaming_state()
        self.samples_processed = 0

    def feed(self, samples: np.ndarray):
        import mlx.core as mx
        proc = self.model._processor_config
        frame_duration = proc.hop_length * self.model.config.fc_encoder_config.subsampling_factor / proc.sampling_rate
        old_offset = self.state.frames_processed * frame_duration
        result, self.state = self.model.feed(np.ascontiguousarray(samples, dtype=np.float32),
                                            self.state, sample_rate=16000, threshold=0.5)
        mx.synchronize()
        probabilities = result.speaker_probs
        if probabilities.ndim == 3 and probabilities.shape[0] == 1:
            probabilities = probabilities[0]
        if probabilities.ndim != 2 or probabilities.shape[1] != 4:
            raise RuntimeError("Unexpected diarization probability shape")
        frames = probabilities.shape[0]
        duration = len(samples) / 16000
        scale = duration / (frames * frame_duration) if frames else 1.0
        offset = self.samples_processed / 16000
        result = replace(result, speaker_probs=probabilities, segments=[replace(seg,
            start=offset + max(0.0, min(duration, (seg.start-old_offset)*scale)),
            end=offset + max(0.0, min(duration, (seg.end-old_offset)*scale))) for seg in result.segments])
        self.samples_processed += len(samples)
        return result
