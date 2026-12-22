import * as THREE from 'three';
import {Scene3D} from './mine/js/scene3d.js';
import {NetworkView} from './mine/js/network.js';
import {EventBridge} from './mine/js/bridge.js';
import {publicReply} from './mine/js/evidence.js';
import {turnIllustration} from './shared/turn-illustration.mjs';
import {formatLayerStatus, formatCompanionStatus, formatRuntimeMode, layerStateOf} from './shared/progress-status.mjs';
import {buildVisualPath} from './shared/semantic-lighting.mjs';
import {PathTimeline} from './mine/js/path-timeline.js';
import {ReviewPanel} from './mine/js/review-panel.js';
import {bindCustomMemories} from './mine/js/custom-memory.js';
import {classifyChatSubmission} from './shared/chat-submission.mjs';
import {ConversationStore} from './mine/js/conversations.js';
const $=id=>document.getElementById(id);
const params=new URLSearchParams(location.search);
let scene,network,config,review,eventBridge,lastPath,lastReply='',currentText='',runId=null;
let pathLines=[],timeline,busy=false,bootReady=false,rotation=false,threadId=crypto.randomUUID(),observed=[];
let speed=1,decay=.965,edgesVisible=true;
const activity=new Map();
let personalNotes={};
let conversations=null,historyAvailable=false;
let draftTimer=null, previousSpeaker=null;
const welcomeTemplate=document.querySelector('.welcome')?.cloneNode(true);
const diag=window.__MINDTRACE={ready:false,errors:[],mode:'anatomy',threadId};
bindCustomMemories();
function conversationError(error){$('conversation-feedback').textContent=error.message;$('conversation-feedback').hidden=false;}
function renderConversationPicker(){
    const picker=$('conversation-select');picker.replaceChildren();
    try{
        for(const row of conversations.list()){
            const option=document.createElement('option');option.value=row.id;
            option.textContent=row.title==='新对话' ? '新对话 · '+new Date(row.createdAt).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}) : row.title;
            picker.append(option);
        }
        picker.value=threadId;
    }catch(e){conversationError(e);const option=document.createElement('option');option.value=threadId;option.textContent='当前对话（未保存）';picker.append(option);}
}
function persistConversation(){
    clearTimeout(draftTimer);
    if(!historyAvailable)return false;
    try{conversations.snapshot(threadId,{draft:$('input').value,question:currentText,reply:lastReply,path:lastPath,notes:personalNotes,contrast:review.currentContrast || null,source:$('data-source').textContent.replace(/^(历史对话记录 · )+/,''),proof:$('event-proof').textContent,runId});return true;}
    catch(e){conversationError(e);return false;}
}
const layerNames = ['行为','情境','感受','念头','规则','根源'];
let progressRequest = 0;
async function syncProgress(clearFirst = true) {
    const request = ++progressRequest, selected = threadId;
    const list = $('confirmed-layers'), status = $('layer-status'), companion = $('companion-status');
    if (clearFirst || !list.children.length) {
        list.replaceChildren();
        status.textContent = '正在读取对话卷宗…';
    }
    try {
        const response = await fetch('/api/mine/progress?threadId='+encodeURIComponent(selected), {cache:'no-store',signal:AbortSignal.timeout(8000)});
        const data = await response.json();
        if (request !== progressRequest || selected !== threadId) return;
        if (!response.ok || !data.ok || data.threadId !== selected || data.layers?.length !== 6) throw new Error();
        const stateText = {confirmed:'已确认', cue:'已留存线索·待核对', overturned:'已纠正·未确认', unseen:'未聊到'};
        const items = data.layers.map((row,i) => {
            if (row.id !== 'L'+(i+1) || typeof row.confirmed !== 'boolean') throw new Error();
            const st = layerStateOf(row, data);
            const item = document.createElement('li');
            item.dataset.confirmed = String(row.confirmed);
            item.dataset.state = st;
            item.textContent = layerNames[i];
            const description = !row.confirmed && data.deferredLayers?.includes(row.id)
                ? '材料不足（尚未确认）' : (stateText[st] || '未确认');
            item.setAttribute('aria-label',layerNames[i]+description);
            item.title = description;
            return item;
        });
        list.replaceChildren(...items);
        const explored = data.layers.findIndex(row => row.id === data.explorationCurrent);
        status.textContent = formatLayerStatus(data, layerNames)
            + (explored >= 0 && data.explorationCurrent !== data.current ? `｜探索线索已到：${layerNames[explored]}（不代表已确认）` : '');
        if (companion) companion.textContent = formatCompanionStatus(data);
    } catch {
        if (request === progressRequest) {
            status.textContent = '卷宗暂时无法读取，确认进度未知。';
            if (companion) companion.textContent = '暂时无法读取卷宗状态';
        }
    }
}
const progressDrawer = $('progress-drawer');
const viewModeToggle = $('view-mode-toggle');
if (progressDrawer && viewModeToggle) {
    const syncDrawerLabel = () => {
        viewModeToggle.textContent = progressDrawer.open ? '收起卷宗（陪伴视图）' : '展开卷宗详情';
        viewModeToggle.setAttribute('aria-expanded', String(progressDrawer.open));
    };
    viewModeToggle.onclick = () => { progressDrawer.open = !progressDrawer.open; syncDrawerLabel(); };
    progressDrawer.addEventListener('toggle', syncDrawerLabel);
    syncDrawerLabel();
}
const PROGRESS_SYNC_KEY = 'mindtrace.progress.sync.v1';
const progressChannel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('mindtrace.progress.v1') : null;
let progressSyncTimer = null;
function scheduleProgressSync() {
    clearTimeout(progressSyncTimer);
    progressSyncTimer = setTimeout(() => { if (!busy) syncProgress(false); }, 120);
}
function notifyProgressChanged(tid) {
    const payload = { threadId: tid, ts: Date.now() };
    try { progressChannel?.postMessage(payload); } catch {}
    try { globalThis.localStorage?.setItem(PROGRESS_SYNC_KEY, JSON.stringify(payload)); } catch {}
}
if (progressChannel) {
    progressChannel.onmessage = e => {
        if (e?.data?.threadId === threadId && !busy) scheduleProgressSync();
    };
}
window.addEventListener('storage', e => {
    if (e.key !== PROGRESS_SYNC_KEY || !e.newValue) return;
    try {
        const msg = JSON.parse(e.newValue);
        if (msg?.threadId === threadId && !busy) scheduleProgressSync();
    } catch {}
});
window.addEventListener('pageshow',e=>{if(e.persisted)syncProgress();});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)syncProgress();});

