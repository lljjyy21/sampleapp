const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const root = path.join(__dirname,'../client')

function register(file, api = {}, state = {}, platform = {}, timers = {}) {
  let result
  const app = { globalData:state,setSession(token,user) { Object.assign(state,{ token,user }) } }
  const capture = spec => { result = spec }
  const context = { Page:capture,Component:capture,getApp:()=>app,wx:platform,require:modulePath=>modulePath==='../../lib/examples'?require(path.join(root,'lib/examples')):api,
    setTimeout:(fn,delay)=>setTimeout(fn,delay).unref(),clearTimeout,...timers }
  vm.runInNewContext(fs.readFileSync(path.join(root,file + '.js'),'utf8'),context)
  const instance = Object.assign({},result,result.methods,{ data:JSON.parse(JSON.stringify(result.data)),setData(fields) {
    for(const [path,value] of Object.entries(fields)){
      const keys=path.split('.'), key=keys.pop()
      keys.reduce((node,k)=>node[k],this.data)[key]=value
    }
  } })
  return instance
}

test('all declared pages, images and bound page methods exist', () => {
  const config = JSON.parse(fs.readFileSync(path.join(root,'app.json'),'utf8'))
  assert.equal(config.tabBar.list.map(x=>x.text).join('/'),'找答案/去分享/我的')
  for(const tab of config.tabBar.list) for(const prop of ['iconPath','selectedIconPath']) assert.ok(fs.existsSync(path.join(root,tab[prop])))
  for(const file of [...config.pages,'components/gate/index']) {
    const markup = fs.readFileSync(path.join(root,file+'.wxml'),'utf8')
    const page=register(file)
    for(const match of markup.matchAll(/\bbind(?::?[\w-]+)="([\w]+)"/g)) assert.equal(typeof page[match[1]],'function',file+' '+match[1])
    JSON.parse(fs.readFileSync(path.join(root,file+'.json'),'utf8'))
    for(const match of markup.matchAll(/src="(\/assets\/[^"{]+)"/g)) assert.ok(fs.existsSync(path.join(root,match[1])),match[1])
  }
})

test('an unchecked gate sends no login; new members bind a roster phone using a fresh WeChat proof after 428', async () => {
  const calls=[], state={}
  let sequence=0
  const gate=register('components/gate/index',{request:async (p,m,data)=>{
    calls.push({p,data})
    if(p==='/auth/wechat' && !data.phoneCode) throw Object.assign(Error('先绑定手机号'),{status:428})
    return p==='/agreement' ? {version:'test-version',text:'terms',privacy:'privacy'} : {token:'test-session',user:{id:'m'}}
  }},state,{login:({success})=>success({code:'wx-proof-'+ ++sequence})})
  gate.triggerEvent=()=>{}
  await gate.loadPolicy()
  assert.equal(gate.data.accepted,false)
  await gate.login()
  assert.equal(calls.length,1)
  gate.change({detail:{value:['accept']}})
  await gate.login()
  assert.equal(calls[1].p,'/auth/wechat')
  assert.equal('phoneCode' in calls[1].data,false)
  assert.equal(gate.data.needsPhone,true)
  assert.equal(gate.data.accepted,true)
  await gate.bindPhone({detail:{}})
  assert.equal(calls.length,2)
  await gate.bindPhone({detail:{code:'test-phone-code'}})
  assert.deepEqual(JSON.parse(JSON.stringify(calls[2].data)),{accepted:true,agreementVersion:'test-version',code:'wx-proof-2',phoneCode:'test-phone-code'})
  assert.equal(state.user.id,'m')
  gate.defer()
  assert.equal(gate.data.accepted,false)
})

test('bound returning member signs in with wx.login alone and privileged login includes the entered TOTP',async()=>{
  const calls=[]
  const gate=register('components/gate/index',{request:async(path,method,body)=>{
    calls.push(body)
    return {token:'test-session',user:{id:'admin'}}
  }},{},{login:({success})=>success({code:'fresh-proof'})})
  gate.triggerEvent=()=>{}
  gate.setData({policy:{version:'V-current'},accepted:true,privileged:true,totp:''})
  await gate.login()
  assert.equal(calls.length,0)
  gate.otp({detail:{value:'123456'}})
  await gate.login()
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0])),{accepted:true,agreementVersion:'V-current',code:'fresh-proof',totp:'123456'})
  assert.equal(gate.data.totp,'')
  assert.equal(gate.data.needsPhone,false)
})

