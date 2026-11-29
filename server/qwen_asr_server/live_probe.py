"""Stage-one console probe, not the final streaming product or acceptance approval."""
from __future__ import annotations
import queue
import threading
import time
import json
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from .config import ROOT

@dataclass(frozen=True)
class Region:
    start: int
    end: int
    speakers: tuple[int,...]

def regions(probabilities: np.ndarray, samples: int, threshold=0.5) -> list[Region]:
    probs = np.asarray(probabilities)
    if probs.ndim == 3:
        probs = probs[0]
    if probs.ndim != 2 or probs.shape[1] != 4 or not len(probs):
        raise ValueError("Expected time x four-speaker probabilities")
    out=[]
    begin=0
    previous=tuple(int(i)+1 for i in np.flatnonzero(probs[0]>=threshold))
    for i in range(1,len(probs)+1):
        current=tuple(int(j)+1 for j in np.flatnonzero(probs[i]>=threshold)) if i<len(probs) else None
        if current != previous:
            out.append(Region(round(begin*samples/len(probs)),round(i*samples/len(probs)),previous))
            begin,previous=i,current
    return out

def run(seconds=60.0, device="mps", show_text=False, ready_prompt=False, guided_two=False):
    import sounddevice as sd
    import torch
    from .asr import ASR
    from .diarization import Diarizer
    from .separation import Separator
    from .speakers import Embedder, SpeakerRegistry
    torch.set_num_threads(4)
    # Resolve all failures before microphone activation.
    print("Loading and warming four offline models...",flush=True)
    asr, diarizer, separator, embedder = ASR(), Diarizer(), Separator(device), Embedder()
    silent=np.zeros(32000,dtype=np.float32)
    asr.transcribe(silent)
    diarizer.feed(silent)
    diarizer.reset()
    # Nonzero synthetic warmup, no speech or persistence.
    separator.separate(np.random.default_rng(0).normal(0,0.001,64000).astype(np.float32))
    embedder.embed(silent)
    registry=SpeakerRegistry()
    sd.check_input_settings(samplerate=16000,channels=1,dtype="float32")
    pending=queue.Queue(maxsize=300)
    overflow=threading.Event()
    input_error=threading.Event()
    def callback(data,frames,info,status):
        if status:
            input_error.set()
        try: pending.put_nowait(data[:,0].copy())
        except queue.Full:
            overflow.set()
            raise sd.CallbackStop
    if ready_prompt:
        while input("模型已就绪。两位都准备好后，输入 START 并回车才开始：").strip().upper() != "START":
            print("尚未开始收音；等待输入 START。",flush=True)
    print(f"Microphone ON for up to {seconds:g}s. Ctrl-C stops capture; audio is never saved.",flush=True)
    if not show_text:
        print("Only numeric results will be displayed. Use --show-text for ephemeral console transcription.",flush=True)
    processed=0
    blocks=[]
    wall=time.monotonic()
    stop_at=wall+seconds
    interrupted=False
    seen=set()
    guidance_stop=threading.Event()
    guidance=None
    try:
        with sd.InputStream(samplerate=16000,channels=1,dtype="float32",blocksize=1600,callback=callback):
            wall=time.monotonic()
            stop_at=wall+seconds
            def guide():
                steps=[(0,"A 单独讲话（B 保持安静）"),(8,"B 单独讲话（A 保持安静）"),
                       (16,"A 和 B 同时讲话，各自说不同内容"),(24,"A 再次单独讲话"),
                       (32,"B 再次单独讲话"),(40,"两位可以停止讲话，等待结束")]
                for offset,message in steps:
                    if guidance_stop.wait(max(0,wall+offset-time.monotonic())):
                        return
                    print("\n=== "+message+" ===",flush=True)
            guidance_stop=threading.Event()
            guidance=None
            if guided_two:
                guidance=threading.Thread(target=guide,daemon=True)
                guidance.start()
            while time.monotonic()<stop_at and not overflow.is_set():
                blocks.append(pending.get(timeout=2))
                if sum(map(len,blocks))<64000:
                    continue
                x=np.concatenate(blocks); blocks=[]
                begin=time.perf_counter()
                result=diarizer.feed(x)
                spans=regions(np.asarray(result.speaker_probs),len(x))
                for span in spans:
                    if not span.speakers or span.end-span.start<4000:
                        continue
                    samples=x[span.start:span.end]
                    if np.sqrt(np.mean(samples**2))<1e-4:
                        continue
                    seen.update(span.speakers)
                    if len(span.speakers)>2:
                        print("WARNING: more than two simultaneous speakers; not transcribed",flush=True)
                        continue
                    if len(span.speakers)==1:
                        speaker=span.speakers[0]
                        if len(samples)>=24000:
                            registry.register(speaker,embedder.embed(samples))
                        texts=[asr.transcribe(samples)]
                        ids=[speaker]
                    elif len(samples)>=16000:
                        separated=separator.separate(samples)
                        features=[embedder.embed(v) for v in separated]
                        ids=registry.assign(features,list(span.speakers))
                        texts=[asr.transcribe(v) for v in separated]
                    else:
                        print("WARNING: short overlap requires context; not counted as verified",flush=True)
                        continue
                    timestamp=(processed+span.start)/16000
                    for speaker,text in zip(ids,texts):
                        label=f"speaker {speaker}" if speaker is not None else "unconfirmed speaker"
                        content=text if show_text else f"{len(text)} characters"
                        print(f"[{timestamp:.2f}s] {label}: {content}",flush=True)
                processing=time.perf_counter()-begin
                processed+=len(x)
                print(f"processed={processed/16000:.1f}s compute={processing:.3f}s backlog={pending.qsize()/10:.1f}s",flush=True)
    except KeyboardInterrupt:
        interrupted=True
    finally:
        guidance_stop.set()
        if guidance is not None:
            guidance.join(timeout=1)
        while not pending.empty():
            try: pending.get_nowait()
            except queue.Empty: break
        blocks.clear()
        registry.clear()
        report={"kind":"console microphone feasibility probe", "requested_seconds":seconds,
                "processed_audio_seconds":processed/16000,"observed_speaker_ids":sorted(seen),
                "backlog_limit_reached":overflow.is_set(),"audio_input_status_error":input_error.is_set(),
                "interrupted":interrupted,"gate":"pending_human_review",
                "limitations":["Fixed non-overlapping four-second probe windows; not final live scheduler",
                "Incomplete capture tail is discarded and is not a final-product acceptance pass",
                "Speaker activity labels and transcript accuracy require human assessment"]}
        path=ROOT/"runtime/live-probe.json"
        path.write_text(json.dumps(report,indent=2)+"\n")
        print(f"Microphone OFF. Metadata-only report: {path}",flush=True)
    return report
