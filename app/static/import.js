const drop=$('drop'), files=$('files');
let records=JSON.parse(localStorage.getItem('kb_imports')||'[]');
const labels={pending:'排队中',processing:'处理中',completed:'已完成',failed:'失败',upload:'上传中',unknown:'状态未知'};
function ended(r){return ['completed','failed','unknown'].includes(r.status)}
function draw(){
  const expanded=new Set(Array.from(document.querySelectorAll('details[open]'),el=>el.id));
  $('tasks').replaceChildren();
  $('clear').disabled=!records.some(ended);
  if(!records.length)$('tasks').append(element('div','empty','暂无导入记录，选择文件后将在这里显示进度'));
  for(const r of records){
    const row=element('details','task'),summary=element('summary','');
    row.id=r.key;
    row.open=expanded.has(row.id);
    const info=element('div','');
    info.append(element('strong','',r.name),element('small','',r.time+' · '+r.size));
    summary.innerHTML=icon('file');
    summary.firstChild.classList.add('doc');
    summary.append(info,element('span',r.status,labels[r.status]));
    row.append(summary);
    if(r.done?.length)row.append(element('p','','已完成　'+r.done.join(' → ')));
    if(r.running?.length&&!ended(r))row.append(element('p','','进行中　'+r.running.join('、')));
    if(r.id)row.append(element('p','','任务 ID　'+r.id));
    $('tasks').append(row);
    if(r.error)$('tasks').append(element('p','error',r.error));
  }
  localStorage.setItem('kb_imports',JSON.stringify(records));
}
async function poll(r){
  try{
    const response=await fetch('/status/'+r.id);
    if(response.status===404){
      r.status='unknown';r.error='任务记录已失效，请核对入库结果。';
    }else{
      if(!response.ok)throw Error();
      const data=await response.json();
      Object.assign(r,{status:data.status,done:data.done_list,running:data.running_list,error:data.error});
    }
  }catch{r.error='连接中断，正在尝试恢复进度…'}
  draw();
  if(!ended(r))setTimeout(()=>poll(r),2200);
}
async function upload(file){
  const r={key:crypto.randomUUID(),name:file.name,size:(file.size/1024).toFixed(1)+' KB',time:new Date().toLocaleString('zh-CN'),status:'upload'};
  records.unshift(r);draw();
  try{
    if(!/\.(pdf|md)$/i.test(file.name)||!file.size)throw Error('请选择非空的 PDF 或 Markdown 文件。');
    const form=new FormData();
    form.append('files',file);
    const data=await api('/upload',{method:'POST',body:form});
    r.id=data.task_ids[0];r.status='pending';draw();poll(r);
  }catch(e){r.status='failed';r.error=e.message;draw()}
}
$('pick').onclick=()=>files.click();
files.onchange=()=>{Array.from(files.files).forEach(upload);files.value=''};
drop.ondragover=e=>{e.preventDefault();drop.classList.add('over')};
drop.ondragleave=()=>drop.classList.remove('over');
drop.ondrop=e=>{e.preventDefault();drop.classList.remove('over');Array.from(e.dataTransfer.files).forEach(upload)};
$('clear').onclick=()=>{records=records.filter(r=>!ended(r));draw()};
for(const r of records){
  if(ended(r))continue;
  if(r.id)poll(r);
  else {r.status='unknown';r.error='上传未确认，请核对处理结果。'}
}
draw();