test('confirmation inspects an eight-character code, requires separate approval and a fresh admin TOTP',async()=>{
  const calls=[],alerts=[]
  const user={id:'admin',name:'测试'}
  const page=register('pages/confirm/index',{failed:(p,e)=>p.setData({error:e.message}),request:async(path,method,data)=>{
    calls.push({path,data})
    if(path.endsWith('/inspect'))return {displayCode:data.displayCode,clientLabel:'Android App',agreementVersion:'V1',requiresTotp:true,expiresAt:Math.ceil(Date.now()/1000)+120}
    return {approved:true}
  }},{user},{showModal:(opts)=>alerts.push(opts.title)})
  page.onLoad({displayCode:'ab-cd 2345'});page.onShow()
  await page.approve()
  assert.equal(calls.length,0)
  await page.inspect()
  assert.equal(calls.length,1)
  assert.equal(calls[0].data.displayCode,'ABCD2345')
  assert.equal(page.data.request.clientLabel,'Android App')
  await page.approve()
  assert.equal(calls.length,1)
  page.otp({detail:{value:'234567'}})
  await page.approve()
  assert.deepEqual(JSON.parse(JSON.stringify(calls[1])),{path:'/auth/wechat/approve',data:{displayCode:'ABCD2345',confirmed:true,totp:'234567'}})
  assert.equal(page.data.totp,'');assert.equal(page.data.displayCode,'')
  assert.deepEqual(alerts,['登录已确认'])
})

test('changing code, backgrounding, expiration or unauthenticated deep link cannot approve',async()=>{
  let approved=0
  const state={user:null}, expired=Math.floor(Date.now()/1000)-1
  const page=register('pages/confirm/index',{request:async(path,method,data)=>{
    if(path.endsWith('/approve'))approved++
    return {displayCode:data.displayCode,clientLabel:'网页',requiresTotp:false,expiresAt:expired}
  }},state)
  page.onLoad({displayCode:'ABCDEFGH'});page.onShow()
  await page.inspect();assert.equal(page.data.request,null)
  state.user={id:'m'};page.refresh()
  await page.inspect();assert.ok(page.data.request)
  page.edit({detail:{value:'BCDEFGHJ'}});await page.approve()
  assert.equal(page.data.request,null)
  await page.inspect();page.onHide();assert.equal(page.data.request,null)
  page.onShow();await page.inspect();await page.approve()
  assert.match(page.data.error,/过期/)
  assert.equal(approved,0)
})

test('cancelled AI confirmation sends no request; a transport retry uses the same request ID', async () => {
  const calls=[]
  let allow=false, attempts=0
  const state={user:{id:'m',qualified:true}}
  const page=register('pages/find/index',{
    confirm:async()=>allow, requestId:()=>Math.random().toString(), failed:()=>{},
    request:async(p,m,data)=>{
      if(p==='/ask'){calls.push(data);if(attempts++===0) throw Error('timeout');return {answer:'有依据的回答',sources:[{id:'a',title:'来源'}],charged:3}}
      return state.user
    }
  },state)
  page.visible=true
  page.setData({user:state.user,query:'一个问题'})
  await page.ask()
  assert.equal(calls.length,0)
  allow=true
  await page.ask()
  await page.ask()
  assert.equal(calls.length,2)
  assert.equal(calls[0].requestId,calls[1].requestId)
  assert.equal(page.data.fee,3)
  await page.ask()
  assert.equal(calls.length,2)
})

test('model changes invalidate a successful ticket and active configuration save only sends the ticket',async()=>{
  const calls=[]
  const page=register('pages/model/index',{
    confirm:async()=>true, failed:()=>{},
    request:async(p,m,data)=>{
      calls.push({p,data})
      if(p.endsWith('/test')) return {ticket:'tested'}
      return {model:'current',hasKey:true,version:2}
    }
  },{},{showToast:()=>{}})
  page.shown=true
  await page.load()
  page.edit({currentTarget:{dataset:{key:'model'}},detail:{value:'candidate'}})
  page.edit({currentTarget:{dataset:{key:'key'}},detail:{value:'transient-test-value'}})
  await page.test()
  assert.equal(page.data.ticket,'tested')
  assert.equal(page.data.key,'')
  page.edit({currentTarget:{dataset:{key:'model'}},detail:{value:'revised'}})
  assert.equal(page.data.ticket,'')
  await page.activate()
  assert.equal(calls.filter(c=>c.p==='/admin/model' && c.data).length,0)
  await page.test()
  await page.activate()
  assert.deepEqual(JSON.parse(JSON.stringify(calls.find(c=>c.p==='/admin/model' && c.data).data)),{ticket:'tested'})
})

