const el=id=>document.getElementById(id);
const storageKey='bid-workbench-v1';
let project=newProject('未命名项目');
let savedText=null;
function message(value){ el('notice').textContent=value; }
function validFile(f){return f && typeof f.name==='string' && /^[a-f0-9]{64}$/.test(f.hash);}
function validate(p){
  const word=v=>typeof v==='string' && v.trim().length>0;
  const channel=v=>['电子','纸件','样衣'].includes(v);
  if (!p || p.schema!==1 || !word(p.title) || !Number.isSafeInteger(p.revision) || p.revision<1 ||
      !Array.isArray(p.items) || !p.items.every(i=>i && [i.title,i.owner,i.source,i.due].every(word) && channel(i.channel) && (i.evidence===null || validFile(i.evidence))) ||
      !Array.isArray(p.reviewers) || !p.reviewers.every(word) ||
      !Array.isArray(p.history) || !p.history.every(h=>h && word(h.time) && word(h.action) && Number.isInteger(h.revision)) ||
      !Array.isArray(p.receipts) || !p.receipts.every(r=>r && channel(r.channel) && validFile(r.file)) ||
      ![p.checked,p.released].every(v=>typeof v==='boolean') ||
      ![p.draft,p.sealed].every(f=>f===null || validFile(f))) throw Error('项目备份格式无效');
}
try{
  savedText=localStorage.getItem(storageKey);
  if(savedText){const data=JSON.parse(savedText);validate(data);project=data;}
}catch(e){message('项目读取失败，请恢复有效备份。'+e.message);}

function commit(change){
  if(localStorage.getItem(storageKey)!==savedText) throw Error('另一窗口已修改项目，请刷新后重试');
  const next=structuredClone(project);
  change(next);
  validate(next);
  const data=JSON.stringify(next);
  localStorage.setItem(storageKey,data);
  project=next;savedText=data;render();message('已保存');
}
function button(label,handler){
  const b=document.createElement('button');b.textContent=label;b.onclick=guard(handler);return b;
}
function guard(handler){return async event=>{try{await handler(event);}catch(e){message(e.message);}};}
function ask(label){return (prompt(label)||'').trim();}
function selectFile(accept,callback){
  const expected=savedText;
  const picker=document.createElement('input');picker.type='file';picker.accept=accept;
  picker.onchange=guard(async()=>{
    const file=picker.files[0];if(!file)return;
    const bytes=await file.arrayBuffer();
    if(accept==='.pdf' && !new TextDecoder().decode(bytes.slice(0,1024)).includes('%PDF-'))throw Error('请选择有效的 PDF 文件');
    const digest=await crypto.subtle.digest('SHA-256',bytes);
    if(savedText!==expected)throw Error('选取文件期间项目已变更，请重试');
    const hash=Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
    callback({name:file.name,hash},bytes);
  });
  picker.click();
}
function render(){
  el('summary').textContent=project.title+' · 第 '+project.revision+' 稿';
  el('items').replaceChildren();
  project.items.forEach((item,index)=>{
    const row=document.createElement('li');
    row.append(item.title+' ｜ '+item.source+' ｜ '+item.owner+' ｜ '+item.due+' ｜ '+item.channel+' ｜ '+(item.evidence?item.evidence.name:'待收件'));
    row.append(button('登记文件',()=>selectFile('',file=>commit(p=>{
      revise(p,'更新交付物 '+item.title+' '+file.name+' '+file.hash);p.items[index].evidence=file;
    }))));
    row.append(button('申请资料',()=>commit(p=>record(p,'已发起资料申请（人工登记）：'+item.title))));
    row.append(button('移除',()=>{if(confirm('移除此项并重新核验本稿？'))commit(p=>{revise(p,'移除 '+item.title);p.items.splice(index,1);});}));
    el('items').append(row);
  });
  const reasons=printBlockers(project);
  el('draftInfo').textContent=(project.draft?'合卷文件 '+project.draft.name:'尚未登记合卷 PDF')+' ｜ 复核人 '+(project.reviewers.join('、')||'待登记');
  el('printStatus').textContent=reasons.length?reasons.join('；'):'当前稿复核齐备，可进行签章。';
  el('check').disabled=!project.draft||project.checked;
  el('review').disabled=!project.checked;
  el('seal').disabled=!!reasons.length;
  el('release').disabled=!project.sealed||project.released;
  el('receipt').disabled=!project.released;
  const missing=submissionBlockers(project);
  el('submitStatus').textContent=missing.length?missing.join('；'):'所需回执已齐，递交完成。';
  el('history').replaceChildren();
  for(const h of project.history.slice().reverse()){
    const li=document.createElement('li');li.textContent=new Date(h.time).toLocaleString()+' · 第 '+h.revision+' 稿 · '+h.action;
    li.style.overflowWrap='anywhere';el('history').append(li);
  }
}
el('create').onclick=guard(()=>{
  const title=ask('项目及标段名称');if(!title)return;
  if(savedText && !confirm('替换当前工作区？请先导出需要保留的项目。'))return;
  commit(p=>{Object.assign(p,newProject(title));record(p,'建立项目');});
});
el('backup').onclick=guard(()=>{
  const url=URL.createObjectURL(new Blob([JSON.stringify(project,null,2)],{type:'application/json'}));
  const a=document.createElement('a');a.download=project.title+'-备份.json';a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
});
el('restore').onclick=guard(()=>selectFile('.json',(file,bytes)=>{
  const data=JSON.parse(new TextDecoder().decode(bytes));validate(data);
  if(confirm('用备份“'+data.title+'”替换当前工作区？'))commit(p=>Object.assign(p,data));
}));
el('add').onsubmit=guard(e=>{
  e.preventDefault();const item=Object.fromEntries(new FormData(e.target));
  commit(p=>{revise(p,'添加必交件 '+item.title);p.items.push({...item,evidence:null});});e.target.reset();
});
el('draft').onclick=guard(()=>selectFile('.pdf',file=>commit(p=>{
  revise(p,'登记合卷 '+file.name+' '+file.hash);p.draft=file;
})));
el('check').onclick=guard(()=>{
  if(confirm('已人工核对当前 PDF 的条款、报价、证书、格式和附件？'))commit(p=>{p.checked=true;record(p,'完成人工检查');});
});
el('review').onclick=guard(()=>{
  const name=ask('实际独立复核本稿的人员姓名');if(!name)return;
  if(project.reviewers.includes(name))throw Error('此人已复核本稿');
  commit(p=>{p.reviewers.push(name);record(p,'复核人 '+name);});
});
el('seal').onclick=guard(()=>selectFile('.pdf',file=>commit(p=>{
  if(printBlockers(p).length)throw Error('当前稿尚未具备签署条件');
  p.sealed=file;p.released=false;p.receipts=[];record(p,'签毕件已人工核验 '+file.name+' '+file.hash);
})));
el('release').onclick=guard(()=>{
  const name=ask('实际放行本签毕件的授权人');if(!name)return;
  commit(p=>{p.released=true;record(p,'授权放行 '+name);});
});
el('receipt').onclick=guard(()=>{
  const channels=[...new Set(project.items.map(i=>i.channel))];
  const channel=ask('本回执对应介质（'+channels.join('、')+'）');if(!channel)return;
  if(!channels.includes(channel))throw Error('介质不在当前标段要求内');
  selectFile('',file=>commit(p=>{p.receipts.push({channel,file});record(p,'登记'+channel+'回执 '+file.name+' '+file.hash);}));
});
render();
