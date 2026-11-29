from __future__ import annotations
import io
import itertools
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from .audio import SAMPLE_RATE, resample, si_sdr
from .config import ROOT, settings

PUBLIC_SAMPLES = (
    "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-ASR-Repo/asr_zh.wav",
    "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-ASR-Repo/asr_en.wav",
)

def public_samples(seconds: float) -> list[np.ndarray]:
    import httpx
    import soundfile as sf
    out = []
    for url in PUBLIC_SAMPLES:
        response = httpx.get(url, timeout=60, follow_redirects=True)
        response.raise_for_status()
        audio, rate = sf.read(io.BytesIO(response.content), dtype="float32")
        audio = resample(audio, rate)[:int(seconds * SAMPLE_RATE)]
        rms = float(np.sqrt(np.mean(audio ** 2)))
        if rms < 1e-5:
            raise ValueError("Public sample contains no usable speech")
        out.append(audio / rms * 0.08)
    n = min(map(len, out))
    return [x[:n] for x in out]

def capture(seconds: float, device=None) -> np.ndarray:
    import sounddevice as sd
    info = sd.query_devices(device, "input")
    rate = int(info["default_samplerate"])
    print(f"Recording {seconds:g}s from {info['name']}; audio stays in memory.", flush=True)
    result = sd.rec(int(seconds * rate), samplerate=rate, channels=1,
                    dtype="float32", device=device, blocking=True)
    return resample(result, rate)

def compare_sources(refs, estimates, mixture):
    options = []
    for order in itertools.permutations(range(2)):
        scores = [si_sdr(refs[i], estimates[order[i]]) for i in range(2)]
        options.append((sum(scores), order, scores))
    _, order, scores = max(options)
    improvements = [scores[i] - si_sdr(refs[i], mixture) for i in range(2)]
    return list(order), scores, improvements

