import { test, expect } from '@playwright/test';
test.skip(
  !process.env.SAYSYNC_TEST_ACCOUNTS || !process.env.QWEN_ASR_TEST_BASE_URL,
  'isolated database only',
);
test('setup, themes, accounts, invitation, settings and guest watch', async ({
  page,
  browser,
}) => {
  const secret = crypto.randomUUID();
  await page.goto('/');
  await expect(page.locator('#signin')).toBeVisible();
  await page.fill('[name=nick]', '管理员');
  await page.fill('[name=login]', 'owner');
  await page.fill('[name=password]', secret);
  await page.locator('#signin button').click();
  await expect(page.locator('#record')).toBeEnabled();
  await page.locator('.header .theme').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.locator('.header .manage').click();
  await page.locator('input[name=guests]').check();
  page.on('dialog', (d) => d.accept());
  await page.locator('form[data-action=settings] button').click();
  await expect(page.locator('#feedback')).toHaveText('已保存');
  await page.click('[data-page=members]');
  await page.click('#invite');
  await expect(page.locator('#invite-preview canvas')).toBeVisible();
  const token = await page.evaluate(async () => {
    const x = await fetch('/api/v1/family/invite', {
      method: 'POST',
      headers: { 'x-saysync': '1' },
      body: '{}',
    });
    return (await x.json()).invite;
  });
  const member = await browser.newPage({
    viewport: { width: 375, height: 800 },
  });
  await member.goto('/#invite=' + token);
  await member.fill('[name=nick]', '家人');
  await member.fill('[name=login]', 'member');
  await member.fill('[name=password]', secret);
  await member.click('#signin button');
  await expect(member.locator('#mobile-menu')).toBeVisible();
  await member.click('#mobile-menu');
  await expect(member.locator('.manage')).toHaveCount(0);
  await member.locator('#mobile-tools .profile').click();
  await expect(member.locator('#enroll')).toBeVisible();
  const reading = member.getByRole('region', { name: /朱自清《春》/ });
  await expect(reading).toContainText('春天的脚步近了');
  await expect(reading).toBeVisible();
  await member.click('#enroll');
  await expect(member.locator('#progress')).toBeVisible();
  await expect(reading).toBeInViewport({ ratio: 1 });
  await expect(member.locator('#enroll')).toBeInViewport();
  await member.click('#enroll');
  await expect(member.locator('#feedback')).toHaveText('已取消录入');
  await member.close();
  await page.click('#back');
  await page.click('#broadcast-start');
  await expect(page.locator('#broadcast-link')).toBeVisible();
  const guest = await browser.newPage();
  await guest.goto(
    new URL((await page.locator('#broadcast-link').getAttribute('href'))!)
      .search,
  );
  await guest.click('#broadcast-join');
  await expect(guest.locator('#broadcast-watch-state')).toContainText(
    '等待收音',
  );
  await page.click('#record');
  await expect(page.locator('#record')).toHaveText('结束收音');
  await page.click('.header .profile');
  await page.click('#back');
  await expect(page.locator('#record')).toHaveText('结束收音');
  await page.click('#record');
  await page.click('#broadcast-end');
  await guest.close();
});
