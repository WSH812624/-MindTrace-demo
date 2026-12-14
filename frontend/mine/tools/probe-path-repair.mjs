/** Isolated UI fixtures. No model/agent calls, no real user data or service restarts. */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdir,writeFile,mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {launch,sleep} from './cdp.mjs';
const root=new URL('../../',import.meta.url),out=new URL('../.verify/',import.meta.url);
await mkdir(out,{recursive:true});
const dir=await mkdtemp(path.join(tmpdir(),'mindtrace-path-probe-'));
const port=18346,base=`http://127.0.0.1:${port}`;
const child=spawn(process.execPath,['server.mjs',String(port)],{cwd:root,windowsHide:true,stdio:'ignore',env:{...process.env,MT_UI_ENTRY:'/mind.html',MT_BRIDGE_URL:'http://127.0.0.1:18347',MT_MARKS_FILE:path.join(dir,'marks.jsonl')}});
const report={note:'Fresh browser and local UI fixtures; no real agent/model calls',checks:{},errors:[]};
let browser;
const check=async(name,fn)=>{try{await fn();report.checks[name]='PASS';}catch(e){report.checks[name]='FAIL';report.errors.push(name+': '+e.message);}};
try{
 for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok)break;}catch{}await sleep(100);}
 browser=await launch(base+'/',{port:9382,size:'1600,1000'});const {cdp}=browser;
 await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*/api/chat',requestStage:'Request'}]});
 cdp.on(m=>{if(m.method==='Fetch.requestPaused')cdp.send('Fetch.fulfillRequest',{requestId:m.params.requestId,responseCode:200,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify({ok:true,mode:'deterministic',reply:'隔离界面测试回复',speaker:{name:'测试专家',duty:'测试展示'},events:[],streamEventIds:[],contrast:{records:[]}})).toString('base64')}).catch(e=>report.errors.push(e.message));});
 const ev=(s)=>cdp.eval(s,true);
 for(let i=0;i<200;i++){if(await ev('window.__MINDTRACE?.ready'))break;await sleep(200);}
 assert.ok(await ev('window.__MINDTRACE?.ready'),'page ready');
 const lines="window.__mindtrace.network.group.parent.children.filter(o=>o.type==='Line')";
 const slow="document.getElementById('s-speed').value=.2;document.getElementById('s-speed').dispatchEvent(new Event('input'))";
 await check('default-lines-travel-before-target-and-glowing-trail',async()=>{
  await ev(slow);await ev("window.__mindtrace.send('想起小时候，我很焦虑，我制定计划')");await sleep(300);
  assert.equal(await ev(lines+'.length'),2);
  assert.ok(await ev(lines+'.every(l=>l.visible)'));
  assert.ok(await ev("window.__mindtrace.network.pulses.length===1 && document.getElementById('region-hippocampus').classList.contains('active') && !document.getElementById('region-amygdala').classList.contains('active')"));
  for(let i=0;i<30;i++){if(await ev('window.__mindtrace.network.pulses[0]?.trail.some(t=>t.visible)'))break;await sleep(100);}
  assert.ok(await ev('window.__mindtrace.network.pulses[0]?.trail.some(t=>t.visible)'));
  assert.ok(await ev("window.__mindtrace.network.nodes.get('hippocampus').halo.material.opacity>window.__mindtrace.network.nodes.get('amygdala').halo.material.opacity+.2"));
  const shot=await cdp.send('Page.captureScreenshot',{format:'png'});await writeFile(new URL('path-repair.png',out),Buffer.from(shot.data,'base64'));
 });
 await check('switch-off-hides-lines-head-and-trail-and-on-restores',async()=>{
  await ev("document.querySelector('[data-toggle=edges]').click()");
  assert.ok(await ev(lines+'.every(l=>!l.visible)'));
  assert.ok(await ev('window.__mindtrace.network.pulses.every(p=>!p.sprite.visible && p.trail.every(t=>!t.visible))'));
  await ev("document.querySelector('[data-toggle=edges]').click()");assert.ok(await ev(lines+'.every(l=>l.visible)'));
 });
 await check('enable-lines-after-play-started-disabled',async()=>{
  await ev("document.querySelector('[data-toggle=edges]').click();document.getElementById('j-replay').click()");
  assert.equal(await ev(lines+'.length'),2);assert.ok(await ev(lines+'.every(l=>!l.visible)'));
  await ev("document.querySelector('[data-toggle=edges]').click()");assert.ok(await ev(lines+'.every(l=>l.visible)'));
 });
 await check('stop-cancels-arrival-clears-lines-and-pulses',async()=>{
  await ev("document.getElementById('animation-stop').click()");await sleep(300);
  assert.equal(await ev(lines+'.length'),0);assert.equal(await ev('window.__mindtrace.network.pulses.length'),0);
  assert.equal(await ev("document.querySelectorAll('.region.active').length"),0);
 });
 await check('speed-change-controls-both-travel-and-arrival',async()=>{
  await ev("document.getElementById('j-replay').click();document.getElementById('s-speed').value=3;document.getElementById('s-speed').dispatchEvent(new Event('input'))");
  for(let i=0;i<60;i++){if(await ev("document.getElementById('region-dlPFC').classList.contains('active')"))break;await sleep(100);}
  assert.ok(await ev("document.getElementById('region-dlPFC').classList.contains('active')"));assert.equal(await ev('window.__mindtrace.network.pulses.length'),0);
 });
 await check('unknown-input-has-no-fabricated-path-and-speaker-still-displays',async()=>{
  await ev("window.__mindtrace.send('你好，我今天来了')");assert.equal(await ev('window.__mindtrace.path.steps.length'),0);
  assert.ok(await ev("!document.getElementById('journey-empty').hidden"));assert.match(await ev("document.getElementById('messages').textContent"),/测试专家/);
  assert.equal(await ev(lines+'.length'),0);
 });
 await check('halo-control-affects-rendered-size',async()=>{
  const sample=async value=>ev(`document.getElementById('s-spread').value=${value};document.getElementById('s-spread').dispatchEvent(new Event('input'));document.querySelector('#preset-list button').click();true`);
  await ev(slow);await sample(0);await sleep(100);const small=await ev("window.__mindtrace.network.nodes.get('precuneus').halo.scale.x");
  await sample(.2);await sleep(100);const large=await ev("window.__mindtrace.network.nodes.get('precuneus').halo.scale.x");assert.ok(large>small+20);
 });
 await check('new-conversation-cleans-animation-and-mobile-fits',async()=>{
  await ev("document.getElementById('new').click()");assert.equal(await ev(lines+'.length'),0);assert.equal(await ev('window.__mindtrace.network.pulses.length'),0);
  await cdp.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await sleep(200);
  assert.ok(await ev('document.documentElement.scrollWidth<=window.innerWidth+1'));
 });
 await check('all-sixteen-coordinates-use-the-shell-transform-with-no-offset',async()=>{
  assert.ok(await ev('window.__mindtrace.config.nodes.length===16 && window.__mindtrace.config.nodes.every(n=>window.__mindtrace.network.nodes.get(n.id).pos.distanceTo(new (window.__mindtrace.network.nodes.get(n.id).pos.constructor)(...n.position).applyMatrix4(window.__mindtrace.network.matrix))<1e-9)'));
 });
 await check('page-has-no-boot-errors',async()=>assert.deepEqual(await ev('window.__MINDTRACE.errors'),[]));
}catch(e){report.errors.push(e.stack);}
finally{
 browser?.kill();child.kill();await rm(dir,{recursive:true,force:true});
 report.ok=!report.errors.length;await writeFile(new URL('path-repair-report.json',out),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));process.exit(report.ok?0:1);
}