class PeakMemory:
    def __enter__(self):
        import psutil
        self.process = psutil.Process()
        self.peak = 0
        self.stop = threading.Event()
        def sample():
            while not self.stop.wait(0.05):
                self.peak = max(self.peak, self.process.memory_info().rss)
        self.thread = threading.Thread(target=sample, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.peak = max(self.peak, self.process.memory_info().rss)
        self.stop.set()
        self.thread.join()

def timed(call):
    start = time.perf_counter()
    value = call()
    return value, time.perf_counter() - start

def run(source="public", seconds=4.0, repeat=3, device="cpu", threads=4, report=None, separation_only=False):
    import torch
    from .asr import ASR
    from .diarization import Diarizer
    from .separation import Separator
    from .speakers import Embedder, SpeakerRegistry
    torch.set_num_threads(threads)
    report = Path(report) if report else ROOT / "runtime" / f"benchmark-{device}.json"
    result = {"at": datetime.now(timezone.utc).isoformat(), "source": source, "device": device,
              "threads": threads, "status": "running", "contains_session_content": False,
              "public_sample_urls": list(PUBLIC_SAMPLES) if source == "public" else [],
              "gate": "pending", "limitations": ["Four-speaker live identity test requires human validation",
              "Public-mixture smoke test is not a sustained microphone or human accuracy test"]}
    try:
        if source == "public":
            refs = public_samples(seconds)
            mixture = (refs[0] + refs[1]).astype(np.float32)
        else:
            refs = None
            mixture = capture(seconds)
        duration = len(mixture) / SAMPLE_RATE
        result["audio_seconds"] = duration
        with PeakMemory() as memory:
            print("Loading offline separation model...", flush=True)
            separator, result["separation_load_seconds"] = timed(lambda: Separator(device))
            print("Warming separation...", flush=True)
            separator.separate(mixture[:min(len(mixture), SAMPLE_RATE * 2)])
            estimates, elapsed = timed(lambda: separator.separate(mixture))
            result["separation_seconds"] = elapsed
            result["separation_rtf"] = elapsed / duration
            if device == "mps":
                print("Checking explicit MPS against CPU on identical input...", flush=True)
                cpu_separator = Separator("cpu")
                cpu_estimates = cpu_separator.separate(mixture)
                _, consistency, _ = compare_sources(list(cpu_estimates), estimates, mixture)
                result["mps_vs_cpu_si_sdr_db"] = consistency
                result["mps_consistency_pass"] = min(consistency) >= 30.0
                del cpu_separator
                if not result["mps_consistency_pass"]:
                    raise RuntimeError("MPS separation did not match CPU baseline (required 30 dB output SI-SDR)")
            if refs:
                order, scores, improvements = compare_sources(refs, estimates, mixture)
                result.update(si_sdr_db=scores, si_sdr_improvement_db=improvements,
                              permutation=list(order))
            if separation_only:
                measures = []
                for _ in range(repeat):
                    estimates, elapsed = timed(lambda: separator.separate(mixture))
                    row = {"separation_seconds": elapsed, "rtf": elapsed/duration}
                    if refs:
                        order, scores, improvements = compare_sources(refs, estimates, mixture)
                        row.update(permutation=order, si_sdr_db=scores, si_sdr_improvement_db=improvements)
                    measures.append(row)
                result.update(status="measured_component", rounds=measures,
                              peak_process_rss_gib=max(memory.peak,memory.process.memory_info().rss)/1024**3,
                              gate="pending_full_pipeline")
                if any(v["separation_seconds"] >= settings()["separation_hop_seconds"] for v in measures):
                    result["gate"] = "failed_component_throughput"
                return result
            print("Loading offline ASR, diarization and embedding models...", flush=True)
            asr, result["asr_load_seconds"] = timed(ASR)
            diarizer, result["diarization_load_seconds"] = timed(Diarizer)
            embedder, result["embedding_load_seconds"] = timed(Embedder)
            asr.transcribe(mixture[:SAMPLE_RATE * 2])
            embedder.embed(mixture[:SAMPLE_RATE * 2])
            registry = SpeakerRegistry()
            if refs:
                for i,r in enumerate(refs):
                    registry.register(i+1, embedder.embed(r))
            rounds = []
            for i in range(repeat):
                print(f"Full pipeline round {i+1}/{repeat}...", flush=True)
                start = time.perf_counter()
                diarized, dt = timed(lambda: diarizer.feed(mixture))
                separated, st = timed(lambda: separator.separate(mixture))
                features, et = timed(lambda: [embedder.embed(v) for v in separated])
                texts, at = timed(lambda: [asr.transcribe(v) for v in separated])
                total = time.perf_counter() - start
                row = {"diarization_seconds":dt, "separation_seconds":st,
                       "embedding_seconds":et, "two_asr_seconds":at,
                       "total_seconds":total, "rtf":total/duration,
                       "window_latency_seconds":duration+total,
                       "asr_output_chars":[len(v) for v in texts],
                       "assigned_speakers":registry.assign(features) if refs else [None,None],
                       "diarization_segments":len(diarized.segments)}
                if refs:
                    order, scores, improvements = compare_sources(refs, separated, mixture)
                    row.update(si_sdr_db=scores, si_sdr_improvement_db=improvements,
                               expected_speakers=[order.index(0)+1,order.index(1)+1])
                    # Source permutation is an objective signal metric, not transcript ground truth.
                rounds.append(row)
            result["rounds"] = rounds
            hop = min(float(settings()["separation_hop_seconds"]), duration)
            result["scheduling_hop_seconds"] = hop
            result["status"] = "measured"
            performance = all(r["total_seconds"] < hop and r["window_latency_seconds"] <= 15 for r in rounds)
            quality = refs is None or all(min(r["si_sdr_improvement_db"]) > 0 and r["assigned_speakers"] == r["expected_speakers"] for r in rounds)
            result["performance_smoke_pass"] = performance
            result["separation_and_identity_smoke_pass"] = quality if refs else None
            result["gate"] = "pending_live_validation" if performance and quality else "failed_smoke"
        result["peak_process_rss_gib"] = memory.peak / 1024**3
    except Exception as exc:
        result.update(status="error", gate="not_passed", error_type=type(exc).__name__, error=str(exc))
        raise
    finally:
        report.parent.mkdir(parents=True,exist_ok=True)
        report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        print(f"Metadata-only report: {report}", flush=True)
    return result
