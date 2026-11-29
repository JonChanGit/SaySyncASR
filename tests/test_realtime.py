import numpy as np
import pytest
from qwen_asr_server.pipeline import Pipeline,align_sources
from qwen_asr_server.config import settings
from fakes import Models,VAD

def pipeline(mode=(1,)):
    models=Models();models.diarizer.mode=mode
    return Pipeline(models,'session',settings(),VAD()),models

def speech(seconds,value=.1):return np.full(round(seconds*16000),value,dtype=np.float32)

def test_partial_and_final_revise_same_row_and_keep_tail():
    p,m=pipeline()
    partial=p.feed(speech(2))
    assert partial[-1]['type']=='partial'
    p.feed(speech(.37))
    final=p.finish()[-1]
    assert final['type']=='final' and final['segment_id']==partial[-1]['segment_id']
    assert final['revision']>partial[-1]['revision']
    assert final['end']==2.37
    assert m.asr.calls[-1]==37920
    p.close()
    assert not p.registry.prototypes and not p.parts
    with pytest.raises(RuntimeError):p.feed(speech(.1))

def test_sub_second_tail_is_not_discarded_and_silence_does_not_hallucinate():
    p,m=pipeline();p.feed(speech(.23));events=p.finish()
    assert events[-1]['type']=='final' and events[-1]['end']==.23
    assert m.asr.calls==[4000]
    p,m=pipeline();p.feed(np.zeros(40000,dtype=np.float32));assert p.finish()==[] and m.asr.calls==[]

def test_overlap_windows_have_two_rows_without_duplicate_time_ownership():
    p,m=pipeline((1,2))
    events=p.feed(speech(10))+p.finish()
    finals=[e for e in events if e['type']=='final']
    assert len(finals)==6
    assert [(e['start'],e['end']) for e in finals]==[(0,4)]*2+[(4,8)]*2+[(8,10)]*2
    assert len(set(e['segment_id'] for e in finals))==6
    assert all(e['overlap_group_id'] for e in finals)
    assert len(p._audio())==0

def test_short_overlap_still_yields_two_distinct_rows():
    p,m=pipeline((1,2));p.feed(speech(.4));events=p.finish()
    assert len(events)==2 and all(e['type']=='final' for e in events)
    assert events[0]['segment_id']!=events[1]['segment_id']
    assert all(e['speaker_id'] is None for e in events)

def test_unknown_overlap_can_be_assigned_after_clean_voices_arrive():
    p,m=pipeline((1,2));initial=p.feed(speech(4))
    original=[e['segment_id'] for e in initial if e['type']=='final']
    assert len(original)==2
    m.diarizer.mode=(1,);events=p.feed(speech(2,.1))
    m.diarizer.mode=(2,);events+=p.feed(speech(2,.2))+p.finish()
    updates=[e for e in events if e['type']=='speaker_update' and e['segment_id'] in original]
    assert {e['speaker_id'] for e in updates}=={1,2}
    assert len(updates)==2

def test_silence_finalizes_once_and_four_speaker_prototypes_are_session_local():
    p,m=pipeline();events=[]
    for slot in range(1,5):
        m.diarizer.mode=(slot,)
        events+=p.feed(speech(2,slot/10))
        events+=p.feed(np.zeros(16000,dtype=np.float32))
    assert len([e for e in events if e['type']=='final'])==4
    assert set(p.registry.prototypes)=={1,2,3,4}
    p.close();assert not p.registry.prototypes

def test_shared_waveform_aligns_permuted_sources():
    rng=np.random.default_rng(42);a=rng.normal(size=(2,64000)).astype(np.float32)
    current=np.concatenate([a[:, -8000:][::-1],rng.normal(size=(2,32000))],axis=1)
    aligned=align_sources(a[:,-8000:],current,prefix=False)
    assert np.allclose(aligned[:,:8000],a[:,-8000:])

def test_three_simultaneous_speakers_warn_without_fabricated_transcripts():
    p,m=pipeline((1,2,3));events=p.feed(speech(2))+p.finish()
    assert [e['code'] for e in events if e['type']=='warning']==['too_many_speakers']
    assert not m.asr.calls
