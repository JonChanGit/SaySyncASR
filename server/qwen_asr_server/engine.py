from __future__ import annotations
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from .config import settings, runtime_environment

log = logging.getLogger(__name__)

class Models:
    def __init__(self):
        runtime_environment()
        from .model_store import verify
        if not all(row["ok"] for row in verify()):
            raise RuntimeError("Model verification failed; run doctor")
        import torch
        from .asr import ASR
        from .diarization import Diarizer
        from .separation import Separator
        from .speakers import Embedder
        torch.set_num_threads(4)
        self.asr = ASR()
        self.diarizer = Diarizer()
        self.separator = Separator(settings()["separation_device"])
        self.embedder = Embedder()
        silent = np.zeros(32000, dtype=np.float32)
        self.asr.transcribe(silent)
        self.diarizer.feed(silent)
        self.diarizer.reset()
        self.separator.separate(np.random.default_rng(7).normal(0, .001, 64000).astype(np.float32))
        self.embedder.embed(silent)

class Engine:
    """Load and use all model state on the same dedicated executor."""
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qwen-models")
        self.models = None
        self.status = "loading"

    async def call(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    async def load(self):
        try:
            self.models = await self.call(Models)
            self.status = "ready"
        except Exception as exc:
            self.status = "failed"
            # Never log model output, PCM, feature vectors, or exception input.
            log.error("Model initialization failed (%s)", type(exc).__name__)

    async def pipeline(self, session_id):
        from .pipeline import Pipeline
        return await self.call(Pipeline, self.models, session_id, settings())

    async def close(self):
        def release():
            self.models = None
        await self.call(release)
        self.pool.shutdown(wait=True, cancel_futures=True)
