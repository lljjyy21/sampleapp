
'use strict'
const KEY = 'zfxx.offline.trial.v1'
const ROLE = { member:'试用会员', adminA:'管理员甲', adminB:'管理员乙' }
const TYPES = { '资料':10, '经验':10, '评价':5, '技术':30, '专利':30 }
const STATUS = { pending:'待审核',published:'已发布',rejected:'已退回',withdrawn:'已撤回' }
const MODELS={brief:'简明摘录',extended:'多来源详读'}
const defaultModel=()=>({id:'brief',hasKey:false})
const demos = [
  {id:'sample-qc',category:'资料',title:'小批量打样的验收清单',summary:'按面料、版型和缝制三个环节记录样衣问题。',body:'小批量打样先核对面料批次、颜色和缩率，再对照规格表检查肩宽、胸围与衣长。最后抽查缝线、扣位及洗后外观，把问题编号、照片和复核结果写进同一份验收记录。',keywords:'打样 样衣 验收 面料 质量 清单 缝制'},
  {id:'sample-digital',category:'经验',title:'数字化项目如何组织试运行',summary:'从试点岗位开始，约定验收条件并跟踪例外。',body:'试运行前由业务负责人列出三个真实任务和各自的验收条件。先安排一个班组试用，记录异常、处理人和反馈时限。每周复盘任务完成率与重复异常，再决定是否扩大范围。',keywords:'数字化 项目 ERP 试运行 实施 业务 验收'}
]
const blankDraft=()=>({category:'资料',title:'',summary:'',body:'',rights:'',file:null,consent:false})
const fresh=()=>({activated:false,acceptedAt:0,role:'member',qualified:false,entries:[],assets:demos.map(x=>Object.assign({},x,{status:'published',owner:'sample',rev:1,file:null})),draft:blankDraft(),favorites:[],unlocks:[],answers:[],grants:[],model:defaultModel()})
const $=s=>document.querySelector(s)
const h=v=>String(v==null?'':v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const uid=()=>Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,9)
const stamp=t=>new Date(t).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
let storeIssue=''
function load(){
  try {const raw=localStorage.getItem(KEY);if(!raw)return fresh();const s=JSON.parse(raw);if(!s.draft||!Array.isArray(s.assets)||!ROLE[s.role])throw Error();return s}
  catch(_){storeIssue='本机试用记录未能读取。';return fresh()}
}
let state=load(),tab='find',mode='ask',query='',filter='',adminPane='review',profilePane='overview',answerKey='',decision=null,noticeTimer,selecting=false
let modelTicket='',modelChoice='',modelError=''
let editingId='',lastPlace=null,restoring=false,exampleRequest=0
const trail=[]
const root=$('#content'),sheet=$('#sheet'),nav=$('#tabs')
const member=()=>state.role==='member'
const balance=(s=state)=>s.entries.reduce((v,e)=>v+e.delta,0)
const currentAssets=()=>state.assets.filter(a=>a.status==='published')
const recentAssets=()=>currentAssets().sort((a,b)=>(b.publishedAt||0)-(a.publishedAt||0)).slice(0,2)
const own=()=>state.assets.filter(a=>a.owner==='member')
const findAsset=id=>state.assets.find(a=>a.id===id)
const versionKey=a=>a.id+'/'+a.rev
const feeText=a=>!state.qualified?'会员正文需获共享资格 · 获批后首读 2 积分':state.unlocks.includes(versionKey(a))?'本版已解锁 · 免费复阅':'首次解锁 2 积分'
const tag=text=>`<span class="tag">${h(text)}</span>`
const button=(label,act,id='',cls='action')=>`<button type="button" class="${cls}" data-act="${h(act)}" data-id="${h(id)}">${h(label)}</button>`
const intro=(title,sub='')=>`<div class="intro"><h1>${h(title)}</h1>${sub?`<p>${h(sub)}</p>`:''}</div>`
const blank=text=>`<div class="blank">${h(text)}</div>`
function notify(text){
  const el=$('#notice');el.textContent=text;el.hidden=false;clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>el.hidden=true,3100)
}
function save(s){
  try{localStorage.setItem(KEY,JSON.stringify(s));state=s;return true}
  catch(_){notify('本机存储未能写入，请缩小附件或检查应用存储。');return false}
}
function commit(change){
  const next=JSON.parse(JSON.stringify(state));change(next);return save(next)
}
function ledger(s,ref,delta,reason){
  if(s.entries.some(e=>e.ref===ref))return
  if(balance(s)+delta<0)throw Error('积分不足')
  s.entries.unshift({ref,delta,reason,at:Date.now()})
}
function openSheet(html,callback=null){
  exampleRequest++;decision=callback;$('#sheetbody').innerHTML=html;$('#close').textContent=callback?'取消':'关闭'
  if(!sheet.open)sheet.showModal();sheet.scrollTop=0
}
function closeSheet(){exampleRequest++;sheet.close();decision=null}
function confirmAction(title,desc,label,done){
  openSheet(`<h2>${h(title)}</h2><p>${h(desc)}</p>${button(label,'confirm','','primary wide')}`,done)
}
function checkQualified(){
  if(state.qualified)return true
  openSheet('<h2>共享资格待审批</h2><p>目录摘要和公开示例可以免费阅读。会员正文与 AI 问答需先获共享资格，本次未扣积分。</p>'+
    button('免费读完整示例','example','','action')+button('去投稿','start-share','','primary wide')+button('查看进度','progress','','action'))
  return false
}
function progress(){
  const items=own(), published=items.some(a=>a.status==='published'),pending=items.some(a=>a.status==='pending')
  const status=state.qualified?'已获共享资格':published?'内容已发布，等待批准共享资格':pending?'已投稿，等待内容审核':items.some(a=>a.status==='rejected')?'贡献已退回，可查看原因并修改':'尚未投稿'
  openSheet('<h2>我的共享资格</h2><p>'+status+'</p><p>提交试用贡献 → 管理员审核内容 → 管理员批准共享资格。获批后可按积分规则阅读和提问。</p>'+
    button('我的贡献记录','my-contributions')+button('去投稿','start-share')+button('切换试用身份','roles'))
}
function eligibilityNote(){
  const sample='<button class="sample-action" data-act="example">'+icon('file-text')+'<strong>免费读完整示例</strong>'+icon('chevron-right')+'</button>'
  if(state.qualified)return '<div class="member-access qualified">'+sample+'<span class="access-status">已获共享资格</span></div>'
  return '<div class="member-access">'+sample+'<div class="access-actions"><span class="access-status">共享资格待审批</span>'+button('去投稿','start-share','','access-link')+button('查看进度','progress','','access-link')+'</div></div>'
}
let publicSamples=[]
function showPublicSample(index){
  const sample=publicSamples[index]
  if(!sample)return
  const catalog=publicSamples.length>1?'<details class="sample-picker"><summary>选择公开示例 · '+publicSamples.length+' 篇</summary>'+publicSamples.map((item,i)=>'<button class="other-sample" data-act="sample-item" data-id="'+i+'" aria-current="'+(i===index?'true':'false')+'">'+h(item.title)+(i===index?'　✓':'')+'</button>').join('')+'</details>':''
  openSheet('<div class="sample-caption">免费完整示例 · 无需开通</div>'+catalog+'<h2>'+h(sample.title)+'</h2><h3>'+h(sample.question)+'</h3><p class="pre">'+h(sample.answer)+'</p><small>'+h(sample.source)+'</small>'+(catalog?button('换一篇公开示例','sample-picker','','other-sample'):''))
}
async function publicExample(){
  if(publicSamples.length){showPublicSample(0);return}
  openSheet('<h2>免费完整示例</h2><p>正在打开包内资料…</p>')
  const request=exampleRequest
  try{
    const res=await fetch('public-example.json')
    if(!res.ok)throw Error()
    const sample=await res.json()
    publicSamples=[sample].concat(Array.isArray(sample.more)?sample.more:[]).filter(x=>x&&x.title&&x.question&&x.answer&&x.source)
    if(!publicSamples.length)throw Error()
    if(sheet.open&&request===exampleRequest)showPublicSample(0)
  }catch(_){
    if(sheet.open&&request===exampleRequest)openSheet('<h2>免费完整示例暂时未能打开</h2><p>请重试，或关闭后继续使用本机试用。</p>'+button('重试','example'))
  }
}
function icon(name){return `<svg class="ico" aria-hidden="true" focusable="false"><use href="icons.svg#${name}" xlink:href="icons.svg#${name}"></use></svg>`}
const ideas=['小批量打样如何验收？','数字化项目如何组织试运行？','样衣缝制出现异常如何记录？']
let shownQuestion=''
function innerBar(title,back,role){
  return `<div class="inner-bar"><button class="icon-button" data-act="${back}" aria-label="返回">${icon('arrow-left')}</button><strong>${h(title)}</strong>${role?`<button class="mini-role" data-act="roles" aria-label="切换试用身份">${h(ROLE[state.role])} ▾</button>`:'<span></span>'}</div>`
}
function draw(){
  const isMember=member()&&state.activated
  const screen=!state.activated?'gate':!isMember?'admin':tab
  const place={role:state.role,activated:state.activated,screen,tab,profilePane,adminPane,query,filter,answerKey,shownQuestion,editingId}
  place.key=[screen,screen==='me'?profilePane:screen==='admin'?adminPane:screen==='share'?editingId:''].join('/')
  if(lastPlace && (place.role!==lastPlace.role||place.activated!==lastPlace.activated)){trail.length=0}
  else if(lastPlace && !restoring && lastPlace.key!==place.key){
    if(screen==='find')trail.length=0
    else {trail.push(lastPlace);if(trail.length>30)trail.shift()}
  }
  lastPlace=place
  document.body.setAttribute('data-screen',screen)
  const brand=`<div class="brandline"><img src="wordmark.png" alt="ZFXX"><b>浙服新享</b></div><div class="association">浙江省服装行业协会 · 知识共享平台</div>`
  const header=$('#masthead')
  if(screen==='find'||screen==='gate'||screen==='catalog'){
    header.innerHTML=`<div class="mast"><div>${brand}</div>${screen==='catalog'?'<button class="catalog-back" aria-label="返回" data-act="back">返回</button>':''}${isMember?`<button class="points-pill" aria-label="积分明细" data-act="points">${icon('coins')}${balance()} 积分</button>`:`<small class="trialflag">本机试用</small>`}</div>`
  }else{
    const titles={share:'去分享',me:({overview:'我的',mine:'我的贡献记录',saved:'我的收藏',ledger:'积分明细',read:'已读资料',settings:'设置'})[profilePane]||'我的',catalog:'资料搜索',chat:'AI 问答',admin:'联盟管理'}
    header.innerHTML=innerBar(titles[screen]||'浙服新享','back',screen==='admin')
  }
  nav.hidden=!isMember
  if(!nav.hidden){
    nav.innerHTML=[['find','找答案','message-square'],['share','去分享','upload'],['me','我的','layers']].map(item=>'<button data-act="nav" data-id="'+item[0]+'" aria-current="'+(screen===item[0]||(item[0]==='find'&&['catalog','chat'].includes(screen))?'page':'false')+'">'+icon(item[2])+'<span>'+item[1]+'</span></button>').join('')
  }
  if(screen==='gate'){root.innerHTML=activation();return}
  if(screen==='admin'){root.innerHTML=administration();return}
  root.innerHTML=screen==='share'?contribute():screen==='me'?profile():screen==='catalog'?catalog():screen==='chat'?chat():home()
}
function activation(){
  return intro('开通试用会员','无需联网，体验会员和联盟管理流程。')+
    button('免费读完整示例','example','','primary wide')+
    `<section class="banner"><span class="tag dark">模拟身份</span><p><strong>试用会员 · T001</strong></p><div class="help">首次开通赠 100 积分，可用同一账户提交成果、查看账本。请使用虚构内容进行测试。</div></section>
    <section class="panel"><h2>开通前请阅读</h2><p class="muted">试用内容保存在此设备。开通后可收藏、投稿；获共享资格后可阅读会员资料和提问。</p><div class="actions">${button('会员使用协议','legal','agreement','link')}${button('隐私政策','legal','privacy','link')}</div>
    <label class="check"><input id="accept" type="checkbox"><span>我已阅读并同意会员使用协议，了解本机试用使用模拟身份。</span></label><button class="primary wide" data-act="activate" id="activate" disabled>同意并开通试用</button></section>`
}
function searchBar(inChat){
  const catalog=tab==='catalog'
  const hint=inChat?'继续提问…':catalog?'搜索标题、类型或关键词…':'输入你的问题…'
  const label=catalog?'搜索关键词':inChat?'继续提问':'您的问题'
  const submit=catalog?'搜索资料':'获取试用回答'
  return `<form id="searchform" class="search-line">${inChat?'':icon('search')}<input name="query" type="search" aria-label="${label}" maxlength="300" value="${h(query)}" placeholder="${hint}"><button aria-label="${submit}" type="submit">${icon('arrow-right')}</button></form>`
}
function modeSwitch(){
  const docs=tab==='catalog'
  return '<div class="query-modes" role="group" aria-label="查询方式"><button data-act="ask-mode" aria-pressed="'+!docs+'">AI 问答</button><button data-act="catalog" aria-pressed="'+docs+'">资料搜索</button></div>'
}
function topics(){
  return '<section class="ideas"><h2>试试这样问</h2>'+ideas.map((v,i)=>'<button class="idea" data-act="idea" data-id="'+i+'">'+icon('message-square')+'<span>'+h(v)+'</span>'+icon('chevron-right')+'</button>').join('')+'</section>'
}
function recentShare(a){
  return '<button class="recent-share" data-act="summary" data-id="'+h(a.id)+'"><span class="recent-mark">'+icon(a.category==='经验'?'layers':'file-text')+'</span><span class="recent-copy"><strong>'+h(a.title)+'</strong><span>'+h(a.summary)+'</span><small>'+h(a.owner==='sample'?'本机教学样例':a.rights||'试用会员贡献')+' · '+h(a.category)+'</small></span>'+icon('chevron-right')+'</button>'
}
function home(){
  return '<div class="home-main"><div class="home-hero"><h1>有问题，就来这里找答案。</h1><p>行业经验 · 真实案例 · 实用资料</p></div>'+modeSwitch()+searchBar(false)+eligibilityNote()+topics()+'<section class="latest"><div class="section-title"><h2>最新分享</h2>'+button('查看全部','catalog','','textbtn')+'</div>'+recentAssets().map(recentShare).join('')+'</section><button class="identity-switch" data-act="roles" aria-label="切换试用身份">本机试用 · 切换身份</button></div>'
}
function catalog(){
  const scope=filter.trim().toLowerCase()
  const items=currentAssets().filter(a=>!scope||[a.title,a.summary,a.category,a.keywords].join(' ').toLowerCase().includes(scope))
  return '<div class="home-main"><div class="home-hero"><h1>有问题，就来这里找答案。</h1><p>行业经验 · 真实案例 · 实用资料</p></div>'+modeSwitch()+searchBar(false)+eligibilityNote()+'<div class="section spread"><h2>'+(scope?'搜索结果':'共享资料')+'</h2><small class="muted">'+items.length+' 项 · 摘要免费</small></div>'+(items.length?items.map(assetCard).join(''):'<section class="panel">'+blank('暂无匹配资料，试试其他关键词。')+'</section>')+'</div>'
}
function chat(){
  const answer=state.answers.find(a=>a.key===answerKey)
  const available=answer&&answer.refs.every(r=>currentAssets().some(a=>versionKey(a)===r))
  const sources=available?answer.refs.map(r=>currentAssets().find(a=>versionKey(a)===r)):[]
  const snippets=available?answer.answer.split('\n\n'):[]
  return `<div class="chat-page"><div class="question-bubble">${h(shownQuestion)}</div><section class="answer-section"><h2>${icon('sparkles')} 综合回答</h2>
  ${available?`<p class="answer-intro">以下摘录来自本机已发布资料。</p><div class="snippets">${snippets.map((part,i)=>`<div class="snippet"><span class="source-check">${icon('check')}</span><div><strong>${h(sources[i] ? sources[i].title : '资料摘录')}</strong><p>${h(part.replace(/^《[^\n]*》\n/,''))}</p></div></div>`).join('')}</div><small class="simulation">模拟 AI · ${h(MODELS[answer.model]||MODELS.brief)} · 本地资料</small>`:'<p class="answer-intro">本机已发布且可引用的资料中暂无匹配内容，本次未扣分。</p>'}</section>
  ${sources.length?`<section class="related"><h2>${icon('clipboard-list')} 相关资料（${sources.length}）</h2>${sources.map(a=>`<button class="source-link" data-act="read" data-id="${h(a.id)}">${icon('file-text')}<span><strong>${h(a.title)}</strong><small>${a.owner==='sample'?'内置教学样例':h(a.rights||'本机会员贡献')} · ${h(a.category)}</small><span class="source-summary">${h(a.summary)}</span></span><em>${state.unlocks.includes(versionKey(a))?'已解锁':'2 积分'}</em></button>`).join('')}</section>`:''}</div>
  <div class="composer"><button class="plus" data-act="catalog" aria-label="资料搜索">${icon('plus')}</button>${searchBar(true)}</div>`
}
function assetCard(a){
  return `<article class="article"><div class="spread"><h3>${h(a.title)}</h3>${tag(a.category)}</div><p class="muted">${h(a.summary)}</p><small class="meta">${a.owner==='sample'?'内置试用样例':'会员本机贡献'} · ${feeText(a)}</small><div class="actions">${button('在线阅读','read',a.id)}${button(state.favorites.includes(a.id)?'取消收藏':'收藏','fav',a.id)}</div></article>`
}
function contribute(){
  const d=editingId?(state.revisions||{})[editingId]:state.draft
  if(!d){editingId='';return contribute()}
  return intro(editingId?'修改退回稿件':'去分享',editingId?'修改后将以同一稿件重新送审。':'提交后切换到模拟管理员审核。')+`<form id="shareform"><section class="panel"><h2>贡献内容</h2>
  <label class="field">贡献类型<select name="category">${Object.keys(TYPES).map(k=>`<option ${d.category===k?'selected':''}>${k}</option>`).join('')}</select></label>
  <p class="reward-hint">本次分享${h(d.category)}，审核通过奖励 <strong>${TYPES[d.category]} 积分</strong>。</p>
  <label class="field">成果标题<input name="title" maxlength="100" required value="${h(d.title)}" placeholder="填写成果名称"></label>
  <label class="field">目录摘要<textarea aria-label="目录摘要" name="summary" maxlength="600" required placeholder="概括内容和适用场景">${h(d.summary)}</textarea></label>
  <label class="field">分享正文<textarea aria-label="分享正文" name="body" maxlength="8000" placeholder="文字可进入本机阅读和模拟问答">${h(d.body)}</textarea></label>
  <label class="field">选择本机附件<input id="attach" type="file" accept=".pdf,.doc,.docx,.txt,image/jpeg,image/png,image/webp"></label>
  <p class="help">本机试用每次可选 1 份非空附件，最多 10 MiB。PDF、Word（.doc/.docx）和试用专用 TXT 只登记名称和大小，JPG、PNG、WebP 可保存缩略图。请在上方填写供阅读或问答的正文。联网投稿支持 PDF、Word 和这三种图片。</p>
  <div id="fileinfo">${fileInfo(d.file,true)}</div></section><section class="panel"><h2>来源与授权</h2>
  <label class="field">来源或权利人<input name="rights" required maxlength="150" value="${h(d.rights)}" placeholder="例如：本人原创试用材料"></label>
  <p class="help">试用受众为本机模拟会员。审核通过后开放本机搜索、阅读和模拟回答。</p>
  <label class="check"><input type="checkbox" name="consent" ${d.consent?'checked':''}><span>我有权提交本次全部试用内容，并同意本机辅助审核和分享。</span></label>
  <button class="primary wide" type="submit">${editingId?'修改并重新提交':'提交试用贡献'}</button><div class="help">文字和已选附件信息会自动保存在本机草稿中。</div></section></form>`
}
function fileInfo(f,remove=false){
  if(!f)return ''
  return `<div class="filemeta"><strong>${h(f.name)}</strong><div class="help">${h(f.size.toLocaleString())} 字节 · ${f.thumbnail?'本机图片缩略图':'本机文件登记'}</div>${f.thumbnail?`<img class="docimg" alt="附件缩略图" src="${h(f.thumbnail)}">`:''}${remove?button('移除附件','remove-file','','link'):''}</div>`
}
function recentAccount(){
  const entry=state.entries[0]
  return entry?'<section class="recent-account"><h2>最近积分动态</h2><p><span>'+h(entry.reason)+'</span><strong>'+(entry.delta>0?'+':'')+h(entry.delta)+' 分</strong></p></section>':''
}
function profile(){
  const row=(text,symbol,act,id='',label=text)=>`<button class="profile-row" aria-label="${h(label)}" data-act="${h(act)}" data-id="${h(id)}">${icon(symbol)}<span>${h(text)}</span>${icon('chevron-right')}</button>`
  if(profilePane==='overview'){
    const stats=[['分享成果',own().filter(a=>a.status==='published').length,'mine'],['已读资料',state.unlocks.length,'read'],['我的收藏',currentAssets().filter(a=>state.favorites.includes(a.id)).length,'saved']]
    return `<div class="profile-cover"><div class="profile-identity"><div class="avatar">${icon('user')}</div><div><h2>试用会员 ${icon('badge-check')}</h2><p>浙江省服装行业协会</p><small>本机模拟身份 · ${state.qualified?'已获共享资格':'资格待审批'}</small></div></div>
    <button class="point-card" aria-label="积分明细" title="当前余额 ${balance()} 积分" data-act="points">${icon('coins')}<span><small>我的积分</small><strong>${balance()}</strong></span>${icon('chevron-right')}</button>
    <div class="statline">${stats.map(t=>`<button data-act="profile" data-id="${t[2]}" aria-label="查看${t[0]}统计"><strong>${t[1]}</strong><small>${t[0]}</small></button>`).join('')}</div>
    <div class="profile-menu">${row('我的贡献记录','clipboard-list','profile','mine','我的贡献')}${row('我的收藏','bookmark','profile','saved')}${row('共享资格与进度','shield-check','progress')}${row('设置','settings','profile','settings')}</div>${recentAccount()}</div>`
  }
  if(profilePane==='settings')return `<section class="settings-menu">${row('切换试用身份','user','roles')}${row('会员使用协议','file-text','legal','agreement')}${row('隐私政策','file-text','legal','privacy')}${row('清除本机试用记录','settings','reset')}</section>`
  if(profilePane==='mine')return own().length?own().map(a=>`<article class="article"><div class="spread"><h3>${h(a.title)}</h3>${tag(STATUS[a.status])}</div><p>${h(a.summary)}</p>${a.status==='rejected'?'<p class="review-reason"><strong>退回原因</strong> '+h(a.rejectionReason||'旧版记录未保存原因，可补充说明后重新送审。')+'</p>':''}${a.file?fileInfo(a.file):''}<div class="actions">${a.status==='rejected'?button('修改并重提','revise',a.id):''}${a.status!=='withdrawn'?button('撤回成果','withdraw',a.id):''}</div></article>`).join(''):`<section class="panel">${blank('您还没有提交试用贡献。')}${button('去分享','start-share')}</section>`
  if(profilePane==='read'){
    const items=currentAssets().filter(a=>state.unlocks.includes(versionKey(a)))
    return items.length?items.map(assetCard).join(''):'<section class="panel">'+blank('暂无可复阅的已解锁资料。')+'</section>'
  }
  if(profilePane==='saved'){
    const saved=currentAssets().filter(a=>state.favorites.includes(a.id));return saved.length?saved.map(assetCard).join(''):`<section class="panel">${blank('暂无收藏。')}</section>`
  }
  return `<section class="panel"><div class="spread"><h2>积分明细</h2>${tag(balance()+' 积分')}</div>${state.entries.map(e=>`<div class="entry spread"><div><strong>${h(e.reason)}</strong><div class="help">${h(stamp(e.at))}</div></div><b class="numbers">${e.delta>0?'+':''}${e.delta}</b></div>`).join('')}</section>`
}
function administration(){
  let body=''
  if(adminPane==='review'){
    const pending=own().filter(a=>a.status==='pending')
    body=`<section class="panel"><div class="spread"><h2>待审贡献</h2>${tag(pending.length+' 项')}</div>${pending.length?pending.map(a=>`<div class="entry"><h3>${h(a.title)}</h3><p>${h(a.summary)}</p><p class="pre">${h(a.body)}</p>${fileInfo(a.file)}<small class="meta">${h(a.category)} · 来源 ${h(a.rights)}</small><div class="actions">${button('批准发布','publish',a.id)}${button('退回','reject',a.id)}</div></div>`).join(''):blank('暂无待审贡献。可先以试用会员身份提交内容。')}</section>`
  }else if(adminPane==='qualify'){
    const n=own().filter(a=>a.status==='published').length
    body=`<section class="panel"><h2>个人共享资格</h2><p><strong>试用会员 T001</strong></p><p>${tag(state.qualified?'已获共享资格':'待审批')} · 当前已发布贡献 ${n} 项</p><p class="help">至少有一项本人已发布的试用成果后，可逐人批准资格。</p><button class="primary wide" data-act="qualify" ${state.qualified||!n?'disabled':''}>批准共享资格</button></section>`
  }else if(adminPane==='model'){
    const active=state.model||defaultModel(),selected=modelChoice||active.id
    body=`<section class="panel soft"><h2>当前模型</h2><p><strong>${h(MODELS[active.id])}</strong></p><div class="help">本机试用引擎 · ${active.hasKey?'测试 Key 已配置':'内置默认模式'}</div></section>
    <section class="panel"><h2>模型配置</h2><label class="field">试用模型<select id="modelChoice" aria-label="试用模型">${Object.entries(MODELS).map(([id,n])=>`<option value="${id}" ${id===selected?'selected':''}>${h(n)}</option>`).join('')}</select></label>
    <p class="help">简明摘录展示首条来源，多来源详读最多展示两条来源及较长摘录。</p>
    <label class="field">测试 API Key<input id="trialKey" type="password" autocomplete="off" maxlength="80" placeholder="${active.hasKey?'留空沿用已验证的测试 Key':'输入下方固定测试 Key'}"></label>
    <p class="help">试用只接受固定测试 Key：<code>ZFXX-LOCAL-TEST</code>。请勿输入真实密钥。</p>${button('填入测试 Key','fill-key','','action')}
    <div class="actions">${button('测试连接','test-model','','secondary')}<button id="activateModel" data-act="save-model" class="primary" ${modelTicket===selected?'':'disabled'}>保存并启用</button></div>
    <p class="${modelError?'warning':'help'}" id="testState" aria-live="polite">${h(modelError||(modelTicket?'本机模拟连接通过，可以保存。':'测试仅校验本机试用配置。'))}</p></section>`
  }else{
    body=`<section class="panel"><h2>申请人工发分</h2><p class="help">领取人：试用会员 T001。由另一位模拟管理员复核后入账。</p><form id="grantform"><label class="field">发放积分<input name="points" type="number" min="1" max="10000" required></label><label class="field">发放事由<input name="reason" maxlength="100" required></label><button type="submit" class="primary wide">提交发分申请</button></form></section><section class="panel"><h2>发分记录</h2>${state.grants.length?state.grants.map(g=>`<div class="entry"><div class="spread"><strong>+${g.amount} 积分</strong>${tag(g.status==='approved'?'已入账':'待复核')}</div><p>${h(g.reason)}</p><small class="meta">经办 ${ROLE[g.creator]}${g.approver?' · 复核 '+ROLE[g.approver]:''}</small>${g.status==='pending'&&g.creator!==state.role?`<div class="actions">${button('复核并入账','grant-approve',g.id)}</div>`:''}</div>`).join(''):blank('暂无人工发分申请。')}</section>`
  }
  return intro('联盟管理','当前为模拟'+ROLE[state.role]+'，操作仅影响这台设备。')+`<div class="switch">${[['review','内容审核'],['qualify','共享资格'],['grant','人工发分'],['model','模型配置']].map(([id,n])=>button(n,'admin-tab',id,id===adminPane?'chosen':'')).join('')}</div>`+body
}
function roles(){
  openSheet(`<h2>切换试用身份</h2><p class="muted">同一台设备可分别体验贡献、审核和复核。</p>${Object.entries(ROLE).map(([id,name])=>`<button class="rolebtn" data-act="role" data-id="${id}"><strong>${name}</strong><small>${id==='member'?'找答案、提交本人贡献、查看积分':id==='adminA'?'审核内容、批准资格、申请发分':'审核内容、批准资格、复核其他管理员申请'}</small></button>`).join('')}`)
}
function legal(kind){
  const title=kind==='privacy'?'隐私政策':'会员使用协议',path=kind==='privacy'?'privacy.txt':'agreement.txt'
  openSheet(`<h2>${title}</h2><p class="help">包内文本用于了解正式服务规则。本机试用保存在此设备，可在「我的」清除。</p><iframe title="${title}" src="${path}"></iframe>`)
}
function activate(){
  if(!($('#accept')||{}).checked||state.activated)return
  if(commit(s=>{s.activated=true;s.acceptedAt=Date.now();ledger(s,'opening',100,'首次开通赠分')})){draw();window.scrollTo(0,0);notify('已开通试用，100 积分已入账')}
}
function draftOf(s,id){return id?(s.revisions||{})[id]:s.draft}
function setDraft(s,id,d){if(id){if(!s.revisions)s.revisions={};s.revisions[id]=d}else s.draft=d}
function revise(id){
  const asset=findAsset(id)
  if(!member()||!asset||asset.owner!=='member'||asset.status!=='rejected')return
  if(!draftOf(state,id)&&!commit(s=>setDraft(s,id,{category:asset.category,title:asset.title,summary:asset.summary,body:asset.body,file:asset.file,rights:asset.rights,consent:false})))return
  editingId=id;tab='share';draw();window.scrollTo(0,0)
}
function recordDraft(form){
  if(!form)return
  const fields=new FormData(form)
  const next=Object.assign({},draftOf(state,editingId),{category:String(fields.get('category')),title:String(fields.get('title')||''),summary:String(fields.get('summary')||''),body:String(fields.get('body')||''),rights:String(fields.get('rights')||''),consent:fields.has('consent')})
  commit(s=>setDraft(s,editingId,next))
}
async function pickFile(file){
  if(!file)return
  const valid=/\.(pdf|docx?|txt|jpg|jpeg|png|webp)$/i.test(file.name)
  if(!valid){notify('支持 PDF、Word、JPG、PNG、WebP，以及本机试用 TXT。');return}
  if(!file.size||file.size>10*1024*1024){notify('请选择非空文件，每份最多 10 MiB。');return}
  selecting=true
  const targetId=editingId
  const info={name:file.name,size:file.size,thumbnail:''}
  try{
    if(/^image\/(jpeg|png|webp)$/.test(file.type)){
      const url=URL.createObjectURL(file)
      try{
        const img=new Image();await new Promise((ok,fail)=>{img.onload=ok;img.onerror=fail;img.src=url});const scale=Math.min(1,640/Math.max(img.width,img.height))
        const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(img.width*scale));canvas.height=Math.max(1,Math.round(img.height*scale))
        const ctx=canvas.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,0,0,canvas.width,canvas.height)
        info.thumbnail=canvas.toDataURL('image/jpeg',.6)
      }catch(_){/* The file can still be registered by name and size. */}finally{URL.revokeObjectURL(url)}
    }
    if(commit(s=>{const draft=draftOf(s,targetId);if(draft){draft.file=info;draft.consent=false}})){draw();notify('已在本机登记附件')}
  }finally{selecting=false}
}
function submitContribution(form){
  if(selecting){notify('正在处理附件，请稍后提交。');return}
  recordDraft(form)
  const d=draftOf(state,editingId)
  if(!d.title.trim()||!d.summary.trim()||!d.rights.trim()||(!d.body.trim()&&!d.file)||!d.consent){notify('请补全标题、摘要、来源、正文或附件，并确认授权。');return}
  const original=editingId&&findAsset(editingId)
  if(editingId&&(!original||original.owner!=='member'||original.status!=='rejected')){notify('稿件状态已改变，请返回贡献记录。');return}
  const a={id:editingId||uid(),owner:'member',category:d.category,title:d.title.trim(),summary:d.summary.trim(),body:d.body.trim(),file:d.file,rights:d.rights.trim(),status:'pending',rev:original?original.rev+1:1}
  if(commit(s=>{
    if(original){Object.assign(s.assets.find(x=>x.id===original.id),a);delete s.revisions[original.id]}
    else{s.assets.unshift(a);s.draft=blankDraft()}
  })){editingId='';tab='me';profilePane='mine';draw();window.scrollTo(0,0);notify('贡献已提交，等待内容审核')}
}
function publish(id,approve){
  const a=findAsset(id);if(member()||!a||a.status!=='pending')return
  if(!approve){
    openSheet('<h2>退回贡献</h2><p>'+h(a.title)+'</p><form id="rejectform" data-id="'+h(id)+'"><label class="field">退回原因<textarea name="reason" required maxlength="500" placeholder="请写明需要补充或更正的内容"></textarea></label><button type="submit" class="primary wide">确认退回</button></form>')
    return
  }
  confirmAction('批准发布',`《${a.title}》将向本机试用会员开放。`,'确认发布',()=>{
    if(commit(s=>{const item=s.assets.find(x=>x.id===id);if(item.status!=='pending')return
      item.status='published';item.publishedAt=Date.now()
      const fp=[a.category,a.title,a.body,(a.file&&a.file.name)||'',(a.file&&a.file.size)||0].join('|').replace(/\s+/g,'')
      ledger(s,'share:'+fp,TYPES[a.category],'贡献审核通过 · '+a.title)
    })){draw();notify('已发布，积分已记账')}
  })
}
function reader(a){
  const doc=a.body||'这项贡献仅登记了附件信息。'
  openSheet(`<h2>${h(a.title)}</h2><p class="help">${h(a.category)} · ${a.owner==='sample'?'内置试用样例':'本机会员贡献'}</p><div class="reader-mark">本机试用　T001　仅限本机阅读</div><p class="pre">${h(doc)}</p>${fileInfo(a.file)}<div class="help">同版本复阅免费。</div>`)
}
function read(id){
  const a=findAsset(id);if(!member()||!a||a.status!=='published'||!checkQualified())return
  const key=versionKey(a)
  if(state.unlocks.includes(key)){reader(a);return}
  if(balance()<2){notify('积分不足，首次解锁需要 2 积分。');return}
  confirmAction('确认在线阅读',`《${a.title}》首次解锁扣 2 积分，同版本复阅免费。`,'确认解锁',()=>{
    if(commit(s=>{if(!s.unlocks.includes(key)){ledger(s,'unlock:'+key,-2,'资料解锁 · '+a.title);s.unlocks.push(key)}})){draw();reader(a)}
  })
}
function normalized(v){return String(v).normalize('NFKC').toLowerCase().replace(/[\s?？!！。，,.]+/g,'')}
function matches(text){
  const norm=v=>String(v).normalize('NFKC').toLowerCase().replace(/异常/g,'问题').replace(/[‐-—]/g,' ')
  const parts=(norm(text).replace(/请问|如何|怎样|怎么|应该|可以|能否|需要|出现|进行|什么|哪些|多少|以及|一个|了|的|吗|呢|和|与|在/g,' ').match(/[a-z0-9]+|[\u3400-\u9fff]+/g)||[]).filter(p=>p.length>=2)
  if(!parts.length||parts.every(p=>/^(?:记录|项目|资料|组织|情况|方法|工作|问题|服装|行业|费用|核算)$/.test(p)))return []
  function covered(word,sources){
    if(sources.some(s=>s.includes(word)))return true
    if(/^[a-z0-9]+$/.test(word))return false
    const reachable=new Set([0])
    for(let end=2;end<=word.length;end++)for(let start=0;start<=end-2;start++){
      if(reachable.has(start)&&sources.some(s=>s.includes(word.slice(start,end)))){reachable.add(end);break}
    }
    return reachable.has(word.length)
  }
  return currentAssets().filter(a=>a.body.trim()).map(a=>{
    const fields=[a.title,a.summary,a.body,a.keywords||''].map(norm)
    const score=parts.every(p=>covered(p,fields))?parts.reduce((n,p)=>n+(fields[0].includes(p)?4:1),0):0
    return {a,score}
  }).filter(r=>r.score>0).sort((a,b)=>b.score-a.score).slice(0,2).map(r=>r.a)
}
function ask(){
  if(!member()||!checkQualified())return
  const q=query.trim();if(!q){notify('请输入您要询问的问题。');return}
  const model=(state.model||defaultModel()).id
  const allSources=matches(q)
  const previous=state.answers.find(item=>item.question===normalized(q)&&item.refs.length&&item.refs.every(ref=>allSources.some(a=>versionKey(a)===ref)))
  function show(key){answerKey=key;shownQuestion=q;query='';tab='chat';draw();window.scrollTo(0,0)}
  if(previous){show(previous.key);notify('已复阅该回答，未重复扣分');return}
  const sources=allSources.slice(0,model==='extended'?2:1)
  if(!sources.length){show('');return}
  const key=normalized(q)+'|'+sources.map(versionKey).join(',')
  if(state.answers.some(x=>x.key===key)){show(key);notify('已复阅该回答，未重复扣分');return}
  if(balance()<3){notify('积分不足，有效回答需要 3 积分。');return}
  confirmAction('获取模拟 AI 回答',`匹配到 ${sources.length} 项已发布资料。本机会从中摘录相关文字，确认后扣 3 积分。`,'确认提问',()=>{
    const result={key,model,question:normalized(q),refs:sources.map(versionKey),answer:sources.map(a=>`《${a.title}》\n${a.body.slice(0,model==='extended'?220:95)}`).join('\n\n')}
    if(commit(s=>{ledger(s,'ask:'+key,-3,'有效试用回答');s.answers.unshift(result)}))show(key)
  })
}
function route(act,id){
  if(act==='example'){publicExample();return}
  if(act==='sample-item'){showPublicSample(Number(id));return}
  if(act==='sample-picker'){const picker=sheet.querySelector('.sample-picker');if(picker){picker.open=true;sheet.scrollTop=0;picker.querySelector('summary').focus()}return}
  if(act==='back'){if(!window.trialBack()&&!member())roles();return}
  if(act==='confirm'){const fn=decision;closeSheet();if(fn)fn();return}
  if(act==='legal'){legal(id);return}
  if(act==='activate'){activate();return}
  if(!state.activated)return
  if(act==='progress'){progress();return}
  if(act==='my-contributions'&&member()){if(sheet.open)closeSheet();tab='me';profilePane='mine';draw();window.scrollTo(0,0);return}
  if(act==='revise'){revise(id);return}
  if(act==='nav'&&member()){
    if(id==='find'&&tab==='find'){const input=$('#searchform input');if(input)input.focus();return}
    tab=id;if(id==='share')editingId='';if(id==='me')profilePane='overview';draw();window.scrollTo(0,0);return
  }
  if((act==='home'||act==='ask-mode')&&member()){tab='find';draw();window.scrollTo(0,0);return}
  if(act==='catalog'&&member()){tab='catalog';filter=query;draw();window.scrollTo(0,0);return}
  if(act==='summary'&&member()){
    const a=findAsset(id);if(!a||a.status!=='published')return
    openSheet('<small>'+h(a.owner==='sample'?'本机教学样例':a.rights||'试用会员贡献')+' · '+h(a.category)+'</small><h2>'+h(a.title)+'</h2><p>'+h(a.summary)+'</p><p class="meta">'+h(feeText(a))+'</p>'+button('在线阅读','summary-read',a.id,'primary wide'));return
  }
  if(act==='summary-read'&&member()){closeSheet();read(id);return}
  if(act==='idea'&&member()&&ideas[Number(id)]){query=ideas[Number(id)];draw();ask();return}
  if(act==='points'&&member()){tab='me';profilePane='ledger';draw();window.scrollTo(0,0);return}
  if(act==='profile-home'&&member()){tab='me';profilePane='overview';draw();window.scrollTo(0,0);return}
  if(act==='roles'){roles();return}
  if(act==='role'&&Object.prototype.hasOwnProperty.call(ROLE,id)){closeSheet();if(commit(s=>s.role=id)){modelTicket='';modelChoice='';modelError='';if(id==='member')tab='me';else adminPane='review';draw();window.scrollTo(0,0)};return}
  if(act==='tab'&&member()){tab=id;if(id==='share')editingId='';if(id==='me')profilePane='overview';draw();window.scrollTo(0,0);return}
  if(act==='profile'&&member()){profilePane=id;draw();return}
  if(act==='admin-tab'&&!member()){adminPane=id;modelTicket='';modelChoice='';modelError='';draw();return}
  if(!member()&&adminPane==='model'){
    if(act==='fill-key'){$('#trialKey').value='ZFXX-LOCAL-TEST';invalidateModel();return}
    if(act==='test-model'){
      const selected=$('#modelChoice').value,key=$('#trialKey').value
      modelChoice=selected
      const valid=Object.prototype.hasOwnProperty.call(MODELS,selected)&&(key==='ZFXX-LOCAL-TEST'||(!key&&(state.model&&state.model.hasKey)))
      modelTicket=valid?selected:'';modelError=valid?'':'测试失败，请使用页面提供的固定测试 Key。'
      draw();return
    }
    if(act==='save-model'&&modelTicket&&modelTicket===$('#modelChoice').value){
      const tested=modelTicket
      confirmAction('启用试用模型','新提问将使用「'+MODELS[tested]+'」。试用积分规则保持一致。','确认启用',()=>{
        if(commit(s=>s.model={id:tested,hasKey:true})){modelTicket='';modelError='';draw();notify('试用模型已启用')}
      });return
    }
  }
  if(act==='start-share'&&member()){if(sheet.open)closeSheet();editingId='';tab='share';draw();window.scrollTo(0,0);return}
  if(act==='remove-file'&&member()){if(commit(s=>{const d=draftOf(s,editingId);d.file=null;d.consent=false}))draw();return}
  if(act==='publish'||act==='reject'){publish(id,act==='publish');return}
  if(act==='qualify'&&!member()&&!state.qualified&&own().some(a=>a.status==='published')){
    confirmAction('批准共享资格','允许试用会员 T001 依积分解锁资料、获取模拟 AI 回答。','确认批准',()=>{if(commit(s=>s.qualified=true)){draw();notify('已批准会员共享资格')}});return
  }
  if(act==='grant-approve'&&!member()){
    const g=state.grants.find(x=>x.id===id)
    if(!g||g.status!=='pending'||g.creator===state.role)return
    confirmAction('复核积分申请',`向试用会员发放 ${g.amount} 积分，事由：${g.reason}`,'确认入账',()=>{if(commit(s=>{const item=s.grants.find(x=>x.id===id);item.status='approved';item.approver=s.role;ledger(s,'grant:'+id,g.amount,'人工发分 · '+g.reason)})){draw();notify('复核通过，积分已入账')}});return
  }
  if(act==='read'){read(id);return}
  if(act==='fav'&&member()&&(findAsset(id)||{}).status==='published'){if(commit(s=>{s.favorites=s.favorites.includes(id)?s.favorites.filter(x=>x!==id):[...s.favorites,id]})){draw();notify(state.favorites.includes(id)?'已收藏':'已取消收藏')};return}
  if(act==='withdraw'&&member()&&(findAsset(id)||{}).owner==='member'){confirmAction('撤回试用成果','该成果将退出本机目录、阅读与模拟问答。','确认撤回',()=>{if(commit(s=>s.assets.find(x=>x.id===id).status='withdrawn')){draw();notify('已撤回')}});return}
  if(act==='reset'&&member()){confirmAction('清除本机试用记录？','将清除这台设备的投稿、试用积分、收藏和身份状态，并恢复内置样例。','确认清除',()=>{if(save(fresh())){tab='find';mode='ask';query='';filter='';profilePane='overview';answerKey='';draw();notify('本机试用已重置')}})}
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-act]');if(b&&!b.disabled)route(b.dataset.act,b.dataset.id||'')})
$('#close').addEventListener('click',closeSheet)
sheet.addEventListener('cancel',()=>{decision=null})
document.addEventListener('input',e=>{
  if(e.target.id==='trialKey'||e.target.id==='modelChoice')invalidateModel()
  if(e.target.id==='accept')$('#activate').disabled=!e.target.checked
  if((e.target.form||{}).id==='searchform'){query=e.target.value;if(lastPlace)lastPlace.query=query}
  if((e.target.form||{}).id==='shareform'&&e.target.id!=='attach'){
    if(e.target.name!=='consent'&&e.target.form.elements.consent)e.target.form.elements.consent.checked=false
    recordDraft(e.target.form)
  }
})
function invalidateModel(){
  modelTicket='';modelError='';modelChoice=$('#modelChoice').value;$('#activateModel').disabled=true
  $('#testState').className='help';$('#testState').textContent='配置已更改，请重新测试。'
}
document.addEventListener('change',e=>{
  if(e.target.id==='attach')pickFile(e.target.files[0])
  if((e.target.form||{}).id==='shareform'&&e.target.name==='category'){recordDraft(e.target.form);draw()}
})
document.addEventListener('submit',e=>{
  e.preventDefault();const form=e.target
  if(form.id==='rejectform'&&!member()){
    const id=form.dataset.id,reason=String(new FormData(form).get('reason')||'').trim().slice(0,500)
    if(!reason){notify('请填写退回原因。');return}
    if((findAsset(id)||{}).status==='pending'&&commit(s=>{const item=s.assets.find(x=>x.id===id);item.rejectionReason=reason;item.status='rejected'})){
      closeSheet();draw();notify('已退回，作者可查看原因并修改重提')
    }
  }
  if(form.id==='searchform'){query=String(new FormData(form).get('query')||'');if(tab==='catalog'){filter=query;draw()}else ask()}
  if(form.id==='shareform'&&member())submitContribution(form)
  if(form.id==='grantform'&&!member()){
    const values=new FormData(form),amount=Number(values.get('points')),reason=String(values.get('reason')||'').trim()
    if(!Number.isInteger(amount)||amount<1||amount>10000||!reason){notify('请填写 1 至 10000 的整数积分和发放事由。');return}
    confirmAction('提交发分申请',`为试用会员申请 ${amount} 积分，须另一位模拟管理员确认。`,'确认提交',()=>{if(commit(s=>s.grants.unshift({id:uid(),amount,reason,creator:s.role,status:'pending'}))){draw();notify('已提交，等待另一位管理员复核')}})
  }
})
window.addEventListener('scroll',()=>{if(lastPlace)lastPlace.scroll=window.scrollY},{passive:true})
window.trialBack=function(){
  if(sheet.open){closeSheet();return true}
  let prev=trail.pop()
  while(prev&&prev.screen==='share'&&prev.editingId&&!draftOf(state,prev.editingId))prev=trail.pop()
  if(!prev){
    if(member()&&state.activated&&tab!=='find'){tab='find';editingId='';draw();window.scrollTo(0,0);return true}
    return false
  }
  tab=prev.tab;profilePane=prev.profilePane;adminPane=prev.adminPane;query=prev.query;filter=prev.filter
  editingId=prev.editingId;answerKey=prev.answerKey;shownQuestion=prev.shownQuestion
  restoring=true;draw();restoring=false;window.scrollTo(0,prev.scroll||0);return true
}
draw()
if(new URLSearchParams(location.search).get('example')==='1')publicExample()
if(storeIssue)notify(storeIssue)
