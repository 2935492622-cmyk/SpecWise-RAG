const $ = id => document.getElementById(id);
const icons = {
  add:'M12 5v14M5 12h14', chat:'M20 15a4 4 0 0 1-4 4H9l-5 3v-6a5 5 0 0 1-1-3V8a5 5 0 0 1 5-5h8a5 5 0 0 1 5 5v5z',
  book:'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14', search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
  upload:'M12 16V3m-5 5 5-5 5 5M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5',
  menu:'M3 6h18M3 12h18M3 18h18', send:'M12 20V4m-7 7 7-7 7 7', arrow:'M5 19 19 5M6 5h13v13',
  file:'M6 2h8l5 5v15H5V2h1m8 0v6h5M9 12h6m-6 5h6', copy:'M8 8h12v13H8zM4 16V3h12',
  settings:'M3 6h6m4 0h8M3 12h11m4 0h3M3 18h4m4 0h10M9 4v4m7 2v4m-7 2v4',
  tool:'M21 6a6 6 0 0 1-8 8l-7 7-3-3 7-7a6 6 0 0 1 8-8l-4 4 3 3z',
  trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 4 3q-1 0-1 2m0 3h.01',
  close:'M5 5l14 14M5 19 19 5', check:'M4 13l5 5L20 6'
};
function icon(name) {
  return '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+icons[name]+'"/></svg>';
}
function element(tag, cls, text) {
  const node=document.createElement(tag);
  node.className=cls;
  if(text!=null) node.textContent=text;
  return node;
}
function pageURL(port, path) {
  const url=new URL(location.href);
  url.port=port;
  url.pathname=path;
  url.search=url.hash='';
  return url.href;
}
const chatURL=pageURL(8001,'/chat.html'), importURL=pageURL(8000,'/import.html');
const onChat=document.body.dataset.page==='chat';
$('brand').innerHTML='<span class="mark">'+icon('book')+'</span>掌柜智库';
$('brand').href=chatURL;
document.querySelectorAll('[data-icon]').forEach(el=>el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon)));
document.querySelectorAll('[data-chat]').forEach(el=>el.href=chatURL);
document.querySelectorAll('[data-import]').forEach(el=>el.href=importURL);
$('menu').onclick=()=>document.body.classList.toggle('open');
$('shade').onclick=()=>document.body.classList.remove('open');
$('help').onclick=()=>$('guide').showModal();
$('dismiss').onclick=()=>$('guide').close();
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.body.classList.remove('open')});
async function api(path, options) {
  const res=await fetch(path,options);
  const data=await res.json();
  if(!res.ok)throw Error(typeof data.detail==='string'?data.detail:'请求失败，请稍后重试');
  return data;
}
async function health(){
  try {
    const data=await api('/health');
    if(!data.ok)throw Error();
    $('health').textContent='服务在线';
    $('health').className='online';
  } catch {
    $('health').textContent='连接中断';
    $('health').className='';
  }
}
health();
setInterval(health,30000);
