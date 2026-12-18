const input=$('input'), messages=$('messages');
let session=localStorage.getItem('kb_session_id'), busy=false;
let sessions=JSON.parse(localStorage.getItem('kb_sessions')||'[]');
$('stream').checked=localStorage.getItem('kb_stream')!=='false';
$('stream').onchange=()=>localStorage.setItem('kb_stream',$('stream').checked);
function drawList(){
  const filter=$('filter').value.toLowerCase().trim();
  $('sessions').replaceChildren();
  for(const item of sessions){
    if(!item.title.toLowerCase().includes(filter))continue;
    const btn=element('button',item.id===session?'selected':'');
    btn.innerHTML=icon('chat');
    btn.append(element('span','',item.title));
    btn.title=item.title;
    btn.onclick=()=>openSession(item.id);
    btn.disabled=busy;
    $('sessions').append(btn);
  }
  if(!$('sessions').childElementCount)$('sessions').append(element('div','empty',filter?'没有匹配的对话':'暂无历史对话'));
}
function remember(title){
  const current=sessions.find(s=>s.id===session)||{id:session,title:title.slice(0,48)};
  sessions=[current,...sessions.filter(s=>s.id!==session)];
  localStorage.setItem('kb_sessions',JSON.stringify(sessions));
  localStorage.setItem('kb_session_id',session);
  drawList();
}
function refresh(){
  const active=!!messages.childElementCount;
  $('home').hidden=$('ideas').hidden=active;
  $('clear').hidden=messages.hidden=!active;
  $('workspace').classList.toggle('active',active);
  $('new').disabled=$('clear').disabled=$('stream').disabled=busy;
  $('send').disabled=busy||!input.value.trim();
  drawList();
}
function resize(){
  input.style.height='auto';
  input.style.height=input.scrollHeight+'px';
  $('send').disabled=busy||!input.value.trim();
}
input.oninput=resize;
input.onkeydown=e=>{
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('ask').requestSubmit()}
};
$('filter').oninput=drawList;
$('new').onclick=()=>openSession(null);
$('clear').onclick=async()=>{
  if(busy||!confirm('确定删除当前对话和对应的历史记录吗？'))return;
  const current=session;
  try{
    await api('/history/'+current,{method:'DELETE'});
    sessions=sessions.filter(s=>s.id!==current);
    localStorage.setItem('kb_sessions',JSON.stringify(sessions));
    if(session===current)openSession(null);
    else drawList();
  }catch{alert('删除失败，请稍后重试')}
};
document.querySelectorAll('[data-prompt]').forEach(btn=>{
  btn.insertAdjacentHTML('beforeend',icon('arrow'));
  btn.onclick=()=>{
    input.value=btn.dataset.prompt;
    input.focus();
    const start=input.value.indexOf('【');
    input.setSelectionRange(start,input.value.indexOf('】')+1);
    resize();
  };
});
function scrollEnd(){messages.scrollTop=messages.scrollHeight}
function bot(){
  const box=element('article','bot'),title=element('b','','掌柜智库');
  title.insertAdjacentHTML('afterbegin',icon('book'));
  const progress=element('details',''), summary=element('summary','','正在处理…'), steps=element('div','');
  progress.append(summary,steps);
  const answer=element('div','answer');
  box.append(title,progress,answer);
  messages.append(box);
  return {box,answer,progress,summary,steps};
}
function finish(view,text,urls=[]){
  const {answer,box,progress,summary,steps}=view;
  progress.hidden=!steps.textContent;
  summary.textContent='查看处理过程';
  const [body,images='']=text.split('【图片】');
  answer.replaceChildren();
  for(const piece of body.trim().split(/(\*\*[^*]+\*\*)/g)){
    answer.append(piece.startsWith('**')?element('strong','',piece.slice(2,-2)):document.createTextNode(piece));
  }
  const links=new Set([...(urls||[]),...(images.match(/https?:\/\/[^\s]+/g)||[]),...(body.match(/https?:\/\/[^\s)]+?\.(?:png|jpe?g|webp|gif)/gi)||[])]);
  for(const url of links){
    if(typeof url!=='string'||!/^https?:\/\//i.test(url))continue;
    const link=element('a',''),img=element('img','');
    link.href=img.src=url;
    link.target='_blank';link.rel='noopener noreferrer';
    img.alt='查看参考图片';img.referrerPolicy='no-referrer';img.loading='lazy';
    link.append(img);answer.append(link);
  }
  const copy=element('button','','复制');
  copy.insertAdjacentHTML('afterbegin',icon('copy'));
  copy.onclick=async()=>{
    try{await navigator.clipboard.writeText(text);copy.textContent='已复制'}
    catch{copy.textContent='请选中文字复制'}
    setTimeout(()=>copy.innerHTML=icon('copy')+'复制',1800);
  };
  box.append(copy);
}
async function openSession(id){
  if(busy)return;
  document.body.classList.remove('open');
  session=id;
  messages.replaceChildren();
  input.value='';resize();
  if(!id){localStorage.removeItem('kb_session_id');refresh();input.focus();return}
  localStorage.setItem('kb_session_id',id);
  busy=true;refresh();
  try{
    const {items}=await api('/history/'+encodeURIComponent(id));
    for(const item of items){
      if(item.role==='user')messages.append(element('div','user',item.text));
      else finish(bot(),item.text||'',item.image_urls);
    }
    if(items.length&&!sessions.some(s=>s.id===id))remember(items[0].text||'历史对话');
  }catch{messages.append(element('p','error','历史加载失败，请检查连接后刷新页面。'))}
  finally{busy=false;refresh();scrollEnd()}
}
function streamAnswer(id,view){
  return new Promise((resolve,reject)=>{
    const es=new EventSource('/stream/'+encodeURIComponent(id));
    es.addEventListener('progress',e=>{
      const data=JSON.parse(e.data);
      view.summary.textContent=data.running_list.join('、')||'正在处理…';
      view.steps.textContent=data.done_list.join(' → ');
    });
    es.addEventListener('delta',e=>{
      const follow=messages.scrollHeight-messages.scrollTop-messages.clientHeight<90;
      view.answer.append(document.createTextNode(JSON.parse(e.data).delta));
      if(follow)scrollEnd();
    });
    es.addEventListener('final',e=>{es.close();resolve(JSON.parse(e.data))});
    es.onerror=e=>{es.close();reject(Error(e.data?JSON.parse(e.data).error:'连接中断，请稍后重新打开对话。'))};
  });
}
$('ask').onsubmit=async e=>{
  e.preventDefault();
  const query=input.value.trim();
  if(!query||busy)return;
  busy=true;
  session ||= crypto.randomUUID();
  remember(query);
  messages.append(element('div','user',query));
  const view=bot();
  input.value='';refresh();resize();scrollEnd();
  const is_stream=$('stream').checked;
  try{
    const data=await api('/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query,session_id:session,is_stream})});
    const result=is_stream?await streamAnswer(data.session_id,view):data;
    if(!is_stream)view.steps.textContent=(data.done_list||[]).join(' → ');
    finish(view,result.answer,result.image_urls);
  }catch(err){
    view.progress.hidden=true;
    view.box.append(element('p','error',err.message));
    const retry=element('button','','重新编辑');
    retry.onclick=()=>{input.value=query;resize();input.focus()};
    view.box.append(retry);
  }finally{busy=false;refresh();scrollEnd()}
};
openSession(session);
