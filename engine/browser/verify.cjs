'use strict';

// Run beside the output folders, or set ARENA_ROOT, ARENA_RESULTS, ARENA_OUT.
// Playwright and a Chrome binary can be specified with PLAYWRIGHT_PATH and CHROME.
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {execFileSync} = require('node:child_process');
const assert = require('node:assert/strict');
const {launch,serve,root,version} = require('./local.cjs');
const {actors,results,build,prefix,work,round,state,checkRig,setup,enter,
  snapshot,waitSteps,mark,pace,finish} = require('./page.cjs');
const selected = new Set(process.argv.slice(2));
const report = {archive_sha256:build.archive_sha256,playwright:version,
  status:'running',tests:[]};
const write=()=>fs.writeFileSync(path.join(selected.size?work:results,'browser.json'),
  JSON.stringify(report,null,2)+'\n');
const hash = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const count = page => page.locator('#steps').textContent().then(Number);

function relocate(dir) {
  const zip=path.join(results,'play.zip');
  assert.equal(hash(zip),build.archive_sha256);
  const files=Object.keys(build.files).sort();
  const list=execFileSync('unzip',['-Z1',zip],{encoding:'utf8'}).trim().split('\n').sort();
  assert.deepEqual(list,files);
  assert.ok(list.every(f=>/^[\w.-]+$/.test(f)));
  execFileSync('unzip',['-qq',zip,'-d',dir]);
  for (const f of files) for (const folder of [dir,process.env.ARENA_OUT||path.join(root,'play')])
    assert.equal(hash(path.join(folder,f)),build.files[f].sha256);
  report.files=files.length;
}

async function switchActor(page,r,trigger,active) {
  const before=await state(page);
  const old=new URLSearchParams(before.query).get('actor')||'scout';
  const next=actors[(actors.indexOf(old)+1)%3];
  await trigger();
  await page.waitForFunction(a=>new URLSearchParams(location.search).get('actor')===a,next);
  const after=await checkRig(page,r,next,true);
  if (active) assert.ok(after.steps>=before.steps);
  else assert.equal(after.steps,before.steps);
}

async function pause(page,r,trigger,paused) {
  const label=r.lang==='zh'?(paused?'暂停':'播放'):(paused?'Pause':'Play');
  await trigger();
  await page.waitForFunction(word=>document.querySelector('canvas').ariaLabel?.endsWith(' · '+word),label);
  assert.equal((await state(page)).byline,paused && r.clip!=='walk');
}

async function reset(page,trigger) {
  await trigger();
  await page.waitForFunction(()=>document.getElementById('steps').textContent==='0');
  assert.equal((await state(page)).side,'-1');
}

async function still(page) {
  await page.waitForTimeout(480);
  const n=await count(page);
  await page.waitForTimeout(650);
  assert.equal(await count(page),n,'movement did not stop');
  return n;
}

async function keyboard(page,r) {
  const k=page.keyboard, press=key=>()=>k.press(key);
  await page.waitForTimeout(1250);
  await mark(page);
  await k.down('w');
  await waitSteps(page,5);
  await page.waitForTimeout(800);
  await k.up('w');
  await k.down('ArrowRight');
  await page.waitForTimeout(600);
  r.pace=await pace(page);
  await snapshot(page,'06-desktop');
  const pre=await count(page);
  await switchActor(page,r,press('Tab'),true);
  await waitSteps(page,pre+2);
  await k.up('ArrowRight');
  await still(page);
  await switchActor(page,r,press('Tab'),false);
  await switchActor(page,r,press('Tab'),false);
  await reset(page,press('r'));
  await k.press('f');
  await k.press('b');
  await k.press('b');
  await k.press('t');
  await k.press('t');
  await k.press('m');
  await k.press('m');
  await k.down('Shift');
  await k.down('ArrowLeft');
  await waitSteps(page,5);
  await page.waitForTimeout(245);
  await k.up('Shift');
  await k.up('ArrowLeft');
  await pause(page,r,press('Space'),true);
  const frozen=await count(page);
  await k.down('ArrowUp');
  await k.press('Tab');
  await page.waitForTimeout(560);
  await k.up('ArrowUp');
  assert.equal(await count(page),frozen);
  await checkRig(page,r,r.actor,true);
  await pause(page,r,press('Escape'),false);
  await k.press('c');
  await page.waitForTimeout(570);
  await snapshot(page,'06-diagnostics');
  await k.press('c');
  await k.press('f');
  await reset(page,press('r'));
  const hit=await points(page);
  const mouse=page.mouse;
  await mouse.move(hit.stick.x,hit.stick.y);
  await mouse.down();
  await mouse.move(hit.move.x,hit.move.y,{steps:4});
  await waitSteps(page,3);
  await mouse.up();
  await still(page);
  await switchActor(page,r,()=>mouse.click(hit.avatar.x,hit.avatar.y),false);
  const before=await state(page);
  const cancelled=await page.evaluate(()=>{
    const data=new DataTransfer();
    data.items.add(new File([new Uint8Array([0,1])],'drop.glb'));
    return !document.querySelector('canvas').dispatchEvent(new DragEvent('drop',{cancelable:true,bubbles:true,dataTransfer:data}));
  });
  assert.ok(cancelled);
  assert.deepEqual(await state(page),before);
  assert.ok((await page.evaluate(()=>captured.keys)).includes('KeyW'));
  r.dropBlocked=cancelled;
}

