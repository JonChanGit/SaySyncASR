import numpy as np
import pytest
from qwen_asr_server.speakers import SpeakerRegistry

def test_swapped_separation_channels_keep_identity():
    s=SpeakerRegistry()
    s.register(1,np.array([1,0,0]))
    s.register(2,np.array([0,1,0]))
    assert s.assign([np.array([0,1,0]),np.array([1,0,0])])==[2,1]

def test_ambiguous_pair_is_not_assigned_twice_to_one_person():
    s=SpeakerRegistry()
    s.register(1,np.array([1,0]))
    s.register(2,np.array([0,1]))
    assert s.assign([np.array([1,1]),np.array([1,1])])==[None,None]

def test_weak_match_and_cleared_session_do_not_inherit_identity():
    s=SpeakerRegistry()
    s.register(1,np.array([1,0,0]))
    assert s.assign([np.array([0,0,1])])==[None]
    s.clear()
    assert s.assign([np.array([1,0,0])])==[None]
    with pytest.raises(ValueError): s.register(5,np.array([1,0]))

def test_insufficient_known_people_remain_unknown():
    s=SpeakerRegistry()
    s.register(1,np.array([1,0]))
    assert s.assign([np.array([1,0]),np.array([0,1])])==[None,None]
