import {test} from 'node:test';
import assert from 'node:assert/strict';
import {serverTimeRange} from '../src/timestamps.ts';

test('preserves server offset and formats dates across midnight',()=>{
  const a='2026-11-29T14:35:20.000+08:00',b='2026-11-29T14:35:25.230+08:00';
  assert.equal(serverTimeRange(a,b).label,'14:35:20 – 14:35:25');
  assert.match(serverTimeRange(a,b).detail,/2026-11-29 14:35:20 UTC\+08:00/);
  assert.equal(serverTimeRange('2026-12-31T23:59:58+08:00','2027-01-01T00:00:03+08:00').label,'2026-12-31 23:59:58 – 2027-01-01 00:00:03');
  assert.equal(serverTimeRange('2026-11-29T10:00:00Z','2026-11-29T10:00:01Z').label,'10:00:00 – 10:00:01');
});
test('missing, unzoned, invalid or reversed time is not inferred from the client',()=>{
  for(const [a,b] of [[undefined,undefined],['2026-11-29T14:35:20','2026-11-29T14:35:25'],['bad','bad'],['2026-11-29T14:35:25Z','2026-11-29T14:35:20Z']]){
    assert.equal(serverTimeRange(a,b).label,'时间待同步');
  }
});
