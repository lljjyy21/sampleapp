// Run through checks/browser_flow.py. All identities and data live in its isolated schema.
const { chromium, request } = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const env = process.env;
  const browser = await chromium.launch({headless:true, ...(env.ZFXX_BROWSER&&env.ZFXX_BROWSER!=='chromium'?{executablePath:env.ZFXX_BROWSER}:{})});
  try {
    const users = await Promise.all([browser.newContext({viewport:{width:390,height:844}}),browser.newContext({viewport:{width:1280,height:900}})]);
    const pages = await Promise.all(users.map(c => c.newPage()));
    const faults=[];
    async function capture(page,name){
      if(!env.QA_SCREEN_DIR)return;
      const fs=require('node:fs'),path=require('node:path');
      fs.mkdirSync(env.QA_SCREEN_DIR,{recursive:true});
      const original=page.viewportSize();
      await page.waitForFunction(()=>!document.querySelector('#notice')?.textContent);
      for(const [size,viewport] of [['mobile',{width:390,height:844}],['desktop',{width:1280,height:900}]]){
        await page.setViewportSize(viewport);await page.evaluate(()=>document.fonts.ready);
        await page.screenshot({path:path.join(env.QA_SCREEN_DIR,name+'-'+size+'.png'),animations:'disabled'});
      }
      await page.setViewportSize(original);
    }
    for(const p of pages) p.on('pageerror',e=>faults.push(e.message));
    async function signin(page,miniToken,totp){
      await page.goto(env.QA_SITE+'/#login');const gate=page.locator('#login');
      assert.equal(await gate.locator('[name=accepted]').isChecked(),false);
      if(miniToken===env.QA_MEMBER_TOKEN&&!signin.gateCaptured){await page.locator('[data-example-count]').getByText(/共 3 篇/).waitFor();await capture(page,'01-login');signin.gateCaptured=true;}
      await gate.getByRole('button',{name:'获取微信登录确认码'}).click();
      assert.equal(await gate.isVisible(),true);
      await gate.getByRole('button',{name:'《会员使用协议》'}).click();
      await page.locator('dialog[open]').getByText('关闭',{exact:true}).click();
      await gate.locator('[name=accepted]').check();await gate.getByRole('button',{name:'获取微信登录确认码'}).click();
      const displayCode=await page.locator('#wechat-code').innerText();
      assert.equal(displayCode.length,8);
      const miniHeaders={Authorization:'Bearer '+miniToken,'X-ZFXX-Client':'wechat'};
      const mini=await request.newContext({baseURL:env.QA_SITE,extraHTTPHeaders:miniHeaders});
      try{
        const inspect=await mini.post('/api/auth/wechat/inspect',{data:{displayCode}});
        assert.equal(inspect.status(),200,'小程序核对登录设备');
        const approval=await mini.post('/api/auth/wechat/approve',{data:{displayCode,confirmed:true,totp}});
        assert.equal(approval.status(),200,'小程序确认本次登录');
      }finally{await mini.dispose();}
      await page.locator('#identity[data-act=ledger]').waitFor();
    }
    const [member,admin]=pages;
    const nav=(page,id)=>page.locator('nav a[href="#'+id+'"]').click();
    const btn=(page,name)=>page.getByRole('button',{name,exact:true});
    const docs=async()=>{await nav(member,'find');await member.locator('#shelf-switch[data-act=all-assets]').click();await member.waitForURL('**/#docs');};
    async function memberReader(){
      await member.waitForFunction(()=>document.querySelector('.reader-sheet:first-child img.reading')?.naturalWidth>0);
      assert.equal(await member.locator('#tabs').isVisible(),false);
      assert.match(new URL(member.url()).hash,/^#reader\//);
    }
    const guest=await browser.newContext({viewport:{width:390,height:844}}),publicPage=await guest.newPage();
    await publicPage.route('**/api/agreement',r=>r.fulfill({status:503,body:'{}',contentType:'application/json'}));
    await publicPage.goto(env.QA_SITE);
    await publicPage.locator('[data-act=public-example]').click();
    await publicPage.locator('#dialog-body').getByText(/52\.8 cm/).waitFor();
    await publicPage.locator('.example-directory summary').click();
    await publicPage.locator('.example-directory button').first().click();
    await publicPage.locator('.example-body').getByText(/来料|缸号/).first().waitFor();
    await btn(publicPage,'关闭').click();await publicPage.locator('#identity[data-act=login]').click();
    assert.equal(await publicPage.locator('#login [name=accepted]').isChecked(),false);
    await guest.close();
    await signin(admin,env.QA_ADMIN_TOKEN,env.QA_TOTP);
    await signin(member,env.QA_MEMBER_TOKEN);
    await member.locator('#home-list .example-row').first().waitFor();
    assert.equal(await member.locator('#home-list .home-row').count(),2);
    assert.deepEqual(await member.locator('#home-list .home-row small').allTextContents(),['免费阅读','免费阅读']);
    assert.equal(await member.locator('#home-list [data-act=read]').count(),0);
    await capture(member,'02-empty-home');
    assert.equal(await member.locator('[data-act=suggest]').count(),0);
    await member.locator('[data-act=public-example]').click();
    await member.locator('#dialog-body').getByText(/52\.8 cm/).waitFor();
    await member.locator('.example-directory summary').click();await capture(member,'08-example-directory');await btn(member,'关闭').click();
    const samples=await (await member.request.get(env.QA_SITE+'/public-example.json')).json();
    await docs();await member.locator('.public-results').waitFor();
    assert.equal(await member.locator('.public-results .example-row').count(),3);
    for(const item of samples.more){
      await member.locator('.example-row').filter({hasText:item.title}).click();
      await member.locator('#dialog-body').getByText(item.source,{exact:false}).waitFor();
      await btn(member,'关闭').click();
    }
    const sharedInput=member.locator('#home-query');
    await sharedInput.fill('试点验收');await member.locator('[name=intent][value=docs]').click();
    assert.equal(await sharedInput.inputValue(),'试点验收');
    await member.getByText(/暂无匹配资料/).waitFor();
    await member.locator('#shelf-switch[data-act=mode-ai]').click();assert.equal(await sharedInput.inputValue(),'试点验收');
    await member.locator('nav a[href="#me"]').click();
    await member.getByText('100',{exact:true}).waitFor();
    await capture(member,'03-profile');
    await member.locator('[data-act=qualification]').click();await member.locator('dialog #dialog-body').getByText(/当期共享资格/).waitFor();await btn(member,'关闭').click();
    await nav(member,'find');await sharedInput.fill('验收');await member.locator('[name=intent][value=ask]').click();
    await member.getByRole('heading',{name:'共享资格待审批'}).waitFor();assert.equal(await btn(member,'确认提问').count(),0);
    await member.locator('dialog').getByRole('button',{name:'去投稿'}).click();
    const f=member.locator('#share');await f.locator('[name=title]').waitFor();await capture(member,'04-share');
    await f.locator('[name=file]').setInputFiles(env.QA_FILE);assert.equal(await f.locator('[name=title]').inputValue(),'fixture');await capture(member,'11-file-chosen');
    await f.locator('[name=title]').fill('联调文档');await f.locator('.optional-notes summary').click();
    await f.locator('[name=summary]').fill('试点验收范围');await f.locator('[name=ownership][value=licensed]').check();
    await f.locator('[name=source]').fill('验证用资料');await f.locator('[name=rightsHolder]').fill('测试成员');await f.locator('[name=consent]').check();
    const otherTab=await member.context().newPage();await otherTab.goto(env.QA_SITE+'/#share');
    assert.equal(await otherTab.locator('#share [name=title]').inputValue(),'联调文档');
    await nav(member,'me');await btn(member,'退出登录').click();await member.locator('#identity[data-act=login]').waitFor();
    await otherTab.locator('#login').waitFor();
    await signin(member,env.QA_ALT_TOKEN);await nav(member,'share');
    assert.equal(await otherTab.locator('#share [name=title]').inputValue(),'');await otherTab.close();
    assert.equal(await f.locator('[name=title]').inputValue(),'');
    await f.locator('[name=title]').fill('隔离草稿');await btn(member,'清除草稿').click();await btn(member,'确认清除').click();
    await member.waitForFunction(()=>document.querySelector('#share [name=title]')?.value==='');
    await nav(member,'me');await btn(member,'退出登录').click();await member.locator('#identity[data-act=login]').waitFor();
    await signin(member,env.QA_MEMBER_TOKEN);await nav(member,'share');await member.reload();
    await f.getByText(/已恢复本机草稿/).waitFor();assert.equal(await f.locator('[name=title]').inputValue(),'联调文档');
    assert.equal(await f.locator('[name=consent]').isChecked(),false);await f.getByText(/fixture.docx.*需要重新选择/).waitFor();
    await f.locator('[name=consent]').check();await btn(member,'提交审核').click();
    await f.locator('.status').getByText(/请重新选择/).waitFor();
    await f.locator('[name=file]').setInputFiles(env.QA_FILE);await f.locator('[name=consent]').check();
    await f.getByRole('button',{name:'提交审核'}).click();await member.getByText('待审核',{exact:true}).waitFor();
    await admin.locator('nav a[href="#me"]').click();await admin.getByRole('button',{name:'联盟管理'}).click();
    await admin.getByRole('button',{name:'查看审核材料'}).click();
    await admin.waitForFunction(()=>document.querySelector('.reader-sheet:first-child img.reading')?.naturalWidth>0);
    assert.equal(await admin.locator('#tabs').isVisible(),false);await admin.locator('.reader-back').click();
    async function revise(reason,title,replaceFile){
      await btn(admin,'退回').click();assert.equal(await btn(admin,'确认退回').isDisabled(),true);
      await admin.getByLabel('退回原因').fill(reason);await btn(admin,'确认退回').click();
      await admin.getByText('暂无待审内容').waitFor();await member.reload();
      await member.getByText(reason,{exact:false}).first().waitFor();await btn(member,'修改原稿').click();
      await f.getByText(/原稿附件/).waitFor();assert.equal(await f.locator('[name=source]').inputValue(),'验证用资料');
      await f.locator('[name=title]').fill(title);
      await f.getByText('查看原附件文字').click();
      await f.getByText(/联调资料用于验证会员可以在线查看/).waitFor();
      if(replaceFile)await f.locator('[name=file]').setInputFiles(env.QA_REPLACEMENT);
      await f.locator('[name=consent]').check();await btn(member,'修改并重新提交').click();
      await member.getByText('待审核',{exact:true}).waitFor();await admin.reload();await btn(admin,'通过并发布').waitFor();
    }
    await revise('请澄清验收对象','修订稿二',false);
    await revise('请补充验收附件','修订稿三',true);
    await member.getByText('第 3 版').waitFor();
    await admin.getByRole('button',{name:'通过并发布'}).click();await admin.locator('dialog button[value=ok]').click();
    await admin.getByText('暂无待审内容').waitFor();await docs();await btn(member,'在线阅读').click();
    await member.getByRole('heading',{name:'共享资格待审批'}).waitFor();assert.equal(await btn(member,'确认阅读').count(),0);await btn(member,'关闭').click();
    const row=admin.locator('.entry').filter({hasText:'测试成员'}).filter({has:admin.getByRole('button',{name:'确认资格'})});
    await row.getByRole('button',{name:'确认资格'}).click();await admin.locator('dialog button[value=ok]').click();
    await admin.waitForFunction(()=>!Array.from(document.querySelectorAll('.entry')).some(e=>e.textContent.includes('测试成员')&&e.textContent.includes('确认资格')));
    await nav(member,'find');const recommendation=member.locator('#home-list .home-row').filter({hasText:'修订稿三'});
    await recommendation.getByText('首次 2 积分').waitFor();await capture(member,'05-published-home');
    await docs();await member.getByRole('button',{name:'在线阅读'}).click();await member.locator('dialog').getByRole('button',{name:'确认阅读'}).click();await memberReader();
    await capture(member,'09-watermarked-reader');await member.locator('.reader-back').click();await member.waitForURL('**/#docs');
    await member.locator('nav a[href="#me"]').click();await member.getByText('108',{exact:true}).waitFor();
    await docs();await btn(member,'免费复阅').click();await memberReader();
    assert.equal(await member.locator('dialog[open]').count(),0);
    await member.locator('.reader-back').click();await member.waitForURL('**/#docs');
    await nav(member,'share');assert.equal(await f.locator('[name=title]').inputValue(),'');
    await member.locator('[data-act=choose-kind][data-id=评价]').click();
    assert.equal(await f.locator('[name=type]').inputValue(),'评价');await f.locator('#rating-fields').waitFor();await member.locator('.kind-note').getByText(/\+5 积分/).waitFor();
    assert.equal(await f.locator('[name=score]:checked').count(),0);await f.getByRole('radio',{name:'4 星',exact:true}).check();assert.equal(await f.locator('[name=score]:checked').inputValue(),'4');await capture(member,'12-inline-rating');
    await f.locator('[name=wouldChoose][value=no]').check();assert.equal(await f.locator('[name=wouldChoose]:checked').inputValue(),'no');
    await member.locator('[data-act=choose-kind][data-id=技术]').click();await member.locator('.kind-note').getByText(/\+30 积分/).waitFor();
    await nav(member,'me');await member.getByText('108',{exact:true}).waitFor();
    const reviewer=await request.newContext({baseURL:env.QA_SITE,extraHTTPHeaders:{Authorization:'Bearer '+env.QA_ADMIN_TOKEN,'X-ZFXX-Client':'wechat'}});
    try{
      const config=await (await reviewer.get('/api/admin/model')).json();
      const result=await reviewer.post('/api/admin/model/test',{data:{model:'fixture-excerpt',key:'browser-key',version:config.version}});
      assert.equal(result.status(),200);
      assert.equal((await reviewer.post('/api/admin/model',{data:{ticket:(await result.json()).ticket}})).status(),200);
    }finally{await reviewer.dispose();}
    await nav(member,'find');await sharedInput.fill('独立附件增加了哪些批次与验收日期信息？');await member.locator('[name=intent][value=ask]').click();await btn(member,'确认提问').click();
    const source=member.locator('.source-row').filter({hasText:'修订稿三'});
    await source.waitFor();await capture(member,'06-answer');
    for(const viewport of [{width:320,height:640},{width:390,height:844},{width:640,height:320},{width:844,height:390},{width:1280,height:900}]){
      await member.setViewportSize(viewport);
      const dock=await member.locator('#tabs').boundingBox(),follow=await member.locator('.followup').boundingBox();
      assert.ok(follow.y+follow.height<=dock.y+1,
        `follow-up/tabs overlap at ${viewport.width}x${viewport.height}: follow bottom ${follow.y+follow.height}, tabs top ${dock.y}`);
      assert.ok(dock.y>=0&&dock.y+dock.height<=viewport.height+1,'tabs visible in viewport');
    }
    await member.setViewportSize({width:390,height:844});
    await source.click();await memberReader();
    await member.locator('.reader-back').click();await member.getByText('本次复阅免费').waitFor();
    const author=await request.newContext({baseURL:env.QA_SITE,extraHTTPHeaders:{Authorization:'Bearer '+env.QA_ALT_TOKEN,'X-ZFXX-Client':'wechat'}});
    const editor=await request.newContext({baseURL:env.QA_SITE,extraHTTPHeaders:{Authorization:'Bearer '+env.QA_ADMIN_TOKEN,'X-ZFXX-Client':'wechat'}});
    try{
      for(const item of [
        {type:'技术',title:'织带张力调节工艺',summary:'换线前后检查张力、记录偏差，并保留复测条件。',contact:'联调资料测试负责人'},
        {type:'经验',title:'多款小单的换线复盘',summary:'记录前一班组的物料交接、首包确认和换线等待时间。'}
      ]){
        const added=await author.post('/api/assets',{data:{...item,content:item.summary+'这是一项隔离验收投稿。',rightsHolder:'草稿隔离成员',source:'隔离现场记录',consent:true}});
        assert.equal(added.status(),200);
        const approved=await editor.post('/api/admin/assets/'+(await added.json()).id+'/review',{data:{approve:true,revision:1}});
        assert.equal(approved.status(),200);
      }
      await nav(member,'find');await member.locator('#home-list [data-act=read]').first().waitFor();
      assert.equal(await member.locator('#home-list .home-row').count(),2);
      assert.equal(await member.locator('#home-list [data-act=read]').count(),2);
      await docs();await member.locator('#results .asset-card').getByText('织带张力调节工艺',{exact:true}).waitFor();
      assert.equal(await member.locator('#results .asset-card').count(),3);
      assert.equal(await member.locator('.public-results .example-row').count(),3);await capture(member,'07-three-published');
      await btn(member,'免费查看对接方式').click();await member.locator('dialog').getByText('联调资料测试负责人').waitFor();await btn(member,'关闭').click();
    }finally{await author.dispose();await editor.dispose();}
    await nav(member,'me');await member.getByText('105',{exact:true}).waitFor();
    await member.locator('.member-balance-card').click();await member.locator('.balance-number').waitFor();
    assert.equal(await member.locator('.balance-number').innerText(),'105');
    assert.deepEqual(await member.locator('.ledger-totals dd').allTextContents(),['110','5']);
    await capture(member,'10-points-ledger');await member.getByRole('radio',{name:'支出'}).check();
    assert.deepEqual((await member.locator('.entry-amount').allTextContents()).sort(),['−2','−3']);
    await nav(member,'me');
    await member.getByRole('button',{name:'退出登录'}).click();await member.locator('#identity[data-act=login]').waitFor();
    async function smsLogin(phone,device) {
      const ctx=await browser.newContext({viewport:{width:390,height:844},...(device?{userAgent:'Mozilla/5.0 ZFXX-Android'}:{})});
      try {
        const page=await ctx.newPage();await page.goto(env.QA_SITE+'/#login');
        const form=page.locator('#login');
        await form.getByLabel('手机号',{exact:true}).fill(phone);
        assert.equal(await form.locator('[name=accepted]').isChecked(),false);
        await btn(page,'获取验证码').click();
        assert.equal(await form.locator('[name=code]').isVisible(),true);
        await form.locator('.status').getByText(/勾选会员/).waitFor();
        assert.equal(await form.getAttribute('data-challenge'),null);
        await form.locator('[name=accepted]').check();await btn(page,'获取验证码').click();
        await page.waitForFunction(()=>Boolean(document.querySelector('#login')?.dataset.challenge));
        assert.equal(await form.locator('[data-act=sms-resend]').isDisabled(),true);
        const otp=require('node:fs').readFileSync(env.QA_SMS_INBOX+phone.slice(-2),'ascii');
        const wrong=otp==='000000'?'999999':'000000';
        await form.locator('[name=code]').fill(wrong);await btn(page,'验证并登录').click();
        await page.waitForFunction(()=>/错误|有误|不正确|无效|不匹配/.test(document.querySelector('#login .status')?.textContent));
        await form.locator('[name=code]').fill(otp);await btn(page,'验证并登录').click();await page.locator('#identity[data-act=ledger]').waitFor();
        const profile=await (await ctx.request.get(env.QA_SITE+'/api/me')).json();
        const ledger=await (await ctx.request.get(env.QA_SITE+'/api/ledger')).json();
        assert.equal(ledger.items.filter(x=>x.delta===100).length,1);
        assert.ok((await ctx.cookies()).some(c=>c.name==='zfxx_session'&&c.httpOnly));
        return profile;
      } finally {await ctx.close();}
    }
    assert.equal((await smsLogin('13811110005',false)).points,100);
    const sameMember=await smsLogin('13811110001',true);
    assert.equal(sameMember.points,105);
    const mini=await request.newContext({baseURL:env.QA_SITE,extraHTTPHeaders:{Authorization:'Bearer '+env.QA_MEMBER_TOKEN,'X-ZFXX-Client':'wechat'}});
    try{const user=(await (await mini.get('/api/me')).json());assert.equal(sameMember.id,user.id);assert.equal(sameMember.points,user.points);}finally{await mini.dispose();}
    console.log('PASS browser SMS: new member 100 once, Android WebView user agent and verified WeChat member share ID and balance 105.');
    assert.deepEqual(faults,[]);
    console.log('PASS browser UI: three full public examples, shared search input, free catalog, type-specific rewards, verified sources and free return, three approved assets, persistent tabs and follow-up geometry at five viewport sizes.');
    console.log('PASS browser: guest public example with agreement service unavailable, empty catalog, eligibility before fee, restored/isolation/cleared drafts, DOCX resubmit twice on original record with preserved/replaced file, required reasons, one contribution award, paid reading and free reread.');
  }finally{await browser.close();}
})().catch(error=>{console.error(error.message);process.exitCode=1;});
