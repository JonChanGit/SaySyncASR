"""Actual local models and two watching proxies; public audio stays in memory."""
import asyncio
from contextlib import AsyncExitStack
import json
from pathlib import Path
import secrets
import time
import numpy as np
from websockets.asyncio.client import connect
from qwen_asr_server.benchmark import public_samples

KINDS={'partial','final','speaker_update'}
ORIGIN='http://127.0.0.1:5173'

def key(e):return e['type'],e['session_id'],e['segment_id'],e['revision']

from local_session import session_headers

async def main():
    headers=session_headers()
    zh,en=public_samples(4)
    quiet=np.zeros(12800,dtype=np.float32)
    samples=np.concatenate([zh,quiet,en,quiet,zh+en,quiet,en[16000:21920]])
    async with AsyncExitStack() as stack:
        control=await stack.enter_async_context(connect('ws://127.0.0.1:5173/api/v1/broadcast/control',additional_headers=headers,origin=ORIGIN))
        token=secrets.token_hex(32)
        await control.send(json.dumps({'type':'create','client_token':token}))
        created=json.loads(await control.recv());assert created['type']=='broadcast_created'
        viewers=[]
        for _ in range(2):
            ws=await stack.enter_async_context(connect('ws://127.0.0.1:5173/api/v1/broadcast/watch',additional_headers=headers,origin=ORIGIN))
            await ws.send(json.dumps({'type':'join','broadcast_id':created['broadcast_id']}))
            assert json.loads(await ws.recv())['type']=='watch_ready'
            assert json.loads(await ws.recv())['type']=='broadcast_state'
            viewers.append(ws)
        owner_events={};watch_events=[{},{}];times={};watch_times=[{},{}]
        async def consume_watch(ws,index):
            recording=False
            async for raw in ws:
                e=json.loads(raw)
                if e['type']=='ping':await ws.send(json.dumps({'type':'pong'}))
                if e['type']=='broadcast_state':
                    if e['state']=='recording':recording=True
                    if e['state']=='waiting' and recording:return
                if e['type'] in KINDS:
                    k=key(e);watch_times[index][k]=time.perf_counter()
                    watch_events[index][k]={n:v for n,v in e.items() if n not in {'broadcast_id','sequence'}}
                assert e['type']!='error'
        consumers=[asyncio.create_task(consume_watch(ws,i)) for i,ws in enumerate(viewers)]
        async with connect('ws://127.0.0.1:5173/api/v1/realtime',additional_headers=headers,origin=ORIGIN) as source:
            await source.send(json.dumps({'type':'start','sample_rate':16000,'channels':1,'encoding':'pcm_s16le','language':None,
                'client_token':token,'broadcast_id':created['broadcast_id'],'publisher_token':created['publisher_token']}))
            assert json.loads(await source.recv())['type']=='ready'
            async def receive():
                async for raw in source:
                    e=json.loads(raw)
                    if e['type'] in KINDS:owner_events[key(e)]=e;times[key(e)]=time.perf_counter()
                    assert e['type']!='error'
                    if e['type']=='completed':return
            receiver=asyncio.create_task(receive());started=time.perf_counter()
            for i in range(0,len(samples),1600):
                await source.send((np.clip(samples[i:i+1600],-1,1)*32767).astype('<i2').tobytes())
                await asyncio.sleep(max(0,started+min(i+1600,len(samples))/16000-time.perf_counter()))
            await source.send(json.dumps({'type':'stop'}))
            await asyncio.wait_for(receiver,45)
            await asyncio.wait_for(asyncio.gather(*consumers),10)
        assert owner_events and any(k[0]=='final' for k in owner_events)
        assert all('start_at' in e and 'end_at' in e for e in owner_events.values() if e['type'] in {'partial','final'})
        assert all(events==owner_events for events in watch_events)
        lag=max(max(0,watch_times[i][k]-times[k]) for i in range(2) for k in owner_events)
        assert lag<1
        await control.send(json.dumps({'type':'end'}))
        while True:
            e=json.loads(await control.recv())
            if e['type']=='ping':await control.send(json.dumps({'type':'pong'}))
            if e['type']=='broadcast_ended':break
        result={'audio_seconds':len(samples)/16000,'viewers':2,'text_events_per_viewer':len(owner_events),
                'streams_equal':True,'max_viewer_arrival_lag_seconds':round(lag,4),
                'elapsed_seconds':round(time.perf_counter()-started,3),'contains_content':False,'human_accuracy_verified':False}
        Path('runtime/broadcast-verification.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result,indent=2))

asyncio.run(main())