function restoreConversation(row){
    stopAnimation();review.reset();$('messages').replaceChildren();
    threadId=row.id;diag.threadId=threadId;syncProgress();runId=typeof row.runId==='string'?row.runId:null;observed=[];
    currentText=typeof row.question==='string'?row.question:'';lastReply=typeof row.reply==='string'?row.reply:'';
    personalNotes=row.notes && typeof row.notes==='object' && !Array.isArray(row.notes) ? row.notes : {};
    lastPath=row.path && typeof row.path.source==='string' && Array.isArray(row.path.steps) && row.path.steps.every(s=>s && config.nodes.some(n=>n.id===s.id) && typeof s.reason==='string') ? row.path : null;
    $('input').value=typeof row.draft==='string'?row.draft:'';
    previousSpeaker=null;
    for(const m of row.messages)message(m.role,m.text,m.error,false,m.speaker);
    if(!row.messages.length && welcomeTemplate)$('messages').append(welcomeTemplate.cloneNode(true));
    if(lastPath)review.showPath({...lastPath,source:'历史记录 · '+lastPath.source});
    review.contrast(row.contrast || null);
    $('data-source').textContent=row.messages.length ? '历史对话记录 · '+(row.source || '解剖示意') : '解剖示意 · 路径为解释性推测，非测量';
    $('event-proof').textContent=typeof row.proof==='string'?row.proof:'';
    $('status').textContent=row.messages.length?'已恢复所选对话':'新对话已开始';
    connectEvents();renderConversationPicker();
    window.dispatchEvent(new CustomEvent('mindtrace:thread-changed',{detail:{threadId}}));
    if(!row.contrast){fetch('/api/mine/contrast?threadId='+encodeURIComponent(threadId),{cache:'no-store',signal:AbortSignal.timeout(5000)}).then(r=>r.ok?r.json():null).then(d=>{if(d?.ok&&d.records?.length&&threadId===row.id)review.contrast(d);}).catch(()=>{});}
}
function message(role,text,error=false,persist=true,speaker=null) {
    document.querySelector('.welcome')?.remove();
    const article=document.createElement('article');article.className='message '+role+(error?' error':'');
    const label=document.createElement('small');label.textContent=role==='user'?'你':'来路';
    if(role==='assistant' && speaker && typeof speaker.name==='string' && typeof speaker.duty==='string'){
        const handoff=previousSpeaker && previousSpeaker!==speaker.name ? previousSpeaker+' → ' : '';
        label.textContent=handoff+speaker.name+' · '+speaker.duty+'（AI）';
        if(typeof speaker.support==='string')label.textContent+=' · '+speaker.support+'协助选取建议';
        previousSpeaker=speaker.name;
    }
    const bubble=document.createElement('div');bubble.className='bubble';bubble.textContent=text;
    article.append(label,bubble);$('messages').append(article);article.scrollIntoView({block:'end',behavior:'smooth'});
    if(persist && historyAvailable){try{conversations.append(threadId,role,text,error,speaker);renderConversationPicker();}catch(e){conversationError(e);}}
    return article;
}
function stopAnimation() {
    timeline?.stop();activity.clear();
    if(scene?.scene){pathLines.forEach(line=>{scene.scene.remove(line);line.geometry.dispose();line.material.dispose();});}
    pathLines=[];
    document.querySelectorAll('.region.active,.journey .active').forEach(e=>e.classList.remove('active'));
    network?.clearPulses();
}
function play(path) {
    if(busy)return;
    stopAnimation();lastPath=path;
    $('data-source').textContent=(path.runtime ? path.runtime+' · ' : '')+path.source+(path.steps.length>1 ? ' · 连线仅为展示顺序' : '');
    if(scene && network){
        for(let i=1;i<path.steps.length;i++) {
            const a=network.nodes.get(path.steps[i-1].id),b=network.nodes.get(path.steps[i].id);if(!a||!b)continue;
            const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints([a.pos,b.pos]),new THREE.LineBasicMaterial({color:0x6ad8f0,transparent:true,opacity:.3,depthTest:false}));
            line.visible=edgesVisible;scene.scene.add(line);pathLines.push(line);
        }
    }
    review.showPath(path);
    timeline.play(path.steps);
}
function onEvent(raw) {
    if(raw.type==='question'){
        if(busy || !runId){runId=raw.runId;diag.runId=runId;}
        return;
    }
    if(raw.threadId===threadId && (raw.type==='event' || raw.type==='state') && !busy){
        scheduleProgressSync();
    }
    if(raw.type!=='event' || raw.runId!==runId)return;
    observed.push(raw);
    // Bridge events are transport evidence only; anatomical paths stay explicit conceptual illustrations.

}
function connectEvents() {
    eventBridge?.disconnect();
    eventBridge=new EventBridge(onEvent,state=>{
        diag.stream=state;
        $('bridge-state').textContent=state==='connected'?'真实事件通道已连接':state==='polling'?'事件轮询中':state==='gap'?'缓存不完整，请重新开始本轮':'事件连接：'+state;
    },{threadId});eventBridge.connect();
}
async function send(text) {
    text=String(text||'').trim();if(busy || !text || !bootReady)return;
    busy=true;$('send').disabled=true;$('new').disabled=true;$('conversation-select').disabled=true;
    const previousRun=runId, previousObserved=observed, draft=$('input').value;
    const userBubble=message('user',text,false,false);
    let accepted=false;
    observed=[];runId=null;$('input').value='';$('status').textContent='正在处理…';
    try {
        const response=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({text,threadId}),signal:AbortSignal.timeout(160000)});
        const result=await response.json();
        const outcome=classifyChatSubmission(response.status,result);
        if(outcome==='draft'){
            userBubble.remove();runId=previousRun;observed=previousObserved;
            if(!$('input').value)$('input').value=draft || text;
            $('status').textContent=(result.error || '未发送')+'。草稿已保留。';
            return;
        }
        if((response.status===503 || response.status===502) && $('reset-conn')){
            $('reset-conn').hidden=false;
            if($('settings'))$('settings').open=true;
            if($('key-feedback'))$('key-feedback').textContent=result.error || '连接超时或中断，请点击「恢复连接」后重试。';
        }
        if(outcome!=='accepted')throw new Error('暂未收到本轮结果');
        accepted=true;
        if(historyAvailable){try{conversations.append(threadId,'user',text);}catch(e){conversationError(e);}}
        review.beginTurn();stopAnimation();lastPath=null;currentText=text;lastReply='';
        $('journey').replaceChildren();$('journey-empty').hidden=false;
        lastReply=publicReply(result.reply,result.publicInfo===true);message('assistant',lastReply || '本轮没有回复正文。',false,true,result.speaker ? {...result.speaker,support:result.contributor} : null);
        const mode=formatRuntimeMode(result);
        const visual=buildVisualPath(text, result.visualHints);
        busy=false;play({...visual,runtime:mode});busy=true;
        $('status').textContent=visual.suppressedReason ? mode : '已收到回复 · 概念示意已更新';
        $('event-proof').textContent='回复已收到，正在核对事件通道；脑图为本地近似示意。';
        const expected=result.streamEventIds || [],deadline=Date.now()+6000;
        while(expected.some(id=>!eventBridge.seen.has(id)) && Date.now()<deadline)await new Promise(r=>setTimeout(r,100));
        const received=expected.filter(id=>eventBridge.seen.has(id)).length;
        diag.proof={expected:expected.length,received};diag.backendMode=result.mode;
        $('event-proof').textContent='事件通道收到 '+received+'/'+expected.length+' 条；内部站点和无证据内容不展示。';
        if(received!==expected.length || (result.events||[]).some(e=>e.delivered===false))$('event-proof').textContent+=' 事件传输不完整。';
        $('status').textContent=result.state?.status==='aborted'?'已暂停溯源，先照顾当下':mode;
        review.contrast(result.contrast);
    }catch{
        if(accepted){$('status').textContent='本轮已发送，网页显示未完成，请查看卷宗。';return;}
        userBubble.remove();runId=previousRun;observed=previousObserved;
        if(!$('input').value)$('input').value=draft || text;
        $('status').textContent=($('reset-conn') && !$('reset-conn').hidden)
            ? '连接超时或中断，请在左下角「模型设置」点击「恢复连接」后重试（草稿已保留）。'
            : '未收到完整结果，服务端可能已处理。草稿已保留，请先查看卷宗再决定是否重发。';
        diag.lastError='chat_response_unconfirmed';
    }finally{busy=false;syncProgress(false);notifyProgressChanged(threadId);persistConversation();$('send').disabled=false;$('new').disabled=false;$('conversation-select').disabled=!historyAvailable;renderConversationPicker();}
}
$('chat').onsubmit=e=>{e.preventDefault();send($('input').value);};
$('input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send($('input').value);}};
$('messages').addEventListener('click',e=>{if(e.target.closest('#example'))send(e.target.closest('#example').textContent);});
$('new').onclick=()=>{
    if(busy)return;
    if(!historyAvailable){
        stopAnimation();review.reset();$('messages').replaceChildren();
        threadId=crypto.randomUUID();diag.threadId=threadId;runId=null;observed=[];currentText='';lastReply='';lastPath=null;personalNotes={};previousSpeaker=null;$('input').value='';
        if(welcomeTemplate)$('messages').append(welcomeTemplate.cloneNode(true));
        syncProgress();connectEvents();$('status').textContent='新对话已开始（未启用浏览器历史存储）';
        window.dispatchEvent(new CustomEvent('mindtrace:thread-changed',{detail:{threadId}}));
        return;
    }
    if(!persistConversation())return;
    try{restoreConversation(conversations.create());message('assistant','新对话已开始。此刻，你想聊些什么？');persistConversation();}catch(e){conversationError(e);}
};
$('conversation-select').onchange=()=>{
    const next=$('conversation-select').value;
    if(busy || !persistConversation()){$('conversation-select').value=threadId;return;}
    try{restoreConversation(conversations.select(next));}catch(e){conversationError(e);$('conversation-select').value=threadId;}
};
$('input').addEventListener('input',()=>{clearTimeout(draftTimer);if(historyAvailable)draftTimer=setTimeout(persistConversation,300);});
$('reset').onclick=()=>scene?.resetView();
$('report-export').onclick=()=>{
    const activeRow = historyAvailable ? conversations?.list().find(c=>c.id===threadId) : null;
    const dialogLines = activeRow?.messages?.length
        ? activeRow.messages.map(m => (m.role==='user' ? '### 你' : '### 来路') + '\n' + m.text)
        : [...document.querySelectorAll('#messages .message')].map(el => '### ' + (el.querySelector('small')?.textContent || '') + '\n' + (el.querySelector('.bubble')?.textContent || ''));
    const text=['# 来路 MindTrace · 本次对话记录','来源：'+$('data-source').textContent,'',
        '## 对话全文', ...(dialogLines.length ? dialogLines : ['（本会话暂无对话内容）']),
        '','## 最近展示站点',...(lastPath?.steps || []).map((s,i)=>(i+1)+'. '+(config.nodes.find(n=>n.id===s.id)?.label||s.id)+' · '+(s.provenance||lastPath.source)+'\n'+s.reason),
        '','## 个人笔记（不代表后端确认）',...Object.entries(personalNotes).map(([node,note])=>(config.nodes.find(n=>n.id===node)?.label||node)+'：'+note),
        '','未出现的部分留空；未确认映射不作为事实；解剖示意不代表脑测量。'].join('\n');
    const url=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));
    const a=document.createElement('a');a.href=url;a.download='MindTrace-本次记录.md';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};
