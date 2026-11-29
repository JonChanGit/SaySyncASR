import asyncio
from contextlib import ExitStack
from types import SimpleNamespace
import numpy as np
import pytest
from fastapi.testclient import TestClient
from qwen_asr_server.app import create_app
from qwen_asr_server.broadcast import Broadcasts, Peer, public_url
from qwen_asr_server.network import origin_allowed, server_hosts
from qwen_asr_server.config import settings
from test_api import FakeEngine, ORIGIN, START, until_complete

TOKEN='a'*64
CONTROL='ws://127.0.0.1/api/v1/broadcast/control'
WATCH='ws://127.0.0.1/api/v1/broadcast/watch'
REALTIME='ws://127.0.0.1/api/v1/realtime'


def create(owner):
    owner.send_json({'type':'create','client_token':TOKEN})
    event=owner.receive_json();assert event['type']=='broadcast_created'
    return event


def join(ws, bid):
    ws.send_json({'type':'join','broadcast_id':bid})
    event=ws.receive_json();assert event['type']=='watch_ready'
    assert ws.receive_json()['type']=='broadcast_state'
    return event


def source_start(created):
    return {**START,'client_token':TOKEN,'broadcast_id':created['broadcast_id'],'publisher_token':created['publisher_token']}


def collect_waiting(ws):
    events=[]
    while True:
        event=ws.receive_json();events.append(event)
        if event['type']=='broadcast_state' and event['state']=='waiting':return events


def test_fanout_multisession_tail_clear_separation_and_no_replay():
    app=create_app(FakeEngine)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        with client.websocket_connect(CONTROL,headers=ORIGIN) as owner:
            created=create(owner);bid=created['broadcast_id']
            status=client.get('/api/v1/broadcast').json()
            assert status['active'] and 'publisher_token' not in status and 'text' not in status
            assert created['watch_url']==f'http://captions.example:5173/?watch={bid}'
            # Nothing from the first session is retained for subsequent watchers.
            with client.websocket_connect(REALTIME,headers=ORIGIN) as source:
                source.send_json(source_start(created));assert source.receive_json()['type']=='ready'
                source.send_bytes(np.full(3680,3000,dtype='<i2').tobytes());source.send_json({'type':'stop'})
                until_complete(source)
            assert client.get('/api/v1/broadcast').json()['state']=='waiting'
            with client.websocket_connect(WATCH,headers=ORIGIN) as a, client.websocket_connect(WATCH,headers=ORIGIN) as b:
                boundary=join(a,bid);assert boundary['sequence']>0
                join(b,bid);assert a.receive_json()['viewers']==2
                for _ in range(2):
                    with client.websocket_connect(REALTIME,headers=ORIGIN) as source:
                        source.send_json(source_start(created));assert source.receive_json()['type']=='ready'
                        source.send_bytes(np.full(3680,3000,dtype='<i2').tobytes());source.send_json({'type':'stop'})
                        until_complete(source)
                    ae,be=collect_waiting(a),collect_waiting(b)
                    assert ae==be
                    final=[e for e in ae if e['type']=='final']
                    assert final and final[0]['end']==.23 and final[0]['sequence']>boundary['sequence']
                    assert 'start_at' in final[0] and 'end_at' in final[0]
                owner.send_json({'type':'end'})
                assert a.receive_json()['type']=='broadcast_ended'
                assert b.receive_json()['type']=='broadcast_ended'
            assert not client.get('/api/v1/broadcast').json()['active']
            with client.websocket_connect(WATCH,headers=ORIGIN) as stale:
                stale.send_json({'type':'join','broadcast_id':bid})
                assert stale.receive_json()['reason']=='not_found'


def test_owner_validation_reservation_and_mid_capture_binding():
    app=create_app(FakeEngine)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        with client.websocket_connect(REALTIME,headers=ORIGIN) as source:
            source.send_json({**START,'client_token':TOKEN});assert source.receive_json()['type']=='ready'
            with client.websocket_connect(CONTROL,headers=ORIGIN) as intruder:
                intruder.send_json({'type':'create','client_token':'b'*64})
                assert intruder.receive_json()['type']=='error'
            with client.websocket_connect(CONTROL,headers=ORIGIN) as owner:
                created=create(owner)
                with client.websocket_connect(CONTROL,headers=ORIGIN) as second:
                    second.send_json({'type':'create','client_token':TOKEN});assert second.receive_json()['type']=='error'
                with client.websocket_connect(WATCH,headers=ORIGIN) as watcher:
                    join(watcher,created['broadcast_id'])
                    source.send_bytes(np.full(3680,3000,dtype='<i2').tobytes());source.send_json({'type':'stop'})
                    until_complete(source);assert any(e['type']=='final' for e in collect_waiting(watcher))
                for start in [START,{**source_start(created),'publisher_token':'wrong'}, {**source_start(created),'client_token':'b'*64}]:
                    with client.websocket_connect(REALTIME,headers=ORIGIN) as denied:
                        denied.send_json(start);assert denied.receive_json()['code']=='busy'
                # Ending broadcast does not cancel a correctly bound source.
                with client.websocket_connect(REALTIME,headers=ORIGIN) as continuing:
                    continuing.send_json(source_start(created));assert continuing.receive_json()['type']=='ready'
                    owner.send_json({'type':'end'})
                    while owner.receive_json()['type']!='broadcast_ended':pass
                    continuing.send_bytes(np.full(3680,3000,dtype='<i2').tobytes());continuing.send_json({'type':'stop'})
                    assert any(e['type']=='final' for e in until_complete(continuing))


