
'use strict'
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {chromium}=require('playwright')
async function run(){
  const base=path.resolve(__dirname,'..'),zf=path.dirname(base),host='https://trial.invalid'
  const files={
    '/':['text/html',path.join(base,'trial-assets/index.html')],
    '/trial.css':['text/css',path.join(base,'trial-assets/trial.css')],
    '/trial.js':['text/javascript',path.join(base,'trial-assets/trial.js')],
    '/wordmark.png':['image/png',path.join(base,'trial-assets/wordmark.png')],
    '/silk.webp':['image/webp',path.join(base,'trial-assets/silk.webp')],
    '/silk-wide.webp':['image/webp',path.join(zf,'web/silk-wide.webp')],
    '/icons.svg':['image/svg+xml',path.join(base,'trial-assets/icons.svg')],
    '/public-example.json':['application/json',path.join(zf,'web/public-example.json')],
    '/AppIcon.png':['image/png',path.join(zf,'brand/AppIcon.png')],
    '/agreement.txt':['text/plain; charset=utf-8',path.join(base,'trial-assets/agreement.txt')],
    '/privacy.txt':['text/plain; charset=utf-8',path.join(base,'trial-assets/privacy.txt')]
  }
  const browser=await chromium.launch({headless:true,channel:'msedge'})
  const ctx=await browser.newContext({viewport:{width:390,height:812},isMobile:true,hasTouch:true,offline:true,locale:'zh-CN'})
  const unrelated=[],errors=[]
  await ctx.route('**/*',async route=>{
    const u=new URL(route.request().url()),file=files[u.pathname]
    if(u.origin!==host||!file){unrelated.push(u.href);await route.abort();return}
    await route.fulfill({status:200,contentType:file[0],body:fs.readFileSync(file[1])})
  })
  const publicExample=JSON.parse(fs.readFileSync(files['/public-example.json'][1],'utf8'));
  const p=await ctx.newPage();p.on('pageerror',err=>errors.push(err.message));p.setDefaultTimeout(5000)
  const btn=n=>p.getByRole('button',{name:n,exact:true}),modal=()=>p.locator('dialog[open]')
  const close=async()=>modal().getByRole('button',{name:'关闭',exact:true}).click()
  const doConfirm=async label=>modal().getByRole('button',{name:label,exact:true}).click()
  const home=async()=>{for(let i=0;i<35&&await p.locator('body').getAttribute('data-screen')!=='find';i++)await btn('返回').click()}
  const profile=async()=>{await home();await btn('我的').click()}
  const identity=async kind=>{if(!await btn('切换试用身份').isVisible())await home();await btn('切换试用身份').click();await modal().getByRole('button',{name:new RegExp('^'+kind)}).click()}
  const ledger=async()=>{await home();await btn('积分明细').click();return Number((await p.locator('main section .tag').innerText()).split(' ')[0])}
  const type=(label,v)=>p.getByLabel(label,{exact:true}).fill(v)
  const capture=async name=>{
    const folder=process.env.ZFXX_TRIAL_CAPTURE_DIR
    if(!folder)return
    fs.mkdirSync(folder,{recursive:true})
    await p.evaluate(()=>window.scrollTo(0,0))
    await p.locator('#notice').waitFor({state:'hidden'})
    await p.waitForLoadState('networkidle')
    await p.screenshot({path:path.join(folder,name+'.png'),fullPage:false})
  }
  try{
    await p.goto(host)
    assert.equal(await btn('同意并开通试用').isDisabled(),true)
    await btn('免费读完整示例').click(); await modal().getByText(/52.8 cm/).waitFor();
    assert.equal(publicExample.more.length,2)
    for(const sample of publicExample.more){
      await modal().locator('summary').getByText(/选择公开示例 · 3 篇/).click()
      await modal().getByRole('button',{name:sample.title,exact:true}).click()
      await modal().getByRole('heading',{name:sample.question,exact:true}).waitFor()
      assert.ok((await modal().innerText()).includes(sample.answer.split('\n')[0]))
    }
    await close();assert.equal(await p.locator('#tabs').isVisible(),false)
    await btn('会员使用协议').click()
    await p.frameLocator('iframe').locator('body').getByText(/浙服新享/).first().waitFor()
    await close()
    await p.getByRole('checkbox').check();await btn('同意并开通试用').click()
    await capture('home')
    const assertTabs=async(expected)=>{
      const nav=p.locator('#tabs'), rect=await nav.boundingBox(),viewport=p.viewportSize();
      assert.ok(rect&&Math.abs(rect.y+rect.height-viewport.height)<2);
      assert.equal(await nav.getByRole('button').count(),3)
      assert.equal(await nav.locator('[aria-current=page]').innerText(),expected)
      assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true)
    }
    for(const viewport of [{width:320,height:640},{width:390,height:812}]){
      await p.setViewportSize(viewport);await assertTabs('找答案');for(const action of await p.locator('.member-access button,.query-modes button,.idea').all())assert.ok((await action.boundingBox()).height>=44)
      await type('您的问题','验收');await btn('资料搜索').click();assert.equal(await p.getByLabel('搜索关键词').inputValue(),'验收');await btn('搜索资料').click()
      await p.getByRole('heading',{name:'搜索结果'}).waitFor();await btn('AI 问答').click();assert.equal(await p.getByLabel('您的问题').inputValue(),'验收')
      await type('您的问题','');await p.locator('.recent-share').first().click();await modal().getByText(/按面料、版型和缝制/).waitFor();await close()
      await btn('去分享').click();await p.getByLabel('贡献类型').selectOption('专利');await p.getByText(/审核通过奖励/).getByText('30 积分').waitFor()
      await p.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));await assertTabs('去分享')
      const buttonBox=await btn('提交试用贡献').boundingBox(),navBox=await p.locator('#tabs').boundingBox();assert.ok(buttonBox.y+buttonBox.height<=navBox.y)
      await p.getByLabel('贡献类型').selectOption('资料');await p.locator('#tabs').getByRole('button',{name:'找答案'}).click()
    }
    await p.setViewportSize({width:844,height:390});await assertTabs('找答案')
    const fabric=await p.evaluate(()=>{const css=getComputedStyle(document.body,'::before');return {width:css.width,image:css.backgroundImage}})
    assert.equal(fabric.width,'844px');assert.ok(fabric.image.includes('silk-wide.webp'));await p.setViewportSize({width:390,height:812})
    assert.equal(await ledger(),100)
    await p.reload();assert.equal(await ledger(),100)
    await home();await btn('资料搜索').click();await btn('在线阅读').first().click();assert.match(await modal().innerText(),/共享资格待审批/)
    assert.equal(await p.evaluate(()=>window.trialBack()),true)
    assert.equal(await modal().count(),0)
    assert.equal(await p.locator('body').getAttribute('data-screen'),'catalog')
    assert.equal(await p.evaluate(()=>window.trialBack()),true)
    assert.equal(await p.locator('body').getAttribute('data-screen'),'find')
    await home();await btn('去分享').click()
    await type('成果标题','本机测试验收表')
    await type('目录摘要','试用会员的样衣验收流程')
    await type('分享正文','样衣验收先核对缝线和规格，异常记录形成复核清单。')
    await type('来源或权利人','试用会员原创')
    await p.getByLabel('选择本机附件',{exact:true}).setInputFiles({name:'试用验收.docx',mimeType:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',buffer:Buffer.from('本机选择器元数据测试')})
    await p.getByText('试用验收.docx',{exact:true}).waitFor()
    await p.reload();await btn('去分享').click();assert.equal(await p.getByLabel('成果标题',{exact:true}).inputValue(),'本机测试验收表')
    await p.getByText('试用验收.docx',{exact:true}).waitFor();await p.getByRole('checkbox').check();await btn('提交试用贡献').click()
    await p.getByText('待审核',{exact:true}).waitFor()
    await home();await btn('资料搜索').click();await type('搜索关键词','本机测试验收表');await btn('搜索资料').click()
    await p.getByText('暂无匹配资料，试试其他关键词。',{exact:true}).waitFor()
    const ownId=await p.evaluate(()=>JSON.parse(localStorage.getItem('zfxx.offline.trial.v1')).assets.find(a=>a.owner==='member').id)
    await home();await btn('去分享').click();await type('成果标题','另存的未提交草稿')
    await identity('管理员甲');await btn('退回').click();await type('退回原因','请注明样衣版本');await doConfirm('确认退回')
    await identity('试用会员');await home();await btn('我的').click();await btn('我的贡献').click()
    await p.getByText(/请注明样衣版本/).waitFor()
    await btn('修改并重提').click();assert.equal(await p.getByLabel('成果标题',{exact:true}).inputValue(),'本机测试验收表')
    await type('目录摘要','试用会员的样衣验收流程，附样衣版本 v2')
    await p.getByRole('checkbox').check();await btn('修改并重新提交').click();await p.getByText('待审核',{exact:true}).waitFor()
    const revised=await p.evaluate(()=>JSON.parse(localStorage.getItem('zfxx.offline.trial.v1')))
    const submissions=revised.assets.filter(a=>a.owner==='member')
    assert.equal(submissions.length,1);assert.equal(submissions[0].id,ownId);assert.equal(submissions[0].rev,2)
    assert.equal(revised.draft.title,'另存的未提交草稿')
    await identity('管理员甲');await btn('批准发布').click();await doConfirm('确认发布')
    await btn('共享资格').click();await btn('批准共享资格').click();await doConfirm('确认批准')
    await btn('人工发分').click();await type('发放积分','12');await type('发放事由','本机试用加分');await btn('提交发分申请').click();await doConfirm('确认提交')
    assert.equal(await btn('复核并入账').count(),0)
    await identity('管理员乙');await btn('人工发分').click();await btn('复核并入账').click();await doConfirm('确认入账')
    await btn('模型配置').click()
    assert.equal(await btn('保存并启用').isDisabled(),true)
    await p.getByLabel('试用模型',{exact:true}).selectOption('extended')
    await type('测试 API Key','intentionally-wrong-test-value')
    await btn('测试连接').click();await p.getByText('测试失败，请使用页面提供的固定测试 Key。',{exact:true}).waitFor()
    await btn('填入测试 Key').click();await btn('测试连接').click()
    assert.equal(await btn('保存并启用').isDisabled(),false)
    await p.getByLabel('试用模型',{exact:true}).selectOption('brief')
    assert.equal(await btn('保存并启用').isDisabled(),true)
    await p.getByLabel('试用模型',{exact:true}).selectOption('extended')
    await btn('填入测试 Key').click();await btn('测试连接').click();await btn('保存并启用').click();await doConfirm('确认启用')
    await p.reload();await btn('模型配置').click();await p.getByText('本机试用引擎 · 测试 Key 已配置',{exact:true}).waitFor()
    assert.equal(await p.getByLabel('试用模型',{exact:true}).inputValue(),'extended')
    assert.equal(await p.getByLabel('测试 API Key',{exact:true}).inputValue(),'')
    assert.doesNotMatch(await p.evaluate(()=>JSON.stringify(localStorage)),/intentionally-wrong|ZFXX-LOCAL-TEST/)
    await identity('试用会员');assert.equal(await ledger(),122)
    await home();await btn('资料搜索').click();await type('搜索关键词','本机测试验收表');await btn('搜索资料').click()
    await btn('收藏').click();await btn('在线阅读').click();await doConfirm('确认解锁')
    assert.match(await modal().innerText(),/样衣验收先核对缝线和规格/);await close()
    await btn('在线阅读').click();assert.equal(await modal().getByRole('button',{name:'确认解锁'}).count(),0);await close()
    assert.equal(await ledger(),120)
    await home();await btn('小批量打样如何验收？').click()
    await doConfirm('确认提问');await p.getByRole('heading',{name:'综合回答'}).waitFor()
    await p.getByText('模拟 AI · 多来源详读 · 本地资料',{exact:true}).waitFor()
    await capture('answer');await assertTabs('找答案')
    for(const viewport of [{width:320,height:640},{width:390,height:812}]){
      await p.setViewportSize(viewport);await p.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));
      const composer=await p.locator('.composer').boundingBox(), navBox=await p.locator('#tabs').boundingBox(), source=await p.locator('.source-link').last().boundingBox();
      assert.ok(composer.y+composer.height<=navBox.y+1);assert.ok(source.y+source.height<=composer.y+1);await assertTabs('找答案')
    }
    await p.locator('.source-link').first().click();if(await btn('确认解锁').isVisible())await btn('取消').click();else await close()
    await type('继续提问','小批量打样如何验收？');await btn('获取试用回答').click();assert.equal(await modal().count(),0)
    for(const invalid of ['出口服装如何核算海运费？','出口服装海运费','项目','记录','打样海运费','海运费如何验收？']){
      await type('继续提问',invalid);await btn('获取试用回答').click();await p.getByText(/暂无匹配内容，本次未扣分/).waitFor()
      assert.equal(await modal().count(),0)
    }
    await type('继续提问','火星采矿');await btn('获取试用回答').click();await p.getByText(/暂无匹配内容，本次未扣分/).waitFor();assert.equal(await ledger(),117)
    await profile();await capture('me');await assertTabs('我的');await btn('共享资格与进度').click();await modal().getByText('已获共享资格',{exact:true}).waitFor();await close();await btn('查看已读资料统计').click();await p.getByRole('heading',{name:'本机测试验收表'}).waitFor();await profile();await btn('我的收藏').click();await p.getByRole('heading',{name:'本机测试验收表'}).waitFor()
    await profile();await btn('我的贡献').click();await btn('撤回成果').click();await doConfirm('确认撤回')
    await profile();await btn('我的收藏').click();await p.getByText('暂无收藏。',{exact:true}).waitFor()
    await p.reload();assert.equal(await ledger(),117)
    await profile();await btn('设置').click();await btn('清除本机试用记录').click();await modal().getByRole('button',{name:'取消'}).click();assert.equal(await ledger(),117)
    await profile();await btn('设置').click();await btn('清除本机试用记录').click();await doConfirm('确认清除')
    assert.equal(await btn('同意并开通试用').isDisabled(),true)
    assert.deepEqual(errors,[]);assert.deepEqual(unrelated,[])
    process.stdout.write('PASS · offline 390px · free sample / consent / modal and page back / draft and attachment / rejection reason and revision / eligibility / approval / grant / paid reading and replay / grounded local answers and zero-cost misses / favorites / withdrawal / reset\n')
  }finally{await browser.close()}
}
run().catch(err=>{console.error(err);process.exitCode=1})
