import {test,expect,type Page,type WebSocketRoute} from '@playwright/test';
import {openTools,closeTools,clickControl} from './controls';

test.skip(!process.env.QWEN_ASR_TEST_BASE_URL,'Use the isolated browser fixture to avoid interrupting deployed capture.');

async function room(page:Page){
  await page.goto('/');await openTools(page);
  await page.getByRole('button',{name:'开启字幕广播',exact:true}).click();
  await expect(page.locator('#broadcast-link')).toBeVisible();
  const id=new URL((await page.locator('#broadcast-link').getAttribute('href'))!).searchParams.get('watch')!;
  await closeTools(page);return id;
}
async function watch(page:Page,id:string){
  await page.goto(`/?watch=${id}`);await page.getByRole('button',{name:'加入观看',exact:true}).click();
  await expect(page.locator('#mobile-state')).toHaveText('等待收音');
}
async function expectCompact(page:Page,height:number){
  await expect.poll(()=>page.locator('.mobile-header').evaluate(n=>n.getBoundingClientRect().height)).toBe(56);
  const bounds=await page.locator('#transcripts').boundingBox();
  expect(bounds!.y).toBe(56);expect(Math.round(bounds!.y+bounds!.height)).toBe(height);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth&&document.documentElement.scrollHeight<=innerHeight)).toBe(true);
  await expect(page.locator('.header')).toBeHidden();await expect(page.locator('.transcript-header')).toBeHidden();
}

for(const width of [320,375,390,430,768,900])test(`compact source fills viewport at ${width}px`,async({page})=>{
  await page.setViewportSize({width,height:844});await page.goto('/');
  await expect(page.getByRole('button',{name:'开始收音',exact:true})).toBeEnabled();
  await expectCompact(page,844);
  await expect(page.getByRole('button',{name:'打开工具菜单',exact:true})).toHaveAttribute('aria-expanded','false');
  await openTools(page);await expect(page.getByRole('combobox',{name:'麦克风',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'开启字幕广播',exact:true})).toBeVisible();
  expect(await page.locator('#mobile-tools').evaluate(n=>n.scrollWidth<=n.clientWidth)).toBe(true);
  await closeTools(page);await expect(page.locator('#mobile-menu')).toBeFocused();
  if(width===390)await page.screenshot({path:'../../.cache/compact-source.png',animations:'disabled'});
});

test('menu and breakpoint changes preserve capture and device nodes',async({page})=>{
  await page.setViewportSize({width:390,height:844});await page.goto('/');
  let sockets=0;page.on('websocket',ws=>{if(ws.url().includes('/realtime'))sockets++;});
  await expect(page.locator("#device")).toBeAttached();
  await page.evaluate(()=>{(window as any).originalDevice=document.querySelector('#device');});
  await page.getByRole('button',{name:'开始收音',exact:true}).click();
  await expect(page.getByRole('button',{name:'结束收音',exact:true})).toBeEnabled();
  await openTools(page);await expect(page.getByRole('combobox',{name:'麦克风',exact:true})).toBeDisabled();
  await closeTools(page);await page.setViewportSize({width:1024,height:900});
  await expect(page.locator('.capture-card #record')).toBeVisible();
  await expect(page.locator('.header')).toBeVisible();await expect(page.locator('#mobile-tools')).toBeHidden();
  await page.setViewportSize({width:844,height:390});await expectCompact(page,390);
  await expect(page.getByRole('button',{name:'结束收音',exact:true})).toBeEnabled();
  expect(sockets).toBe(1);
  expect(await page.evaluate(()=>document.querySelector('#device')===(window as any).originalDevice)).toBe(true);
  expect(await page.locator('#record').count()).toBe(1);
  await clickControl(page,page.getByRole('button',{name:'取消本次',exact:true}));
  await expect(page.getByRole('button',{name:'开始收音',exact:true})).toBeEnabled();
});

test('watch page keeps size, full height, QR tools and safe menu focus',async({page,browser})=>{
  await page.setViewportSize({width:390,height:844});const id=await room(page);
  const context=await browser.newContext({viewport:{width:390,height:844},permissions:[]});
  try{
    const viewer=await context.newPage();await watch(viewer,id);await expectCompact(viewer,844);
    await openTools(viewer);await expect(viewer.getByRole('combobox',{name:'麦克风',exact:true})).toHaveCount(0);
    await viewer.getByRole('button',{name:'转写字号 20 像素',exact:true}).click();
    await viewer.keyboard.press('Escape');await expect(viewer.locator('#mobile-menu')).toBeFocused();
    await expect(viewer.locator('.transcript-card')).toHaveCSS('--transcript-font-size','20px');
    await openTools(viewer);await viewer.mouse.click(10,10);await expect(viewer.locator('#mobile-tools')).toBeHidden();
    await viewer.setViewportSize({width:1024,height:900});
    await expect(viewer.locator('.transcript-card')).toHaveCSS('--transcript-font-size','20px');
    await expect(viewer.locator('.transcript-tools')).toBeVisible();
    await viewer.setViewportSize({width:390,height:700});await expectCompact(viewer,700);
    await openTools(viewer);await expect(viewer.getByRole('button',{name:'转写字号 20 像素',exact:true})).toHaveAttribute('aria-pressed','true');await closeTools(viewer);
    await page.getByRole('button',{name:'开始收音',exact:true}).click();await expect(page.getByRole('button',{name:'结束收音',exact:true})).toBeEnabled();
    await page.waitForTimeout(420);await page.getByRole('button',{name:'结束收音',exact:true}).click();
    await expect(viewer.locator('.utterance')).toHaveCount(1);await expect(viewer.locator('.utterance p')).toHaveCSS('font-size','20px');
    await viewer.screenshot({path:'../../.cache/compact-watch.png',animations:'disabled'});
    await openTools(page);await expect(page.locator('#broadcast-qr')).toBeVisible();
    await page.screenshot({path:'../../.cache/compact-tools.png',animations:'disabled'});
    await page.getByRole('button',{name:'放大二维码',exact:true}).click();await expect(page.locator('#broadcast-dialog')).toBeVisible();
    await page.getByRole('button',{name:'关闭',exact:true}).click();await expect(page.locator('#mobile-tools')).toBeVisible();
    await page.getByRole('button',{name:'结束广播',exact:true}).click();await closeTools(page);
    await expect(viewer.locator('#mobile-state')).toHaveText('已结束');await expect(viewer.locator('.utterance')).toHaveCount(1);
    await clickControl(viewer,viewer.getByRole('button',{name:'退出观看',exact:true}));await expect(viewer.locator('.utterance')).toHaveCount(0);
  }finally{await context.close();}
});