async function points(page) {
  // Mirror the stock HUD coordinates in Godot logical units, including shell inset.
  return page.evaluate(()=>{
    const canvas=document.getElementById('canvas');
    const box=canvas.getBoundingClientRect(), a=canvas.width/canvas.height;
    const portrait=a<.71, h=portrait?648/a:Math.max(canvas.height<570?665:800,1000/a);
    const w=h*a;
    const p=(x,y,id=1)=>({id,x:Math.round(box.left+x*box.width/w),y:Math.round(box.top+y*box.height/h)});
    const y=h-(portrait?227:138);
    return {avatar:p(135,60),pause:p(w-56,59),play:p(w/2,h/2+132),reset:p(w-129,59),
      view:p(w-202,59),diagnostics:portrait?p(w-90,h-69):p(w-214,h-139),stick:p(135,y),
      move:p(192,y-57),turn:p(54,y),boost:portrait?p(w-115,h-221,2):p(w-105,h-108,2)};
  });
}

async function touch(page,r) {
  const cdp=await page.context().newCDPSession(page);
  const dispatch=(type,...touchPoints)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints});
  let loc=await points(page);
  const tap=name=>()=>page.touchscreen.tap(loc[name].x,loc[name].y);
  await page.waitForTimeout(1000);
  await mark(page);
  await dispatch('touchStart',loc.stick);
  await dispatch('touchMove',loc.move);
  await waitSteps(page,5);
  await page.waitForTimeout(420);
  await dispatch('touchStart',loc.move,loc.boost);
  await waitSteps(page,(await count(page))+3);
  r.pace=await pace(page);
  await snapshot(page,'08-mobile');
  await dispatch('touchMove',loc.turn,loc.boost);
  await waitSteps(page,(await count(page))+3);
  await dispatch('touchEnd');
  r.releaseSteps=await still(page);
  await tap('diagnostics')();
  await page.waitForTimeout(350);
  await snapshot(page,'08-diagnostics');
  await tap('diagnostics')();
  for (let i=0;i<3;++i) await switchActor(page,r,tap('avatar'),false);
  await pause(page,r,tap('pause'),true);
  await page.waitForTimeout(310);
  await snapshot(page,'08-pause');
  await pause(page,r,tap('play'),false);
  await reset(page,tap('reset'));
  await page.setViewportSize({width:844,height:390});
  await page.waitForTimeout(820);
  assert.ok((await state(page)).compact);
  loc=await points(page);
  await switchActor(page,r,tap('avatar'),false);
  await dispatch('touchStart',loc.stick);
  await dispatch('touchMove',loc.turn);
  await waitSteps(page,5);
  await snapshot(page,'08-landscape');
  await dispatch('touchCancel');
  r.cancelSteps=await still(page);
  await reset(page,tap('reset'));
  const touches=await page.evaluate(()=>captured.touches);
  assert.ok(touches.some(([type,n])=>type==='touchstart' && n===2));
  assert.ok(touches.some(([type])=>type==='touchcancel'));
  await cdp.detach();
}

