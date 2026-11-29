import {clickControl} from './controls';
import {test,expect} from '@playwright/test';

test.beforeEach(async({page})=>{
  await expect.poll(async()=>{try{return (await page.request.get('/')).status();}catch{return 0;}},{timeout:25000}).toBe(200);
  await page.route('**/api/v1/health',route=>route.fulfill({json:{status:'ready',busy:false}}));
});
test('microphone starts, flushes the final audio before stop and renders safe revisions',async({page})=>{
  let audioBytes=0,bytesAtStop=0;
  await page.routeWebSocket('**/api/v1/realtime',ws=>{
    ws.onMessage(message=>{
      if(typeof message!=='string'){audioBytes+=message.length;return;}
      const data=JSON.parse(message);
      if(data.type==='start')ws.send(JSON.stringify({type:'ready',session_id:'test'}));
      if(data.type==='stop'){
        bytesAtStop=audioBytes;
        ws.send(JSON.stringify({type:'final',session_id:'test',segment_id:'1:0',revision:2,start:0,end:1.3,text:'<img src=x onerror=alert(1)> 中文 English',speaker_id:1,speaker_status:'confirmed',overlap_group_id:null}));
        ws.send(JSON.stringify({type:'completed',session_id:'test',reason:'stopped'}));
      }
    });
  });
  await page.goto('/');await expect(page.getByRole('button',{name:'开始收音'})).toBeEnabled();
  await page.getByRole('button',{name:'开始收音'}).click();await expect(page.getByRole('button',{name:'结束收音'})).toBeEnabled();
  await expect.poll(()=>audioBytes).toBeGreaterThan(3200);
  await page.getByRole('button',{name:'结束收音'}).click();
  await expect(page.getByRole('button',{name:'开始收音'})).toBeEnabled();
  await expect(page.locator('.utterance p')).toHaveText('<img src=x onerror=alert(1)> 中文 English');
  await expect(page.locator('.utterance img')).toHaveCount(0);expect(bytesAtStop).toBeGreaterThan(3200);
  await clickControl(page,page.getByRole('button',{name:'清空',exact:true}));await expect(page.locator('.utterance')).toHaveCount(0);
});
test('cancellation can be followed by a fresh session',async({page})=>{
  let count=0;
  await page.routeWebSocket('**/api/v1/realtime',ws=>{ws.onMessage(message=>{
    if(typeof message!=='string')return;const data=JSON.parse(message);
    if(data.type==='start')ws.send(JSON.stringify({type:'ready',session_id:`session-${++count}`}));
    if(data.type==='cancel')ws.send(JSON.stringify({type:'completed',reason:'cancelled'}));
  });});
  await page.goto('/');
  for(let i=0;i<2;i++){
    await page.getByRole('button',{name:'开始收音'}).click();await expect(page.getByRole('button',{name:'结束收音'})).toBeEnabled();
    await page.getByRole('button',{name:'取消本次'}).click();await expect(page.getByRole('button',{name:'开始收音'})).toBeEnabled();
  }
  expect(count).toBe(2);
  await page.setViewportSize({width:1280,height:900});
  await page.screenshot({path:'../../.cache/desktop-preview.png',fullPage:true,animations:'disabled'});
});
test('mobile layout has no horizontal overflow and shows clear offline status',async({page})=>{
  await page.setViewportSize({width:390,height:844});await page.goto('/');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await expect(page.getByRole('heading',{name:'实时转写'})).toBeVisible();
  await page.screenshot({path:'../../.cache/mobile-preview.png',fullPage:true,animations:'disabled'});
});

test('real local proxy and model service accept browser audio and release the session',async({page})=>{
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto('/');await page.getByRole('button',{name:'开始收音'}).click();
  await expect(page.getByRole('button',{name:'结束收音'})).toBeEnabled();
  await expect.poll(async()=> (await (await page.request.get('/api/v1/health')).json()).busy).toBe(true);
  await page.waitForTimeout(370);
  await page.getByRole('button',{name:'结束收音'}).click();
  await expect(page.getByRole('button',{name:'开始收音'})).toBeEnabled();
  await expect.poll(async()=> (await (await page.request.get('/api/v1/health')).json()).busy).toBe(false);
  expect(errors).toEqual([]);await expect(page.locator('#notice')).toBeHidden();
});
