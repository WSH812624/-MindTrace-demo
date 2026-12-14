import assert from 'node:assert/strict';
import {writeFile,mkdir} from 'node:fs/promises';
import {launch,sleep} from './cdp.mjs';
const base=process.env.MT_TEST_BASE || 'http://127.0.0.1:8135';
const out=new URL('../.verify/',import.meta.url);await mkdir(out,{recursive:true});
const report={url:base,checks:{},errors:[],note:'UI-only checks; custom-memory fixtures use a fresh isolated browser profile; no chat requests or real user data'};
const requests=[];
const {cdp,kill}=await launch(base+'/',{port:9364,size:'1500,1000'});
const ev=async expression=>{const r=await cdp.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result?.value;};
async function ready(){for(let i=0;i<150;i++){if(await ev('window.__MINDTRACE?.ready'))return;await sleep(400);}throw new Error('page not ready');}
async function check(name,fn){try{await fn();report.checks[name]='PASS';}catch(e){report.checks[name]='FAIL';report.errors.push(name+': '+e.message);}}
async function navigate(url){await cdp.send('Page.navigate',{url});await sleep(300);await ready();}
try{
 await cdp.send('Runtime.enable');await cdp.send('Page.enable');await cdp.send('Network.enable');
 cdp.on(m=>{if(m.method==='Network.requestWillBeSent')requests.push(m.params.request.url);});await ready();
 await check('root-is-anatomy-with-16-regions',async()=>{assert.equal(await ev('window.__MINDTRACE.mode'),'anatomy');assert.equal(await ev("document.querySelectorAll('.region').length"),16);});
 await check('cognitive-view-switch-removed',async()=>assert.equal(await ev("document.getElementById('view-mode')"),null));
 await check('all-three-anatomical-presets-retained',async()=>assert.deepEqual(await ev("Array.from(document.querySelectorAll('#preset-list button'),b=>b.textContent)"),['自我与意义','想起了从前','情绪与身体']));
 await check('preset-replay-and-stop-work',async()=>{
  await ev("document.querySelector('#preset-list button').click()");
  const ids=await ev('window.__mindtrace.path.steps.map(s=>s.id)');assert.deepEqual(ids,['precuneus','vmPFC','dlPFC','broca']);
  await ev("document.getElementById('j-replay').click()");assert.deepEqual(await ev('window.__mindtrace.path.steps.map(s=>s.id)'),ids);
  await ev("document.getElementById('animation-stop').click()");await sleep(150);assert.ok(await ev('Array.from(window.__mindtrace.network.nodes.values()).every(n=>n.activity===0)'));
 });
 await check('history-cases-and-group-filter-are-not-exposed-or-fetched',async()=>{
  assert.ok(await ev("['trace-group','trace-list','trace-count'].every(id=>document.getElementById(id)===null)"));
  assert.ok(!requests.some(url=>url.includes('/api/mine/traces')));
 });
 await check('custom-memory-add-edit-cancel-and-safe-text',async()=>{
  await ev("document.querySelector('#custom-memory-panel summary').click();document.getElementById('memory-kind').value='event';document.getElementById('memory-title').value='测试事件';document.getElementById('memory-content').value='这是隔离浏览器中的测试事件';document.getElementById('memory-form').requestSubmit()");
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),1);
  await ev("document.getElementById('memory-kind').value='quote';document.getElementById('memory-title').value='测试原话';document.getElementById('memory-content').value='<img src=x onerror=window.__memoryXss=1>';document.getElementById('memory-form').requestSubmit()");
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),2);
  assert.equal(await ev("document.querySelectorAll('#memory-list img').length"),0);
  assert.equal(await ev('window.__memoryXss || 0'),0);
  await ev("document.querySelector('#memory-list [data-action=edit]').click();document.getElementById('memory-content').value='修改后的测试原话';document.getElementById('memory-form').requestSubmit()");
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),2);
  assert.match(await ev("document.getElementById('memory-list').textContent"),/修改后的测试原话/);
  await ev("document.querySelector('#memory-list [data-action=edit]').click();document.getElementById('memory-content').value='不应保存的修改';document.getElementById('memory-cancel').click()");
  assert.doesNotMatch(await ev("document.getElementById('memory-list').textContent"),/不应保存/);
 });
 await check('custom-memory-survives-reload-and-new-conversation',async()=>{
  await cdp.send('Page.reload');await sleep(400);await ready();
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),2);
  await ev("document.getElementById('new').click()");
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),2);
  assert.match(await ev("document.querySelector('#custom-memory-panel .memory-hint').textContent"),/暂未接入智能体/);
 });
 await check('custom-memory-delete-persists',async()=>{
  await ev("document.querySelector('#memory-list [data-action=delete]').click()");
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),1);
  await cdp.send('Page.reload');await sleep(400);await ready();
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),1);
  await ev("document.querySelector('#memory-list [data-action=delete]').click()");
  assert.equal(await ev("document.querySelectorAll('.memory-card').length"),0);
 });
 await check('notes-dialog-keeps-16-anatomical-choices',async()=>{await ev("document.getElementById('open-note').click()");assert.equal(await ev("document.getElementById('note-node').options.length"),16);await ev("document.getElementById('note-cancel').click()");});
 await check('old-cognitive-query-cannot-open-cognitive-view',async()=>{await navigate(base+'/?view=user');assert.equal(await ev('window.__MINDTRACE.mode'),'anatomy');assert.equal(await ev("document.querySelectorAll('.region').length"),16);});
 await check('old-engineering-page-leads-to-retained-page',async()=>{await navigate(base+'/mine/index.html?config=./config/user-mind.json');assert.equal(await ev('location.pathname'),'/');assert.equal(await ev('window.__MINDTRACE.mode'),'anatomy');});
 await check('mobile-no-horizontal-overflow',async()=>{await cdp.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await sleep(300);assert.ok(await ev('document.documentElement.scrollWidth<=window.innerWidth+1'));await ev("document.body.classList.add('review-open');document.getElementById('custom-memory-panel').open=true");assert.ok(await ev("document.getElementById('memory-content').getBoundingClientRect().width>150"));assert.ok(await ev("document.getElementById('memory-content').getBoundingClientRect().right<=window.innerWidth"));});
 await check('page-ready-without-errors',async()=>assert.deepEqual(await ev('window.__MINDTRACE.errors'),[]));
}catch(e){report.errors.push(e.message);}
finally{kill();report.ok=report.errors.length===0;await writeFile(new URL('anatomy-only-report.json',out),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));process.exit(report.ok?0:1);}