test('file submission retains actual extension, names the designated representative and needs fresh consent',async()=>{
  let result
  const user={id:'member'}
  const page=register('pages/share/index',{failed:()=>{},upload:async(p,data)=>{result={p,data}}},{user})
  page.refresh()
  page.setData({ form:{...page.data.form,title:'专项研究',summary:'范围说明',source:'企业研究',rightsHolder:'企业',representativeId:'rep',designated:'member,peer'} })
  page.setData({form:{...page.data.form,content:'本次附表为最后复核数据。'}})
  page.accept('/tmp/wxfile','空文件.PDF',0)
  assert.match(page.data.error,/0 字节/)
  for(const name of ['尺码质检表.xlsx','工艺培训.pptx']){
    page.accept('/tmp/wxfile',name,4096)
    assert.match(page.data.error,/暂不支持 Excel 或 PowerPoint.*导出为 PDF/)
  }
  page.accept('/tmp/wxfile','报告.DOCX',1024)
  page.setData({enterprise:true})
  await page.submit()
  assert.equal(result,undefined)
  page.tick({detail:{value:['yes']}})
  await page.submit()
  assert.equal(result.data.consent,'true')
  assert.equal(result.data.filename,'报告.DOCX')
  assert.equal(result.data.content,'本次附表为最后复核数据。')
  assert.equal(result.data.representativeId,'rep')
  assert.deepEqual(JSON.parse(result.data.designatedIds),['member','peer'])
  assert.equal(page.data.consent,false)
})


test('roster permission, required approval and duplicate errors govern single enrollment',async()=>{
  const calls=[]
  let permissions=['review'], duplicate=true,confirmed=true
  const page=register('pages/admin/index',{
    confirm:async()=>confirmed,failed:()=>{},
    request:async(path,method,data)=>{
      calls.push({path,method,data})
      if(path==='/me')return {id:'operator',permissions}
      if(path==='/admin/members' && method==='POST'){
        if(duplicate)throw Error('该手机号已在实名名单中。')
        return {id:'new-member'}
      }
      if(path==='/admin/audit')return {items:[{id:'evt',actor:'reviewer',subject:'asset',action:'published',created:10}]}
      return {items:[]}
    }
  },{},{showToast:()=>{}})
  await page.onShow()
  assert.deepEqual(Array.from(page.data.sections,s=>s.key),['review','published','audit'])
  page.setData({active:'published',query:'录入样例',offset:20});await page.load();
  assert.ok(calls.some(c=>c.path==='/admin/published?q='+encodeURIComponent('录入样例')+'&offset=20'));
  page.setData({active:'audit'});await page.load()
  assert.equal(page.data.items[0].actionName,'批准发布')
  await page.addMember()
  assert.equal(calls.some(c=>c.method==='POST'),false)
  permissions=['qualify'];await page.onShow()
  assert.deepEqual(Array.from(page.data.sections,s=>s.key),['qualify'])
  const form={phone:'13900000001',name:'名册测试',organization:'',approvalRef:''}
  page.setData({roster:form,rosterOpen:true})
  await page.addMember();assert.match(page.data.rosterError,/批准依据/)
  form.approvalRef='测试批件';confirmed=false
  await page.addMember();assert.equal(calls.some(c=>c.method==='POST'),false)
  confirmed=true;await page.addMember()
  assert.match(page.data.rosterError,/已在实名名单/);assert.equal(page.data.roster.phone,form.phone)
  duplicate=false;await page.addMember()
  const payload=calls.filter(c=>c.method==='POST').at(-1)
  assert.equal(payload.path,'/admin/members')
  assert.deepEqual(JSON.parse(JSON.stringify(payload.data)),form)
  assert.equal(page.data.roster.phone,'')
  assert.equal(page.data.rosterOpen,false)
})

