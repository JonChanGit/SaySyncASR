import os
import time
from datetime import datetime, timezone
import numpy as np
import pytest
from fastapi.testclient import TestClient
from qwen_asr_server.audio_clock import AudioClock
from qwen_asr_server.app import create_app
from test_api import FakeEngine, ORIGIN, START, until_complete


@pytest.fixture
def server_timezone():
    original=os.environ.get('TZ')
    def set_zone(name):
        os.environ['TZ']=name;time.tzset()
    yield set_zone
    if original is None:os.environ.pop('TZ',None)
    else:os.environ['TZ']=original
    time.tzset()


def test_anchor_timezone_preview_overlap_and_clock_changes(server_timezone):
    server_timezone('Asia/Singapore')
    origin=datetime(2026,11,29,6,35,20,tzinfo=timezone.utc).timestamp()
    clock=AudioClock();assert clock.stamp({'type':'ready'})=={'type':'ready'}
    clock.observe(0,origin-100)
    clock.observe(1600,origin+.1)
    clock.observe(1600,origin+4000)  # Later network/inference/clock changes cannot move the anchor.
    partial=clock.stamp({'type':'partial','start':0,'end':2})
    assert partial['start_at']=='2026-11-29T14:35:20.000+08:00'
    assert partial['end_at']=='2026-11-29T14:35:22.000+08:00'
    final=clock.stamp({'type':'final','start':0,'end':5})
    assert final['start_at']==partial['start_at']
    assert final['end_at']=='2026-11-29T14:35:25.000+08:00'
    lane=clock.stamp({'type':'final','start':0,'end':5,'segment_id':'other'})
    assert lane['start_at']==final['start_at'] and lane['end_at']==final['end_at']
    assert clock.stamp({'type':'speaker_update','revision':3})=={'type':'speaker_update','revision':3}
    assert clock.stamp({'type':'warning'})=={'type':'warning'}
    for event in [{'type':'final'}, {'type':'final','start':float('nan'),'end':1}, {'type':'final','start':2,'end':1}]:
        assert 'start_at' not in clock.stamp(event)


def test_midnight_and_new_capture_origin(server_timezone):
    server_timezone('UTC')
    origin=datetime(2026,12,31,23,59,58,tzinfo=timezone.utc).timestamp()
    clock=AudioClock();clock.observe(1600,origin+.1)
    event=clock.stamp({'type':'final','start':0,'end':5})
    assert event['start_at']=='2026-12-31T23:59:58.000+00:00'
    assert event['end_at']=='2027-01-01T00:00:03.000+00:00'
    second=AudioClock();second.observe(1600,origin+100+.1)
    assert second.origin!=clock.origin


def test_session_stamps_before_sending_from_first_packet_not_render_time(monkeypatch,server_timezone):
    from qwen_asr_server import session as module
    server_timezone('UTC')
    origin=datetime(2026,11,29,23,59,58,tzinfo=timezone.utc).timestamp()
    ticks=iter([origin+.1,origin+120,origin+3600])
    monkeypatch.setattr(module,'wall_time',lambda:next(ticks))
    with TestClient(create_app(FakeEngine),base_url='http://127.0.0.1') as client:
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);assert ws.receive_json()['type']=='ready'
            ws.send_bytes(np.full(1600,3000,dtype='<i2').tobytes())
            ws.send_bytes(np.full(2080,3000,dtype='<i2').tobytes())
            ws.send_json({'type':'stop'})
            events=until_complete(ws)
    final=next(e for e in events if e['type']=='final')
    assert final['start_at']=='2026-11-29T23:59:58.000+00:00'
    assert final['end_at']=='2026-11-29T23:59:58.230+00:00'
    assert final['start']==0 and final['end']==.23
