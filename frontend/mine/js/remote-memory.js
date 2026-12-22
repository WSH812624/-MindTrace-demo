/** Existing local entries remain untouched; new writes go through backend validation. */
export class MemoryAPI {
 constructor(fetcher=globalThis.fetch.bind(globalThis)){this.fetcher=fetcher;}
 async request(body){
  const response=await this.fetcher('/api/memory',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
  const data=await response.json();
  if(!response.ok || !data.ok)throw new Error(data.error || '记忆操作未完成，请刷新列表核对后再试');
  return data;
 }
}

export function bindRemoteMemories(LocalStore){
 const $=id=>document.getElementById(id),form=$('memory-form'),status=$('memory-status'),api=new MemoryAPI();
 let rows=[],editing=null,busy=false,legacy=null,editingItem=null,capabilities={};
 const hint=form.parentElement.querySelector('.memory-hint');
 hint.textContent='保存在本机后端，按当前会话隔离显示。总开关默认开启（可在下方随时关闭）；开启后，符合门控的少量记忆可能随对话发送给你配置的模型服务。交付版暂不支持跨会话读取或编辑记忆；同一会话仍可使用已授权的记忆。删除只清记忆库，不删除已有对话、浏览器旧记录或备份。';
 const el=(tag,text)=>{const node=document.createElement(tag);if(text)node.textContent=text;return node;};
 const enabled=el('input');enabled.type='checkbox';enabled.id='memory-enabled';
 const enabledLabel=el('label','允许智能体使用个人记忆（仅本机单用户）');enabledLabel.prepend(enabled);form.before(enabledLabel);
 const refresh=el('button','刷新记忆');refresh.type='button';form.before(refresh);
 $('memory-kind').replaceChildren(new Option('用户自述事件','event'),new Option('表达偏好','preference'));
 $('memory-title').hidden=true;form.querySelector('label[for="memory-title"]').hidden=true;
 const content=$('memory-content');
 content.removeAttribute('maxlength');
 const count=el('output');content.after(count);
 function updateCount(){const n=Array.from(content.value).length;count.textContent=n+' / 200 字';content.setCustomValidity(n>200?'内容超过200字，请缩短后保存。':'');}
 content.addEventListener('input',updateCount);
 $('memory-content').placeholder='仅写自己的原话，不存系统解释，最多 200 字';
 const preference=el('select');preference.id='memory-preference';preference.append(new Option('回复简短','concise'),new Option('避免比喻','no_metaphors'));
 const preferenceLabel=el('label','表达偏好');preferenceLabel.append(preference);$('memory-content').after(preferenceLabel);
 const cues=el('input');cues.id='memory-cues';cues.placeholder='原文中的具体线索，如：健身房；逗号分隔';
 const cuesLabel=el('label','相关线索（每项 3–24 字，最多 5 项）');cuesLabel.append(cues);preferenceLabel.after(cuesLabel);
 const pick=el('button','将选中文字用作线索');pick.type='button';cuesLabel.append(pick);
 pick.onclick=()=>{const selected=content.value.slice(content.selectionStart,content.selectionEnd);
  if(!selected){status.textContent='请先在原始内容中选中文字。';return;}
  cues.value=cues.value?cues.value+'，'+selected:selected;};
 const consent=el('input');consent.type='checkbox';consent.id='memory-consent';consent.required=true;
 const consentLabel=el('label','我确认这是自己的表达，且同意保存到本机后端记忆库');consentLabel.prepend(consent);cuesLabel.after(consentLabel);
 const legacyBox=el('div');legacyBox.id='memory-legacy';$('memory-list').after(legacyBox);
 function kindChange(){updateCount();const event=$('memory-kind').value==='event';preferenceLabel.hidden=event;cuesLabel.hidden=!event;$('memory-content').hidden=!event;$('memory-content').required=event;}
 function reset(){editing=null;editingItem=null;form.reset();$('memory-kind').disabled=false;$('memory-save').textContent='保存记忆';$('memory-cancel').hidden=true;kindChange();}
 async function operation(body,message){
  if(busy)return;busy=true;
  const controls=[...form.parentElement.querySelectorAll('button,input,select,textarea')];
  const disabled=controls.map(n=>n.disabled);controls.forEach(n=>n.disabled=true);
  try{const payload=body && typeof body==='object' && !body.threadId && window.__MINDTRACE?.threadId ? {...body,threadId:window.__MINDTRACE.threadId} : body;const data=await api.request(payload);rows=data.items;capabilities=data.capabilities||{};enabled.checked=data.enabled;render();if(message)status.textContent=message;return data;}
  catch(e){status.textContent=(e.name==='TimeoutError'||e instanceof TypeError||e instanceof SyntaxError)?'暂时无法确认操作结果，请先刷新记忆列表。':e.message;return null;}
  finally{controls.forEach((n,i)=>n.disabled=disabled[i]);busy=false;}
 }
 function render(){
  const list=$('memory-list');list.replaceChildren();$('memory-count').textContent=rows.length+' 条';
  if(!rows.length)list.append(el('li','后端记忆库暂无条目。'));
  for(const row of rows){
   const item=el('li');item.className='memory-card';item.dataset.memoryId=row.id;
   item.append(el('small',row.kind==='event'?'用户自述 · 不作为本轮证据':'表达偏好'),el('p',row.text));
   const edit=el('button','编辑');edit.type='button';edit.dataset.action='edit';
   edit.onclick=()=>{if(busy)return;editing=row.id;editingItem=row;$('memory-kind').value=row.kind;$('memory-kind').disabled=true;$('memory-content').value=row.text;cues.value=(row.cues||[]).join('，');preference.value=row.preference||'concise';consent.checked=false;$('memory-save').textContent='保存修改';$('memory-cancel').hidden=false;kindChange();};
   const del=el('button','删除');del.type='button';del.dataset.action='delete';
   del.onclick=async()=>{if(await operation({action:'delete',id:row.id},'已从后端记忆库删除；已有对话与外部副本不在此次删除范围。')){if(editing===row.id)reset();}};
   const cross=el('input');cross.type='checkbox';cross.checked=row.cross_session;cross.dataset.action='cross';
   const crossLabel=el('label','允许跨会话使用');crossLabel.prepend(cross);
   cross.onchange=async()=>{const desired=cross.checked;cross.checked=row.cross_session;await operation({action:'cross',id:row.id,enabled:desired},'跨会话设置已保存；仍须通过相关性和安全门控。');};
   const mute=el('button',row.muted?'恢复可用':'静音');mute.type='button';
   mute.onclick=()=>operation({action:'mute',id:row.id,enabled:!row.muted},'静音设置已保存');
   if(capabilities.memoryEdit===true)item.append(edit);
   item.append(del);
   if(capabilities.crossSessionMemory===true)item.append(crossLabel);
   item.append(mute);list.append(item);
  }
 }
 function renderLegacy(){
  legacyBox.replaceChildren();
  try{
   legacy=new LocalStore(globalThis.localStorage);const old=legacy.list();
   if(!old.length)return;
   legacyBox.append(el('p','浏览器旧记录（未自动导入，原记录保留）：'));
   for(const row of old){
    const box=el('div');box.append(el('p',(row.title?row.title+'：':'')+row.content));
    const load=el('button','填入表单，逐条确认导入');load.type='button';
    load.onclick=()=>{if(busy)return;reset();$('memory-kind').value='event';$('memory-content').value=row.content;updateCount();status.textContent='请核对是否为本人原话，补充具体线索并同意保存。超过 200 字请自行选取原文，不会自动截断；第三方引语不要作为本人事件导入。';};
    box.append(load);legacyBox.append(box);
   }
  }catch(e){legacyBox.append(el('p',e.message+'；原浏览器数据未改动。'));}
 }
 form.onsubmit=async e=>{
  e.preventDefault();if(busy)return;
  const threadId=window.__MINDTRACE?.threadId;
  const kind=$('memory-kind').value;
  const body={action:'save',id:editing||undefined,expectedItem:editingItem||undefined,threadId,kind,consented:consent.checked,
   text:kind==='event'?$('memory-content').value:preference.selectedOptions[0].textContent,
   cues:kind==='event'?cues.value.split(/[,，]/).map(s=>s.trim()).filter(Boolean):[],preference:kind==='preference'?preference.value:undefined};
  if(await operation(body)){status.textContent=enabled.checked?'已保存并从后端读回。事件引用还需符合授权和当前探索条件。':'已保存并从后端读回。个人记忆使用开关当前关闭。';reset();}
 };
 enabled.onchange=async()=>{const desired=enabled.checked;enabled.checked=!desired;await operation({action:'enabled',enabled:desired},desired?'个人记忆使用已开启，仍按原有门控调用。':'个人记忆使用已关闭。');};
 refresh.onclick=()=>operation({action:'list'},'已读取后端最新记忆');
 window.addEventListener('mindtrace:thread-changed',()=>{operation({action:'list'});});
 $('memory-kind').onchange=kindChange;$('memory-cancel').onclick=()=>{if(!busy)reset();};
 reset();renderLegacy();operation({action:'list'});
 return {list:()=>rows};
}
