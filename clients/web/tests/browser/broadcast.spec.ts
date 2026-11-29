import {clickControl} from './controls';
import {test,expect,type Browser,type Page} from '@playwright/test';
import jsQR from 'jsqr';

// The dedicated fixture uses real transport without occupying the deployed model service.
test.skip(!process.env.QWEN_ASR_TEST_BASE_URL,'Run .venv/bin/python scripts/verify-broadcast.py for isolated broadcast checks.');

const join=async(page:Page)=>{
  await page.getByRole('button',{name:/^(查看广播|加入观看)$/}).click();
  await expect(page.locator('#broadcast-watch-state')).toContainText(/等待收音|正在广播/);
};
const utterances=(page:Page)=>page.locator('.utterance');
async function owner(page:Page){
  await page.goto('/');await clickControl(page,page.getByRole('button',{name:'开启字幕广播',exact:true}));
  await expect(page.locator('#broadcast-sharing')).toBeVisible();
  const link=await page.locator('#broadcast-link').getAttribute('href');
  return {link:link!,id:new URL(link!).searchParams.get('watch')!};
}
async function record(page:Page){
  await page.getByRole('button',{name:'开始收音',exact:true}).click();
  await expect(page.getByRole('button',{name:'结束收音',exact:true})).toBeEnabled();
  await page.waitForTimeout(420);
  await page.getByRole('button',{name:'结束收音',exact:true}).click();
  await expect(page.getByRole('button',{name:'开始收音',exact:true})).toBeEnabled();
}
async function viewer(browser:Browser,width=1440){
  const context=await browser.newContext({permissions:[],viewport:{width,height:900}});
  // Any attempt to acquire microphone input is a test failure.
  await context.addInitScript(()=>{if(navigator.mediaDevices)navigator.mediaDevices.getUserMedia=async()=>{throw new Error('viewer microphone must not be requested');};});
  const page=await context.newPage();return {context,page};
}

