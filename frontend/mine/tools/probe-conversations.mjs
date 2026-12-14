/** UI conversation fixtures only: intercepted chat replies, no agent/model execution. */
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {launch,sleep} from './cdp.mjs';
const out=new URL('../.verify/',import.meta.url);await mkdir(out,{recursive:true});
const report={checks:{},errors:[],note:'Isolated browser, intercepted UI chat fixtures; no real model or user data'};
const {cdp,kill}=await launch('http://127.0.0.1:8135/',{port:9367,size:'1500,1000'});
const requests=[];let held=null;
const ev=async expression=>{const r=await cdp.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result?.value;};
async function reply(id,text){await cdp.send('Fetch.fulfillRequest',{requestId:id,responseCode:200,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify({ok:true,mode:'deterministic',reply:'界面测试回复：'+text,events:[],streamEventIds:[],contrast:{records:[]}})).toString('base64')});}
async function ready(){for(let i=0;i<150;i++){if(await ev('window.__MINDTRACE?.ready'))return;await sleep(400);}throw new Error('page not ready');}
async function check(name,fn){try{await fn();report.checks[name]='PASS';}catch(e){report.checks[name]='FAIL';report.errors.push(name+': '+e.message);}}
let first,second;
try{
 await cdp.send('Runtime.enable');await cdp.send('Page.enable');
 cdp.on(m=>{if(m.method==='Fetch.requestPaused'){
  const body=JSON.parse(m.params.request.postData);requests.push(body);
  if(body.text==='等待测试')held=m.params.requestId;else reply(m.params.requestId,body.text).catch(e=>report.errors.push(e.message));
 }});
 await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*/api/chat',requestStage:'Request'}]});await ready();
 await check('requested-label-and-duplicate-rotation-button-removed',async()=>{
  assert.doesNotMatch(await ev('document.body.innerText'),/沿用原工程 RAS 代表坐标|分区待复核/);
  assert.equal(await ev("document.getElementById('rotate')"),null);
  assert.ok(await ev("!!document.querySelector('[data-toggle=rotate]')"));
  assert.equal(await ev("document.getElementById('conversation-select').nextElementSibling.id"),'new');
 });
 await check('new-dialog-is-listed-and-titled-from-first-message',async()=>{
  first=await ev('window.__MINDTRACE.threadId');await ev("window.__mindtrace.send('第一段测试对话')");
  assert.match(await ev("document.getElementById('conversation-select').selectedOptions[0].textContent"),/第一段测试对话/);
  await ev("document.getElementById('input').value='尚未发送的草稿';document.getElementById('input').dispatchEvent(new Event('input'));document.getElementById('new').click()");
  second=await ev('window.__MINDTRACE.threadId');assert.notEqual(first,second);
  await ev("window.__mindtrace.send('第二段测试对话')");
  assert.equal(await ev("document.getElementById('conversation-select').options.length"),2);
 });
 await check('switch-restores-messages-draft-and-original-thread',async()=>{
  await ev(`document.getElementById('conversation-select').value=${JSON.stringify(first)};document.getElementById('conversation-select').dispatchEvent(new Event('change'))`);
  const text=await ev("document.getElementById('messages').textContent");assert.match(text,/第一段测试对话/);assert.doesNotMatch(text,/第二段测试对话/);
  assert.equal(await ev("document.getElementById('input').value"),'尚未发送的草稿');
  assert.equal(await ev('window.__MINDTRACE.threadId'),first);
  await ev("window.__mindtrace.send('继续第一段测试对话')");assert.equal(requests.at(-1).threadId,first);
 });
 await check('reload-restores-active-history-and-other-dialog',async()=>{
  await cdp.send('Page.reload');await sleep(400);await ready();
  assert.equal(await ev('window.__MINDTRACE.threadId'),first);
  assert.match(await ev("document.getElementById('messages').textContent"),/继续第一段测试对话/);
  await ev(`document.getElementById('conversation-select').value=${JSON.stringify(second)};document.getElementById('conversation-select').dispatchEvent(new Event('change'))`);
  assert.match(await ev("document.getElementById('messages').textContent"),/第二段测试对话/);
  assert.doesNotMatch(await ev("document.getElementById('messages').textContent"),/第一段测试对话/);
 });
 await check('pending-reply-locks-conversation-switch',async()=>{
  await ev("window.__pending=window.__mindtrace.send('等待测试');true");
  for(let i=0;i<50&&!held;i++)await sleep(100);
  assert.ok(held);assert.ok(await ev("document.getElementById('conversation-select').disabled && document.getElementById('new').disabled"));
  await ev(`document.getElementById('conversation-select').value=${JSON.stringify(first)};document.getElementById('conversation-select').dispatchEvent(new Event('change'))`);
  assert.equal(await ev('window.__MINDTRACE.threadId'),second);
  await reply(held,'等待测试');held=null;await ev('window.__pending');
 });
 await check('HTML-history-is-safe-after-reload',async()=>{
  await ev("window.__mindtrace.send('<img src=x onerror=window.__historyXss=1>')");
  await cdp.send('Page.reload');await sleep(400);await ready();
  assert.equal(await ev('window.__historyXss || 0'),0);assert.equal(await ev("document.querySelectorAll('#messages img').length"),0);
 });
 const shot=await cdp.send('Page.captureScreenshot',{format:'png'});await writeFile(new URL('conversation-picker.png',out),Buffer.from(shot.data,'base64'));
 await check('mobile-picker-and-new-button-fit',async()=>{
  await cdp.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await sleep(300);
  assert.ok(await ev('document.documentElement.scrollWidth<=window.innerWidth+1'));
  assert.ok(await ev("document.getElementById('conversation-select').getBoundingClientRect().right<=window.innerWidth"));
  assert.ok(await ev("document.getElementById('new').getBoundingClientRect().right<=window.innerWidth"));
 });
 await check('no-page-errors',async()=>assert.deepEqual(await ev('window.__MINDTRACE.errors'),[]));
}catch(e){report.errors.push(e.message);}
finally{if(held)await reply(held,'结束测试').catch(()=>{});kill();report.ok=report.errors.length===0;await writeFile(new URL('conversations-report.json',out),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));process.exit(report.ok?0:1);}
