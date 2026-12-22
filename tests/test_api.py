import asyncio
import numpy as np
from fastapi.testclient import TestClient
from fakes import signed_app as create_app
from qwen_asr_server.pipeline import Pipeline
from qwen_asr_server.config import settings
from fakes import Models,VAD

class FakeEngine:
    status='loading'
    def __init__(self):self.models=Models()
    async def load(self):self.status='ready'
    async def call(self,fn,*args):return fn(*args)
    async def pipeline(self,sid):return Pipeline(self.models,sid,settings(),VAD())
    async def close(self):pass

ORIGIN={'origin':'http://127.0.0.1:5173'}
START={'type':'start','sample_rate':16000,'channels':1,'encoding':'pcm_s16le','language':None}

def until_complete(ws):
    events=[]
    while True:
        event=ws.receive_json();events.append(event)
        if event['type']=='completed':return events

def test_health_origin_single_session_and_tail_flush():
    with TestClient(create_app(FakeEngine),base_url="http://127.0.0.1") as client:
        assert client.get('/api/v1/health').json()['status']=='ready'
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);assert ws.receive_json()['type']=='ready'
            with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as other:
                assert other.receive_json()['code']=='busy'
            ws.send_bytes(np.full(3680,3000,dtype='<i2').tobytes());ws.send_json({'type':'stop'})
            events=until_complete(ws)
            assert events[-1]['reason']=='stopped'
            assert any(e.get('end')==.23 and e['type']=='final' for e in events)
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);assert ws.receive_json()['type']=='ready'
            ws.send_json({'type':'cancel'});assert until_complete(ws)[-1]['reason']=='cancelled'
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers={'origin':'https://untrusted.example'}) as ws:
            assert ws.receive_json()['code']=='origin_denied'

def test_malformed_messages_do_not_echo_input_or_leave_busy_lease():
    with TestClient(create_app(FakeEngine),base_url="http://127.0.0.1") as client:
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json({'type':'start','private':'do-not-echo'})
            error=ws.receive_json();assert error['code']=='invalid_start' and 'do-not-echo' not in str(error)
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);ws.receive_json();ws.send_bytes(b'x')
            events=until_complete(ws);assert events[0]['code']=='invalid_audio'
        assert not client.get('/api/v1/health').json()['busy']

def test_disconnect_releases_lease_and_cancel_drops_buffered_tail():
    with TestClient(create_app(FakeEngine),base_url="http://127.0.0.1") as client:
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);ws.receive_json();ws.send_bytes(bytes(1600))
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);assert ws.receive_json()['type']=='ready'
            ws.send_bytes(np.full(4000,3000,dtype='<i2').tobytes());ws.send_json({'type':'cancel'})
            events=until_complete(ws);assert not any(e['type']=='final' for e in events)

def test_completion_is_sent_only_after_lease_is_reusable():
    with TestClient(create_app(FakeEngine),base_url='http://127.0.0.1') as client:
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as first:
            first.send_json(START);first.receive_json();first.send_json({'type':'stop'});until_complete(first)
            with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as second:
                second.send_json(START);assert second.receive_json()['type']=='ready'
                second.send_json({'type':'cancel'});until_complete(second)

def test_cancel_inflight_inference_suppresses_old_output_before_cleanup():
    import threading,time
    from concurrent.futures import ThreadPoolExecutor
    started=threading.Event();finished=threading.Event();closed=threading.Event()
    class SlowPipeline:
        def feed(self,audio):
            started.set();time.sleep(.15);finished.set()
            return [{'type':'final','text':'must-not-leak-to-cancelled-session'}]
        def finish(self):return []
        def close(self):assert finished.is_set();closed.set()
    class SlowEngine(FakeEngine):
        def __init__(self):super().__init__();self.pool=ThreadPoolExecutor(max_workers=1)
        async def call(self,fn,*args):return await asyncio.get_running_loop().run_in_executor(self.pool,fn,*args)
        async def pipeline(self,sid):return SlowPipeline()
        async def close(self):self.pool.shutdown(wait=True)
    with TestClient(create_app(SlowEngine),base_url='http://127.0.0.1') as client:
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);ws.receive_json();ws.send_bytes(bytes(3200));assert started.wait(2)
            ws.send_json({'type':'cancel'});events=until_complete(ws)
            assert [e['type'] for e in events]==['completed']
            assert finished.is_set() and closed.is_set()

def test_backlog_limit_drains_accepted_audio_without_accepting_unbounded_input(monkeypatch):
    import qwen_asr_server.app as module
    base=settings();base['max_backlog_seconds']=.05
    monkeypatch.setattr(module,'settings',lambda:base)
    with TestClient(create_app(FakeEngine),base_url='http://127.0.0.1') as client:
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);ws.receive_json();ws.send_bytes(bytes(3200))
            events=until_complete(ws)
            assert events[0]['code']=='backlog_limit'
            assert events[-1]['reason']=='backlog_limit'

def test_lan_host_and_http_https_origins_are_allowed_but_other_sites_are_not(monkeypatch):
    import qwen_asr_server.app as module
    monkeypatch.setattr(module,'server_hosts',lambda:{'127.0.0.1','localhost','192.0.2.10'})
    with TestClient(create_app(FakeEngine),base_url='http://192.0.2.10') as client:
        assert client.get('/api/v1/health').status_code==200
        for origin in ['http://192.0.2.10:5173','https://192.0.2.10:5174']:
            with client.websocket_connect('ws://192.0.2.10/api/v1/realtime',headers={'origin':origin}) as ws:
                ws.send_json(START);assert ws.receive_json()['type']=='ready'
                ws.send_json({'type':'cancel'});until_complete(ws)
        with client.websocket_connect('ws://192.0.2.10/api/v1/realtime',headers={'origin':'http://192.0.2.10.evil.example:5173'}) as ws:
            assert ws.receive_json()['code']=='origin_denied'
