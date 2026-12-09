'use strict';
const el=id=>document.getElementById(id);
let agreement, sample, device, mini;
function notice(value){el('message').textContent=value;el('message').hidden=!value;}
async function api(path,body,token){
  const headers={'X-ZFXX-Client':token?'wechat':'web'};
  if(token)headers.Authorization='Bearer '+token;
  if(body)headers['Content-Type']='application/json';
  const r=await fetch(path,{headers,method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,
                            credentials:'same-origin',cache:'no-store'});
  const data=await r.json();
  if(!r.ok)throw Error(data.error||'请求未完成');
  return data;
}
function sync(){el('start').disabled=!(agreement&&el('trial').checked&&el('accept').checked);el('submit').disabled=!el('rights').checked;}
function run(id,callback){el(id).addEventListener('click',async()=>{
  const button=el(id);button.disabled=true;notice('');
  try{await callback();}catch(e){notice(e.message);}finally{button.disabled=false;sync();}
});}
el('trial').onchange=sync;el('accept').onchange=sync;el('rights').onchange=sync;
async function initialize(){
  agreement=await api('/api/agreement');
  el('agreement').textContent=agreement.text;el('privacy').textContent=agreement.privacy;
  sample=await api('/__handset/sample');el('title').textContent=sample.title;el('sampleText').textContent=sample.content;
  let user;try{user=await api('/api/me');}catch(e){}
  if(user){el('currentName').textContent=user.name+' · '+user.points+' 积分';el('current').hidden=false;el('samplePanel').hidden=false;}
  sync();
}
run('start',async()=>{
  if(!el('trial').checked||!el('accept').checked)return;
  const consent={accepted:true,agreementVersion:agreement.version};
  mini=await api('/__handset/mini',{...consent,trial:true,identity:el('identity').value});
  device=await api('/api/auth/wechat/request',consent);
  const info=await api('/api/auth/wechat/inspect',{displayCode:device.displayCode},mini.token);
  el('display').textContent=info.displayCode;
  el('reviewInfo').textContent=mini.user.name+' 正在授权 '+info.clientLabel+' 使用本机测试服务。';
  el('mfa').hidden=!info.requiresTotp;el('shownOtp').textContent='';el('otp').value='';
  el('review').hidden=false;el('begin').hidden=true;el('review').scrollIntoView();
});
run('readOtp',async()=>{el('shownOtp').textContent=(await api('/__handset/otp',null,mini.token)).totp;});
run('approve',async()=>{
  const body={displayCode:device.displayCode,confirmed:true};
  if(!el('mfa').hidden)body.totp=el('otp').value;
  await api('/api/auth/wechat/approve',body,mini.token);
  const result=await api('/api/auth/wechat/complete',{requestToken:device.requestToken});
  if(!result.user)throw Error('请重新核对本次确认。');
  mini=null;device=null;location.assign('/index.html');
});
run('cancel',async()=>{
  await api('/api/auth/wechat/cancel',{requestToken:device.requestToken});
  mini=null;device=null;el('review').hidden=true;el('begin').hidden=false;el('accept').checked=false;el('trial').checked=false;
});
run('submit',async()=>{
  if(!el('rights').checked)return;
  await api('/api/assets',{title:sample.title,summary:sample.summary,type:sample.type,content:sample.content,consent:true,source:'USB 虚构联调样例'});
  el('rights').checked=false;notice('样例已提交。切换管理员后可审核并单独审批会员资格。');
});
initialize().catch(e=>notice(e.message));
