'use strict';

// Observe the visible Web build from Playwright. All counters below live in test contexts only.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {root,work} = require('./local.cjs');
const results = path.resolve(process.env.ARENA_RESULTS || path.join(root,'results'));
const build = JSON.parse(fs.readFileSync(path.join(results,'build.json')));
const copy = JSON.parse(fs.readFileSync(path.join(__dirname,'web-controls.json')));
const actors = ['scout','hauler','original'];
const credit = 'https://github.com/nanhudev/stanceik/blob/v0.2.0/docs/gameplay.md';
const prefix = '/repository/play/';
const round = v => +v.toFixed(3);

function observe({noFont}) {
  const data = window.captured = {times:[], keys:[], touches:[], steps:[], lost:0};
  const frame = () => {data.times.push(performance.now()); requestAnimationFrame(frame);};
  requestAnimationFrame(frame);
  addEventListener('keydown', e => {
    if (e.isTrusted) data.keys.push(e.code);
  },true);
  for (const type of ['touchstart','touchmove','touchend','touchcancel'])
    addEventListener(type,e => {
      if (e.isTrusted) data.touches.push([type,e.touches.length]);
    },{passive:true,capture:true});
  addEventListener('webglcontextlost',()=>data.lost++,true);
  if (noFont) {
    // Simulate an unsupported CJK font by returning blank glyphs only on the atlas canvas.
    const fill=CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText=function(...args) {
      if (this.canvas.width!==512 || !this.font.includes('54px')) return fill.apply(this,args);
    };
  }
  document.addEventListener('DOMContentLoaded',()=>{
    const steps=document.getElementById('steps');
    new MutationObserver(list=>{
      for (const m of list) for (const node of m.addedNodes)
        data.steps.push({count:+node.textContent,side:document.getElementById('soles').dataset.side,
          at:performance.now()});
    }).observe(steps,{childList:true});
    data.loadingText=document.getElementById('status').textContent;
    data.creditVisible=!document.getElementById('byline').hidden;
    new MutationObserver(()=>{
      if (document.body.hasAttribute('data-playing')) data.ready=performance.now();
    }).observe(document.body,{attributes:true,attributeFilter:['data-playing']});
  });
}

function state(page) {
  return page.evaluate(()=>{
    const el=id=>document.getElementById(id);
    const rect=id=>el(id).getBoundingClientRect();
    const left=rect('return'), mid=rect('identity'), right=rect('source'), view=rect('canvas');
    return {
      title:document.title, query:location.search, back:el('return').getAttribute('href'),
      label:el('back').textContent, ui:document.documentElement.lang, hud:el('canvas').lang,
      clip:el('clip').textContent, distance:el('distance').textContent, duration:el('duration').textContent,
      steps:+el('steps').textContent, side:el('soles').dataset.side,
      credit:!el('source').hidden, byline:!el('byline').hidden,
      compact:document.documentElement.scrollWidth<=innerWidth && left.right<=mid.left &&
        (el('source').hidden || mid.right<=right.left && right.right<=innerWidth) &&
        Math.abs(view.bottom-innerHeight)<1 && view.top>=left.bottom &&
        Math.abs(view.width-innerWidth)<1,
      focus:document.activeElement===el('canvas'),
      aria:el('canvas').getAttribute('aria-label')
    };
  });
}

async function checkRig(page, r, actor, active=false) {
  const {clip,lang} = r;
  const s=await state(page);
  const params=new URLSearchParams(s.query);
  assert.equal(params.get('clip')||'walk',clip);
  assert.equal(params.get('actor')||'scout',actor);
  assert.equal(params.get('lang')||lang,lang);
  assert.equal(s.ui,lang==='zh'?'zh-CN':'en');
  assert.equal(s.hud,r.noFont?'en':s.ui);
  assert.equal(s.back,'../?lang='+lang+'&clip='+clip+'&actor='+actor);
  assert.equal(s.label,copy[lang==='zh'?'returnZh':'returnEn']);
  const title=clip==='walk'?(lang==='zh'?copy.labelsZh.testTrack:'Test Track'):'O3DE · '+clip;
  assert.equal(s.clip,title);
  const name=actor==='original'?(lang==='zh'?copy.labelsZh.original:'Original'):actor==='scout'?'Scout':'Hauler';
  assert.equal(s.title,title+' · '+name+' · StanceIK');
  const pair=build.pairs[clip][actor];
  assert.equal(s.duration,pair.duration_s.toFixed(3)+' s');
  assert.equal(s.distance,pair.distance_m.toFixed(2)+' m');
  assert.equal(s.credit,clip!=='walk');
  assert.ok(s.focus && s.compact,'focus or layout '+JSON.stringify(s));
  if (!active) assert.equal(s.steps,0);
  r.rigs.push({actor,steps:s.steps,distance:s.distance,duration:s.duration,back:s.back});
  return s;
}

