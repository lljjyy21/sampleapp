'use strict';
const app = document.querySelector('#app');
const dialog = document.querySelector('#dialog');
const tabs = document.querySelector('#tabs');
const state = {user:null, agreement:null, mode:'ai', query:'', catalogQuery:'', tick:0, disposeReader:null, modelTicket:null};
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const list = items => items || [];
const statusName = value => ({pending:'待审核',published:'已发布',rejected:'已退回',withdrawn:'已撤回',awaiting_representative:'待企业确认'}[value] || value);
const empty = text => '<p class="meta">'+esc(text)+'</p>';
const button = (action,label,id='') => '<button type="button" data-act="'+esc(action)+'" data-id="'+esc(id)+'">'+esc(label)+'</button>';
const requestId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b=>b.toString(16).padStart(2,'0')).join('');
const field = (label,name,type='text',extra='required') => '<label>'+label+'<input name="'+name+'" type="'+type+'" '+extra+'></label>';
const scope = permission => (state.user?.permissions || []).includes(permission);
function message(text){const node=document.querySelector('#notice');node.textContent=text;clearTimeout(message.timer);message.timer=setTimeout(()=>{node.textContent='';},4500);}
function popup(title,body,confirmLabel){
  if(dialog.open) dialog.close();
  document.querySelector('#dialog-title').textContent=title;
  document.querySelector('#dialog-body').textContent=body;
  document.querySelector('#dialog-actions').innerHTML=(confirmLabel?'<button value="cancel">取消</button>':'')+'<button class="primary" value="ok">'+esc(confirmLabel||'关闭')+'</button>';
  dialog.returnValue='';dialog.showModal();
  return new Promise(resolve=>dialog.addEventListener('close',()=>resolve(dialog.returnValue==='ok'),{once:true}));
}
dialog.querySelector('#dialog-actions').addEventListener('click',event=>{if(event.target.value)dialog.close(event.target.value);});
async function api(path,options={}){
  const headers={'X-ZFXX-Client':'web',...options.headers};
  if(options.json){headers['Content-Type']='application/json';options.body=JSON.stringify(options.json);}
  const response=await fetch('/api'+path,{method:options.method||((options.json||options.body)?'POST':'GET'),body:options.body,headers,credentials:'same-origin',cache:'no-store'});
  if(!response.ok){
    let msg='操作未完成（'+response.status+'）';try{const data=await response.json();msg=data.error||data.detail||msg;}catch{}
    if(response.status===401 && state.user){clearMemberState();route();}
    const error=new Error(msg);error.status=response.status;throw error;
  }
  if(options.image)return response.blob();
  return response.status===204?{}:response.json();
}
function clearReader(){if(state.disposeReader)state.disposeReader();state.disposeReader=null;clearTimeout(state.readTimer);}
function checkCurrent(tick){return state.tick===tick;}
let wechatRequest=null;
let pollTimer;
function stopWechatRequest(){clearTimeout(pollTimer);wechatRequest=null;}
function clientKind(){
  if(navigator.userAgent.includes('ZFXX-Android'))return 'android';
  if(navigator.userAgent.includes('ZFXX-iOS'))return 'ios';
  return 'web';
}
function showWechatCode(){
  const request=wechatRequest;
  app.innerHTML='<section class="gate"><h1>在微信中确认登录</h1><div class="panel"><p>打开微信小程序「浙服新享」，进入「我的 → 确认 App 或网页登录」，输入下方确认码。</p>'+
    '<output class="wechat-code" id="wechat-code">'+esc(request.displayCode)+'</output><p class="meta">仅确认本人发起的登录。确认后回到本页即可进入。</p><p id="wechat-status" role="status">等待微信确认</p>'+
    button('reset-login','返回登录')+'</div></section>';
}
async function pollWechat(){
  const request=wechatRequest;
  if(!request||request.polling||document.hidden)return;
  clearTimeout(pollTimer);
  if(Date.now()>=request.deadline){stopWechatRequest();gate();message('确认码已过期，请重新获取。');return;}
  request.polling=true;
  try{
    const result=await api('/auth/wechat/complete',{json:{requestToken:request.requestToken}});
    if(wechatRequest!==request)return;
    if(result.user){stopWechatRequest();state.user=result.user;notifySessionChange();await route();return;}
  }catch(err){
    if(wechatRequest!==request)return;
    if(err.status && err.status<500 && err.status!==429){stopWechatRequest();gate();message(err.message);return;}
    const status=document.querySelector('#wechat-status');if(status)status.textContent='等待连接恢复，确认码有效期内会自动重试。';
  }finally{request.polling=false;}
  if(wechatRequest===request)pollTimer=setTimeout(pollWechat,3000);
}
function gate(){
  if(wechatRequest){showWechatCode();return;}
  const ready=!!(state.agreement?.text && state.agreement?.privacy && state.agreement?.published!==false);
  const unavailable=ready?'':' disabled';
  app.innerHTML='<section class="gate phone-entry"><h1>手机号登录</h1><p class="meta">使用协会登记的手机号登录或首次开通。</p>'+
    '<form id="login" class="panel" novalidate><div class="phone-field"><label for="member-phone">手机号</label><button type="button" class="link" data-act="sms-change" hidden>更换手机号</button></div>'+
    '<input id="member-phone" name="phone" type="tel" autocomplete="tel-national" inputmode="tel" maxlength="22" placeholder="输入 11 位手机号" required>'+
    '<div class="terms-line"><input id="member-consent" type="checkbox" name="accepted" required aria-label="我已阅读并同意会员使用协议和隐私政策"><span><label for="member-consent">我已阅读并同意</label><button type="button" class="link" data-act="agreement">《会员使用协议》</button>和<button type="button" class="link" data-act="privacy">《隐私政策》</button></span></div>'+
    '<label for="member-code">短信验证码</label><div class="code-line" id="sms-fields"><input id="member-code" name="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位数字" required><button type="button" data-act="sms-resend"'+unavailable+'>获取验证码</button></div>'+
    '<details class="admin-factor"><summary>管理员动态口令</summary><label>验证器口令<input name="totp" type="password" inputmode="numeric" maxlength="6" autocomplete="off"></label></details>'+
    '<p class="status" role="status" aria-live="polite">'+(ready?'':esc(state.legalStatus||'正在读取签约文件…'))+'</p>'+
    '<button class="primary" type="submit"'+unavailable+'>验证并登录</button><small class="auth-award">首次开通获赠 100 积分</small>'+
    '<button type="button" class="link wx-alternative" data-act="wechat-login"'+unavailable+'>获取微信登录确认码</button>'+
    (!ready&&state.legalStatus?'<button type="button" class="link" data-act="retry-connection">重新连接会员服务</button>':'')+'</form>'+exampleLink()+'</section>';
  const count=app.querySelector('[data-example-count]');
  examples().then(items=>{if(count?.isConnected)count.textContent='共 '+items.length+' 篇 · 步骤与来源均可查看，无需登录。';}).catch(()=>{});
}

