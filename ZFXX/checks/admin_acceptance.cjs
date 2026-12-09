'use strict';
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
async function main(){
  const site=process.env.QA_SITE, accounts=JSON.parse(process.env.QA_ACCOUNTS), ids=JSON.parse(process.env.QA_IDS);
  assert.match(site,/^http:\/\/127\.0\.0\.1:\d+$/);
  // Edge by default. ZFXX_BROWSER=chromium uses Playwright's bundled Chromium; any other value is an executable path.
  const pick=process.env.ZFXX_BROWSER, engine=!pick?{channel:'msedge'}:pick==='chromium'?{}:{executablePath:pick};
  const browser=await chromium.launch({...engine,headless:true}), errors=[];
  const btn=(p,n)=>p.getByRole('button',{name:n,exact:true});
  const confirm=async p=>p.locator('dialog[open] button[value=ok]').click();
  async function signed(key){
    const c=await browser.newContext({baseURL:site,locale:'zh-CN',viewport:{width:1060,height:870}});
    await c.addCookies([{name:'zfxx_session',value:accounts[key],url:site+'/api',httpOnly:true,sameSite:'Strict'}]);
    const p=await c.newPage();p.setDefaultTimeout(5000);p.on('pageerror',e=>errors.push(e.message));await p.goto(site);await p.locator('nav a[href="#me"]').click();return p;
  }
  const admin=async p=>{await btn(p,'联盟管理').click();await p.getByRole('heading',{name:'联盟管理'}).waitFor();};
  const row=(p,t)=>p.locator('.entry').filter({has:p.locator('b').filter({hasText:t})});
  try{
    const p=await signed('first'), second=await signed('second'), rep=await signed('rep');await admin(p);await admin(second);
    assert.equal(await p.getByText('企业代表双层验收',{exact:true}).count(),0);
    await rep.locator('[data-act=confirmations]').click();await btn(rep,'确认企业授权及 AI 用途').click();await confirm(rep);
    await rep.getByText('暂无企业授权待确认').waitFor();await p.reload();
    const ent=row(p,'企业代表双层验收');await ent.locator("p.meta").filter({hasText:"已确认"}).waitFor();await btn(ent,'退回').click();assert.equal(await btn(p,'确认退回').isDisabled(),true);await p.getByLabel('退回原因').fill('补全企业版本与授权起始日期');await btn(p,'确认退回').click();await ent.waitFor({state:'detached'});
    const doc=row(p,'多页运维资料');await btn(doc,'查看审核材料').click();
    await p.waitForFunction(()=>document.querySelector('.reader-sheet:first-child img.reading')?.naturalWidth>0);
    const progress=p.locator('.reader-range');
    assert.equal(await progress.inputValue(),'1');assert.equal(await progress.getAttribute('max'),'2');
    assert.equal(await p.locator('#tabs').isVisible(),false);
    await p.locator('.reader-tools').click();
    const tools=p.locator('dialog[open]');assert.equal(await tools.getByRole('button',{name:'第 1 页'}).getAttribute('aria-current'),'page');
    assert.equal(await tools.locator('.reader-pages button').count(),2);await tools.getByRole('button',{name:'第 2 页'}).click();
    await p.waitForFunction(()=>document.querySelector('.reader-range')?.value==='2'&&document.querySelector('.reader-sheet:nth-child(2) img.reading')?.naturalWidth>0);
    await p.locator('.reader-back').click();await doc.waitFor();
    await btn(doc,'AI 辅助审核').click();await p.locator('dialog').getByText(/联调规则提示/).waitFor();await btn(p,'关闭').click();await btn(doc,'通过并发布').click();await confirm(p);await p.getByText('暂无待审内容').waitFor();
    const member=row(p,'虚构会员 · 林一');await btn(member,'确认资格').click();await confirm(p);await btn(member,'暂停共享资格').click();await confirm(p);await btn(member,'确认资格').click();await confirm(p);
    await p.locator('summary').filter({hasText:'登记协会已批准的成员'}).click();const roster=p.locator('#roster');await roster.locator('[name=name]').fill('录入成员乙');await roster.locator('[name=phone]').fill('19900008506');await roster.locator('[name=approvalRef]').fill('虚构批件1401');await btn(p,'录入待绑定名单').click();const added=row(p,'录入成员乙');await added.getByText('待本人开通').waitFor();assert.equal(await btn(added,'确认资格').count(),0);
    await p.locator('#member-filter').fill('录入成员乙');assert.equal(await member.isVisible(),false);await p.locator('#member-filter').fill('');await btn(added,'停用成员').click();await confirm(p);await added.getByText('已停用').waitFor();await btn(added,'恢复准入').click();await confirm(p);await added.getByText('待本人开通').waitFor();
    const expired=row(p,'到期名单样本');await btn(expired,'确认续期名单').click();await confirm(p);await expired.getByText('已核验，待本人续签').waitFor();assert.equal(await btn(row(p,'虚构管理员 · 周甲'),'停用成员').count(),0);
    const grant=p.locator('#grant');await grant.locator('select').selectOption(ids.member);await grant.locator('[name=amount]').fill('7');await grant.locator('[name=reason]').fill('虚构运营奖励');await btn(p,'提交复核').click();await p.getByText('虚构运营奖励',{exact:true}).waitFor();assert.equal(await btn(p,'复核入账').count(),0);await second.reload();await btn(second,'复核入账').click();await confirm(second);await second.getByText(/已复核 ·/).waitFor();
    const model=p.locator('#model');await model.locator('[name=model]').fill('usb-evidence-v2');await model.locator('[name=key]').fill('wrong-fixture-key');await btn(p,'测试连接').click();await p.getByText('隔离测试模型拒绝候选配置。',{exact:true}).waitFor();assert.equal(await btn(p,'保存并启用').isDisabled(),true);await model.locator('[name=key]').fill('USB-TEST-ONLY');await btn(p,'测试连接').click();await p.waitForFunction(()=>!document.querySelector('#save-model').disabled);assert.equal(await model.locator('[name=key]').inputValue(),'');await btn(p,'保存并启用').click();await p.getByText(/当前模型 usb-evidence-v2/).waitFor();
    await p.locator('#published-search [name=q]').fill('多页运维');await btn(p,'查询已发布成果').click();await btn(p,'撤回已发布成果').click();await confirm(p);await p.getByText('没有匹配的已发布成果。').waitFor();await btn(p,'查看近期审核记录').click();await p.locator('dialog').getByText(/补全企业版本与授权起始日期/).waitFor();await p.locator('dialog').getByText(/撤回/).waitFor();await btn(p,'关闭').click();
    const memberSession=await signed('member');assert.equal(await btn(memberSession,'联盟管理').count(),0);
    await btn(member,'停用成员').click();await confirm(p);await member.getByText('已停用').waitFor();
    assert.ok([401,403].includes((await memberSession.request.get('/api/me')).status()));
    await btn(member,'恢复准入').click();await confirm(p);await member.getByText('共享资格待审批').waitFor();
    assert.ok([401,403].includes((await memberSession.request.get('/api/me')).status()));assert.deepEqual(errors,[]);
    console.log('PASS '+(pick||'Edge')+' · roster + member search, qualify/suspend, renew, deactivate/restore, representative consent, both preview pages, reasoned rejection, publish/withdraw, audit detail, dual grants and masked model change');
  }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});