def test_readonly_invalid_origins_and_owner_disconnect():
    app=create_app(FakeEngine)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        with client.websocket_connect(CONTROL,headers={'origin':'http://evil.invalid:5173'}) as ws:
            assert ws.receive_json()['code']=='origin_denied'
        with client.websocket_connect(WATCH,headers={'origin':'http://evil.invalid:5173'}) as ws:
            assert ws.receive_json()['code']=='origin_denied'
        with client.websocket_connect(CONTROL,headers=ORIGIN) as owner:
            created=create(owner)
            with client.websocket_connect(WATCH,headers=ORIGIN) as viewer:
                join(viewer,created['broadcast_id'])
                viewer.send_json({'type':'end'})
                assert viewer.receive()['type']=='websocket.close'
            assert client.get('/api/v1/broadcast').json()['active']
        assert not client.get('/api/v1/broadcast').json()['active']


def test_viewer_limit_and_ephemeral_server_restart():
    app=create_app(FakeEngine)
    with TestClient(app,base_url='http://127.0.0.1') as client, ExitStack() as stack:
        owner=stack.enter_context(client.websocket_connect(CONTROL,headers=ORIGIN));created=create(owner)
        for i in range(32):
            ws=stack.enter_context(client.websocket_connect(WATCH,headers=ORIGIN))
            join(ws,created['broadcast_id']);assert owner.receive_json()['viewers']==i+1
        extra=stack.enter_context(client.websocket_connect(WATCH,headers=ORIGIN))
        extra.send_json({'type':'join','broadcast_id':created['broadcast_id']})
        assert extra.receive_json()['code']=='viewer_limit'
        owner.send_json({'type':'end'});assert owner.receive_json()['type']=='broadcast_ended'
    with TestClient(create_app(FakeEngine),base_url='http://127.0.0.1') as fresh:
        assert not fresh.get('/api/v1/broadcast').json()['active']


def test_bounded_queue_overflow_and_event_revision_fanout():
    async def check():
        hub=Broadcasts('http://captions.example:5173')
        owner=Peer(None);room=hub.create(owner,TOKEN,None)
        a,b=Peer(None),Peer(None);hub.join(a,room.id);hub.join(b,room.id)
        room.source='source'
        for event in [dict(type='partial',revision=1,text='test'),dict(type='final',revision=2,text=''),dict(type='speaker_update',revision=3,speaker_id=2)]:
            hub.publish('source',event)
        def texts(peer):
            import json
            return [json.loads(peer.queue.get_nowait()[0]) for _ in range(peer.queue.qsize())]
        assert [e for e in texts(a) if 'revision' in e]==[e for e in texts(b) if 'revision' in e]
        small=Peer(None,max_events=2,max_bytes=1000)
        assert small.offer({'type':'partial'}) and small.offer({'type':'partial'})
        assert not small.offer({'type':'partial'}) and small.closed and small.queue.qsize()==1
        assert 'slow_viewer' in small.queue.get_nowait()[0]
        huge=Peer(None,max_bytes=20);assert not huge.offer({'text':'x'*100})
        # Queue pressure never waits for a socket or model task.
        blocked=Peer(None);room.viewers.add(blocked)
        for i in range(100):hub.publish('source',{'type':'partial','revision':i,'text':'demo'})
        assert blocked.closed
    asyncio.run(check())


@pytest.mark.parametrize('value',['ftp://host:9','http://host/path','http://u:p@host','http://host?q=1','http://host#x','http://host:bad','http://host:0','', 'http://host/?'])
def test_invalid_url_never_breaks_normal_health(value):
    with pytest.raises(ValueError):public_url(value)
    assert Broadcasts(value).status()['configuration_error']


def test_configured_domain_and_default_port_origins():
    config={**settings(),'broadcast_public_url':'https://captions.example'}
    hosts=server_hosts(config)
    assert 'captions.example' in hosts
    assert origin_allowed('https://captions.example',config,hosts)
    assert origin_allowed('https://captions.example:443',config,hosts)
    assert not origin_allowed('http://captions.example',config,hosts)
    assert not origin_allowed('https://captions.example:444',config,hosts)
    assert not origin_allowed('https://captions.example/extra',config,hosts)


def test_invalid_broadcast_config_leaves_existing_asr_available(monkeypatch):
    from qwen_asr_server import app as module
    config={**settings(),'broadcast_public_url':'not-an-address'}
    monkeypatch.setattr(module,'settings',lambda:config)
    with TestClient(create_app(FakeEngine),base_url='http://127.0.0.1') as client:
        assert client.get('/api/v1/health').json()['status']=='ready'
        assert client.get('/api/v1/broadcast').json()['configuration_error']
        with client.websocket_connect(CONTROL,headers=ORIGIN) as owner:
            owner.send_json({'type':'create','client_token':TOKEN})
            assert owner.receive_json()['code']=='broadcast_unavailable'
        with client.websocket_connect(REALTIME,headers=ORIGIN) as source:
            source.send_json(START);assert source.receive_json()['type']=='ready'
            source.send_json({'type':'stop'});assert until_complete(source)[-1]['type']=='completed'
