// Run through checks/chief_acceptance.py. Identities are synthetic and live in its temporary database.
'use strict';
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
(async () => {
  const env = process.env, site = env.QA_SITE, pick = env.ZFXX_BROWSER;
  const engine = !pick ? {channel: 'msedge'} : pick === 'chromium' ? {} : {executablePath: pick};
  const browser = await chromium.launch({...engine, headless: true});
  try {
    for (const viewport of [{width: 1060, height: 870}, {width: 390, height: 844}]) {
      const context = await browser.newContext({baseURL: site, locale: 'zh-CN', viewport});
      await context.addCookies([{name: 'zfxx_session', value: env.QA_TOKEN, url: site + '/api', httpOnly: true, sameSite: 'Strict'}]);
      const page = await context.newPage(), errors = [];
      page.setDefaultTimeout(6000);
      page.on('pageerror', e => errors.push(e.message));
      const shot = async name => { if (env.QA_SCREEN_DIR) await page.screenshot({path: env.QA_SCREEN_DIR + '/chief-' + viewport.width + '-' + name + '.png', fullPage: true}); };
      await page.goto(site);
      await page.locator('nav a[href="#me"]').click();
      await page.getByText('联盟管理', {exact: true}).click();
      const panel = page.locator('section.panel', {has: page.getByRole('heading', {name: '分管理员', exact: true})});
      await panel.getByText('虚构总管理员　总管理员').waitFor();
      // The chief holds every duty although the roster entry was created with one.
      for (const title of ['内容审核', '共享资格审批', '人工发放积分', '模型与 API 密钥']) await page.getByRole('heading', {name: title, exact: true}).waitFor();
      await panel.locator('summary').click();
      const form = panel.locator('#deputy');
      await form.locator('[name=memberId]').selectOption({label: await form.locator('option', {hasText: '虚构分管候选'}).innerText()});
      await form.getByRole('button', {name: '保存任命'}).click();
      await page.locator('#notice', {hasText: '请至少选择一项职责'}).waitFor();
      await form.getByLabel('内容审核').check();
      await form.getByLabel('人工发分').check();
      await shot('form');
      await form.getByRole('button', {name: '保存任命'}).click();
      const dialog = page.locator('dialog[open]');
      await dialog.getByText('验证器配对信息').waitFor();
      const text = await dialog.locator('#dialog-body').innerText();
      assert.match(text, /密钥：[A-Z2-7]{16,}/);
      assert.match(text, /otpauth:\/\/totp\//);
      const box = await dialog.locator('#dialog-body').boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= viewport.width, 'pairing details stay inside the viewport');
      assert.ok(await dialog.locator('#dialog-body').evaluate(node => node.scrollWidth <= node.clientWidth), 'pairing details wrap instead of being cut off');
      await shot('enrollment');
      await dialog.getByRole('button', {name: '关闭'}).click();
      const row = panel.locator('.entry', {hasText: '虚构分管候选'});
      await row.getByText('内容审核、人工发分').waitFor();
      await shot('listed');
      // Changing duties keeps the authenticator unless a new one is requested.
      await panel.locator('summary').click();
      await form.locator('[name=memberId]').selectOption({label: await form.locator('option', {hasText: '虚构分管候选'}).innerText()});
      // Choosing an existing deputy shows the duties already held, so saving cannot drop them by accident.
      assert.equal(await form.getByLabel('内容审核').isChecked(), true);
      assert.equal(await form.getByLabel('人工发分').isChecked(), true);
      assert.equal(await form.getByLabel('名单与共享资格').isChecked(), false);
      await form.getByLabel('模型配置').check();
      await form.getByRole('button', {name: '保存任命'}).click();
      await page.locator('#notice', {hasText: '分管理员职责已更新'}).waitFor();
      await panel.locator('.entry', {hasText: '虚构分管候选'}).getByText('内容审核、人工发分、模型配置').waitFor();
      await panel.locator('.entry', {hasText: '虚构分管候选'}).getByRole('button', {name: '撤销分管理员'}).click();
      await page.locator('dialog[open] button[value=ok]').click();
      await panel.locator('.entry', {hasText: '虚构分管候选'}).waitFor({state: 'detached'});
      assert.equal(await panel.locator('.entry').count(), 1);
      assert.deepEqual(errors, []);
      await context.close();
    }
    console.log('PASS ' + (pick || 'Edge') + ' · chief holds all duties; appoint with pairing details, adjust, revoke deputies at desktop and phone widths');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
