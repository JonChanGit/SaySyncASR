import {clickControl} from './controls';
import {test,expect,type Page,type WebSocketRoute} from '@playwright/test';

async function transcription(page:Page){
  let connection:WebSocketRoute|undefined;
  await page.route('**/api/v1/health',route=>route.fulfill({json:{status:'ready',busy:false}}));
  await page.routeWebSocket('**/api/v1/realtime',ws=>{
    connection=ws;
    ws.onMessage(message=>{
      if(typeof message==='string'&&JSON.parse(message).type==='start')ws.send(JSON.stringify({type:'ready',session_id:'readability'}));
    });
  });
  await page.goto('/');
  await page.getByRole('button',{name:'开始收音',exact:true}).click();
  await expect(page.getByRole('button',{name:'结束收音',exact:true})).toBeEnabled();
  const send=(index:number,changes:Record<string,unknown>={})=>connection!.send(JSON.stringify({
    type:'final',session_id:'readability',segment_id:String(index),revision:1,start:index*2,end:index*2+2,
    speaker_id:index%2+1,speaker_status:'confirmed',overlap_group_id:index<2?'overlap-demo':null,
    text:'让每一个声音，都清楚地显示在这里。中文 English mixed speech. '+('LongEnglishWord'.repeat(8)),...changes,
  }));
  for(let i=0;i<12;i++)send(i);
  await expect(page.locator('.utterance')).toHaveCount(12);
  await atBottom(page);
  return send;
}
async function atBottom(page:Page){
  await expect.poll(()=>page.locator('#transcripts').evaluate(box=>Math.abs(box.scrollHeight-box.clientHeight-box.scrollTop))).toBeLessThan(2);
}
async function scrollAway(page:Page){
  await page.locator('#transcripts').evaluate(box=>{box.scrollTop=0;});
  await expect(page.locator('#transcripts')).toHaveJSProperty('scrollTop',0);
}
for(const width of [1024,1440,1920,2560])test(`full-width desktop readability at ${width}px`,async({page})=>{
  await page.setViewportSize({width,height:1000});
  const send=await transcription(page);
  send(12,{type:'partial',speaker_id:null,speaker_status:'provisional'});
  await expect(page.locator('.partial .pending')).toHaveText('识别中');
  for(const size of [28,36,44]){
    await page.getByRole('button',{name:`转写字号 ${size} 像素`,exact:true}).click();
    await expect(page.locator('.utterance p').first()).toHaveCSS('font-size',`${size}px`);
    await expect(page.locator('.partial p')).toHaveCSS('font-size',`${size}px`);
    await atBottom(page);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    expect(await page.locator('#transcripts').evaluate(box=>box.scrollWidth<=box.clientWidth)).toBe(true);
  }
  const bounds=await page.locator('.transcript-card').boundingBox();
  const aside=await page.locator('.workspace>aside').boundingBox();
  expect(aside!.width).toBe(260);
  expect(bounds!.x).toBe((width>1600?32:24)+260+24);
  expect(width-bounds!.x-bounds!.width).toBe(width>1600?32:24);
  await expect(page.locator('.utterance strong').first()).toHaveCSS('font-size','18px');
  await expect(page.locator('.utterance time').first()).toHaveCSS('font-size','13px');
  await page.getByRole('button',{name:'转写字号 36 像素',exact:true}).click();
  if(width===1920||width===1024)await page.screenshot({path:`../../.cache/readability-${width}.png`,fullPage:true,animations:'disabled'});
});

test('always follows updates, revisions, identity, font and viewport changes',async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  const send=await transcription(page);
  await atBottom(page);
  await scrollAway(page);send(12,{type:'partial'});await expect(page.locator('.utterance')).toHaveCount(13);await atBottom(page);
  await scrollAway(page);send(12,{revision:2,text:'修订后的最新内容',type:'final'});
  await expect(page.locator('.utterance p').last()).toHaveText('修订后的最新内容');await atBottom(page);
  await scrollAway(page);send(0,{type:'speaker_update',revision:2,speaker_id:4});
  await expect(page.locator('.utterance strong').first()).toHaveText('说话人 4');await atBottom(page);
  await scrollAway(page);await page.getByRole('button',{name:'转写字号 44 像素',exact:true}).click();await atBottom(page);
  await expect(page.getByRole('button',{name:'转写字号 44 像素',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'转写字号 28 像素',exact:true}).focus();await page.keyboard.press('Enter');
  await expect(page.getByRole('button',{name:'转写字号 28 像素',exact:true})).toHaveAttribute('aria-pressed','true');await atBottom(page);
  await scrollAway(page);await page.setViewportSize({width:1024,height:800});await atBottom(page);
  await page.evaluate(()=>{
    Object.defineProperty(navigator,'clipboard',{value:{writeText:async(text:string)=>{document.documentElement.dataset.copied=text;}}});
  });
  await clickControl(page,page.getByRole('button',{name:'复制',exact:true}));
  await expect(page.locator('#toast')).toHaveText('已复制当前文字');
  expect(await page.evaluate(()=>document.documentElement.dataset.copied)).toContain('修订后的最新内容');
  await clickControl(page,page.getByRole('button',{name:'取消本次',exact:true}));
  await page.reload();
  await expect(page.getByRole('button',{name:'转写字号 36 像素',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.utterance')).toHaveCount(0);
});

test('mobile keeps its typography and follows the latest text',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const send=await transcription(page);
  await expect(page.getByRole('group',{name:'转写字号'})).toBeHidden();
  await expect(page.locator('.utterance p').first()).toHaveCSS('font-size','13px');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await scrollAway(page);send(12);await expect(page.locator('.utterance')).toHaveCount(13);await atBottom(page);
  await page.screenshot({path:'../../.cache/readability-mobile.png',fullPage:true,animations:'disabled'});
  await clickControl(page,page.getByRole('button',{name:'取消本次',exact:true}));
  await clickControl(page,page.getByRole('button',{name:'清空',exact:true}));await expect(page.locator('.utterance')).toHaveCount(0);
});

test('mobile wraps dated server ranges and labels legacy events pending',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const send=await transcription(page);
  send(12,{start_at:'2026-12-31T23:59:58.000+08:00',end_at:'2027-01-01T00:00:03.000+08:00'});
  await expect(page.locator('.utterance time').last()).toHaveText('2026-12-31 23:59:58 – 2027-01-01 00:00:03');
  await expect(page.locator('.utterance time').last()).toHaveAttribute('title',/UTC\+08:00/);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  expect(await page.locator('#transcripts').evaluate(box=>box.scrollWidth<=box.clientWidth)).toBe(true);
  await atBottom(page);
  await page.screenshot({path:'../../.cache/server-time-mobile.png',fullPage:true,animations:'disabled'});
  send(13);await expect(page.locator('.utterance time').last()).toHaveText('时间待同步');
});
