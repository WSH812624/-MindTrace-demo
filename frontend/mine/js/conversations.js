/** Browser conversation archive. IDs are the existing Python thread IDs. */
export const CONVERSATION_STORAGE_KEY='mindtrace.conversations.v1';
const validMessage=m=>m && ['user','assistant'].includes(m.role) && typeof m.text==='string' && typeof m.error==='boolean';
const validConversation=c=>c && typeof c.id==='string' && /^[\w-]{1,80}$/.test(c.id)
 && typeof c.title==='string' && Number.isFinite(Date.parse(c.createdAt)) && Number.isFinite(Date.parse(c.updatedAt))
 && Array.isArray(c.messages) && c.messages.every(validMessage);
export class ConversationStore {
 constructor(storage){if(!storage)throw new Error('当前浏览器无法保存对话');this.storage=storage;}
 state(){
  let raw;try{raw=this.storage.getItem(CONVERSATION_STORAGE_KEY);}catch{throw new Error('无法读取对话记录，请检查浏览器存储权限');}
  if(raw===null)return {version:1,activeId:null,conversations:[]};
  try{
   const data=JSON.parse(raw);
   if(data.version!==1 || !Array.isArray(data.conversations) || !data.conversations.every(validConversation)
    || new Set(data.conversations.map(c=>c.id)).size!==data.conversations.length
    || (data.conversations.length ? !data.conversations.some(c=>c.id===data.activeId) : data.activeId!==null))throw new Error();
   return data;
  }catch{throw new Error('对话记录无法读取，原数据未覆盖');}
 }
 write(data){try{this.storage.setItem(CONVERSATION_STORAGE_KEY,JSON.stringify(data));}catch{throw new Error('对话保存失败，请检查浏览器存储空间或权限');}}
 list(){return this.state().conversations.sort((a,b)=>Date.parse(b.updatedAt)-Date.parse(a.updatedAt));}
 current(){const data=this.state();return data.conversations.find(c=>c.id===data.activeId) || this.create();}
 create(){
  const data=this.state(),now=new Date().toISOString();
  const row={id:crypto.randomUUID(),title:'新对话',createdAt:now,updatedAt:now,messages:[],draft:'',question:'',reply:'',path:null,notes:{},contrast:null,source:'解剖示意 · 路径为解释性推测，非测量',proof:'',runId:null};
  data.conversations.unshift(row);data.activeId=row.id;this.write(data);return row;
 }
 select(id){const data=this.state(),row=data.conversations.find(c=>c.id===id);if(!row)throw new Error('没有找到这段对话');data.activeId=id;this.write(data);return row;}
 append(id,role,text,error=false,speaker=null){
  const data=this.state(),row=data.conversations.find(c=>c.id===id),message={role,text,error:!!error};
  if(!row || !validMessage(message))throw new Error('无法保存这条对话记录');
  if(role==='user' && !row.messages.some(m=>m.role==='user'))row.title=text.replace(/\s+/g,' ').trim().slice(0,32) || '新对话';
  if(role==='assistant' && speaker)message.speaker={name:speaker.name,duty:speaker.duty,...(speaker.support ? {support:speaker.support} : {})};
  row.messages.push(message);row.updatedAt=new Date().toISOString();this.write(data);return row;
 }
 snapshot(id,patch){
  const data=this.state(),row=data.conversations.find(c=>c.id===id);if(!row)throw new Error('没有找到这段对话');
  for(const key of ['draft','question','reply','path','notes','contrast','source','proof','runId'])if(Object.hasOwn(patch,key))row[key]=patch[key];
  row.updatedAt=new Date().toISOString();this.write(data);return row;
 }
}