test('recovery notice expires but gap detail and terminal status remain',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const id='a'.repeat(32);let attempts=0;let route:WebSocketRoute;
  await page.route('**/api/v1/broadcast',r=>r.fulfill({json:{active:true,broadcast_id:id,state:'waiting',viewers:0}}));
  await page.routeWebSocket('**/api/v1/broadcast/watch',ws=>{
    route=ws;attempts++;
    ws.onMessage(raw=>{if(typeof raw==='string'&&JSON.parse(raw).type==='join')ws.send(JSON.stringify({type:'watch_ready',broadcast_id:id,state:'waiting',sequence:0}));});
  });
  await watch(page,id);route!.close();
  await expect(page.locator('#mobile-state')).toHaveText('重连中');
  await expect(page.locator('#mobile-alert')).toContainText('中断期间的字幕未补发',{timeout:10000});
  await expect(page.locator('#mobile-state')).toHaveText('等待收音');
  await expect(page.locator('#mobile-alert')).toBeHidden({timeout:7000});
  await expectCompact(page,844);await openTools(page);
  await expect(page.locator('#broadcast-gap-note')).toBeVisible();await closeTools(page);
  route!.send(JSON.stringify({type:'broadcast_ended',broadcast_id:id,reason:'ended'}));
  await expect(page.locator('#mobile-state')).toHaveText('已结束');expect(attempts).toBe(2);
});

test('ignored discovery becomes a header entry and still needs consent',async({page})=>{
  await page.setViewportSize({width:320,height:700});const id='b'.repeat(32);
  let watches=0;page.on('websocket',ws=>{if(ws.url().includes('/broadcast/watch'))watches++;});
  await page.route('**/api/v1/broadcast',r=>r.fulfill({json:{active:true,broadcast_id:id,state:'waiting',viewers:0}}));
  await page.goto('/');await expect(page.locator('#broadcast-discovery')).toBeVisible();
  await page.getByRole('button',{name:'暂不查看',exact:true}).click();
  await expect(page.locator('#broadcast-discovery')).toBeHidden();await expect(page.getByRole('button',{name:'查看可用广播',exact:true})).toBeVisible();
  expect(watches).toBe(0);await expectCompact(page,700);
  await page.getByRole('button',{name:'查看可用广播',exact:true}).click();
  await expect(page.getByRole('button',{name:'查看广播',exact:true})).toBeVisible();expect(watches).toBe(0);
});

test('insecure mobile HTTP shows compact setup and can watch without microphone',async({page})=>{
  await page.setViewportSize({width:390,height:844});const id='c'.repeat(32);let viewing=false;
  await page.route('http://mobile.test:18173/**',async route=>{
    const url=new URL(route.request().url());
    if(url.pathname==='/api/v1/health'){await route.fulfill({json:{status:'ready',busy:false,https_port:5174}});return;}
    if(url.pathname==='/api/v1/broadcast'){await route.fulfill({json:{active:viewing,broadcast_id:viewing?id:null,state:'waiting',viewers:0}});return;}
    url.hostname='127.0.0.1';
    await route.fulfill({response:await route.fetch({url:url.href,headers:{...route.request().headers(),host:url.host}})});
  });
  await page.routeWebSocket('**/api/v1/broadcast/watch',ws=>{
    ws.onMessage(raw=>{if(typeof raw==='string'&&JSON.parse(raw).type==='join')ws.send(JSON.stringify({type:'watch_ready',broadcast_id:id,state:'waiting',sequence:0}));});
  });
  await page.goto('http://mobile.test:18173/');expect(await page.evaluate(()=>window.isSecureContext)).toBe(false);
  await expect(page.locator('#mobile-state')).toHaveText('需安全收音');await expect(page.locator('#record')).toBeDisabled();
  await expect(page.locator('#http-help')).toBeHidden();await expectCompact(page,844);
  await page.locator('#mobile-state').click();await expect(page.locator('#http-help')).toBeVisible();
  await expect(page.locator('#https-link')).toHaveAttribute('href','https://mobile.test:5174/');await closeTools(page);
  viewing=true;await page.goto(`http://mobile.test:18173/?watch=${id}`);await page.getByRole('button',{name:'加入观看',exact:true}).click();
  await expect(page.locator('#mobile-state')).toHaveText('等待收音');await expectCompact(page,844);
  await openTools(page);await expect(page.locator('#http-help')).toBeHidden();
});