async function setup(browser, server, r) {
  const mobile=!!r.mobile;
  const context=await browser.newContext({viewport:r.viewport,hasTouch:mobile,isMobile:mobile,
    deviceScaleFactor:mobile?2:1,locale:r.locale||'en-US',serviceWorkers:'block'});
  const page=await context.newPage();
  page.setDefaultTimeout(18000);
  const origin=r.insecure?'http://arena.invalid':server.origin;
  r.requests=[]; r.errors=[]; r.warnings=[]; r.rigs=[]; r.outside=[]; r.runtime=[];
  page.on('pageerror',e=>r.errors.push(e.message.slice(0,250)));
  page.on('worker',()=>r.errors.push('Unexpected worker'));
  page.on('console',msg=>{
    const t=msg.text().replace(/\[\.WebGL-0x[a-f0-9]+\]/ig,'[WebGL]').slice(0,300);
    if (msg.type()==='error' || /SCRIPT ERROR|^ERROR:/.test(t)) r.errors.push(t);
    if (msg.type()==='warning' && !r.warnings.includes(t)) r.warnings.push(t);
    if (/^Godot Engine|^OpenGL API|^Build configuration/.test(t)) r.runtime.push(t);
  });
  page.on('requestfailed',req=>r.errors.push(new URL(req.url()).pathname+' '+req.failure()?.errorText));
  page.on('response',res=>{
    const h=res.headers();
    if (h['cross-origin-embedder-policy'] || h['cross-origin-opener-policy']) r.errors.push('Isolation header');
    if (res.status()!==200) r.errors.push(res.status()+' '+new URL(res.url()).pathname);
  });
  await context.route('**/*',async route=>{
    const req=route.request(), u=new URL(req.url());
    if (u.origin!==origin || !u.pathname.startsWith(prefix) || req.method()!=='GET') {
      r.outside.push(u.origin+u.pathname);
      return route.abort();
    }
    const file=u.pathname.slice(prefix.length);
    r.requests.push(file||'index.html');
    if (!r.insecure) return route.continue();
    // Chrome trusts localhost. Serve the same bytes to a nonsecure reserved origin
    // via interception before resolution. No DNS or non-loopback connection is used.
    const response=await context.request.get(server.origin+u.pathname,{maxRedirects:0});
    try { await route.fulfill({response}); } finally { await response.dispose(); }
  });
  await page.addInitScript(observe,{noFont:!!r.noFont});
  return {page,context,origin};
}

async function enter(page, origin, r) {
  const url=origin+prefix+(r.filename||'')+(r.query?'?'+r.query:'');
  await page.goto(url,{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>window.captured?.ready && document.getElementById('loading').hidden,
    null,{timeout:35000});
  const meta=await page.evaluate(()=>{
    const gl=document.querySelector('canvas').getContext('webgl2');
    const info=gl.getExtension('WEBGL_debug_renderer_info');
    const c=document.querySelector('#source'), b=document.querySelector('#byline');
    return {secure:isSecureContext,isolated:crossOriginIsolated,shared:typeof SharedArrayBuffer!=='undefined',
      gl:gl.getParameter(info.UNMASKED_RENDERER_WEBGL),bootMs:Math.round(captured.ready),
      loading:captured.loadingText,initialCredit:captured.creditVisible,credit:c.href,byline:b.href,
      aria:c.getAttribute('aria-label'),full:b.textContent,notices:[...document.querySelectorAll('link[rel=license]')]
        .map(e=>new URL(e.href).pathname.split('/').at(-1)).sort()};
  });
  assert.equal(meta.secure,!r.insecure);
  assert.ok(!meta.isolated && !meta.shared && /SwiftShader/i.test(meta.gl),JSON.stringify(meta));
  assert.equal(meta.loading,copy[r.lang==='zh'?'readyZh':'readyEn']);
  assert.equal(meta.initialCredit,r.clip!=='walk');
  assert.equal(meta.credit,credit);
  assert.equal(meta.byline,credit);
  assert.equal(meta.full,copy[r.lang==='zh'?'sourceZh':'sourceEn']);
  assert.equal(meta.aria,meta.full);
  assert.deepEqual(meta.notices,Object.keys(build.files).filter(f=>/\.(txt|json)$/.test(f)).sort());
  r.bootMs=meta.bootMs; r.secure=meta.secure; r.renderer=meta.gl; r.isolated=meta.isolated; r.shared=meta.shared;
  await checkRig(page,r,r.actor);
  await page.waitForTimeout(500);
}

async function snapshot(page,name) {
  await page.screenshot({path:path.join(results,name+'.png'),scale:'css',timeout:15000});
}

async function waitSteps(page,count) {
  await page.waitForFunction(n=>+document.getElementById('steps').textContent>=n,count,{timeout:9000});
}
async function mark(page) {
  await page.evaluate(()=>window.captured.times=[]);
}
async function pace(page) {
  const ts=await page.evaluate(()=>window.captured.times);
  assert.ok(ts.length>5,'too few animation frames');
  const span=ts.at(-1)-ts[0];
  const ms=ts.slice(1).map((t,i)=>t-ts[i]).sort((a,b)=>a-b);
  return {frames:ms.length,wallMs:round(span),rafHz:round(1000*ms.length/span),
    medianMs:round(ms[Math.floor(ms.length*.5)]),p95Ms:round(ms[Math.ceil(ms.length*.95)-1])};
}

async function finish(page, r) {
  const observations=await page.evaluate(()=>{
    const {keys,touches,lost,steps}=captured;
    return {keys,touches,lost,changes:steps.map(({count})=>count),times:steps.map(e=>Math.round(e.at))};
  });
  assert.equal(observations.lost,0);
  const ns=observations.changes;
  assert.ok(ns.every((n,i)=>n===0 || n===(ns[i-1]||0)+1),'discontinuous step display '+ns.join(','));
  r.input=observations;
  for (const f of ['index.js','index.pck','index.wasm']) assert.ok(r.requests.includes(f));
  assert.ok(r.requests.every(f=>Object.hasOwn(build.files,f)));
  assert.ok(r.runtime.some(line=>line.includes('single-threaded')));
  assert.deepEqual(r.errors,[]);
  assert.deepEqual(r.outside,[]);
}

module.exports = {actors,results,build,prefix,work,round,state,checkRig,setup,enter,snapshot,waitSteps,mark,pace,finish};
