"""Five-minute, real-time public-sample engineering check. No content is saved."""
import asyncio,json,time
from pathlib import Path
import numpy as np
import psutil
from websockets.asyncio.client import connect
from qwen_asr_server.benchmark import public_samples
from qwen_asr_server.processes import health

from local_session import session_headers

async def main():
    headers=session_headers()
    zh,en=public_samples(4);quiet=np.zeros(12800,dtype=np.float32)
    enrollment=np.concatenate([zh,quiet,en,quiet])
    total=300*16000
    samples=np.concatenate([enrollment,np.resize(zh+en,total-len(enrollment))])
    pid=json.loads(Path('runtime/processes.json').read_text())['server']['pid']
    proc=psutil.Process(pid);peak=0;backlog=0.;events=0;finals=0;pairs=set();speakers=set();errors=[]
    first=None;max_end_delay=0.;max_segment_age=0.
    async with connect('ws://127.0.0.1:8000/api/v1/realtime',additional_headers=headers,origin='http://127.0.0.1:5173',max_queue=64) as ws:
        await ws.send(json.dumps({'type':'start','sample_rate':16000,'channels':1,'encoding':'pcm_s16le','language':None}))
        assert json.loads(await ws.recv())['type']=='ready'
        start=time.perf_counter()
        async def receive():
            nonlocal events,first,finals,max_end_delay,max_segment_age
            async for payload in ws:
                e=json.loads(payload);events+=1;now=time.perf_counter()-start
                if e['type'] in ('partial','final') and e.get('text'):
                    if first is None:first=now
                    max_end_delay=max(max_end_delay,now-e['end']);max_segment_age=max(max_segment_age,now-e['start'])
                    if e.get('speaker_id') is not None:speakers.add(e['speaker_id'])
                    if e.get('overlap_group_id'):pairs.add(e['overlap_group_id'])
                    if e['type']=='final':finals+=1
                if e['type'] in ('error','warning'):errors.append(e.get('code'))
                if e['type']=='completed':return e['reason']
        reader=asyncio.create_task(receive())
        for i in range(0,total,1600):
            if reader.done():break
            await ws.send((np.clip(samples[i:i+1600],-1,1)*32767).astype('<i2').tobytes())
            if i%16000==0:
                peak=max(peak,proc.memory_info().rss)
                state=await asyncio.to_thread(health,8000);backlog=max(backlog,state['backlog_seconds'])
                if i%(30*16000)==0:print(json.dumps({'sent_seconds':i/16000,'backlog_seconds':state['backlog_seconds'],'rss_gib':round(peak/1024**3,3)}),flush=True)
            await asyncio.sleep(max(0,start+(i+1600)/16000-time.perf_counter()))
        await ws.send(json.dumps({'type':'stop'}))
        reason=await asyncio.wait_for(reader,45)
    result={'kind':'five-minute public-mixture real-time integration','audio_seconds':total/16000,'elapsed_seconds':time.perf_counter()-start,'first_text_seconds':first,'maximum_observed_backlog_seconds':backlog,'peak_process_rss_gib':peak/1024**3,'events':events,'final_rows':finals,'overlap_groups':len(pairs),'speaker_ids':sorted(speakers),'max_end_delay_seconds':max_end_delay,'max_segment_age_seconds':max_segment_age,'codes':errors,'reason':reason,'contains_content':False,'human_four_speaker_accuracy_verified':False}
    result['engineering_pass']=reason=='stopped' and not errors and backlog<10 and max_segment_age<15 and bool(pairs) and len(speakers)>=2
    Path('runtime/sustained-verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2),flush=True)
    assert result['engineering_pass']

asyncio.run(main())
