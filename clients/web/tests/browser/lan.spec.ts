import {clickControl} from './controls';
import {test,expect,chromium} from '@playwright/test';
import {networkInterfaces} from 'node:os';
const address=process.env.QWEN_ASR_TEST_LAN_ADDRESS||Object.values(networkInterfaces()).flat().find(v=>v?.family==='IPv4'&&!v.internal&&(v.address.startsWith('192.168.')||v.address.startsWith('10.')))?.address;
const http=`http://${address}:5173`,https=`https://${address}:5174`;
test.skip(!address,'No LAN IPv4 interface available');

test('LAN HTTP explains the browser restriction and serves only the public iPhone profile',async({page})=>{
  await page.goto(http);
  expect(await page.evaluate(()=>window.isSecureContext)).toBe(false);
  await expect(page.locator('#http-help')).toBeVisible();
  await expect(page.getByRole('button',{name:'开始收音'})).toBeDisabled();
  await expect(page.locator('#https-link')).toHaveAttribute('href',`${https}/`);
  const response=await page.request.get(`${http}/api/v1/lan-ca.mobileconfig`);
  expect(response.status()).toBe(200);expect(response.headers()['content-type']).toContain('application/x-apple-aspen-config');
  const xml=await response.text();expect(xml).toContain('com.apple.security.root');expect(xml).not.toContain('PRIVATE KEY');
});

test('Chrome can capture over LAN HTTP with an exception scoped to this origin',async()=>{
  const browser=await chromium.launch({channel:'chromium',args:['--disable-gpu','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',`--unsafely-treat-insecure-origin-as-secure=${http}`]});
  try{
    const context=await browser.newContext({permissions:['microphone']});const page=await context.newPage();
    await page.goto(http);expect(await page.evaluate(()=>window.isSecureContext)).toBe(true);
    await page.getByRole('button',{name:'开始收音'}).click();await expect(page.getByRole('button',{name:'结束收音'})).toBeEnabled();
    await page.waitForTimeout(350);await page.getByRole('button',{name:'结束收音'}).click();
    await expect(page.getByRole('button',{name:'开始收音'})).toBeEnabled();await expect(page.locator('#notice')).toBeHidden();
    await context.close();
  }finally{await browser.close();}
});

test('LAN HTTPS supports secure-context audio and WSS via the local proxy',async({browser})=>{
  // CA/SAN verification is exercised separately with Python's explicit project CA.
  const context=await browser.newContext({ignoreHTTPSErrors:true,permissions:['microphone']});
  try{
    const page=await context.newPage();await page.goto(https);
    expect(await page.evaluate(()=>window.isSecureContext)).toBe(true);
    await expect(page.locator('#http-help')).toBeHidden();
    await page.getByRole('button',{name:'开始收音'}).click();await expect(page.getByRole('button',{name:'结束收音'})).toBeEnabled();
    await page.waitForTimeout(350);await page.getByRole('button',{name:'结束收音'}).click();
    await expect(page.getByRole('button',{name:'开始收音'})).toBeEnabled();await expect(page.locator('#notice')).toBeHidden();
  }finally{await context.close();}
});

test('LAN HTTP can watch subtitles without microphone or a secure context',async({page,browser})=>{
  const status=await (await page.request.get('/api/v1/broadcast')).json();
  test.skip(status.active,'An existing broadcast is in use; never interrupt it.');
  await page.goto('/');await clickControl(page,page.getByRole('button',{name:'开启字幕广播',exact:true}));
  await expect(page.locator('#broadcast-link')).toBeVisible();
  const link=await page.locator('#broadcast-link').getAttribute('href');
  const bid=new URL(link!).searchParams.get('watch');
  const context=await browser.newContext({permissions:[],viewport:{width:390,height:844}});
  try{
    const watch=await context.newPage();const errors:string[]=[];watch.on('pageerror',e=>errors.push(e.message));
    await watch.goto(`${http}/?watch=${bid}`);
    expect(await watch.evaluate(()=>window.isSecureContext)).toBe(false);
    await expect(watch.locator('#http-help')).toBeHidden();
    await watch.getByRole('button',{name:'加入观看',exact:true}).click();
    await expect(watch.locator('#broadcast-watch-state')).toContainText('等待收音');
    await expect(page.locator('#broadcast-count')).toHaveText('1 人观看');
    await expect(watch.locator('.capture-card')).toBeHidden();expect(errors).toEqual([]);
    await clickControl(page,page.getByRole('button',{name:'结束广播',exact:true}));
    await expect(watch.locator('#broadcast-watch-state')).toContainText('广播已结束');
  }finally{
    await context.close();
    if(await page.locator('#broadcast-end').isVisible())await page.locator('#broadcast-end').click();
  }
});