test('signed receipt detail keeps agreement and privacy from the selected version',async()=>{
  const page=register('pages/records/index',{request:async()=>({items:[
    {id:'signed',version:'V1',text:'signed agreement',privacy:'signed privacy',signedAt:100}
  ]})},{},{setNavigationBarTitle:()=>{}})
  page.onLoad({kind:'agreements'})
  await page.load()
  assert.equal(page.data.items[0].text,undefined)
  page.reviewContent({currentTarget:{dataset:{id:'signed-privacy'}}})
  assert.equal(page.data.excerpt,'signed privacy')
  page.reviewContent({currentTarget:{dataset:{id:'signed'}}})
  assert.equal(page.data.excerpt,'signed agreement')
  page.onHide()
  assert.equal(page.data.excerpt,'')
})


function manualTimers(){
  const scheduled=new Map()
  let id=0
  return {scheduled,setTimeout(fn,delay){scheduled.set(++id,{fn,delay});return id},
    clearTimeout(handle){scheduled.delete(handle)},
    tick(){const [handle,task]=scheduled.entries().next().value;scheduled.delete(handle);return task.fn()}}
}

test('visible reader clears the previous canvas before online permission refresh, without unlocking again',async()=>{
  const timers=manualTimers(), paths=[]
  let allow=true
  const page=register('pages/reader/index',{request:async(path,method)=>{
    paths.push([path,method])
    if(!allow)throw Error('授权已失效')
    return new ArrayBuffer(8)
  }},{},{arrayBufferToBase64:()=>'test'},timers)
  page.visible=true;page.assetId='asset';page.canvas={
    createImage:()=>({width:100,height:142,set src(value){this.onload()}}),
    getContext:()=>({drawImage(){}})
  }
  await page.drawPage()
  assert.equal(page.canvas.width,100)
  assert.ok([...timers.scheduled.values()][0].delay<=45000)
  allow=false
  timers.tick()
  assert.equal(page.canvas.width,1)
  await new Promise(resolve=>setImmediate(resolve))
  assert.match(page.data.error,/失效/)
  assert.deepEqual(paths,[['/assets/asset/pages/1','GET'],['/assets/asset/pages/1','GET']])
  assert.equal(timers.scheduled.size,0)
  allow=true
  await page.drawPage()
  assert.equal(timers.scheduled.size,1)
  page.onHide()
  assert.equal(timers.scheduled.size,0)
  assert.equal(page.canvas.width,1)
})

test('visible paid answer expires and free reread validates the same request ID and current sources',async()=>{
  const timers=manualTimers(),requests=[]
  let confirmations=0,allowed=true
  const state={user:{id:'m',qualified:true}}
  const page=register('pages/find/index',{
    confirm:async()=>{confirmations++;return true},requestId:()=>'original',
    request:async(path,method,data)=>{
      if(path==='/me')return state.user
      requests.push(data)
      return allowed?{answer:'已授权内容',sources:[{id:'a'}],charged:3}:{answer:'来源授权已失效',sources:[],charged:0}
    },failed:()=>{}
  },state,{},timers)
  page.visible=true
  page.setData({query:'已授权的问题',user:state.user})
  await page.ask()
  assert.ok([...timers.scheduled.values()][0].delay<=45000)
  timers.tick()
  assert.equal(page.data.answer,'');assert.equal(page.data.sources.length,0);assert.equal(page.data.reread,true)
  allowed=false
  await page.ask()
  assert.deepEqual(requests.map(r=>r.requestId),['original','original'])
  assert.equal(confirmations,1);assert.equal(page.data.answer,'来源授权已失效');assert.equal(page.data.fee,0)
  page.switchMode({currentTarget:{dataset:{mode:'search'}}})
  assert.equal(timers.scheduled.size,0);assert.equal(page.data.answer,'')
  page.change({detail:{value:'另一问题'}})
  assert.equal(page.data.reread,false);assert.equal(page.askKey,'')
  page.onUnload()
  assert.equal(timers.scheduled.size,0)
})

