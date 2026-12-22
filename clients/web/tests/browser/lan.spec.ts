
import {test,expect,chromium} from '@playwright/test';
import {networkInterfaces} from 'node:os';
const address=process.env.QWEN_ASR_TEST_LAN_ADDRESS||Object.values(networkInterfaces()).flat().find(v=>v?.family==='IPv4'&&!v.internal&&(v.address.startsWith('192.168.')||v.address.startsWith('10.')))?.address;
const http=`http://${address}:5173`,https=`https://${address}:5174`;
test.skip(!address,'No LAN IPv4 interface available');

test('LAN HTTP explains the browser restriction and serves only the public iPhone profile',async({page})=>{
  await page.goto(http);
  expect(await page.evaluate(()=>window.isSecureContext)).toBe(false);
  await expect(page.locator('.gate')).toBeVisible();
  await expect(page.locator('input[type=password]')).toHaveCount(0);
  await expect(page.getByText('打开 HTTPS 入口')).toHaveAttribute('href',`${https}/`);
  const response=await page.request.get(`${http}/api/v1/lan-ca.mobileconfig`);
  expect(response.status()).toBe(200);expect(response.headers()['content-type']).toContain('application/x-apple-aspen-config');
  const xml=await response.text();expect(xml).toContain('com.apple.security.root');expect(xml).not.toContain('PRIVATE KEY');
});

test('browser exception cannot override the family HTTPS requirement',async()=>{
  const browser=await chromium.launch({channel:'chromium',args:['--disable-gpu','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',`--unsafely-treat-insecure-origin-as-secure=${http}`]});
  try{
    const context=await browser.newContext({permissions:['microphone']});const page=await context.newPage();
    await page.goto(http);expect(await page.evaluate(()=>window.isSecureContext)).toBe(true);
    await expect(page.locator('.gate')).toBeVisible();
    await expect(page.locator('#record')).toHaveCount(0);
    await expect(page.locator('#signin')).toHaveCount(0);
    await context.close();
  }finally{await browser.close();}
});

test('LAN HTTPS protects initialization and requires an account before capture',async({browser})=>{
  // Verify CA separately. Never send credentials over an unverified TLS connection.
  const context=await browser.newContext({ignoreHTTPSErrors:true,permissions:[]});
  try{
    const page=await context.newPage();
    await page.goto(https);
    await expect(page.locator('.gate')).toBeVisible();
    const state=await (await page.request.get(https+'/api/v1/family')).json();
    expect(state['local']).toBe(false);
    expect(state.secure).toBe(true);
    await expect(page.locator('#record')).toHaveCount(0);
    await expect(page.locator('#signin')).toHaveCount(state.setup?0:1);
  }finally{await context.close();}
});

test('anonymous LAN link follows the admin viewing policy',async({page})=>{
  const state=await (await page.request.get(http+'/api/v1/family')).json();
  await page.goto(http+'/?watch=expired');
  if(!state.guests){
    await expect(page.locator('.gate')).toBeVisible();
    await expect(page.getByText('打开 HTTPS 入口')).toHaveAttribute('href',https+'/?watch=expired');
  }else{
    await expect(page.locator('#broadcast-watch-state')).toContainText('结束');
    await expect(page.locator('.capture-card')).toBeHidden();
  }
});
