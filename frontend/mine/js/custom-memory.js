/** Legacy browser records retained for explicit import; active UI uses the backend. */
import {bindRemoteMemories} from './remote-memory.js';
export const MEMORY_STORAGE_KEY='mindtrace.custom-memories.v1';
function valid(row){
 return row && typeof row.id==='string' && row.id.length<=100 && ['event','quote'].includes(row.kind)
  && typeof row.title==='string' && row.title.length<=80 && typeof row.content==='string'
  && row.content.trim().length>0 && row.content.length<=3000 && row.origin==='user_entered'
  && Number.isFinite(Date.parse(row.createdAt)) && Number.isFinite(Date.parse(row.updatedAt));
}
export class MemoryStore {
 constructor(storage){if(!storage)throw new Error('当前浏览器无法保存记忆');this.storage=storage;}
 list(){
  let raw;
  try{raw=this.storage.getItem(MEMORY_STORAGE_KEY);}catch{throw new Error('无法读取本地记忆，请检查浏览器存储权限');}
  if(raw===null)return [];
  try{
   const data=JSON.parse(raw);
   if(data.version!==1 || !Array.isArray(data.memories) || !data.memories.every(valid)
     || new Set(data.memories.map(r=>r.id)).size!==data.memories.length)throw new Error();
   return data.memories;
  }catch{throw new Error('本地记忆数据无法读取，原数据未覆盖');}
 }
 write(rows){try{this.storage.setItem(MEMORY_STORAGE_KEY,JSON.stringify({version:1,memories:rows}));}catch{throw new Error('记忆保存失败，请检查浏览器存储空间或权限');}}
 save(input){
  const rows=this.list(),old=input.id ? rows.find(r=>r.id===input.id) : null;
  if(input.id && !old)throw new Error('这条记忆已不存在，请重新选择');
  const now=new Date().toISOString();
  const row={id:old?.id || crypto.randomUUID(),kind:input.kind,title:String(input.title || '').trim(),
   content:typeof input.content==='string' ? input.content.trim() : '',origin:'user_entered',createdAt:old?.createdAt || now,updatedAt:now};
  if(!valid(row))throw new Error('请选择记忆类型并填写内容，标题限80字，内容限3000字');
  if(old)rows[rows.findIndex(r=>r.id===old.id)]=row;else rows.unshift(row);
  this.write(rows);return row;
 }
 remove(id){const rows=this.list();if(!rows.some(r=>r.id===id))throw new Error('这条记忆已不存在');this.write(rows.filter(r=>r.id!==id));}
}

export function bindCustomMemories(){
 return bindRemoteMemories(MemoryStore);
}

export function bindLegacyMemories(){
 const $=id=>document.getElementById(id),form=$('memory-form'),status=$('memory-status');
 let store,editingId=null;
 function reset(){editingId=null;form.reset();$('memory-save').textContent='保存记忆';$('memory-cancel').hidden=true;}
 function render(){
  const rows=store.list(),list=$('memory-list');list.replaceChildren();$('memory-count').textContent=rows.length+' 条';
  if(!rows.length){const empty=document.createElement('li');empty.className='memory-empty';empty.textContent='还没有记忆，写下一件事或一句话。';list.append(empty);}
  for(const row of rows){
   const item=document.createElement('li');item.className='memory-card';item.dataset.memoryId=row.id;
   const label=document.createElement('small');label.textContent=row.kind==='event'?'特殊事件':'想保留的话';
   const title=document.createElement('strong');title.textContent=row.title || (row.kind==='event'?'未命名事件':'一句话');
   const content=document.createElement('p');content.textContent=row.content;
   const actions=document.createElement('div');actions.className='memory-actions';
   const edit=document.createElement('button');edit.type='button';edit.textContent='编辑';edit.dataset.action='edit';edit.setAttribute('aria-label','编辑 '+title.textContent);
   edit.onclick=()=>{editingId=row.id;$('memory-kind').value=row.kind;$('memory-title').value=row.title;$('memory-content').value=row.content;$('memory-save').textContent='保存修改';$('memory-cancel').hidden=false;status.textContent='正在编辑这条记忆';$('memory-content').focus();};
   const remove=document.createElement('button');remove.type='button';remove.textContent='删除';remove.dataset.action='delete';remove.setAttribute('aria-label','删除 '+title.textContent);
   remove.onclick=()=>{try{store.remove(row.id);if(editingId===row.id)reset();render();status.textContent='记忆已删除';}catch(e){status.textContent=e.message;}};
   actions.append(edit,remove);item.append(label,title,content,actions);list.append(item);
  }
 }
 form.onsubmit=e=>{
  e.preventDefault();
  try{if(!store)throw new Error('当前浏览器无法保存记忆');store.save({id:editingId || undefined,kind:$('memory-kind').value,title:$('memory-title').value,content:$('memory-content').value});reset();render();status.textContent='已保存在当前浏览器，暂未发送给智能体';}
  catch(e){status.textContent=e.message;}
 };
 $('memory-cancel').onclick=()=>{reset();status.textContent='已取消编辑';};
 try{store=new MemoryStore(globalThis.localStorage);render();}catch(e){status.textContent=e.message;}
 return {list:()=>store?.list() || []};
}