test('per-member contribution drafts survive reopening and returned attachments keep their original revision',async()=>{
  const state={user:{id:'a'}}, local=new Map(), submitted=[]
  const platform={getStorageSync:k=>local.get(k),setStorageSync:(k,d)=>local.set(k,JSON.parse(JSON.stringify(d))),removeStorageSync:k=>local.delete(k)}
  const returned={id:'r1',type:'资料',revision:3,title:'退回原题',content:'',summary:'原摘要',filename:'原件.pdf',attachmentText:'原件尺寸记录',source:'作者',rightsHolder:'作者',memberIds:[],designatedIds:[],reviewReason:'补充摘要'}
  const api={request:async(path,method,body)=>{if(method==='POST')submitted.push({path,body});else return returned}}
  const open=()=>register('pages/share/index',api,state,platform)
  let page=open();page.onShow()
  page.edit({currentTarget:{dataset:{key:'title'}},detail:{value:'尚未完成的草稿'}})
  page=open();page.onShow();assert.equal(page.data.form.title,'尚未完成的草稿')
  state.user={id:'b'};page.refresh();assert.equal(page.data.form.title,'')
  state.user={id:'a'};page.refresh();await page.openRevision('r1')
  assert.equal(page.data.originalFilename,'原件.pdf');assert.equal(page.data.consent,false)
  page.toggleOriginal();assert.equal(page.data.showOriginal,true);assert.equal(page.data.originalText,'原件尺寸记录')
  page.edit({currentTarget:{dataset:{key:'summary'}},detail:{value:'已修正摘要'}})
  page.tick({detail:{value:['yes']}});await page.submit()
  assert.equal(submitted[0].path,'/assets/r1/resubmit');assert.equal(submitted[0].body.revision,3)
  assert.equal(submitted[0].body.summary,'已修正摘要');assert.equal(page.data.form.title,'尚未完成的草稿')
})

test('public sample and unqualified guidance do not create billing requests',async()=>{
  const paths=[], calls=[]
  const wx={navigateTo:o=>paths.push(o.url)}
  const find=register('pages/find/index',{request:path=>calls.push(path)}, {}, wx)
  find.setData({query:'核算海运费',user:{qualified:false}})
  await find.ask();find.example()
  assert.match(find.data.error,/资格/);assert.deepEqual(calls,[])
  assert.deepEqual(paths,['/pages/example/index'])
  const example=require(path.join(root,'pages/example/case.js'))
  assert.match(example.question,/样衣/)
  assert.match(example.answer,/52.8/)
})

test('phone sign-in verifies SMS and binds the current WeChat identity to the same member',async()=>{
  const calls=[],state={}
  const gate=register('components/gate/index',{request:async(path,method,data)=>{
    calls.push({path,data})
    if(path.endsWith('/send'))return {challengeId:'mine',resendAfter:60,expiresIn:300}
    return {token:'member-session',user:{id:'member-by-phone',points:100}}
  }},state,{login:opts=>opts.success({code:'from-wx-login'})})
  gate.triggerEvent=()=>{}
  gate.setData({phone:'13811110005',policy:{version:'test-current'}})
  await gate.sendSms();assert.equal(calls.length,0)
  gate.setData({accepted:true})
  await gate.sendSms();await gate.sendSms()
  assert.equal(calls.length,1);assert.equal(gate.data.challengeId,'mine');assert.ok(gate.data.resendSeconds>0)
  gate.setData({smsCode:'123456'});await gate.smsLogin()
  assert.equal(calls[1].data.wechatCode,'from-wx-login')
  assert.equal(calls[1].data.challengeId,'mine');assert.equal(calls[1].data.accepted,true)
  assert.equal(state.user.id,'member-by-phone');assert.equal(state.user.points,100)
})

test('native tabs keep one query across paid AI and free catalog, using server summaries and public examples',async()=>{
  const calls=[], links=[]
  const asset={id:'r1',title:'联合验收表',summary:'经授权的目录摘要',type:'资料'}
  const user={id:'m',qualified:true}
  const page=register('pages/find/index',{request:async path=>{
    calls.push(path)
    if(path==='/me')return user
    return {items:path.endsWith('q=') ? [asset]:[]}
  }},{user},{navigateTo:v=>links.push(v.url)})
  page.visible=true;await page.refresh()
  assert.deepEqual(JSON.parse(JSON.stringify(page.data.recent)),[asset])
  page.change({detail:{value:'棉纱规格'}})
  const select=mode=>page.switchMode({currentTarget:{dataset:{mode}}})
  await select('search')
  assert.equal(page.data.query,'棉纱规格');assert.equal(page.data.items.length,0)
  assert.equal(calls.at(-1),'/assets?q='+encodeURIComponent('棉纱规格'))
  await select('ask');assert.equal(page.data.query,'棉纱规格')
  assert.equal(calls.includes('/ask'),false)
  const detail=register('pages/example/index')
  assert.equal(detail.data.examples.length,3)
  for(let index=0;index<detail.data.examples.length;index++){
    page.example({currentTarget:{dataset:{index}}});detail.onLoad({index:String(index)})
    assert.equal(detail.data.item.title,detail.data.examples[index].title)
    for(const part of ['question','answer','source'])assert.ok(detail.data.item[part])
  }
  assert.deepEqual(links,['/pages/example/index','/pages/example/index?index=1','/pages/example/index?index=2'])
})

