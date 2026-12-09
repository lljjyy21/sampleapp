'use strict';

// Each page comes from the authenticated watermarked image endpoint.
function mountMemberReader({container, count, title, backLabel, asset, review, load, denied, back}) {
  const pages = Math.max(1, Number(count) || 1);
  container.innerHTML = '<section class="member-reader" aria-label="在线阅读">'+
    '<header><button type="button" class="reader-back"></button><strong></strong><button type="button" class="reader-zoom" aria-pressed="false">放大</button><button type="button" class="reader-tools" aria-label="阅读工具">目录</button></header>'+
    '<div class="reader-track" tabindex="0" aria-label="资料正文，左右滑动翻页"></div>'+
    '<footer><input class="reader-range" type="range" aria-label="快速翻页" min="1" step="1"><output hidden></output></footer></section>';
  const root=container.querySelector('.member-reader'), track=root.querySelector('.reader-track');
  const slider=root.querySelector('.reader-range'), label=root.querySelector('output');
  const exit=root.querySelector('.reader-back'), zoom=root.querySelector('.reader-zoom');
  exit.innerHTML=icon('chevron-left');
  exit.setAttribute('aria-label',backLabel);
  root.querySelector('header strong').textContent=title||'在线阅读';
  slider.max=pages;slider.value=1;slider.disabled=pages===1;
  let current=0, generation=0, closed=false, hideLabel, frame;
  const cache=new Map();
  const sheets=Array.from({length:pages},(_,n)=>{
    const sheet=document.createElement('div');
    sheet.className='reader-sheet';sheet.setAttribute('role','group');
    sheet.setAttribute('aria-label','第 '+(n+1)+' 页');
    track.append(sheet);return sheet;
  });
  function clear(index) {
    const cached=cache.get(index);
    if(cached?.url)URL.revokeObjectURL(cached.url);
    cache.delete(index);
    sheets[index].replaceChildren();
  }
  async function fill(index) {
    if(closed||index<0||index>=pages||cache.has(index))return;
    const ticket={generation};cache.set(index,ticket);
    try{
      const blob=await load(index+1);
      if(closed||ticket.generation!==generation||cache.get(index)!==ticket)return;
      const url=URL.createObjectURL(blob);ticket.url=url;
      const image=new Image();image.className='reading';image.alt='第 '+(index+1)+' 页，含会员水印';
      image.draggable=false;image.src=url;sheets[index].replaceChildren(image);
    }catch(error){
      if(closed||cache.get(index)!==ticket)return;
      clear(index);
      if(index===current||[401,403,404,410].includes(error.status))denied(error);
    }
  }
  function populate() {
    for(const index of [...cache.keys()])if(Math.abs(index-current)>1)clear(index);
    fill(current);fill(current+1);fill(current-1);
    slider.value=current+1;slider.setAttribute('aria-valuetext','第 '+(current+1)+' 页，共 '+pages+' 页');
  }
  function flash(){
    clearTimeout(hideLabel);label.value=String(current+1);label.textContent=String(current+1);label.hidden=false;
    hideLabel=setTimeout(()=>{label.hidden=true;},650);
  }
  function jump(n){
    current=Math.max(0,Math.min(pages-1,n));
    track.scrollLeft=current*track.clientWidth;populate();flash();
  }
  track.addEventListener('scroll',()=>{
    if(frame||closed)return;
    frame=requestAnimationFrame(()=>{
      frame=0;const next=Math.round(track.scrollLeft/Math.max(1,track.clientWidth));
      if(next!==current){current=next;populate();flash();}
    });
  },{passive:true});
  track.addEventListener('keydown',e=>{
    if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();jump(current+(e.key==='ArrowRight'?1:-1));}
  });
  slider.oninput=()=>jump(Number(slider.value)-1);
  exit.onclick=back;
  zoom.onclick=()=>{
    const on=root.classList.toggle('zoomed');
    zoom.setAttribute('aria-pressed',String(on));zoom.textContent=on?'还原':'放大';
  };
  root.querySelector('.reader-tools').onclick=()=>{
    popup('阅读工具','');
    const body=document.querySelector('#dialog-body');
    const label=document.createElement('p');label.textContent='跳到指定页';body.append(label);
    const markers=document.createElement('div');markers.className='reader-pages';body.append(markers);
    sheets.forEach((_,i)=>{
      const b=document.createElement('button');b.type='button';b.textContent=i+1;b.setAttribute('aria-label','第 '+(i+1)+' 页');
      if(i===current)b.setAttribute('aria-current','page');b.onclick=()=>{dialog.close();jump(i);};markers.append(b);
    });
    if(!review)body.insertAdjacentHTML('beforeend','<div class="actions">'+button('helpful','有帮助',asset)+button('applied','已实际应用',asset)+'</div>');
  };
  const observer=new ResizeObserver(()=>{track.scrollLeft=current*track.clientWidth;});observer.observe(track);
  const timer=setInterval(()=>{
    if(document.hidden)return;
    generation++;for(const index of [...cache.keys()])clear(index);populate();
  },45000);
  populate();
  return ()=>{
    closed=true;generation++;observer.disconnect();clearInterval(timer);clearTimeout(hideLabel);cancelAnimationFrame(frame);
    for(const index of [...cache.keys()])clear(index);
    if(dialog.open&&container.contains(root))dialog.close('cancel');
  };
}
