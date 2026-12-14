/** Real local deterministic Bridge E2E. Extra injected events are explicit test fixtures. */
import assert from 'node:assert/strict';
import { writeFile, mkdir } from 'node:fs/promises';
import { launch, sleep } from './cdp.mjs';
const root=new URL('../.verify/',import.meta.url);
await mkdir(root,{recursive:true});
const base=process.env.MT_TEST_BASE || 'http://127.0.0.1:8134';
const report={date:'2026-11-27',backend:'real Python deterministic; no model call',checks:{},errors:[]};
const {cdp,kill}=await launch(base+'/mine/',{port:9355,size:'1500,1000'});
const ev=async expression=>{const r=await cdp.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result?.value;};
async function check(name,fn){try {await fn();report.checks[name]='PASS';}catch(e){report.checks[name]='FAIL';report.errors.push(name+': '+e.message);}}
async function shot(name){const r=await cdp.send('Page.captureScreenshot',{format:'png'});await writeFile(new URL(name,root),Buffer.from(r.data,'base64'));}
try {
    await cdp.send('Runtime.enable');await cdp.send('Page.enable');
    cdp.on(m=>{if(m.method==='Runtime.exceptionThrown')report.errors.push('browser: '+m.params.exceptionDetails.text);});
    for(let i=0;i<180;i++){const s=await ev('window.__DIAG?.status');if(s==='ready' || s==='error')break;await sleep(500);}
    await check('page-ready',async()=>assert.equal(await ev('window.__DIAG.status'),'ready'));
    await check('default-user-mode',async()=>assert.equal(await ev('window.__neural.state.cfg.meta.mode'),'user-mind'));
    await check('event-driven-no-spread-or-causal-edges',async()=>{
        assert.equal(await ev('window.__neural.state.engine.spread'),0);
        assert.equal(await ev('window.__neural.state.net.edgesVisible'),false);
    });
    await check('real-python-event-reaches-SSE-and-reply',async()=>{
        await ev("window.__neural.ask('我总在截止日前关掉文档刷手机','agent')");
        assert.equal(await ev('window.__neural.state.lastResult.mode'),'deterministic');
        assert.ok((await ev("document.getElementById('reply-text').textContent")).length>5);
        const proof=await ev('window.__DIAG.sseProof');
        assert.ok(proof.expected>=1);assert.equal(proof.received,proof.expected);
        assert.deepEqual(await ev('window.__neural.journey().map(e=>e.node)'),['hear']);
        report.sseProof=proof;
    });
    await check('legacy-mapping-shown-unconfirmed',async()=>assert.match(await ev("document.getElementById('journey').textContent"),/未确认/));
    await check('unreported-core-has-no-glow',async()=>{
        assert.equal(await ev("window.__neural.state.net.nodes.get('core').halo.material.opacity"),0);
        assert.ok(await ev("window.__neural.state.net.nodes.get('core').core.material.color.getHSL({}).l < 0.3"));
    });
    await check('duplicate-question-is-a-new-run',async()=>{
        const id=await ev('window.__neural.state.runId');
        await ev("window.__neural.ask('我总在截止日前关掉文档刷手机','agent')");
        assert.notEqual(await ev('window.__neural.state.runId'),id);
        assert.equal(await ev('window.__neural.journey().length'),1);
    });
    await check('HTML-input-and-event-note-render-as-text',async()=>{
        await ev("window.__neural.ask('<img src=x onerror=window.__xss=1>','agent')");
        await ev(`(async()=>{const s=window.__neural.state;return fetch('/api/mine/event',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runId:s.runId,threadId:s.threadId,stage:'feel',origin:'rule_inference',note:'<img src=x onerror=window.__xss=1>',eventId:'fixture-xss'})}).then(r=>r.json());})()`);
        await sleep(400);
        assert.equal(await ev('window.__xss || 0'),0);
        assert.equal(await ev("document.querySelectorAll('#log-list img,#journey img,#reply-text img').length"),0);
        assert.match(await ev("document.getElementById('journey').textContent"),/<img/);
    });
    await check('core-without-evidence-and-internal-nodes-withheld',async()=>{
        await ev(`(async()=>{const s=window.__neural.state;return fetch('/api/mine/event',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runId:s.runId,threadId:s.threadId,events:[{stage:'core',note:'guess'},{stage:'trace',note:'L6'}]})});})()`);
        await sleep(300);
        const ids=await ev('window.__neural.journey().map(e=>e.node)');assert.ok(!ids.includes('core')&&!ids.includes('trace'));
    });
    await check('disconnect-reconnect-catches-up-once',async()=>{
        await ev('window.__neural.state.bridge.disconnect()');
        const n=await ev('window.__neural.journey().length');
        await ev(`(async()=>{const s=window.__neural.state;return fetch('/api/mine/event',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runId:s.runId,threadId:s.threadId,stage:'thought',eventId:'fixture-reconnect',note:'test reconnect'})});})()`);
        await ev('window.__neural.state.bridge.connect()');await sleep(600);
        assert.equal(await ev('window.__neural.journey().length'),n+1);
    });
    await check('new-thread-clears-history-and-notes',async()=>{
        await ev("window.__neural.mark('feel','测试笔记，不是用户业务数据')");
        const tid=await ev('window.__neural.state.threadId');
        await ev("document.getElementById('ask-new').click()");await sleep(700);
        assert.notEqual(await ev('window.__neural.state.threadId'),tid);
        assert.equal(await ev('window.__neural.journey().length'),0);
        assert.deepEqual(await ev('window.__neural.marks()'),{});
    });
    await check('real-deterministic-paused-and-aborted-states',async()=>{
        await ev("window.__neural.ask('有时候觉得活着真的没什么意思','agent')");
        assert.equal(await ev('window.__neural.state.lastResult.state.status'),'paused');
        await ev("window.__neural.ask('我不想活了','agent')");
        assert.equal(await ev('window.__neural.state.lastResult.state.status'),'aborted');
        assert.match(await ev("document.getElementById('ask-out').textContent"),/已暂停/);
        assert.doesNotMatch(await ev("document.getElementById('ask-out').textContent"),/失败/);
    });
    await check('preset-demo-does-not-write-server-events',async()=>{
        const before=await ev("fetch('/api/mine/state?threadId='+window.__neural.state.threadId).then(r=>r.json()).then(s=>s.recent.length)");
        await ev("window.__neural.ask('演示交互，不做分析','demo')");await sleep(3100);
        const after=await ev("fetch('/api/mine/state?threadId='+window.__neural.state.threadId).then(r=>r.json()).then(s=>s.recent.length)");
        assert.equal(after,before);assert.match(await ev("document.getElementById('source-badge').textContent"),/预设演示/);
    });
    await check('empty-contrast-stays-empty',async()=>assert.equal(await ev('window.__neural.contrast().records'),0));
    await ev("window.__neural.ask('今天在工位上，我关掉了文档','agent')");
    await shot('competition-desktop.png');
    await check('mobile-layout-no-overflow',async()=>{
        await cdp.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
        await sleep(800);
        assert.ok(await ev('document.documentElement.scrollWidth<=window.innerWidth+1'));
        assert.ok(await ev("document.getElementById('ask-input').getBoundingClientRect().width>250"));
        await shot('competition-mobile.png');
    });
    await check('no-internal-fields-in-user-output',async()=>{
        const txt=await ev("document.getElementById('ask-out').textContent+' '+document.getElementById('journey').textContent+' '+document.getElementById('reply-text').textContent");
        assert.doesNotMatch(txt,/\bL[0-6]\b|handoff|archetype|五型|图式|root_ask/);
    });
    await check('no-browser-errors',async()=>assert.deepEqual(await ev('window.__DIAG.errors'),[]));
}catch(e){report.errors.push(e.stack || e.message);}
finally {
    kill();report.ok=report.errors.length===0 && Object.values(report.checks).every(s=>s==='PASS');
    await writeFile(new URL('competition-report.json',root),JSON.stringify(report,null,2));
    console.log(JSON.stringify(report,null,2));process.exit(report.ok ? 0 : 1);
}
