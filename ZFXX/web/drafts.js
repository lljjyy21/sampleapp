'use strict';
const shareDrafts=(()=>{
  const keys=['type','product','version','scenario','period','score','wouldChoose','title','summary','content','source','rightsHolder','contact','audience','memberIds','expiresAt','ownership','representativeId','designatedIds'];
  function load(key){
    try{return JSON.parse(localStorage.getItem(key)||'null');}catch{return null;}
  }
  function write(form){
    const values={};
    for(const key of keys){
      const el=form.elements.namedItem(key);
      if(el)values[key]=el.type==='checkbox'?el.checked:el.value;
    }
    const file=form.elements.file.files[0];
    try{
      localStorage.setItem(form.dataset.draftKey,JSON.stringify({values,filename:file?.name||form.dataset.expectedFile||'',suggestedTitle:form.dataset.suggestedTitle||'',time:Date.now()}));
      form.querySelector('.draft-status').textContent='草稿已保存在此浏览器，仅当前会员可在页面中恢复。';
    }catch{form.querySelector('.draft-status').textContent='浏览器未能保存草稿，请保持此页打开。';}
  }
  function remove(key){try{localStorage.removeItem(key);}catch{}}
  function populate(form,data){
    for(const key of keys){
      if(data[key]==null)continue;
      const el=form.elements.namedItem(key);
      if(!el)continue;
      if(el.type==='checkbox')el.checked=data[key]===true;
      else el.value=Array.isArray(data[key])?data[key].join(', '):String(data[key]);
    }
  }
  function attachment(form){
    const node=form.querySelector('.attachment-state');node.replaceChildren();
    const picked=form.elements.file.files[0];
    const existing=form.dataset.originalFile;
    if(picked){node.textContent='已选 '+(picked.size>=1048576?(picked.size/1048576).toFixed(1)+' MiB':Math.ceil(picked.size/1024)+' KiB')+'，离开页面后需重选。';}
    else if(form.dataset.expectedFile){node.textContent='草稿中的附件「'+form.dataset.expectedFile+'」需要重新选择。';}
    else if(existing){node.textContent='原稿附件「'+existing+'」将沿用，选择新文件可替换。';}
    if(picked||form.dataset.expectedFile){
      const b=document.createElement('button');b.type='button';b.className='text-action';b.dataset.act='drop-draft-file';
      b.textContent=existing?'改用原稿附件':'取消本次附件';node.append(' ',b);
    }
  }
  function prepare(form,user,original){
    const item=original||{};
    form.dataset.owner=user.id;
    form.dataset.editId=item.id||'';
    form.dataset.revision=item.revision||'';
    form.dataset.originalFile=item.filename||'';
    const key='zfxx.contribution.v1.'+encodeURIComponent(user.id)+'.'+(item.id?encodeURIComponent(item.id)+'.'+item.revision:'new');
    form.dataset.draftKey=key;
    if(original){
      const value={...item,...(item.rating||{})};
      value.ownership=item.enterprise?'enterprise':(item.source && item.source!=='本人原创') || (item.rightsHolder && item.rightsHolder!==user.name)?'licensed':'own';
      if(item.rating)value.wouldChoose=item.rating.wouldChoose?'yes':'no';
      if(item.expiresAt){const d=new Date(item.expiresAt*1000);value.expiresAt=[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');}
      populate(form,value);
    }
    const draft=load(key);
    if(draft&&draft.values){
      const restored={...draft.values};
      if(!restored.ownership)restored.ownership=restored.enterprise?'enterprise':restored.source||restored.rightsHolder?'licensed':form.elements.ownership.value;
      if(!draft.suggestedTitle && draft.filename && !restored.title)restored.title=draft.filename.replace(/\.[^.]+$/,'').slice(0,160);
      populate(form,restored);form.dataset.expectedFile=draft.filename||'';
      form.dataset.suggestedTitle=draft.suggestedTitle||'';
      form.querySelector('.draft-status').textContent='已恢复本机草稿 · '+new Date(draft.time).toLocaleString();
    }
    const rating=form.querySelector('#rating-fields');rating.disabled=rating.hidden=form.elements.type.value!=='评价';
    if(original?.enterprise){
      form.elements.ownership.value='enterprise';
      for(const option of form.elements.ownership)option.disabled=option.value!=='enterprise';
    }
    form.elements.consent.checked=false;
    attachment(form);
  }
  return {prepare,write,remove,attachment};
})();