test('five contribution categories carry backend rewards, and an unqualified profile can load its real contribution count',async()=>{
  const scroll=[],s=register('pages/share/index',{}, {},{pageScrollTo:args=>scroll.push(args.selector)})
  assert.deepEqual(s.data.choices.map(c=>[c.type,c.reward]),[['资料',10],['经验',10],['评价',5],['技术',30],['专利',30]])
  for(const choice of s.data.choices){
    assert.ok(fs.existsSync(path.join(root,'assets','ui-'+choice.icon+'.png')))
    s.pickKind({currentTarget:{dataset:{type:choice.type}}});assert.equal(s.data.type,choice.type)
  }
  assert.equal(scroll.length,0)
  const user={id:'m',name:'甲',points:100,qualified:false}
  const paths=[],profile=register('pages/me/index',{request:async path=>{
    paths.push(path)
    return path==='/me'?user:{items:[{status:'published'},{status:'pending'}]}
  }},{user})
  await profile.refresh()
  assert.deepEqual(paths,['/me','/assets/mine'])
  assert.equal(profile.data.stats.shared,1);assert.equal(profile.data.stats.saved,null)
})

test('cancelled follow-up preserves the answer and an accepted follow-up sends its current context once',async()=>{
  const user={id:'m',qualified:true},requests=[];let approved=false,dialogs=0
  const page=register('pages/find/index',{confirm:async()=>{dialogs++;return approved},requestId:()=> 'new-turn',
    request:async(path,method,body)=>{
      if(path==='/me')return user
      requests.push(body);return {answer:'后续回答',charged:3,sources:[{id:'a',title:'原始资料'}]}
    }},{user})
  page.visible=true;page.setData({pane:'answer',query:'之前的问题',followup:'补充说明？',answer:'已付费原回答',user})
  await page.follow();assert.equal(page.data.answer,'已付费原回答');assert.equal(page.data.followup,'补充说明？')
  assert.equal(requests.length,0)
  approved=true;await page.follow()
  assert.equal(dialogs,2);assert.equal(requests.length,1);assert.match(requests[0].question,/之前的问题.*补充说明/)
  assert.equal(page.data.sources[0].title,'原始资料')
  page.onHide()
})

test('file-first original needs only a file and explicit consent; direct stars keep a real selection',async()=>{
  const calls=[],user={id:'me',name:'张会员'}
  const page=register('pages/share/index',{upload:async(p,meta)=>calls.push(meta),failed:(p,e)=>p.setData({error:e.message})},{user})
  page.refresh()
  page.accept('/tmp/swatch','春季样衣.png',580)
  assert.equal(page.data.form.title,'春季样衣')
  page.tick({detail:{value:['yes']}});await page.submit()
  assert.equal(calls[0].summary,'春季样衣');assert.equal(calls[0].source,'本人原创');assert.equal(calls[0].rightsHolder,'张会员')
  page.pickKind({currentTarget:{dataset:{type:'评价'}}})
  assert.equal(page.data.rating.score,0)
  page.chooseScore({currentTarget:{dataset:{score:4}}})
  assert.equal(page.data.rating.score,4);assert.equal(page.data.consent,false)
})

test('ledger uses complete member entries for balance, totals and native filters',async()=>{
  const records=register('pages/records/index',{request:async()=>({items:[
    {id:'debit',delta:-3,reason:'AI 问答',createdAt:1770000001},{id:'credit',delta:100,reason:'注册赠送',createdAt:1770000000}
  ]})})
  records.setData({kind:'ledger'});await records.load()
  assert.equal(records.data.balance,97);assert.equal(records.data.earned,100);assert.equal(records.data.spent,3)
  records.filterLedger({currentTarget:{dataset:{key:'expense'}}})
  assert.equal(records.data.ledgerRows.length,1);assert.equal(records.data.ledgerRows[0].id,'debit')
  records.filterLedger({currentTarget:{dataset:{key:'income'}}});assert.equal(records.data.ledgerRows[0].id,'credit')
})

