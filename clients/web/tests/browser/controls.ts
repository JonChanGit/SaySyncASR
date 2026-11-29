import {expect,type Page,type Locator} from '@playwright/test';

export async function openTools(page:Page){
  const menu=page.getByRole('button',{name:'打开工具菜单',exact:true});
  if(await menu.isVisible()&&!await page.locator('#mobile-tools').isVisible())await menu.click();
}
export async function closeTools(page:Page){
  if(await page.locator('#mobile-tools').isVisible())await page.getByRole('button',{name:'关闭工具菜单',exact:true}).click();
}
export async function clickControl(page:Page,control:Locator){
  const wasOpen=await page.locator('#mobile-tools').isVisible();
  if(!await control.isVisible())await openTools(page);
  await control.click();
  if(!wasOpen)await closeTools(page);
}
