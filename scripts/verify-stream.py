"""Developer-only public-sample websocket check; never writes audio or text."""
import asyncio,json,time
from pathlib import Path
import numpy as np
from websockets.asyncio.client import connect
from qwen_asr_server.benchmark import public_samples

from local_session import session_headers

async def main():
    headers=session_headers()
    zh,en=public_samples(4)
    quiet=np.zeros(12800,dtype=np.float32)
    samples=np.concatenate([zh,quiet,en,quiet,zh+en,quiet,en[16000:21920]])
    events=[];started=time.perf_counter();first=None
    async with connect('ws://127.0.0.1:8000/api/v1/realtime',additional_headers=headers,origin='http://127.0.0.1:5173') as ws:
        await ws.send(json.dumps({'type':'start','sample_rate':16000,'channels':1,'encoding':'pcm_s16le','language':None}))
        ready=json.loads(await ws.recv());assert ready['type']=='ready',ready.get('code')
        started=time.perf_counter()
        async def receive():
            nonlocal first
            async for payload in ws:
                e=json.loads(payload)
                row={k:v for k,v in e.items() if k not in ('text','message','nickname')}
                if 'text' in e:
                    row['text_chars']=len(e['text'])
                    if e['text'] and first is None:first=time.perf_counter()-started
                row['wall_seconds']=round(time.perf_counter()-started,3)
                events.append(row)
                if e['type']=='completed':return
        receiver=asyncio.create_task(receive())
        for i in range(0,len(samples),1600):
            await ws.send((np.clip(samples[i:i+1600],-1,1)*32767).astype('<i2').tobytes())
            await asyncio.sleep(max(0,started+min(i+1600,len(samples))/16000-time.perf_counter()))
        await ws.send(json.dumps({'type':'stop'}))
        await asyncio.wait_for(receiver,45)
    result={'kind':'public-sample real-time websocket integration','audio_seconds':len(samples)/16000,'elapsed_seconds':time.perf_counter()-started,'first_text_seconds':first,'contains_content':False,'events':events,'human_accuracy_verified':False}
    Path('runtime/stream-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'audio_seconds':result['audio_seconds'],'elapsed_seconds':result['elapsed_seconds'],'first_text_seconds':first,'types':{kind:sum(e['type']==kind for e in events) for kind in set(e['type'] for e in events)},'speaker_ids':sorted({e['speaker_id'] for e in events if e.get('speaker_id') is not None})},indent=2))
    assert events and events[-1]['type']=='completed'
    assert not any(e['type']=='error' for e in events)
    assert any(e['type']=='final' for e in events)

asyncio.run(main())