test('QR link, opt-in, two live viewers, independent clear and continuous broadcast',async({page,browser})=>{
  const {link,id}=await owner(page);
  expect(link).toBe(`${process.env.QWEN_ASR_TEST_PUBLIC_URL}/?watch=${id}`);
  await expect.poll(()=>page.locator('#broadcast-qr').evaluate((c:HTMLCanvasElement)=>c.width)).toBe(192);
  const pixels=await page.locator('#broadcast-qr').evaluate((c:HTMLCanvasElement)=>({width:c.width,height:c.height,data:Array.from(c.getContext('2d')!.getImageData(0,0,c.width,c.height).data)}));
  expect(jsQR(new Uint8ClampedArray(pixels.data),pixels.width,pixels.height)?.data).toBe(link);
  await clickControl(page,page.getByRole('button',{name:'放大二维码',exact:true}));
  await expect(page.locator('#broadcast-dialog')).toBeVisible();
  await expect(page.locator('#broadcast-qr-large')).toHaveJSProperty('width',320);
  await page.getByRole('button',{name:'关闭',exact:true}).click();
  const a=await viewer(browser),b=await viewer(browser,390);
  try{
    let watches=0;a.page.on('websocket',ws=>{if(ws.url().includes('/broadcast/watch'))watches++;});
    await a.page.goto('/');await expect(a.page.locator('#broadcast-discovery')).toBeVisible();
    expect(watches).toBe(0);
    await record(page);await expect(utterances(page)).toHaveCount(1);
    await expect(utterances(a.page)).toHaveCount(0);expect(watches).toBe(0);
    await join(a.page);
    await b.page.goto(`/?watch=${id}`);await expect(b.page.locator('#http-help')).toBeHidden();
    await join(b.page);await expect(page.locator('#broadcast-count')).toHaveText('2 人观看');
    await expect(utterances(a.page)).toHaveCount(0);await expect(utterances(b.page)).toHaveCount(0);
    await record(page);
    await expect(utterances(a.page)).toHaveCount(1);await expect(utterances(b.page)).toHaveCount(1);
    await expect(a.page.locator('.workspace>aside')).toBeHidden();
    await expect(b.page.locator('.utterance p')).toHaveCSS('font-size','28px');
    expect(await b.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await clickControl(a.page,a.page.getByRole('button',{name:'清空',exact:true}));
    await expect(utterances(a.page)).toHaveCount(0);await expect(utterances(b.page)).toHaveCount(1);
    await record(page);await expect(utterances(a.page)).toHaveCount(1);await expect(utterances(b.page)).toHaveCount(2);
    await a.page.reload();await expect(utterances(a.page)).toHaveCount(0);await join(a.page);
    await expect(utterances(a.page)).toHaveCount(0);
    await clickControl(page,page.getByRole('button',{name:'结束广播',exact:true}));
    await expect(b.page.locator('#broadcast-watch-state')).toContainText('广播已结束');
    await expect(utterances(b.page)).toHaveCount(2);
    await b.page.screenshot({path:'../../.cache/broadcast-mobile.png',fullPage:true,animations:'disabled'});
    await clickControl(b.page,b.page.getByRole('button',{name:'退出观看',exact:true}));
    await expect(utterances(b.page)).toHaveCount(0);await expect(b.page.getByRole('button',{name:'开始收音',exact:true})).toBeVisible();
    await a.page.reload();await expect(a.page.locator('#broadcast-watch-state')).toContainText('广播已结束');
    await expect(a.page.getByRole('button',{name:'加入观看',exact:true})).toBeHidden();
  }finally{await a.context.close();await b.context.close();}
});

test('viewer reconnect gets no history; source close ends the room',async({page,browser})=>{
  const {id}=await owner(page);const a=await viewer(browser);
  try{
    await a.page.goto(`/?watch=${id}`);await join(a.page);await record(page);
    await expect(utterances(a.page)).toHaveCount(1);
    await a.context.setOffline(true);
    await expect(a.page.locator('#broadcast-watch-state')).toContainText('广播连接中断');
    await record(page);
    await a.context.setOffline(false);
    await expect(a.page.locator('#broadcast-watch-state')).toContainText('中断期间的字幕未补发',{timeout:15000});
    await expect(utterances(a.page)).toHaveCount(1);
    await record(page);await expect(utterances(a.page)).toHaveCount(2);
    await page.screenshot({path:'../../.cache/broadcast-owner.png',fullPage:true,animations:'disabled'});
    await a.page.screenshot({path:'../../.cache/broadcast-desktop.png',fullPage:true,animations:'disabled'});
    await page.reload();await expect(a.page.locator('#broadcast-watch-state')).toContainText('广播已结束');
    await expect(utterances(a.page)).toHaveCount(2);
  }finally{await a.context.close();}
});

test('dismiss leaves a manual entry and never joins implicitly',async({page,browser})=>{
  await owner(page);const a=await viewer(browser);
  try{
    await a.page.goto('/');await expect(a.page.locator('#broadcast-discovery')).toBeVisible();
    await a.page.getByRole('button',{name:'暂不查看',exact:true}).click();
    await expect(a.page.locator('#broadcast-discovery')).toHaveClass(/dismissed/);
    await expect(a.page.getByRole('button',{name:'暂不查看',exact:true})).toBeHidden();
    await expect(a.page.locator('.workspace>aside')).toBeVisible();
    await join(a.page);await expect(a.page.locator('.workspace>aside')).toBeHidden();
    await clickControl(page,page.getByRole('button',{name:'结束广播',exact:true}));
  }finally{await a.context.close();}
});

test('watch revisions, overlap lanes, clear ownership and font controls',async({page,browser})=>{
  const {id}=await owner(page);const a=await viewer(browser);
  let send:(data:Record<string,unknown>)=>void=()=>{throw new Error('watch socket not ready');};
  try{
    await a.page.routeWebSocket('**/api/v1/broadcast/watch',ws=>{
      send=data=>ws.send(JSON.stringify(data));
      ws.onMessage(raw=>{
        if(typeof raw==='string'&&JSON.parse(raw).type==='join')send({type:'watch_ready',broadcast_id:id,state:'recording',sequence:0});
      });
    });
    await a.page.goto(`/?watch=${id}`);await join(a.page);
    let sequence=0;
    const text=(changes:Record<string,unknown>={})=>send({type:'partial',broadcast_id:id,sequence:++sequence,session_id:'synthetic',segment_id:'a',revision:1,start:0,end:1,text:'中文 English <img src=x>',speaker_id:null,speaker_status:'provisional',overlap_group_id:'two',...changes});
    text();await expect(a.page.locator('.pending')).toHaveText('识别中');await expect(a.page.locator('.utterance img')).toHaveCount(0);
    text({type:'final',revision:2,text:'第一路字幕',speaker_id:1,speaker_status:'confirmed'});
    text({type:'final',segment_id:'b',text:'第二路字幕',speaker_id:2,speaker_status:'confirmed'});
    await expect(utterances(a.page)).toHaveCount(2);await expect(a.page.locator('.overlap')).toHaveCount(2);
    text({type:'speaker_update',revision:3,speaker_id:4,speaker_status:'confirmed'});
    await expect(a.page.locator('.utterance strong').first()).toHaveText('说话人 4');
    text({revision:1,text:'旧修订不得覆盖'});await expect(a.page.locator('.utterance p').first()).toHaveText('第一路字幕');
    await a.page.getByRole('button',{name:'转写字号 44 像素',exact:true}).click();await expect(a.page.locator('.utterance p').first()).toHaveCSS('font-size','44px');
    await clickControl(a.page,a.page.getByRole('button',{name:'清空',exact:true}));
    text({type:'final',revision:4,text:'清空片段不得复现'});text({type:'final',segment_id:'c',text:'新片段'});
    await expect(utterances(a.page)).toHaveCount(1);await expect(a.page.locator('.utterance p')).toHaveText('新片段');
    await clickControl(page,page.getByRole('button',{name:'结束广播',exact:true}));
  }finally{await a.context.close();}
});

test('invalid and stale QR targets never join the current new room',async({page,browser})=>{
  await owner(page);const a=await viewer(browser);
  try{
    for(const query of ['', 'not-a-valid-id', 'z'.repeat(32)]){
      await a.page.goto(`/?watch=${query}`);
      await expect(a.page.locator('#broadcast-watch-state')).toContainText(/链接无效|已结束|不存在/);
      await expect(a.page.getByRole('button',{name:'加入观看',exact:true})).toBeHidden();
      await expect(a.page.locator('#http-help')).toBeHidden();
      await expect(page.locator('#broadcast-count')).toHaveText('0 人观看');
    }
    await clickControl(page,page.getByRole('button',{name:'结束广播',exact:true}));
  }finally{await a.context.close();}
});

test('server timestamp labels agree across viewer timezones and incorrect clocks',async({page,browser})=>{
  const {id}=await owner(page);
  const contexts=await Promise.all(['Pacific/Honolulu','Asia/Tokyo'].map(timezoneId=>browser.newContext({timezoneId,permissions:[]})));
  try{
    const viewers:Page[]=[];
    for(const context of contexts){
      await context.addInitScript(()=>{Date.now=()=>0;});
      const watch=await context.newPage();await watch.goto(`/?watch=${id}`);await join(watch);viewers.push(watch);
    }
    await record(page);
    const source=page.locator('.utterance time').last();await expect(source).toHaveAttribute('datetime',/^\d{4}-\d{2}-\d{2}T.*[+-]\d{2}:\d{2}$/);
    const text=await source.textContent();expect(text).toMatch(/^\d{2}:\d{2}:\d{2} – \d{2}:\d{2}:\d{2}$/);
    const title=await source.getAttribute('title');
    for(const watch of viewers){
      await expect(watch.locator('.utterance time').last()).toHaveText(text!);
      await expect(watch.locator('.utterance time').last()).toHaveAttribute('title',title!);
      expect(await watch.evaluate(()=>Date.now())).toBe(0);
    }
    await clickControl(page,page.getByRole('button',{name:'结束广播',exact:true}));
  }finally{for(const context of contexts)await context.close();}
});