const icon=id=>'<svg class="icon" aria-hidden="true"><use href="/icons.svg#'+id+'"></use></svg>';
function exampleLink(){return '<button type="button" class="example-link" data-act="public-example">'+icon('file-text')+'<span><b>免费读完整示例</b><small data-example-count>查看实务问答、步骤与来源，无需登录。</small></span>'+icon('chevron-right')+'</button>';}
let exampleData;
async function examples(){
  if(!exampleData){
    const r=await fetch('/public-example.json',{credentials:'omit',cache:'no-cache'});
    if(!r.ok)throw Error('公开示例暂未加载，请重试。');
    const root=await r.json();
    exampleData=[root,...(Array.isArray(root.more)?root.more:[])].filter(x=>x.title&&x.question&&x.answer&&x.source);
  }
  return exampleData;
}
async function showExample(index=0){
  const items=await examples(),data=items[index];
  if(!data)throw Error('公开示例暂不可用。');
  const alreadyOpen=dialog.open&&dialog.classList.contains('public-reading');
  const done=alreadyOpen?null:popup(data.title,'');
  if(alreadyOpen)document.querySelector('#dialog-title').textContent=data.title;
  else{
    dialog.classList.add('public-reading');
    dialog.addEventListener('close',()=>dialog.classList.remove('public-reading'),{once:true});
  }
  document.querySelector('#dialog-body').innerHTML=(items.length>1?'<details class="example-directory"><summary>切换公开示例（'+items.length+' 篇）</summary><div class="example-switch">'+items.map((x,i)=>i===index?'<span aria-current="true">'+esc(x.title)+' · 当前</span>':'<button type="button" data-act="example-index" data-id="'+i+'">'+esc(x.title)+'</button>').join('')+'</div></details>':'')+
    '<div class="example-body"><b>'+esc(data.question)+'</b>'+
    data.answer.split(/\n\s*\n/).map(p=>'<p>'+esc(p)+'</p>').join('')+'<small>来源 · '+esc(data.source)+'</small></div>';
  document.querySelector('#dialog-body').scrollTop=0;
  if(done)await done;
}
function publicRows(samples,query=''){
  return samples.flatMap((item,i)=>{
    if(query&&!((item.title+' '+item.question+' '+item.answer).includes(query)))return [];
    return ['<button type="button" class="home-row example-row" data-act="'+(i?'example-index':'public-example')+'" data-id="'+i+'">'+
      icon('file-text')+'<span>'+esc(item.title)+'</span><small>免费阅读</small></button>'];
  });
}
function eligibilityNote(user){
  if(user?.qualified)return '';
  const renewal=user?.cycleStatus==='renewal';
  return '<section class="eligibility"><b>'+(renewal?'共享权益待续期':'共享资格待审批')+'</b><p>'+(renewal?'请与协会确认新周期名单与签约状态。':'先提交一项贡献，内容发布后由协会逐人审批共享资格。')+'审批前可免费查看目录、摘要和公开示例。</p><div class="actions">'+button('new-share','去投稿')+button('contributions','查贡献状态')+'</div></section>';
}
async function maySpend(){
  const user=await api('/me');state.user=user;
  if(user.qualified)return true;
  const wait=popup('共享资格待审批','当前可看公开示例和资料摘要。获取会员 AI 回答或阅读完整资料前，请先完成有效贡献并由协会批准共享资格。');
  document.querySelector('#dialog-actions').innerHTML='<button value="cancel">关闭</button><button value="contributions">查贡献状态</button><button class="primary" value="share">去投稿</button>';
  await wait;
  if(['share','contributions'].includes(dialog.returnValue))navigate(dialog.returnValue);
  return false;
}
let activeQuestion=null;
function composer(followup=false){
  if(followup)return '<form id="search" class="composer" aria-label="追问"><input type="text" name="query" maxlength="600" placeholder="继续提问…" aria-label="继续提问" required><button type="submit" aria-label="提交追问">'+icon('arrow-right')+'</button></form>';
  return '<form id="search" class="home-search"><label class="query-box" for="home-query">'+icon('search')+
    '<input id="home-query" name="query" type="search" enterkeyhint="search" maxlength="600" aria-label="输入问题或资料关键词" placeholder="输入问题或资料关键词" autocomplete="off" value="'+esc(state.query)+'"></label>'+
    '<div class="query-actions"><button class="ask" type="submit" name="intent" value="ask">'+icon('sparkles')+'问 AI <small>3 积分</small></button>'+
    '<button type="submit" name="intent" value="docs">'+icon('layers')+'搜资料 <small>免费</small></button></div></form>';
}
function recommendedMemberRow(item){
  return '<button type="button" class="home-row" data-act="read" data-id="'+esc(item.id)+'">'+icon('file-text')+'<span>'+esc(item.title)+'</span><small>'+
    (item.unlocked?'免费复阅':'首次 2 积分')+'</small></button>';
}
async function findView(tick){
  const catalog=state.mode==='docs';
  const query=catalog?state.catalogQuery:'';
  const member=state.user;
  chromeView('find');
  if(!document.querySelector('.home-search')){
    app.innerHTML='<section class="welcome"><h1>有问题，就来这里找答案。</h1><p>行业经验 · 真实案例 · 实用资料</p></section>'+
      composer()+'<section class="home-shelf"><div class="suggestion-head"><h2 id="shelf-title"></h2><button type="button" id="shelf-switch" class="text-action"></button></div>'+
      '<div id="home-list" aria-live="polite"></div><div id="query-ideas" hidden></div></section>';
  }
  document.querySelector('#shelf-title').textContent=catalog?(query?'搜索结果':'资料目录'):'推荐';
  const switcher=document.querySelector('#shelf-switch');
  switcher.dataset.act=catalog?'mode-ai':'all-assets';switcher.textContent=catalog?'返回推荐':'资料目录 ›';
  const [records,publicItems,account]=await Promise.all([member?api('/assets'+(query?'?q='+encodeURIComponent(query):'')).then(x=>list(x.items)):[],examples(),member?api('/me'):null]);
  if(!checkCurrent(tick))return;
  if(account){state.user=account;chromeView('find');}
  const target=document.querySelector('#home-list');
  const ideas=document.querySelector('#query-ideas');
  ideas.innerHTML=publicItems.slice(0,3).map(x=>'<button type="button" class="home-row" data-act="use-question" data-id="'+esc(x.question)+'">'+icon('search')+'<span>'+esc(x.question)+'</span></button>').join('');
  const publicList=publicRows(publicItems,query);
  if(!catalog){target.innerHTML=records.map(recommendedMemberRow).concat(publicList).slice(0,2).join('')||empty('暂无推荐资料。');return;}
  target.innerHTML='<div id="results"></div><div class="public-results"></div>';
  if(records.length)displayAssets(target.querySelector('#results'),records,true);
  target.querySelector('.public-results').innerHTML=publicList.join('');
  if(!records.length&&!publicList.length)target.innerHTML=empty(query?'暂无匹配资料，可换个关键词。':'暂无可阅读的资料。');
}
async function answerView(tick,refresh=false){
  if(!activeQuestion){navigate('find');return;}
  const turn=activeQuestion;
  if(!refresh)app.innerHTML='<div class="thread"><div class="question-bubble">'+esc(turn.display)+'</div><div id="answer-content" aria-live="polite"><p class="meta">正在查找已授权资料…</p></div></div>';
  const target=document.querySelector('#answer-content');
  const result=await api('/ask',{json:turn.request});
  if(!checkCurrent(tick)||turn!==activeQuestion||!target.isConnected)return;
  const sources=list(result.sources);
  pendingAsk=null;lastAnswer=sources.length?turn.request:null;
  const answer=String(result.answer||'当前没有可用的回答。');
  target.innerHTML='<section class="answer-body"><h2>'+icon('sparkles')+'综合回答</h2><p class="pre">'+esc(answer)+'</p>'+
    '<p class="settlement">'+(turn.settled?'本次复阅免费':'本次结算 '+esc(result.charged||0)+' 积分')+'</p></section>'+
    (sources.length?'<section class="source-list"><h2>'+icon('clipboard-list')+'相关资料 <span>（'+sources.length+'）</span></h2>'+sources.map(s=>
    '<button type="button" class="source-row" data-act="read" data-id="'+esc(s.id)+'">'+icon('file-text')+'<span><b>'+esc(s.title)+'</b><small>'+
    [s.revision?'版本 '+esc(s.revision):'',s.segment?'片段 '+esc(s.segment):''].filter(Boolean).join(' · ')+'</small></span><em>'+(s.unlocked?'免费复阅':'阅读 · 首次 2 积分')+'</em>'+icon('chevron-right')+'</button>').join('')+'</section>':'');
  turn.settled=true;
  if(!refresh)app.insertAdjacentHTML('beforeend','<div class="followup"><button type="button" data-act="docs" aria-label="查找资料">'+icon('plus')+'</button>'+composer(true)+'</div>');
  state.readTimer=setTimeout(()=>{if(checkCurrent(tick))answerView(tick,true).catch(()=>{if(checkCurrent(tick))route();});},45000);
}
function shareView(original){
  const types=Object.keys(contributionKinds);
  const choices=(name,items,checked='')=>items.map(([value,label])=>'<label class="choice"><input type="radio" name="'+name+'" value="'+value+'"'+(checked===value?' checked':'')+'><span>'+label+'</span></label>').join('');
  const stars=[1,2,3,4,5].map(n=>'<label class="star-choice"><input type="radio" name="score" required value="'+n+'" aria-label="'+n+' 星"><span aria-hidden="true">★</span></label>').join('');
  app.innerHTML='<div class="page-intro share-intro"><h1>去分享</h1><p class="kind-note" aria-live="polite"></p></div>'+
    (original?'<section class="eligibility"><b>修改原稿 · 第 '+esc(original.revision)+' 版</b><p>退回原因：'+esc(original.reviewReason||'请联系审核员了解修改要求。')+'</p></section>':'')+
    '<form id="share" class="contribution-form"><input type="hidden" name="type" value="资料">'+
    '<div class="contribution-types" role="group" aria-label="分享类型">'+types.map(k=>'<button type="button" data-act="choose-kind" data-id="'+k+'">'+k+'</button>').join('')+'</div>'+
    '<fieldset id="rating-fields" class="quick-rating" hidden disabled><legend>实际使用评分</legend><div class="star-picks">'+stars+'</div><output class="star-summary" aria-live="polite">请选择 1 至 5 星</output></fieldset>'+
    '<label class="select-file"><input type="file" name="file" aria-label="选择附件" aria-describedby="file-rules attachment-state" accept=".pdf,.doc,.docx,.jpg,.jpeg,.png,.webp">'+icon('upload')+'<span><b class="filename">选择文件</b><small>每次 1 份，最大 10 MiB</small></span>'+icon('chevron-right')+'</label>'+
    '<p id="attachment-state" class="attachment-state meta" role="status"></p><details id="file-rules" class="file-rules"><summary>PDF（最多 60 页）、Word、JPG、PNG、WebP</summary><p>Word 支持 DOC、DOCX，文字和表格会重排。Excel、PowerPoint 或需保留版式的文档请先导出为 PDF。</p></details>'+
    '<div class="form-card">'+field('标题','title','text','required maxlength="160" placeholder="给这次分享起个名字"')+
    '<fieldset class="rating-context" hidden disabled><legend>使用记录</legend>'+field('供应商或产品名','product','text','required maxlength="120"')+field('型号或版本','version','text','required maxlength="80"')+field('实际使用场景','scenario','text','required maxlength="150"')+field('实际使用月份','period','month','required max="'+new Date().toLocaleDateString('sv-SE').slice(0,7)+'"')+
    '<fieldset class="choice-group"><legend>是否愿意再次选择？</legend>'+choices('wouldChoose',[['yes','愿意'],['no','不愿意']])+'</fieldset></fieldset>'+
    '<div class="body-slot"><label class="body-field"><span>正文</span><textarea name="content" maxlength="30000" rows="3" placeholder="写下做法、经验或使用说明"></textarea></label></div>'+
    '<details class="optional-notes"><summary><span>补充摘要</span><small>选填</small></summary>'+field('公开摘要','summary','text','maxlength="500" placeholder="简要说明适用场景"')+'<small class="meta">未填写时，资料目录使用标题作为摘要。</small><div class="optional-body"></div></details>'+
    '<fieldset class="choice-group rights-choices"><legend>内容权属</legend>'+choices('ownership',[['own','本人原创'],['licensed','获授权转载'],['enterprise','企业成果']],'own')+'</fieldset>'+
    '<fieldset class="attribution" hidden disabled><legend>来源与权利人</legend>'+field('内容来源','source','text','required maxlength="300"')+field('权利主体','rightsHolder','text','required maxlength="180"')+'</fieldset>'+
    '<fieldset class="enterprise-fields" hidden disabled><legend>企业授权</legend>'+field('企业授权代表会员编号','representativeId')+'<div class="enterprise-designated"></div></fieldset>'+
    '<label class="contact-field" hidden>对接方式<input name="contact" maxlength="160" placeholder="会员获准后可查看"></label>'+
    '<details class="sharing-settings"><summary>共享设置<small class="scope-summary"></small></summary><fieldset class="choice-group"><legend>可见范围</legend>'+choices('audience',[['members','获准会员'],['selected','指定会员']],'members')+'</fieldset>'+
    '<label class="audience-members" hidden>指定会员编号<input name="memberIds" placeholder="多个编号用逗号分隔"></label>'+field('授权截止日期（默认三年）','expiresAt','date','')+'<div class="sharing-designated"><label class="designated-field">成果对应委员编号<input name="designatedIds" placeholder="多个编号用逗号分隔"></label></div></details></div>'+
    '<label class="check submission-consent"><input name="consent" type="checkbox" required><span>我确认内容权属，同意 AI 读取全文辅助审核，发布后向授权会员提供在线阅读和 AI 问答。</span></label>'+
    '<p class="status" role="alert"></p><button class="primary" type="submit">'+(original?'修改并重新提交':'提交审核')+'</button><div class="draft-tools"><span class="draft-status" role="status">文字草稿保存在本机</span>'+button('clear-draft','清除草稿')+'</div></form>';
  const form=app.querySelector('#share');
  if(original?.hasAttachment && original.attachmentText){
    const details=document.createElement('details'),summary=document.createElement('summary'),content=document.createElement('p');
    summary.textContent='查看原附件文字';content.className='pre';content.textContent=original.attachmentText;
    details.append(summary,content);form.querySelector('.attachment-state').after(details);
  }
  shareDrafts.prepare(form,state.user,original);
  showKind(form);
}
const contributionKinds={资料:10,经验:10,评价:5,技术:30,专利:30};