async function walk(page,r) {
  await page.keyboard.down('ArrowDown');
  await waitSteps(page,2);
  await page.keyboard.up('ArrowDown');
  await still(page);
  await snapshot(page,'walk');
  for (let i=0;i<3;i++) await switchActor(page,r,()=>page.keyboard.press('Tab'),false);
  await reset(page,()=>page.keyboard.press('r'));
}

async function quick(page,r) {
  await page.keyboard.down('d');
  await waitSteps(page,2);
  await page.keyboard.up('d');
  await still(page);
  if (r.noFont) await snapshot(page,'fallback');
}

async function rejects(page,origin,r) {
  const bad=['clip=6','clip=07','clip=06&clip=08','clip=08&actor=hauler&actor=scout',
    'actor=scout,hauler','actor=Scout','actor=','clip=','clip=06&lang=ja','lang=zh&lang=en',
    'src=loop.glb','actor=../original','actor=..%2fscout','clip=06&url=https://invalid.example/',
    'clip=%30%36','clip=08%00','actor=original%26clip%3D06','file=loop.glb','clip=06&',
    'clip=06&&actor=scout','__proto__=06','constructor=scout','clip=06=08','a'.repeat(90)];
  r.rejected=0;
  for (const query of bad) {
    const before=r.requests.length;
    await page.goto(origin+prefix+'?'+query);
    assert.deepEqual(r.requests.slice(before),['index.html'],query);
    assert.ok(await page.locator('#replay').isVisible());
    assert.ok(await page.evaluate(()=>!window.stanceUI && !window.Engine && !document.querySelector('script[src]')));
    r.rejected++;
  }
  assert.deepEqual(r.outside,[]);
  assert.deepEqual(r.errors,[]);
}

const large={width:1280,height:800};
const small={width:390,height:844};
const scenarios=[
  ['rejects',rejects,{viewport:large}],
  ['desktop',keyboard,{query:'clip=06&actor=scout',clip:'06',actor:'scout',lang:'en',viewport:large}],
  ['mobile',touch,{query:'clip=08&actor=hauler&lang=zh',clip:'08',actor:'hauler',lang:'zh',
    mobile:true,insecure:true,viewport:small}],
  ['builtin',walk,{query:'',clip:'walk',actor:'scout',lang:'en',viewport:large}],
  ['original',quick,{query:'clip=walk&actor=original',clip:'walk',actor:'original',lang:'en',
    filename:'index.html',insecure:true,viewport:{width:1024,height:640}}],
  ['fallback',quick,{query:'lang=zh&clip=06&actor=original',clip:'06',actor:'original',lang:'zh',
    mobile:true,noFont:true,viewport:{width:320,height:568}}],
  ['locale',quick,{query:'clip=08',clip:'08',actor:'scout',lang:'zh',locale:'zh-CN',
    viewport:{width:1024,height:640}}],
];

async function main() {
  for (const id of selected) assert.ok(scenarios.some(([key])=>key===id),'scenario '+id);
  const dir=fs.mkdtempSync(path.join(work,'relocated game-'));
  let browser,server;
  try {
    relocate(dir);
    browser=await launch();
    report.chrome=browser.version();
    server=await serve(dir,prefix);
    for (const [id,drive,opts] of scenarios) {
      if (selected.size && !selected.has(id)) continue;
      const r={id,...opts};
      report.tests.push(r);
      const {page,context,origin}=await setup(browser,server,r);
      try {
        if (drive===rejects) await rejects(page,origin,r);
        else {
          await enter(page,origin,r);
          await drive(page,r);
          await finish(page,r);
        }
        r.status='pass';
        console.log(id,'pass',r.rejected??r.bootMs,r.pace||'');
      } catch (e) {
        process.exitCode=1;
        r.status='fail'; r.failure=e.message.slice(0,800);
        console.error(id,e.message,r.errors,r.outside);
        r.current=await state(page).catch(()=>null);
        await page.screenshot({path:path.join(work,id+'-failed.png'),scale:'css',timeout:6000}).catch(()=>{});
      } finally {await context.close();write();}
    }
    assert.ok(server.requests.every(e=>e.url.startsWith(prefix) && e.status===200));
    report.localRequests=server.requests.length;
    report.status=report.tests.every(r=>r.status==='pass')?'pass':'fail';
    write();
  } finally {
    await browser?.close();
    await server?.close();
    fs.rmSync(dir,{recursive:true,force:true});
  }
}
main().catch(e=>{process.exitCode=1;console.error(e);});
