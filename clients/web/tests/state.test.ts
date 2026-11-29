import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Resampler} from '../src/resampler.ts';
import {Transcript} from '../src/transcript.ts';

test('48k and 44.1k stream conversion preserves duration, tail and chunk boundaries',()=>{
  for(const rate of [48000,44100,16000]){
    const x=Float32Array.from({length:rate},(_,i)=>Math.sin(2*Math.PI*1000*i/rate));
    const batch=new Resampler(rate),stream=new Resampler(rate);
    const expected=[...batch.push(x),...batch.flush()];const result:number[]=[];
    for(let i=0;i<x.length;i+=128)result.push(...stream.push(x.slice(i,i+128)));
    result.push(...stream.flush());assert.equal(result.length,16000);assert.deepEqual(result,expected);
    assert.equal(stream.flush().length,0);
  }
});
test('anti-aliasing attenuates 12kHz before 48k to 16k conversion',()=>{
  const rms=(freq:number)=>{const r=new Resampler(48000);const x=Float32Array.from({length:48000},(_,i)=>Math.sin(2*Math.PI*freq*i/48000));const y=[...r.push(x),...r.flush()].slice(100,-100);return Math.sqrt(y.reduce((sum,v)=>sum+v*v,0)/y.length);};
  assert.ok(rms(1000)>.65);assert.ok(rms(12000)<.02);
});
test('late revisions, clear, identity updates and new sessions preserve display ownership',()=>{
  const t=new Transcript();const base={type:'partial' as const,session_id:'a',segment_id:'1:0',revision:1,start:10,end:12,text:'临时内容',speaker_id:null,speaker_status:'provisional' as const};
  t.apply(base);t.apply({...base,type:'final',revision:3,text:'确定内容'});
  assert.equal(t.apply({...base,revision:2}),false);
  t.apply({...base,type:'speaker_update',revision:4,speaker_id:2,speaker_status:'confirmed'});
  assert.equal(t.ordered()[0].text,'确定内容');assert.equal(t.ordered()[0].speaker,2);
  t.apply({...base,session_id:'b',start:0,text:'下一会话'});
  assert.deepEqual(t.ordered().map(r=>r.session),['a','b']);
  t.clear();assert.equal(t.apply({...base,type:'final',revision:5}),false);assert.equal(t.rows.size,0);
});

test('server wall times survive revisions and speaker updates',()=>{
  const t=new Transcript();
  const base={type:'partial' as const,session_id:'clock',segment_id:'a',revision:1,start:0,end:2,start_at:'2026-11-29T14:35:20.000+08:00',end_at:'2026-11-29T14:35:22.000+08:00',text:'字幕',speaker_id:null,speaker_status:'provisional' as const};
  t.apply(base);t.apply({...base,type:'final',revision:2,end:5,end_at:'2026-11-29T14:35:25.000+08:00'});
  t.apply({type:'speaker_update',session_id:'clock',segment_id:'a',revision:3,speaker_id:1,speaker_status:'confirmed'});
  assert.equal(t.ordered()[0].startAt,base.start_at);assert.equal(t.ordered()[0].endAt,'2026-11-29T14:35:25.000+08:00');
  assert.equal(t.apply({...base,revision:1}),false);
});