function showKind(form){
  const fields=form.elements,type=fields.type.value, rating=type==='评价', ownership=fields.ownership.value;
  const chosen=fields.file.files[0]?.name||form.dataset.expectedFile||form.dataset.originalFile||'';
  for(const [selector,visible] of [['#rating-fields',rating],['.rating-context',rating],['.attribution',ownership!=='own'],['.enterprise-fields',ownership==='enterprise']]){
    const section=form.querySelector(selector);section.hidden=section.disabled=!visible;
  }
  const designated=form.querySelector('.designated-field');
  const where=form.querySelector(ownership==='enterprise'?'.enterprise-designated':'.sharing-designated');
  if(designated.parentNode!==where)where.append(designated);
  fields.designatedIds.required=ownership==='enterprise';
  fields.designatedIds.placeholder=fields.designatedIds.required?'须包含本人编号，多个用逗号分隔':'选填，多个编号用逗号分隔';
  for(const item of fields.wouldChoose)item.required=rating;
  form.querySelector('.star-summary').textContent=fields.score.value?'已选 '+fields.score.value+' 星':'请选择 1 至 5 星';
  for(const input of fields.score)input.parentNode.classList.toggle('is-filled',Number(input.value)<=Number(fields.score.value));
  const body=form.querySelector('.body-field'),holder=form.querySelector(chosen||rating?'.optional-body':'.body-slot');
  if(body.parentNode!==holder)holder.append(body);
  body.querySelector('span').textContent=chosen?'附件说明':rating?'使用心得':'正文';
  form.querySelector('.optional-notes summary span').textContent=chosen?'补充附件说明':rating?'补充评价说明':'补充摘要';
  form.querySelector('.filename').textContent=chosen||'选择文件';
  const contact=['技术','专利'].includes(type);
  fields.contact.disabled=form.querySelector('.contact-field').hidden=!contact;
  const selected=fields.audience.value==='selected';
  fields.memberIds.disabled=form.querySelector('.audience-members').hidden=!selected;
  fields.memberIds.required=selected;
  form.querySelector('.scope-summary').textContent=(selected?'指定会员':'获准会员')+' · '+(fields.expiresAt.value||'三年');
  form.querySelector('[type=submit]').textContent=form.dataset.editId?'修改并重新提交':ownership==='enterprise'?'提交企业确认':'提交审核';
  app.querySelector('.kind-note').textContent=type+'审核发布后，+'+contributionKinds[type]+' 积分。';
  form.querySelectorAll('[data-act=choose-kind]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.id===type)));
}

function fileProblem(file){
  if(!file?.name)return '';
  if(!file.size)return '文件为空（0 字节），请重新选择。';
  if(file.size>10*1024*1024)return '文件超过 10 MiB，请压缩或拆分后提交。';
  if(/\.(xlsx?|pptx?)$/i.test(file.name))return '请先将 Excel 或 PowerPoint 导出为 PDF，再选择文件。';
  return /\.(pdf|docx?|jpe?g|png|webp)$/i.test(file.name)?'':'请选择 PDF、DOC、DOCX、JPG、JPEG、PNG 或 WebP。';
}
function suggestShareTitle(form,suggestion){
  const field=form.elements.title;
  if(field.value.trim() && field.value!==form.dataset.suggestedTitle)return;
  form.dataset.suggestedTitle=field.value=suggestion.trim().slice(0,160);
}

const rowLink=(act,mark,title,after='')=>'<button type="button" class="menu-row" data-act="'+act+'">'+icon(mark)+'<span>'+title+'</span>'+(after?'<small>'+esc(after)+'</small>':'')+icon('chevron-right')+'</button>';
const activeShares=items=>items.filter(x=>x.status==='published'&&(!x.expiresAt||x.expiresAt*1000>Date.now()));
async function maybeMemberList(path){
  try{return await api(path);}catch(err){if(err.status===403)return null;throw err;}
}
async function meView(tick){
  const [user,mine,feedback,confirmations]=await Promise.all([api('/me'),api('/assets/mine'),maybeMemberList('/feedback/mine'),api('/assets/confirmations')]);
  if(!checkCurrent(tick))return;
  state.user=user;
  const feedbackTotal=key=>feedback?list(feedback.items).reduce((total,x)=>total+(Number(x[key])||0),0):'—';
  const metric=(n,label)=>'<button type="button" data-act="contributions"><b>'+esc(n)+'</b><small>'+label+'</small></button>';
  app.innerHTML='<section class="profile-id"><span class="avatar">'+icon('user')+'</span><div><h1>'+esc(user.name)+'</h1><span class="verified" title="已实名绑定" aria-label="已实名绑定">'+icon('check')+'</span><p>'+esc(user.organization||'协会会员')+' · '+(user.qualified?'共享资格已获批':'待共享资格审批')+'</p></div></section>'+
    '<button type="button" class="points-card member-balance-card" data-act="ledger"><span><small>我的积分</small><strong>'+pointNumber.format(user.points)+'</strong></span><small class="balance-link">积分明细</small>'+icon('chevron-right')+'</button>'+
    '<div class="metrics">'+metric(activeShares(list(mine.items)).length,'分享成果')+metric(feedbackTotal('helpful'),'有帮助反馈')+metric(feedbackTotal('applied'),'应用反馈')+'</div>'+
    '<section class="profile-menu">'+rowLink('contributions','clipboard-list','我的贡献记录',mine.items.length+' 条')+rowLink('qualification','shield-check','共享资格',user.qualified?'已开通':user.cycleStatus==='renewal'?'待续期':'待审批')+rowLink('favorites','bookmark','我的收藏')+rowLink('settings','settings','账号与设置','设备 · 协议')+
    (confirmations.items.length?rowLink('confirmations','shield-check','企业授权待确认',confirmations.items.length):'')+
    ((user.permissions||[]).length?rowLink('admin','shield-check','联盟管理'):'')+'</section><button type="button" class="signout" data-act="logout">退出登录</button>';
}
const pointNumber = new Intl.NumberFormat('zh-CN');
const ledgerDate = new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'long',day:'numeric'});
const ledgerTime = new Intl.DateTimeFormat('zh-CN',{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const ledgerFilters = {all:'全部',income:'收入',expense:'支出'};

function renderLedgerPage(entries){
  let income=0, expense=0;
  for(const item of entries){
    if(item.delta>0)income+=item.delta;
    else expense-=item.delta;
  }
  const balance=income-expense;
  state.user.points=balance;
  const filters=Object.entries(ledgerFilters).map(([key,label])=>
    '<label><input type="radio" name="ledger-filter" value="'+key+'"'+(key==='all'?' checked':'')+'><span>'+label+'</span></label>').join('');
  app.innerHTML='<h1 class="ledger-sr">积分明细</h1><section class="ledger-summary" aria-label="积分余额和收支"><span>可用积分</span>'+icon('coins')+
    '<strong class="balance-number">'+pointNumber.format(balance)+'</strong><dl class="ledger-totals">'+
    '<div><dt>累计收入</dt><dd>'+pointNumber.format(income)+'</dd></div><div><dt>累计支出</dt><dd>'+pointNumber.format(expense)+'</dd></div></dl></section>'+
    '<section class="ledger-history"><h2>收支记录</h2><fieldset class="ledger-filters"><legend class="ledger-sr">筛选收支记录</legend>'+filters+
    '</fieldset><div class="ledger-results"></div><p class="ledger-sr" role="status"></p>'+
    '<button type="button" class="ledger-more" hidden>查看更多记录</button></section>';
  const results=app.querySelector('.ledger-results'),more=app.querySelector('.ledger-more'),status=app.querySelector('.ledger-history [role=status]');
  let filtered=[],shown=0,dayKey='',group;
  function appendPage(){
    const end=Math.min(shown+30,filtered.length);
    for(const item of filtered.slice(shown,end)){
      const instant=item.createdAt ? new Date(item.createdAt*1000) : null;
      const day=instant?ledgerDate.format(instant):'历史记录';
      if(day!==dayKey){
        results.insertAdjacentHTML('beforeend','<section class="ledger-day"><h3>'+esc(day)+'</h3><ul></ul></section>');
        group=results.lastElementChild.querySelector('ul');
        dayKey=day;
      }
      const direction=item.delta<0?'expense':'income';
      const amount=(item.delta<0?'−':item.delta>0?'+':'')+pointNumber.format(Math.abs(item.delta));
      group.insertAdjacentHTML('beforeend','<li class="ledger-entry '+direction+'"><span class="ledger-mark">'+icon('arrow-up')+'</span>'+
        '<div class="ledger-copy"><strong>'+esc(item.reason)+'</strong>'+(instant?'<time datetime="'+instant.toISOString()+'">'+ledgerTime.format(instant)+'</time>':'')+
        '</div><b class="entry-amount">'+amount+'</b></li>');
    }
    shown=end;more.hidden=shown>=filtered.length;
    status.textContent='已显示 '+shown+' 条，共 '+filtered.length+' 条';
  }
  function selectFilter(value){
    filtered=value==='all'?entries:entries.filter(item=>value==='income'?item.delta>0:item.delta<0);
    shown=0;dayKey='';group=null;results.replaceChildren();
    if(!filtered.length)results.innerHTML='<p class="ledger-empty">暂无'+(value==='all'?'积分':ledgerFilters[value])+'记录</p>';
    appendPage();
  }
  app.querySelector('.ledger-filters').addEventListener('change',event=>selectFilter(event.target.value));
  more.addEventListener('click',appendPage);
  selectFilter('all');
}
async function accountDetail(name,tick){
  let html='';
  if(name==='ledger'){
    const data=await api('/ledger');
    if(checkCurrent(tick))renderLedgerPage(list(data.items));
    return;
  }
  if(name==='contributions'){
    const [mine,feedback]=await Promise.all([api('/assets/mine'),maybeMemberList('/feedback/mine')]);
    const next={awaiting_representative:'等待企业授权代表确认，随后进入内容审核。',pending:'内容审核中，已提交的资料尚未对会员开放。',published:'内容已发布；个人共享资格由协会另行审批。',rejected:'请按退回原因修改原稿，再次提交审核。',withdrawn:'已停止新的阅读、检索与引用。'};
    html='<div class="actions">'+button('new-share','去投稿')+'</div>'+ (list(mine.items).map(x=>{
      const f=feedback?.items.find(v=>v.id===x.id);
      return '<article><span class="tag">'+esc(statusName(x.status))+'</span><small class="revision">第 '+esc(x.revision||1)+' 版</small><h2>'+esc(x.title)+'</h2><p>'+esc(x.summary)+'</p>'+empty(next[x.status]||'')+(x.status==='rejected'?'<p class="review-reason"><b>退回原因</b>　'+esc(x.reviewReason||'历史记录未附原因，请联系审核员。')+'</p>':'')+(f?empty('确认有帮助 '+f.helpful+' · 实际应用 '+f.applied):'')+(x.status!=='withdrawn'?'<div class="actions">'+(x.status==='rejected'?button('revise','修改原稿',x.id):'')+button('withdraw','撤回',x.id)+'</div>':'')+'</article>';
    }).join('')||empty('暂无已提交的贡献。可先填写草稿。'));
  }
  if(name==='favorites'){
    const favorites=await maybeMemberList('/favorites');
    html=favorites?favorites.items.map(x=>'<article><h2>'+esc(x.title)+'</h2><p>'+esc(x.summary)+'</p><div class="actions">'+button('read',x.unlocked?'免费复阅':'在线阅读',x.id)+button('unfavorite','取消收藏',x.id)+'</div></article>').join('')||empty('暂无收藏'):empty('当前会员周期不可访问收藏。');
  }
  if(name==='settings'){
    const sessions=await api('/sessions');
    html='<section class="panel"><h2>账号与协议</h2><p class="meta">会员编号 '+esc(state.user.id)+'</p><div class="actions">'+button('signed','查阅签署记录')+button('agreement','会员使用协议')+button('privacy','隐私政策')+'</div></section><section class="panel"><h2>登录设备与会话</h2>'+sessions.items.map(x=>'<div class="entry head"><span>'+esc(x.label)+(x.current?' · 当前设备':'')+'</span>'+button('revoke-session','退出此会话',x.id)+'</div>').join('')+'</section>'+button('logout','退出登录');
  }
  if(name==='confirmations'){
    const data=await api('/assets/confirmations');
    html=data.items.map(x=>'<article data-revision="'+esc(x.revision)+'"><h2>'+esc(x.title)+'</h2><p>提交人 '+esc(x.submitter||x.ownerId||'未提供')+' · 权利主体 '+esc(x.rightsHolder)+'</p><p>来源 '+esc(x.source||'未填写')+' · 企业 '+esc(x.organization)+'</p><p>受众 '+esc(x.audience==='selected'?'指定会员 '+list(x.memberIds).join('、'):'全体有效会员')+' · 授权截止 '+esc(new Date(x.expiresAt*1000).toLocaleDateString())+'</p><p>指定委员 '+esc(list(x.designatedIds).join('、')||'无')+'</p><p>确认后交审核员处理，可使用 AI 辅助审核。经人工批准后，受众范围内的资料可供阅读与问答。</p><p class="pre">'+esc(x.content)+'</p>'+button('confirmEnterprise','确认企业授权及 AI 用途',x.id)+'</article>').join('')||empty('暂无企业授权待确认');
  }
  if(checkCurrent(tick))app.innerHTML=html;
}
function adminMemberRow(m){
  const ordinary=m.id!==state.user.id&&m.role==='member'&&!m.permissions?.length;
  const status=!m.active?'已停用':!m.signed?'待本人开通':m.cycleStatus==='renewal'?(m.renewalReady?'已核验，待本人续签':'已到期，待核验'):m.qualified?'已获共享资格':'共享资格待审批';
  const actions=[];
  if(m.active&&m.signed&&m.cycleStatus==='active')actions.push(m.qualified?button('suspend-qualify','暂停共享资格',m.id):button('qualify','确认资格',m.id));
  if(ordinary){
    if(m.active&&m.signed&&m.cycleStatus==='renewal'&&!m.renewalReady)actions.push(button('renew-ready','确认续期名单',m.id));
    actions.push(m.active?button('disable','停用成员',m.id):button('enable','恢复准入',m.id));
  }
  return '<div class="entry" data-member-row><b>'+esc(m.name)+'</b><p>'+esc(m.organization||'未登记单位')+' · '+esc(m.id)+'</p><p>'+status+'</p><div class="actions">'+actions.join('')+'</div></div>';
}
function reviewMetadata(x){
  const terms=['提交人 '+x.submitter,'来源 '+x.source,'权利主体 '+x.rightsHolder,'受众 '+(x.audience==='selected'?'指定会员 '+list(x.memberIds).join('、'):'全体有效会员'),'授权截止 '+new Date(x.expiresAt*1000).toLocaleDateString(),'第 '+x.revision+' 版 · '+x.pages+' 页'];
  if(x.enterprise)terms.push('企业 '+x.organization,'企业代表 '+x.representativeId,'已确认 '+new Date(x.representativeConfirmedAt*1000).toLocaleString(),'指定委员 '+(x.designatedIds.join('、')||'无'));
  if(x.rating)terms.push('使用评价 '+[x.rating.product,x.rating.version,x.rating.scenario,x.rating.period,x.rating.score+' 星',x.rating.wouldChoose?'愿意再选':'不愿再选'].join(' · '));
  return '<p class="meta">'+terms.map(esc).join('<br>')+'</p>';
}
function grantRow(g){
  return '<div class="entry"><b>'+esc(g.memberName)+'　+'+esc(g.amount)+' 分</b><p>'+esc(g.reason)+'</p><p class="meta">经办 '+esc(g.createdBy)+' · '+(g.status==='approved'?'已复核 · '+esc(g.approvedBy):'待另一位经办人复核')+'</p>'+(g.status==='pending'&&(g.createdBy!==state.user.id||state.user.chief)?button('grantApprove','复核入账',g.id):'')+'</div>';
}
async function publishedResults(form,offset=0){
  const target=document.querySelector('#published-results'),q=form.elements.q.value.trim();
  const stamp=requestId();target.dataset.request=stamp;
  const data=await api('/admin/published?q='+encodeURIComponent(q)+'&offset='+offset);
  if(!target.isConnected||target.dataset.request!==stamp)return;
  target.dataset.offset=String(offset);target.dataset.query=q;
  target.innerHTML=data.items.map(x=>'<div class="entry"><b>'+esc(x.title)+'</b><p>'+esc(x.submitter)+' · '+esc(x.kind)+' · 第 '+esc(x.revision)+' 版</p>'+button('admin-withdraw','撤回已发布成果',x.id)+'</div>').join('')||empty('没有匹配的已发布成果。');
  if(offset||data.hasMore)target.insertAdjacentHTML('beforeend','<div class="actions">'+(offset?button('published-prev','上一组'):'')+(data.hasMore?button('published-next','下一组'):'')+'</div>');
}
const duties={review:'内容审核',qualify:'名单与共享资格',grant:'人工发分',model:'模型配置'};
function deputyRow(x){
  return '<div class="entry"><b>'+esc(x.name)+(x.chief?'　总管理员':'')+'</b><p class="meta">'+esc(x.organization||'未登记单位')+' · 手机尾号 '+esc(x.phoneTail)+(x.active?'':' · 已停用')+'</p><p>'+esc(x.chief?'全部职责，由部署配置指定':Object.keys(duties).filter(k=>x.permissions.includes(k)).map(k=>duties[k]).join('、'))+'</p>'+(x.chief?'':button('deputy-revoke','撤销分管理员',x.id))+'</div>';
}
function fillDeputyDuties(form){
  const current=list(state.deputies).find(x=>x.id===form.elements.memberId.value);
  form.querySelectorAll('[name=duty]').forEach(box=>{box.checked=!!current&&current.permissions.includes(box.value);});
  form.elements.resetAuthenticator.checked=false;form.elements.resetAuthenticator.disabled=!current;
}
document.addEventListener('change',event=>{if(event.target.name==='memberId'&&event.target.form?.id==='deputy')fillDeputyDuties(event.target.form);});
function deputyPanel(deputies,members){
  state.deputies=list(deputies.items).filter(x=>!x.chief);
  const options='<option value="">请选择</option>'+list(members.items).filter(m=>m.active&&m.id!==state.user.id).map(m=>'<option value="'+esc(m.id)+'">'+esc(m.name)+' · '+esc(m.id)+'</option>').join('');
  return '<section class="panel"><h2>分管理员</h2><p class="meta">总管理员只有一位，由服务器配置的手机号确定。分管理员可有多名，由总管理员在此任免。</p>'+list(deputies.items).slice().sort((a,b)=>b.chief-a.chief).map(deputyRow).join('')+
    '<details class="card"><summary>任命或调整分管理员</summary><form id="deputy"><label>名单成员<select name="memberId" required>'+options+'</select></label>'+
    Object.entries(duties).map(([k,v])=>'<label class="check"><input name="duty" type="checkbox" value="'+k+'"><span>'+v+'</span></label>').join('')+
    '<label class="check"><input name="resetAuthenticator" type="checkbox"><span>为已任命的分管理员重新发放验证器</span></label><button class="primary">保存任命</button></form></details></section>';
}
async function adminView(tick){
  const [members,pending,grants,model,deputies]=await Promise.all([scope('qualify')||scope('grant')?api('/admin/members'):{items:[]},scope('review')?api('/admin/pending'):{items:[]},scope('grant')?api('/admin/grants'):{items:[]},scope('model')?api('/admin/model'):{},state.user?.chief?api('/admin/deputies'):{items:[]}]);
  if(!checkCurrent(tick))return;
  state.modelVersion=model.version;
  const membersOptions=list(members.items).filter(m=>m.active&&m.signed).map(m=>'<option value="'+esc(m.id)+'">'+esc(m.name)+' · '+esc(m.id)+'</option>').join('');
  app.innerHTML='<div class="head"><h1>联盟管理</h1>'+button('me','返回我的')+'</div>'+
    (state.user?.chief?deputyPanel(deputies,members):'')+
    (scope('review')?'<section class="panel"><h2>内容审核</h2>'+list(pending.items).map(x=>'<div class="entry" data-revision="'+esc(x.revision)+'"><b>'+esc(x.title)+'</b><p>'+esc(x.summary)+'</p>'+reviewMetadata(x)+'<p class="pre">'+esc(x.reviewNotes||'')+'</p><div class="actions">'+button('review-info','查看审核材料',x.id)+button('analyze','AI 辅助审核',x.id)+button('approve','通过并发布',x.id)+button('reject','退回',x.id)+'</div></div>').join('')+(!pending.items?.length?empty('暂无待审内容'):'')+'</section>':'')+
    (scope('review')?'<section class="panel"><h2>已发布成果管理</h2><form id="published-search"><label>成果标题、编号或提交人<input name="q" maxlength="150"></label><button>查询已发布成果</button></form><div id="published-results"></div></section>':'')+
    '<section class="panel"><h2>运营审计</h2>'+button('audit','查看近期审核记录')+'</section>'+
    (scope('qualify')?'<section class="panel"><h2>共享资格审批</h2><label>查找名单成员<input id="member-filter" type="search" placeholder="姓名、单位或编号"></label>'+list(members.items).map(adminMemberRow).join('')+' <details class="card"><summary>登记协会已批准的成员</summary><form id="roster">'+field('实名姓名','name')+field('手机号','phone','tel')+field('所属单位','organization','text','')+field('协会批准记录编号或依据','approvalRef')+'<button class="primary">录入待绑定名单</button></form></details></section>':'')+
    (scope('grant')?'<section class="panel"><h2>人工发放积分</h2><form id="grant"><label>实名会员<select name="memberId" required>'+membersOptions+'</select></label>'+field('分值','amount','number','min="1" step="1" required')+field('发放事由','reason')+'<button class="primary">提交复核</button></form><h3>发放与复核记录</h3>'+list(grants.items).map(grantRow).join('')+'</section>':'')+
    (scope('model')?'<section class="panel"><h2>模型与 API 密钥</h2><p class="meta">当前模型 '+esc(model.model||'尚未配置')+' · 服务商 '+esc(model.provider||'尚未设置')+' · 密钥'+(model.hasKey?'已配置':'待配置')+' · 最近变更 '+esc(model.updatedAt?new Date(model.updatedAt*1000).toLocaleString():'尚无记录')+'</p><form id="model">'+field('模型标识','model','text','required value="'+esc(model.model||'')+'"')+field('新 API Key','key','password','autocomplete="new-password" placeholder="'+(model.hasKey?'留空沿用现有密钥':'输入服务商密钥')+'"')+'<div class="actions">'+button('testModel','测试连接')+'<button class="primary" id="save-model" disabled>保存并启用</button></div></form></section>':'');
}
function displayAssets(target,items,catalog){
  if(!items.length){
    const filtered=catalog&&state.catalogQuery;
    target.innerHTML='<div class="feed-empty">'+icon('layers')+'<div><b>'+(filtered?'暂无匹配资料':'尚无对您开放的会员分享')+'</b><p>'+(filtered?'可换个关键词，或查看全部已发布资料。':'可先阅读公开示例，也欢迎提交您有权分享的内容。')+'</p></div>'+
      (filtered?button('clear-search','查看全部'):button('new-share','去分享'))+'</div>';return;
  }
  target.innerHTML=items.map(x=>'<article class="asset-card"><div class="asset-type"><span class="tag">'+esc(x.type)+'</span><small>'+(!state.user?.qualified?'全文需共享资格 · ':'')+(x.unlocked?'本版已解锁':'首次阅读 2 积分')+'</small></div>'+
    '<h3><button type="button" class="asset-title" data-act="read" data-id="'+esc(x.id)+'">'+esc(x.title)+'</button></h3><p>'+esc(x.summary)+'</p>'+
    '<div class="actions">'+button('read',x.unlocked?'免费复阅':'在线阅读',x.id)+(catalog?button('favorite','收藏',x.id):'')+(x.type==='评价'?button('ratings','评价汇总',x.id):'')+(['技术','专利'].includes(x.type)?button('contact','免费查看对接方式',x.id):'')+'</div></article>').join('');
}
function leaveReader(){
  if(history.state?.memberReader)history.back();
  else navigate('find');
}
async function reader(id,reviewPages=0,restoring=false){
  if(!state.user){navigate('login');return;}
  const tick=state.tick, returnTo=restoring?(history.state?.from||'find'):(location.hash.slice(1)||'find');
  const active=()=>checkCurrent(tick);
  const restoreSource=()=>{if(restoring&&active())leaveReader();};
  let total=Number(reviewPages);
  if(!total){
    if(!await maySpend()){restoreSource();return;}
    const access=await api('/assets/'+encodeURIComponent(id)+'/access');
    if(!active())return;
    if(!access.unlocked&&!await popup('在线阅读','首次解锁第 '+access.revision+' 版扣 '+access.price+' 积分，同版本再次阅读免费。','确认阅读')){restoreSource();return;}
    if(!active())return;
    total=Number((await api('/assets/'+encodeURIComponent(id)+'/unlock',{json:{confirmed:true,revision:access.revision}})).pages);
  }
  if(!active())return;
  if(!Number.isInteger(total)||total<1)throw Error('资料页数暂不可用，请重试。');
  clearReader();
  if(!restoring)history.pushState({memberReader:true,from:returnTo,reviewPages},'','#reader/'+encodeURIComponent(id));
  const viewTick=++state.tick;chromeView('reader');window.scrollTo(0,0);
  const backLabel=reviewPages?'返回审核':returnTo==='answer'?'返回问答':returnTo==='favorites'?'返回收藏':'返回资料列表';
  state.disposeReader=mountMemberReader({container:app,count:total,asset:id,title:'在线阅读',backLabel,review:!!reviewPages,back:leaveReader,
    load:n=>api((reviewPages?'/admin':'')+'/assets/'+encodeURIComponent(id)+'/pages/'+n,{image:true}),
    denied:err=>{if(checkCurrent(viewTick)){clearReader();leaveReader();message(err.message);}}
  });
}
const titles={docs:'资料搜索',answer:'AI 问答',me:'我的',share:'去分享',admin:'联盟管理',ledger:'积分明细',contributions:'我的贡献记录',favorites:'我的收藏',settings:'设置',confirmations:'企业授权',reader:'在线阅读'};
function setSearchEntry(on){
  const ideas=document.querySelector('#query-ideas'),listing=document.querySelector('#home-list');
  document.body.classList.toggle('search-edit',on);
  document.querySelector('#cancel-search').hidden=!on;
  if(ideas&&listing){
    ideas.hidden=!on;listing.hidden=on;
    document.querySelector('#shelf-title').textContent=on?'试试这样问':state.mode==='docs'?(state.catalogQuery?'搜索结果':'资料目录'):'推荐';
    document.querySelector('#shelf-switch').hidden=on;
  }
}
function chromeView(name){
  if(name!=='find')setSearchEntry(false);
  document.body.dataset.view=name;
  document.querySelector('#chrome-title').textContent=titles[name]||'';
  const chip=document.querySelector('#identity');
  chip.hidden=name!=='find'&&name!=='share';
  chip.dataset.act=state.user?'ledger':'login';
  chip.setAttribute('aria-label',state.user?'查看积分明细，当前 '+state.user.points+' 积分':'手机号登录');
  chip.innerHTML=state.user?icon('coins')+'<span>'+esc(state.user.points)+' 积分</span>':icon('user')+'<span>登录</span>';
  tabs.hidden=name==='reader';
  const section=['find','docs','answer','reader'].includes(name)?'find':name==='share'?'share':'me';
  for(const a of tabs.querySelectorAll('a')){
    a.classList.toggle('active',a.hash==='#'+section);
    if(a.hash==='#'+section)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
  }
}
async function route(){
  setSearchEntry(false);
  clearReader();const tick=++state.tick;const name=location.hash.slice(1)||'find';state.modelTicket=null;
  const revisionRoute=name.startsWith('revise/');
  const homeRoute=name==='find'||name==='docs';
  if(homeRoute)state.mode=name==='docs'?'docs':'ai';
  chromeView(homeRoute?'find':state.user?(revisionRoute?'share':titles[name]?name:'find'):'gate');
  window.scrollTo(0,0);
  try{
    if(!state.user&&!homeRoute){gate();return;}
    if(name==='login'&&state.user){navigate('find');return;}
    if(name.startsWith('reader/')){if(!document.hidden)await reader(decodeURIComponent(name.slice(7)),history.state?.memberReader?history.state.reviewPages:0,true);return;}
    if(name==='share'||revisionRoute){

      const account=await api('/me');
      if(!checkCurrent(tick))return;
      if(account.id!==state.user?.id)clearMemberState();
      state.user=account;
      const original=revisionRoute?await api('/assets/'+encodeURIComponent(name.slice(7))+'/edit'):null;
      if(checkCurrent(tick))shareView(original);
    }
    else if(name==='me')await meView(tick);
    else if(name==='admin'&&(state.user.permissions||[]).length)await adminView(tick);
    else if(name==='answer')await answerView(tick);
    else if(name==='docs'){state.mode='docs';await findView(tick);}
    else if(['ledger','contributions','favorites','settings','confirmations'].includes(name))await accountDetail(name,tick);
    else{
      chromeView('find');await findView(tick);
    }
  }catch(err){if(checkCurrent(tick)){app.innerHTML='<section class="panel"><h1>暂时无法显示</h1><p>'+esc(err.message)+'</p>'+button('retry','重试')+'</section>';}}
}
function navigate(name){if(location.hash==='#'+name)route();else location.hash=name;}
function showError(err,form){const status=form?.querySelector('.status');if(status)status.textContent=err.message;else message(err.message);}
let pendingAsk=null;
let lastAnswer=null;
let pendingGrant=null;
function clearMemberState(){
  state.user=null;state.query='';state.catalogQuery='';state.mode='ai';activeQuestion=null;pendingAsk=null;lastAnswer=null;pendingGrant=null;
}
function notifySessionChange(){
  try{localStorage.setItem('zfxx.session.changed',requestId());}catch{}
}
window.addEventListener('storage',async event=>{
  if(event.key!=='zfxx.session.changed')return;
  stopWechatRequest();clearReader();clearMemberState();
  if(dialog.open)dialog.close('cancel');
  const tick=++state.tick;
  chromeView('gate');app.innerHTML=empty('正在核对当前登录会员…');
  let account=null;
  try{account=await api('/me');}catch{}
  if(!checkCurrent(tick))return;
  state.user=account;route();
});
document.addEventListener('invalid',ev=>{
  if(ev.target.closest('#share')){
    const collapsed=ev.target.closest('details:not([open])');
    if(collapsed)collapsed.open=true;
  }
},true);
document.addEventListener('submit',async ev=>{
  ev.preventDefault();const f=ev.target;const d=Object.fromEntries(new FormData(f));const submit=f.querySelector('button:not([type]),button[type="submit"]');
  if(submit?.disabled)return;if(submit)submit.disabled=true;
  try{
    if(f.id==='login'){
      await phoneLogin.submit(f);
      return;
    }
    if(f.id==='search'){
      setSearchEntry(false);
      if(document.body.dataset.view==='find'&&(ev.submitter?.value==='docs'||(!ev.submitter&&state.mode==='docs'))){
        if(d.query.trim().length>200)throw Error('资料搜索关键词最多 200 字。');
        state.query=d.query;state.catalogQuery=d.query.trim();f.elements.query.blur();navigate('docs');return;
      }
      const display=d.query.trim();if(!display)throw Error('请输入问题');
      if(!state.user){navigate('login');return;}
      f.elements.query.blur();if(!await maySpend())return;
      const followup=document.body.dataset.view==='answer'&&activeQuestion;
      const text=followup?('前一问：'+activeQuestion.display.slice(0,120)+'。追问：'+display):display;
      if(text.length>600)throw Error('问题过长，请缩短后重试。');
      const reread=lastAnswer?.question===text;
      if(!reread&&!await popup('AI 问答','有效回答每次 3 积分。资料不足或生成失败不扣分。','确认提问'))return;
      const request=reread?lastAnswer:(pendingAsk?.question===text?pendingAsk:{question:text,confirmed:true,requestId:requestId()});
      pendingAsk=request;
      activeQuestion={display,request,settled:!!reread};
      navigate('answer');
    }
    if(f.id==='share'){
      const account=await api('/me');
      if(account.id!==f.dataset.owner){clearMemberState();state.user=account;navigate('share');message('登录会员已变更，已切换到该会员的草稿。');return;}
      const file=d.file;
      delete d.file;
      d.consent=d.consent==='on';
      d.enterprise=d.ownership==='enterprise';
      if(d.ownership==='own'){d.source='本人原创';d.rightsHolder=account.name;}
      delete d.ownership;
      d.title=d.title.trim();
      d.content=(d.content||'').trim();
      d.summary=(d.summary||'').trim()||d.title;
      const problem=fileProblem(file);
      if(problem)throw Error(problem);
      const edit=f.dataset.editId;
      if(f.dataset.expectedFile&&!file?.size)throw Error('请重新选择草稿中的附件，或在附件下方取消本次附件。');
      if(d.type==='评价'){d.rating={product:d.product,version:d.version,scenario:d.scenario,period:d.period,score:Number(d.score),wouldChoose:d.wouldChoose==='yes'};for(const k of Object.keys(d.rating))delete d[k];}
      d.designatedIds=(d.designatedIds||'').split(/[,，\s]+/).filter(Boolean);
      d.memberIds=(d.memberIds||'').split(/[,，\s]+/).filter(Boolean);
      if(d.expiresAt)d.expiresAt=Math.floor(new Date(d.expiresAt+'T23:59:59').getTime()/1000);else delete d.expiresAt;
      if(!d.representativeId)delete d.representativeId;
      if(!d.content&&!file?.size&&!f.dataset.originalFile){
        if(!d.rating)throw Error('请填写正文或选择文件。');
        const r=d.rating;
        d.content=[r.product+' · '+r.version,r.scenario,r.period+' · '+r.score+' 星',r.wouldChoose?'愿意再次选择':'不愿再次选择'].join('\n');
      }
      if(edit)d.revision=Number(f.dataset.revision);
      const dest=edit?'/assets/'+encodeURIComponent(edit)+'/resubmit':'/assets';
      if(file?.size){
        const form=new FormData();
        if(edit)form.set('metadata',JSON.stringify(d));else for(const [k,v] of Object.entries(d))form.set(k,typeof v==='object'?JSON.stringify(v):String(v));
        form.append('file',file);await api(dest+'/upload',{body:form});
      }else await api(dest,{json:d});
      shareDrafts.remove(f.dataset.draftKey);
      message(edit?'修改稿已重新提交审核。':'已提交，可在“我的贡献记录”查看状态');navigate('contributions');
    }
    if(f.id==='grant'){
      const grant={memberId:d.memberId,amount:Number(d.amount),reason:d.reason.trim()};
      const signature=JSON.stringify(grant);
      if(!pendingGrant||pendingGrant.signature!==signature)pendingGrant={signature,requestId:requestId()};
      await api('/admin/grants',{json:{...grant,requestId:pendingGrant.requestId}});
      pendingGrant=null;message('已提交，请另一位授权人员复核');await route();
    }
    if(f.id==='deputy'){
      const permissions=[...f.querySelectorAll('[name=duty]:checked')].map(x=>x.value);
      if(!permissions.length)throw Error('请至少选择一项职责。');
      const made=await api('/admin/deputies',{json:{memberId:f.elements.memberId.value,permissions,resetAuthenticator:f.elements.resetAuthenticator.checked}});
      await route();
      if(made.enrollment)await popup('验证器配对信息','请当面交给 '+made.name+' 本人，在验证器应用中手动添加。此信息只显示这一次。\n\n密钥：'+made.enrollment.secret+'\n\n'+made.enrollment.uri);
      else message('分管理员职责已更新，对方需重新登录。');
    }
    if(f.id==='published-search')await publishedResults(f);
    if(f.id==='roster'){await api('/admin/members',{json:d});message('已登记，待会员本人绑定签约');await route();}
    if(f.id==='model'){if(!state.modelTicket)throw Error('请先测试连接');await api('/admin/model',{json:{ticket:state.modelTicket}});message('新配置已启用');await route();}
  }catch(err){showError(err,f);}finally{if(submit&&submit.isConnected)submit.disabled=false;}
});
document.addEventListener('input',event=>{
  if(event.target.matches('#search input')&&document.body.dataset.view==='find')state.query=event.target.value;
  if(event.target.id==='member-filter'){const term=event.target.value.trim().toLowerCase();document.querySelectorAll('[data-member-row]').forEach(row=>{row.hidden=!row.textContent.toLowerCase().includes(term);});}
  if(event.target.closest('#model')){state.modelTicket=null;document.querySelector('#save-model').disabled=true;}
  const form=event.target.closest('#share');
  if(form&&form.dataset.owner===state.user?.id){
    if(event.target.name!=='consent')form.elements.consent.checked=false;
    if(event.target.name==='product' && !form.elements.file.files.length && form.elements.type.value==='评价'){
      suggestShareTitle(form,event.target.value.trim()?event.target.value.trim()+'使用评价':'');
    }
    shareDrafts.write(form);
  }
});
document.addEventListener('change',event=>{
  const form=event.target.closest('#share');if(!form||form.dataset.owner!==state.user?.id)return;
  if(event.target.name==='file'){
    const file=form.elements.file.files[0];
    if(file){
      form.dataset.expectedFile=file.name;
      const problem=fileProblem(file);
      form.elements.file.setCustomValidity(problem);
      if(!problem)suggestShareTitle(form,file.name.replace(/\.[^.]+$/,''));
      shareDrafts.attachment(form);
      if(problem)form.querySelector('.attachment-state').prepend(problem+' ');
    }
  }
  showKind(form);
  if(event.target.name!=='consent')form.elements.consent.checked=false;
  shareDrafts.write(form);
});
document.addEventListener('click',async ev=>{
  const b=ev.target.closest('[data-act]');if(!b)return;const a=b.dataset.act,id=b.dataset.id;
  try{
    if(a==='retry-connection'){
      b.disabled=true;
      const form=b.form, entered=form?.elements.phone.value;
      try{
        const agreement=await api('/agreement');
        if(!b.isConnected)return;
        state.agreement=agreement;gate();
        const phone=document.querySelector('#member-phone');if(phone&&entered)phone.value=entered;
      }catch{message('会员服务暂未连接，请稍后重试。');}finally{if(b.isConnected)b.disabled=false;}
      return;
    }
    if(a==='use-question'){
      const q=document.querySelector('#home-query');if(q){q.value=id;state.query=id;q.focus({preventScroll:true});}return;
    }
    if(a==='cancel-search'){setSearchEntry(false);document.querySelector('#home-query')?.blur();return;}
    if(a==='sms-change'){phoneLogin.reset(b.form);return;}
    if(a==='sms-resend'){await phoneLogin.resend(b.form);return;}
    if(a==='wechat-login'){
      const form=b.form;
      if(form.dataset.busy==='yes')return;
      if(!form.elements.accepted.checked){form.elements.accepted.reportValidity();return;}
      form.dataset.busy='yes';b.disabled=true;
      try {
        const data=await api('/auth/wechat/request',{json:{accepted:true,agreementVersion:state.agreement.version,client:clientKind()}});
        if(!form.isConnected)return;
        wechatRequest={displayCode:data.displayCode,requestToken:data.requestToken,deadline:Date.now()+data.expiresIn*1000,polling:false};
        showWechatCode();pollTimer=setTimeout(pollWechat,1800);
      }catch(err){showError(err,form);}finally{delete form.dataset.busy;b.disabled=false;}
      return;
    }
    if(a==='public-example'||a==='example-index'){await showExample(Number(id)||0);return;}
    if(a==='choose-kind'){const type=app.querySelector('#share [name=type]');if(type&&Object.hasOwn(contributionKinds,id)){type.value=id;type.dispatchEvent(new Event('change',{bubbles:true}));}return;}
    if(a==='login'){navigate('login');return;}
    if(a==='all-assets'||a==='clear-search'){state.catalogQuery='';state.query='';const q=document.querySelector('#home-query');if(q)q.value='';navigate('docs');return;}
    if(a==='mode-ai'){navigate('find');return;}

    if(a==='qualification'){
      const user=await api('/me'),end=user.cycleEndsAt?new Date(user.cycleEndsAt*1000).toLocaleDateString():'';
      const wait=popup('共享资格',user.qualified?'当前已开通共享资格，可以提问与阅读授权资料。周期至 '+end+'。':user.cycleStatus==='renewal'?'当前周期已结束，请联系协会核对续期，再签约并完成当期贡献。':'目录和摘要可免费查看。提交一项本人贡献，或由企业指定为成果委员。内容发布后，由协会审批当期共享资格。');
      if(!user.qualified)document.querySelector('#dialog-actions').innerHTML='<button value="cancel">关闭</button><button value="contributions">查贡献状态</button><button class="primary" value="share">去投稿</button>';
      await wait;if(['share','contributions'].includes(dialog.returnValue))navigate(dialog.returnValue);
      return;
    }
    if(a==='new-share'){navigate('share');return;}
    if(a==='revise'){navigate('revise/'+id);return;}
    if(a==='clear-draft'){
      const form=b.closest('#share');if(form&&await popup('清除本机草稿',form.dataset.editId?'清除未提交修改，恢复审核退回时的原稿。':'清除已在本机保存的文字和附件选择记录。','确认清除')){
        shareDrafts.remove(form.dataset.draftKey);await route();message('本机草稿已清除。');
      }return;
    }
    if(a==='drop-draft-file'){
      const form=b.closest('#share');form.dataset.expectedFile='';form.elements.file.value='';form.elements.consent.checked=false;
      form.elements.file.setCustomValidity('');
      if(form.elements.title.value===form.dataset.suggestedTitle)suggestShareTitle(form,'');
      shareDrafts.attachment(form);showKind(form);shareDrafts.write(form);return;
    }
    if(a==='agreement'||a==='privacy'){if(!state.agreement)state.agreement=await api('/agreement');await popup(a==='agreement'?'会员使用协议':'隐私政策',state.agreement[a==='agreement'?'text':'privacy']||'当前签约文件尚未发布。');}
    if(a==='signed'){const record=await api('/agreements/mine');await popup('本人签署记录',record.items.map(x=>x.version+' · '+new Date(x.signedAt*1000).toLocaleString()+'\n'+x.text).join('\n\n')||'暂无签署记录');}
    if(['find','me','admin','docs','ledger','contributions','favorites','settings','confirmations'].includes(a))navigate(a);
    if(a==='back-view'){
      const name=document.body.dataset.view;
      if(name==='reader'){leaveReader();return;}
      navigate(['ledger','settings','contributions','favorites','admin','confirmations'].includes(name)?'me':'find');
    }
    if(a==='retry')await route();
    if(a==='reset-login'&&wechatRequest){
      const request=wechatRequest;b.disabled=true;clearTimeout(pollTimer);
      try{await api('/auth/wechat/cancel',{json:{requestToken:request.requestToken}});}
      finally{if(wechatRequest===request){stopWechatRequest();gate();}b.disabled=false;}
    }
    if(a==='read')await reader(id);
    if(a==='favorite'||a==='unfavorite'){await api('/assets/'+id+'/favorite',{json:{saved:a==='favorite'}});message(a==='favorite'?'已收藏':'已取消收藏');if(a==='unfavorite')await route();}
    if(a==='helpful'||a==='applied'){await api('/assets/'+id+'/feedback',{json:{kind:a}});message('反馈已记录');}
    if(a==='ratings'){const r=await api('/ratings?assetId='+encodeURIComponent(id));await popup('评价汇总',r.product+' · '+r.version+' · '+r.scenario+'\n独立企业样本 '+r.sampleCount+(r.mean==null?'，样本不足，暂不显示综合分。':'\n综合分 '+r.mean+' / 5，再选意愿 '+r.wouldChoosePercent+'%'));}
    if(a==='revoke-session'&&await popup('退出会话','该会话将立即失效。','确认退出')){await api('/sessions/'+id+'/revoke',{json:{}});await route();}
    if(a==='contact'){const x=await api('/assets/'+id+'/contact');await popup('技术对接',x.contact||'未登记');}
    if(a==='logout'){await api('/auth/logout',{json:{}});clearMemberState();notifySessionChange();navigate('find');}
    if(a==='testModel'){const f=b.closest('form');const values=Object.fromEntries(new FormData(f));b.disabled=true;
      try{const data=await api('/admin/model/test',{json:{...values,version:state.modelVersion}});if(f.isConnected&&values.model===f.elements.model.value&&values.key===f.elements.key.value){state.modelTicket=data.ticket;f.elements.key.value='';document.querySelector('#save-model').disabled=false;message('连接测试通过');}}finally{b.disabled=false;}}
    if(a==='published-prev'||a==='published-next'){
      const form=document.querySelector('#published-search'),result=document.querySelector('#published-results');
      const offset=form.elements.q.value.trim()===result.dataset.query?Number(result.dataset.offset)+(a==='published-next'?20:-20):0;
      await publishedResults(form,Math.max(0,offset));
    }
    if(['renew-ready','disable','enable','suspend-qualify','admin-withdraw'].includes(a)){
      const item=b.closest('.entry').querySelector('b').textContent;
      const impact={'renew-ready':'核验名单后，成员仍需本人续签，再完成当期贡献及资格审批。',disable:'将撤销该成员的登录会话、验证码和共享资格。',enable:'恢复后须本人重新登录，共享资格仍需审批。','suspend-qualify':'该成员将失去资料正文与付费问答权限。','admin-withdraw':'将立即停止该成果的新检索、阅读及问答引用。'};
      if(!await popup(b.textContent,item+'。'+impact[a],'确认'))return;
      if(a==='admin-withdraw'){await api('/assets/'+id+'/withdraw',{json:{}});await publishedResults(document.querySelector('#published-search'));}
      else if(a==='suspend-qualify'){await api('/admin/members/'+id+'/qualify',{json:{qualified:false}});await route();}
      else {await api('/admin/members/'+id+'/status',{json:{action:a}});await route();}
      message('操作已记录');
    }
    if(a==='deputy-revoke'&&await popup('撤销分管理员','撤销后该成员恢复为普通会员，原验证器失效，需重新登录。','确认撤销')){await api('/admin/deputies/'+id+'/revoke',{json:{}});message('已撤销');await route();}
    if(a==='review-info'){const x=await api('/admin/pending');const asset=x.items.find(i=>i.id===id);if(asset)await reader(id,asset.pages);else message('该记录已处理');}
    if(a==='audit'){const log=await api('/admin/audit');const names={published:'发布',rejected:'退回',withdraw:'撤回','ai-review':'AI 辅助审核','confirm-enterprise-rights':'企业授权','register-approved-member':'登记已批准名单',qualify:'批准资格','suspend-qualification':'暂停资格','renew-ready':'确认续期名单',disable:'停用名单成员',enable:'恢复名单成员','propose-grant':'申请人工发分','approve-grant':'复核人工发分','model-test-ok':'模型测试通过','model-test-failed':'模型测试失败','model-save-failed':'模型启用失败','enable-model':'启用模型','appoint-deputy':'任命或调整分管理员','revoke-deputy':'撤销分管理员'};await popup('近期审核记录',log.items.map(x=>new Date(x.created*1000).toLocaleString()+'　'+(names[x.action]||x.action)+'\n经办 '+x.actor+'　对象 '+x.subject+(x.detail?'　'+x.detail:'')).join('\n\n')||'暂无审核记录');}
    if(a==='analyze'){b.disabled=true;try{const result=await api('/admin/assets/'+id+'/analyze',{json:{}});await popup('AI 审核意见',result.reviewNotes);await route();}finally{b.disabled=false;}}
    const revision=Number(b.closest('[data-revision]')?.dataset.revision);
    if(a==='confirmEnterprise'&&await popup('确认企业授权','本人作为企业授权代表确认此成果的权属、对应委员及平台 AI 用途。','确认授权')){await api('/assets/'+id+'/confirm',{json:{confirmed:true,revision}});await route();}
    if(a==='reject'){
      const confirmation=popup('退回原稿','请说明需要修改的具体内容。会员将在贡献记录中看到原因。','确认退回');
      const label=document.createElement('label'),reason=document.createElement('textarea');
      reason.maxLength=500;label.textContent='退回原因';label.append(reason);document.querySelector('#dialog-body').append(label);
      const accept=document.querySelector('#dialog-actions [value=ok]');accept.disabled=true;reason.focus();
      reason.addEventListener('input',()=>{accept.disabled=!reason.value.trim();});
      if(await confirmation&&reason.value.trim()){await api('/admin/assets/'+id+'/review',{json:{approve:false,reason:reason.value.trim(),revision}});message('已退回，会员可修改原稿后重提。');await route();}
      return;
    }
    const paths={withdraw:'/assets/'+id+'/withdraw',approve:'/admin/assets/'+id+'/review',qualify:'/admin/members/'+id+'/qualify',grantApprove:'/admin/grants/'+id+'/approve'};
    if(a in paths && await popup(b.textContent,'请确认本次操作。','确认')){await api(paths[a],{json:a==='approve'?{approve:true,revision}:a==='qualify'?{qualified:true}:{}});message('操作已记录');await route();}
  }catch(err){showError(err);}
});
window.addEventListener('hashchange',route);
let fullViewportHeight=window.visualViewport?.height||innerHeight;
let lastViewportWidth=innerWidth;
function syncKeyboard(){
  const v=window.visualViewport;
  const h=v?.height||innerHeight;
  if(innerWidth!==lastViewportWidth){lastViewportWidth=innerWidth;fullViewportHeight=h;}
  const editing=document.activeElement?.matches('textarea, input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=range]):not([type=button])');
  if(!editing||h>fullViewportHeight)fullViewportHeight=Math.max(h,editing?fullViewportHeight:innerHeight);
  const offset=Math.max(0,innerHeight-h-(v?.offsetTop||0));
  const active=Boolean(editing)&&(fullViewportHeight-h>105||offset>105);
  document.body.classList.toggle('ime-active',active);
  document.body.style.setProperty('--ime-offset',offset+'px');
}
document.addEventListener('focusin',event=>{
  if(event.target.id==='home-query')setSearchEntry(true);
  syncKeyboard();
});
document.addEventListener('focusout',()=>requestAnimationFrame(syncKeyboard));
window.visualViewport?.addEventListener('resize',syncKeyboard);
window.addEventListener('resize',syncKeyboard);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&wechatRequest)pollWechat();});
document.addEventListener('contextmenu',e=>{if(e.target.closest('.reading'))e.preventDefault();});
document.addEventListener('visibilitychange',()=>{
  if(!location.hash.startsWith('#reader/'))return;
  if(document.hidden){clearReader();state.tick++;app.replaceChildren();}else route();
});
document.addEventListener('visibilitychange',()=>{if(document.body.dataset.view==='answer'){
  if(document.hidden){clearReader();state.tick++;app.replaceChildren();}
  else route();
}});
window.addEventListener('pageshow',ev=>{if(ev.persisted)location.reload();});
(async()=>{
  const initial=location.hash.slice(1)||'find';
  if(['find','docs'].includes(initial)){void route();}else{chromeView('gate');gate();}
  const [agreement,current]=await Promise.allSettled([api('/agreement'),api('/me')]);
  const enteredPhone=document.querySelector('#member-phone')?.value;
  const pendingRoute=location.hash;
  state.agreement=agreement.status==='fulfilled'?agreement.value:null;
  state.legalStatus=state.agreement?.published===false?'正式协议与隐私政策尚未发布，可先阅读完整示例。':'签约服务暂不可用，仍可免费阅读完整示例。';
  state.user=current.status==='fulfilled'?current.value:null;
  await route();
  const field=document.querySelector('#member-phone');
  if(!state.user&&field&&location.hash===pendingRoute&&enteredPhone&&!field.value)field.value=enteredPhone;
})();

