import numpy as np
from qwen_asr_server.benchmark import compare_sources

def test_separation_permutation_and_duplicate_output_detection():
    rng=np.random.default_rng(4)
    a=rng.normal(size=32000)
    b=rng.normal(size=32000)
    mix=a+b
    order,_,gain=compare_sources([a,b],np.array([b,a]),mix)
    assert order==[1,0]
    assert min(gain)>80
    _,_,duplicated_gain=compare_sources([a,b],np.array([mix,mix]),mix)
    assert max(abs(v) for v in duplicated_gain)<1e-8


def test_speaker_activity_regions_keep_overlap_and_exact_sample_ownership():
    from qwen_asr_server.live_probe import regions
    probs=np.array([[.9,0,0,0],[.8,.8,0,0],[0,.9,0,0],[0,0,0,0]])
    spans=regions(probs,16000)
    assert [(v.start,v.end,v.speakers) for v in spans]==[
        (0,4000,(1,)),(4000,8000,(1,2)),(8000,12000,(2,)),(12000,16000,())]


def test_streaming_clock_does_not_accumulate_padding_drift(monkeypatch):
    import sys,types
    from dataclasses import dataclass
    from types import SimpleNamespace
    from qwen_asr_server.diarization import Diarizer
    fake=types.ModuleType("mlx.core")
    fake.synchronize=lambda:None
    parent=types.ModuleType("mlx")
    parent.core=fake
    monkeypatch.setitem(sys.modules,"mlx",parent)
    monkeypatch.setitem(sys.modules,"mlx.core",fake)
    @dataclass
    class Segment:
        start:float
        end:float
        speaker:int=0
    @dataclass
    class Output:
        segments:list
        speaker_probs:object
    class FakeModel:
        _processor_config=SimpleNamespace(hop_length=160,sampling_rate=16000)
        config=SimpleNamespace(fc_encoder_config=SimpleNamespace(subsampling_factor=8))
        def feed(self,audio,state,**kwargs):
            start=state.frames_processed*.08
            return Output([Segment(start,start+2.08)],np.zeros((26,4))),SimpleNamespace(frames_processed=state.frames_processed+26)
    d=Diarizer.__new__(Diarizer)
    d.model=FakeModel()
    d.state=SimpleNamespace(frames_processed=0)
    d.samples_processed=0
    for i in range(10):
        result=d.feed(np.zeros(32000,dtype=np.float32))
        assert abs(result.segments[0].start-i*2)<1e-8
        assert abs(result.segments[0].end-(i+1)*2)<1e-8
