'use strict';

const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {once} = require('node:events');

const root = path.resolve(process.env.ARENA_ROOT || process.cwd());
const work = path.join(root, '.work');
const types = {'.html':'text/html; charset=utf-8', '.js':'text/javascript; charset=utf-8',
  '.wasm':'application/wasm', '.pck':'application/octet-stream', '.txt':'text/plain; charset=utf-8',
  '.png':'image/png', '.json':'application/json'};
const browserPath = process.env.CHROME ? {executablePath:path.resolve(process.env.CHROME)} : {channel:'chrome'};
const pw = process.env.PLAYWRIGHT_PATH || 'playwright';
isolate();
const playwright = require(pw);
const version = require(path.join(pw,'package.json')).version;

function isolate() {
  for (const [key, folder] of Object.entries({TMPDIR:'tmp', TMP:'tmp', TEMP:'tmp', HOME:'home',
    CFFIXED_USER_HOME:'home', XDG_CACHE_HOME:'cache', XDG_DATA_HOME:'data', XDG_CONFIG_HOME:'config'})) {
    process.env[key] = path.join(work, folder);
    fs.mkdirSync(process.env[key], {recursive:true});
  }
}

async function launch() {
  return playwright.chromium.launch({...browserPath, headless:true, env:{...process.env}, args:[
    '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader',
    '--ignore-gpu-blocklist', '--disable-background-networking', '--disable-sync',
    '--disable-component-update','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--no-default-browser-check',
    '--disable-breakpad', '--disable-crash-reporter', '--disable-domain-reliability',
    '--disable-client-side-phishing-detection', '--disable-extensions', '--mute-audio'
  ]});
}

// Loopback only, files from the release root only. No CORS or isolation headers.
async function serve(dir, prefix) {
  const requests = [];
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    const name = url.pathname.slice(prefix.length) || 'index.html';
    const ext = path.extname(name);
    const good = req.method === 'GET' && url.pathname.startsWith(prefix) &&
      /^[A-Za-z0-9._-]+$/.test(name) && types[ext] && fs.existsSync(path.join(dir, name));
    requests.push({url:url.pathname, status:good?200:404});
    if (!good) { res.writeHead(404).end(); return; }
    const file = path.join(dir, name);
    res.writeHead(200, {'Content-Type':types[ext], 'Content-Length':fs.statSync(file).size});
    fs.createReadStream(file).on('error',()=>res.destroy()).pipe(res);
  });
  server.listen(0, '127.0.0.1');
  await once(server,'listening');
  const origin = 'http://127.0.0.1:'+server.address().port;
  const close = async () => {
    const done = once(server,'close');
    server.close();
    server.closeAllConnections();
    await done;
  };
  return {origin, requests, close};
}

module.exports = {root, work, launch, serve, version};