async function settings(clear=false) {
    const response=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:clear?'':$('api-key').value,url:$('api-url').value,model:$('model').value})});
    const result=await response.json();if(!response.ok)throw new Error(result.error);
    $('api-key').value='';$('key-status').textContent=result.hasKey?'已配置':'未配置';
    $('key-feedback').textContent=result.hasKey?'已应用，下一轮连接模型。':'已清除，需重新填写 Kimi Key 才能继续对话。';
}
$('key-form').onsubmit=async e=>{e.preventDefault();try{await settings();}catch(e){$('key-feedback').textContent=e.message;}};
$('clear-key').onclick=async()=>{try{await settings(true);}catch(e){$('key-feedback').textContent=e.message;}};
if($('reset-conn'))$('reset-conn').onclick=async()=>{try{const r=await fetch('/api/reset-quarantine',{method:'POST'});const d=await r.json();if(!r.ok||!d.ok)throw new Error(d.error||'恢复失败');$('reset-conn').hidden=true;$('key-feedback').textContent='已恢复连接，可继续对话。';$('status').textContent='已恢复连接';}catch(e){$('key-feedback').textContent=e.message;}};
$('open-note').onclick=()=>{
    const node=lastPath?.steps.at(-1)?.id || config.nodes[0].id;
    $('note-node').value=node;$('note-text').value=personalNotes[node] || '';$('note-status').textContent='';$('note-dialog').showModal();
};
$('note-node').onchange=()=>{$('note-text').value=personalNotes[$('note-node').value] || '';};
$('note-cancel').onclick=()=>$('note-dialog').close();
$('note-form').onsubmit=async e=>{
    e.preventDefault();const node=$('note-node').value,text=$('note-text').value.trim(),noteThread=threadId;if(!text)return;
    try {
        const response=await fetch('/api/mine/mark',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({threadId,runId,node,text})});
        const out=await response.json();if(!response.ok || !out.ok)throw new Error(out.error || '保存失败');
        if(noteThread===threadId){personalNotes[node]=text;persistConversation();$('note-status').textContent='笔记已保存，不代表后端确认。';}
        else if(historyAvailable){const old=conversations.list().find(c=>c.id===noteThread);if(old)conversations.snapshot(noteThread,{notes:{...old.notes,[node]:text}});}
    }catch(e){$('note-status').textContent=e.message;}
};
async function boot() {
    config=await fetch('/mine/config/brain-anatomy.json').then(r=>r.json());
    config.nodes.forEach(n=>{n.label=n.label.replaceAll(' ','');});
    config.edges=[];
    for(const node of config.nodes){const option=document.createElement('option');option.value=node.id;option.textContent=node.label;$('note-node').append(option);}
    document.querySelector('.aside-title').textContent='脑区图谱 · 示意';
    document.querySelector('aside>p').textContent='点击查看空间位置，非测量';
    $('data-source').textContent='解剖示意 · 路径为解释性推测，非测量';
    let webglNotice='';
    try {
        scene=new Scene3D($('viewport'));
        scene.onContextChange=state=>{$('status').textContent=state==='lost'?'3D 渲染上下文已中断（纯文字对话仍正常）':'3D 渲染上下文已恢复';};
        const shell=await scene.loadShell((p,text)=>$('status').textContent=text);
        network=new NetworkView(scene.scene,config,shell.matrix);network.setEdgesVisible(edgesVisible);
        network.glowSpread=Number($('s-spread').value);
        network.nodes.forEach(n=>{n.core.geometry=n.core.geometry.clone();n.core.geometry.scale(.48,.48,.48);});
    } catch (err) {
        scene=null;network=null;diag.errors.push('webgl_fallback: '+err.message);
        webglNotice='3D 脑图暂不可用（文字对话与卷宗正常）';
        $('viewport').textContent='';
        const fallback=document.createElement('div');
        fallback.style.cssText='padding:24px;color:#8aa7b7;font-size:12px;text-align:center;';
        fallback.textContent=webglNotice;
        $('viewport').append(fallback);
    }
    timeline=new PathTimeline({
        activate:index=>{const step=lastPath.steps[index];$('region-'+step.id)?.classList.add('active');review.highlight(index);activity.set(step.id, typeof step.intensity==='number' ? step.intensity : 0.7);},
        travel:(from,to,duration)=>network?.spawnPulse(from,to,.8,duration)
    });
    review=new ReviewPanel(config,{
        play,replay:()=>lastPath&&play({...lastPath,source:'本次记录重播'}),stop:stopAnimation,
        parameter:(name,value)=>{if(name==='decay')decay=value;if(name==='spread'&&network)network.glowSpread=value;if(name==='speed')speed=value;if(name==='blum'&&scene)scene.setBloom(value);},
        toggle:(name,on)=>{if(name==='shell'&&scene)scene.setShellVisible(on);if(name==='edges'){edgesVisible=on;pathLines.forEach(l=>l.visible=on);network?.setEdgesVisible(on);}if(name==='labels'&&network)network.setLabelsVisible(on);if(name==='rotate'&&scene){rotation=on;scene.setAutoRotate(on);}}
    });
    document.querySelector('[data-toggle=dev]').hidden=params.get('debug')!=='1';
    config.nodes.forEach(node=>{
        const button=document.createElement('button');button.className='region';button.id='region-'+node.id;button.style.setProperty('--color',node.color);
        const dot=document.createElement('i'),label=document.createElement('span'),side=document.createElement('em');label.textContent=node.label;
        side.textContent=node.position[0]<0?'左侧':'右侧';
        button.append(dot,label,side);$('regions').append(button);
        button.onclick=()=>play({source:'脑区定位示意',note:'单点定位，不表示该脑区当前激活。',steps:[{id:node.id,reason:node.anchor.basis+'；此锚点为继承的示意位置，尚未认证毫米精度。'}]});
    });
    const state=await fetch('/api/settings').then(r=>r.json());$('key-status').textContent=state.hasKey?'已配置':'未配置';$('api-url').value=state.url;$('model').value=state.model;
    try{conversations=new ConversationStore(globalThis.localStorage);const current=conversations.current();historyAvailable=true;restoreConversation(current);}catch(e){conversationError(e);syncProgress();connectEvents();renderConversationPicker();}
    $('conversation-select').disabled=!historyAvailable;$('send').disabled=false;$('new').disabled=false;
    bootReady=true;
    if(webglNotice)$('status').textContent=webglNotice;
    else if(!$('messages').querySelector('.message'))$('status').textContent=state.hasKey?'模型已配置 · 等待输入':'未配置 Key · 请在左下角「模型设置」填写 Kimi Key';
    diag.ready=true;
    let previous=performance.now();
    function frame(now){const dt=Math.min((now-previous)/1000,.05);previous=now;if(!document.hidden){timeline?.update(dt*speed);if(scene&&network){activity.forEach((v,k)=>activity.set(k,Math.max(.35,v*Math.pow(decay,dt*60*speed))));network.update(dt*speed);network.applyActivity({get:id=>activity.get(id)||0});scene.render();}}requestAnimationFrame(frame);}requestAnimationFrame(frame);
    window.__mindtrace={send,diag,get notes(){return {...personalNotes};},get path(){return lastPath;},get busy(){return busy;},get bridge(){return eventBridge;},get network(){return network;},get config(){return config;},get reply(){return lastReply;}};
}
window.addEventListener('pagehide',()=>{if(historyAvailable)persistConversation();eventBridge?.disconnect();stopAnimation();});
boot().catch(e=>{diag.errors.push(e.message);$('status').textContent='载入失败 · '+e.message;});
