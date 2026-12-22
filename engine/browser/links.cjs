'use strict';

// Optional integration test against the owner's static gallery. Read both folders
// in place, mounting the gallery beside the game inside a disposable browser context.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const {root,launch,serve} = require('./local.cjs');
const {actors,build,results} = require('./page.cjs');
const base = '/nested%20site/';
const prefix = base+'play/';
const mime = {'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8',
  '.css':'text/css; charset=utf-8','.json':'application/json','.svg':'image/svg+xml',
  '.mp4':'video/mp4','.glb':'model/gltf-binary','.woff2':'font/woff2','.png':'image/png'};
const sha = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const gallery = fs.realpathSync(process.argv[2]);
const play = process.env.ARENA_OUT||path.join(root,'play');
const report = {status:'running',archive_sha256:build.archive_sha256,site:base,
  app_sha256:sha(path.join(gallery,'app.js')),cases:[]};

async function back(browser,server,clip,actor,lang,cycle) {
  const r={clip,actor,lang,cycle,files:[],errors:[],outside:[]};
  report.cases.push(r);
  const ctx=await browser.newContext({viewport:{width:1080,height:720},serviceWorkers:'block'});
  const page=await ctx.newPage();
  page.on('pageerror',e=>r.errors.push(e.message.slice(0,160)));
  page.on('console',e=>{if(e.type()==='error')r.errors.push(e.text().slice(0,160));});
  await ctx.route('**/*',async route=>{
    const req=route.request(), url=new URL(req.url());
    if (req.method()!=='GET' || url.origin!==server.origin || !url.pathname.startsWith(base)) {
      r.outside.push(url.origin+url.pathname);
      return route.abort();
    }
    if (url.pathname.startsWith(prefix)) return route.continue();
    const rel=url.pathname.slice(base.length)||'index.html';
    const ext=path.extname(rel);
    if (!/^[a-zA-Z0-9._/-]+$/.test(rel) || rel.includes('..') || !mime[ext]) {
      r.errors.push('Unexpected gallery request '+rel);return route.abort();
    }
    const file=path.join(gallery,rel);
    if (!fs.existsSync(file) || !fs.realpathSync(file).startsWith(gallery+path.sep)) {
      r.errors.push('Missing gallery asset '+rel);return route.abort();
    }
    r.files.push(rel);
    return route.fulfill({status:200,path:file,contentType:mime[ext]});
  });
  try {
    await page.goto(server.origin+prefix+'?clip='+clip+'&actor='+actor+'&lang='+lang);
    await page.waitForFunction(()=>document.body.hasAttribute('data-playing'));
    let target=actor;
    if (cycle) {
      target=actors[(actors.indexOf(actor)+1)%3];
      await page.keyboard.press('Tab');
      await page.waitForFunction(a=>new URLSearchParams(location.search).get('actor')===a,target);
    }
    r.href=await page.locator('#return').getAttribute('href');
    await page.locator('#return').click();
    await page.waitForURL(u=>u.pathname===base);
    await page.waitForFunction(()=>document.querySelector('#source')?.dataset.preview &&
      document.querySelector('#cast button[aria-pressed="true"]'),null,{timeout:15000});
    r.selection=await page.evaluate(()=>({
      clip:document.querySelector('#example').value,lang:document.documentElement.lang,
      actor:document.querySelector('#cast button[aria-pressed="true"]').dataset.actor||'original',
      video:document.querySelector('#source').dataset.preview,
      camera:document.querySelector('[data-camera][aria-pressed="true"]')?.dataset.camera
    }));
    const walk=clip==='walk';
    if (await page.locator('html[data-arena]').count()) {
      const link=page.locator('#arena');
      await link.waitFor({state:'visible'});
      r.outbound=await link.getAttribute('href');
      assert.equal(r.outbound,'./play/?clip='+clip+'&actor='+target+'&lang='+lang);
      assert.equal(await link.getAttribute('target'),'_blank');
    }
    assert.equal(r.selection.clip,clip);
    assert.equal(r.selection.lang,lang==='zh'?'zh-CN':'en');
    assert.equal(r.selection.actor,target);
    assert.equal(r.selection.video,walk?'demo/walk.mp4':'examples/'+clip+'/clip.mp4');
    if (!walk) assert.equal(r.selection.camera,'follow');
    assert.ok(r.files.includes((walk?'demo/':'examples/'+clip+'/follow/')+'report.json'));
    assert.deepEqual(r.outside,[]);
    assert.deepEqual(r.errors,[]);
    console.log(r.href,'pass');
  } finally {await ctx.close();}
}

async function main(){
  for (const [f,meta] of Object.entries(build.files)) assert.equal(sha(path.join(play,f)),meta.sha256);
  const server=await serve(play,prefix);
  let browser;
  try {
    browser=await launch();
    report.chrome=browser.version();
    await back(browser,server,'06','scout','zh',false);
    await back(browser,server,'08','hauler','en',false);
    await back(browser,server,'08','hauler','zh',true);
    await back(browser,server,'walk','original','en',false);
    report.status='pass';
  } finally {
    await browser?.close();
    await server.close();
    fs.writeFileSync(path.join(results,'links.json'),JSON.stringify(report,null,2)+'\n');
  }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
