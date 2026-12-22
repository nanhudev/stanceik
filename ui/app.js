import {
  createElement,
  Upload,
  Download,
  ChevronDown,
  Github,
  Maximize,
  Minimize,
  PersonStanding,
  Route,
  Footprints,
  Scan,
  Rotate3d,
  Play,
  Pause,
  StepBack,
  StepForward,
  Repeat2,
  Film,
  ScanLine,
  Activity,
  CircleHelp,
  Box,
  ArrowDownToLine,
  Bone,
  FileJson,
  X,
  RotateCcw,
  ArrowUpRight,
  FileVideo,
  Link2,
  Terminal,
} from 'lucide'
import { copy } from './copy.js'
import { Stage } from './stage.js'
const icons = {
  Upload,
  Download,
  ChevronDown,
  Github,
  Maximize,
  Minimize,
  PersonStanding,
  Route,
  Footprints,
  Scan,
  Rotate3d,
  Play,
  Pause,
  StepBack,
  StepForward,
  Repeat2,
  Film,
  ScanLine,
  Activity,
  CircleHelp,
  Box,
  ArrowDownToLine,
  Bone,
  FileJson,
  X,
  RotateCcw,
  ArrowUpRight,
  FileVideo,
  Link2,
  Terminal,
}
const repo = 'https://github.com/nanhudev/stanceik'
const $ = (q) => document.querySelector(q),
  $$ = (q) => [...document.querySelectorAll(q)]
const element = (tag, value) => {
  const el = document.createElement(tag)
  if (value != null) el.textContent = value
  return el
}
const icon = (name) => {
  const el = createElement(icons[name])
  el.setAttribute('aria-hidden', 'true')
  return el
}
for (const i of $$('[data-l]')) i.replaceWith(icon(i.dataset.l))
const args = new URLSearchParams(location.search)
let language =
  args.get('lang') || (navigator.language.startsWith('zh') ? 'zh' : 'en')
if (!copy[language]) language = 'en'
const tr = (key) => copy[language][key] || key
const hint = (el, key) => {
  el.title = tr(key)
  el.setAttribute('aria-label', tr(key))
}
let cast = null,
  actor = '',
  switching = false
let info,
  track,
  base,
  selected,
  studio,
  videoURL,
  showOverlay = true
let running = false,
  repeating = true,
  ready = false,
  rate = 1,
  elapsed = 0,
  index = 0,
  mode = 'motion'
let frameTimes = [],
  flags = [],
  clipStart = 0,
  clipEnd = 0,
  drawn = -1,
  inFlight = false
const video = $('#source'),
  bar = $('#scrub'),
  modal = $('#details'),
  content = $('#content')
const stage = new Stage($('#scene'))
const preferPaused =
  matchMedia('(prefers-reduced-motion: reduce)').matches || args.has('paused')
function translate() {
  document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en'
  document.title = tr('title')
  for (const el of $$('[data-i]')) el.textContent = tr(el.dataset.i)
  for (const el of $$('[data-t]')) hint(el, el.dataset.t)
  $('#lang').textContent = language === 'zh' ? 'EN' : '中文'
  hint($('#lang'), 'language')
  hint($('#upload'), 'runMine')
  hint($('#demo'), 'importDemo')
  hint($('#download'), 'export')
  $('.appname').textContent = tr('pitch')
  if (ready) {
    labels()
    drawn = -1
    updatePlay()
  }
}
function popup(key) {
  $('#details h2').textContent = tr(key)
  content.replaceChildren()
  if (!modal.open) modal.showModal()
}
function note(key) {
  content.append(element('p', tr(key)))
}
function link(key, url, label, glyph = 'ArrowDownToLine', external = false) {
  const a = element('a')
  if (external) {
    a.target = '_blank'
    a.rel = 'noreferrer'
  } else a.download = label
  a.href = url
  a.append(
    icon(glyph),
    document.createTextNode(tr(key)),
    element('span', label),
  )
  content.append(a)
  return a
}
function install() {
  popup('runMine')
  note('staticOnly')
  const code = element(
    'code',
    'git clone ' +
      repo +
      ".git\ncd stanceik\npython3.12 -m venv .venv\nsource .venv/bin/activate\npython -m pip install -e '.[video,studio]'\nstanceik setup\nstanceik studio",
  )
  content.append(code)
  link('usage', repo + '#quickstart', 'GitHub', 'ArrowUpRight', true)
}
function exportsMenu() {
  if (!ready) return
  popup('export')
  if (actor) {
    for (const key of ['motion', 'inplace', ...(info.stride ? ['loop'] : [])]) {
      const file = actor + '_' + key + '.glb'
      link(key === 'inplace' ? 'loopInPlace' : key, base + file, file, 'Box')
    }
    link(
      'diagnostics',
      base + actor + '_motion.json',
      actor + '_motion.json',
      'FileJson',
    )
  }
  for (const [k, f] of [
    ['stabilized', 'motion.glb'],
    ['motion', 'motion.bvh'],
    ['root', 'root.glb'],
    ['loopInPlace', 'inplace.glb'],
    ...(info.stride
      ? [
          ['rootLabel', 'cycle.glb'],
          ['loop', 'loop.glb'],
        ]
      : []),
    ['gait', 'game.json'],
    ['diagnostics', 'report.json'],
    ['track', 'track.json'],
    ['baseline', 'before.glb'],
    ['baseline', 'before.bvh'],
  ]) {
    link(
      k,
      base + f,
      f,
      f.endsWith('glb') ? 'Box' : f.endsWith('bvh') ? 'Bone' : 'FileJson',
    )
  }
}
function explain() {
  popup('diagnostics')
  if (!selected) note('captureNote')
  note('slipMetric')
  note('contactHint')
  note('cameraHint')
  if (ready) {
    content.append(
      element(
        'code',
        tr('solver') +
          '  ' +
          info.diagnostics.camera_model +
          '\n' +
          tr('contact') +
          '  ' +
          info.diagnostics.contact_evidence +
          '\n' +
          tr('frame') +
          '  ' +
          info.time.length +
          '\n' +
          tr('confidence') +
          '  ' +
          (100 * info.evidence.usable_lower_body_fraction).toFixed(1) +
          '%',
      ),
    )
    link('diagnostics', base + 'report.json', 'report.json', 'FileJson')
  }
  link(
    'openMetrics',
    repo + '/blob/main/docs/evaluation.md',
    'GitHub',
    'ArrowUpRight',
    true,
  )
}
function openUpload() {
  if (!studio) return install()
  popup('runMine')
  note('videoHint')
  if (!studio.video) note('noModel')
  const btn = element('button', tr('dropMP4'))
  btn.prepend(icon('Upload'))
  btn.className = 'solid'
  btn.style.cssText = 'height:84px;margin:8px 0'
  btn.onclick = () => $('#file').click()
  content.append(btn)
  note('temporary')
}
function working(key, failed = false) {
  if (!key) {
    $('#wait').hidden = true
    return
  }
  $('#wait').hidden = false
  $('#wait .spinner').hidden = failed
  $('#wait span:last-child').textContent = tr(key)
}
const request = async (url, opt) => {
  const response = await fetch(url, { ...opt, cache: 'no-store' })
  const body = await response.json()
  if (!response.ok) throw Error(body.detail || 'failed')
  return body
}
async function upload(file) {
  if (!studio) return install()
  if (!file || inFlight || switching) return
  modal.close()
  inFlight = true
  setPlaying(false)
  const ext = file.name.split('.').pop().toLowerCase()
  try {
    working('working')
    const job = await request('/api/jobs?type=' + encodeURIComponent(ext), {
      method: 'POST',
      body: file,
      headers: { 'X-StanceIK': '1' },
    })
    const dir = '/api/jobs/' + job.id
    while (true) {
      const job = await request(dir)
      if (job.stage === 'error') throw Error(job.error || 'errorInput')
      if (job.stage === 'finished') break
      working(job.stage)
      await new Promise((r) => setTimeout(r, 350))
    }
    await load(dir + '/', file)
  } catch (e) {
    working()
    popup('error')
    note(copy.en[e.message] ? e.message : 'errorInput')
    note('cameraHint')
  } finally {
    $('#file').value = ''
    inFlight = false
  }
}
function fmt(t) {
  return (
    String(Math.floor(t / 60)).padStart(2, '0') +
    ':' +
    (t % 60).toFixed(2).padStart(5, '0')
  )
}
const fmtN = (v, n = 2) => (v == null ? '—' : v.toFixed(n))
function labels() {
  $('#demo').hidden = !selected
  $('.insight h2 span').textContent =
    (actor ? tr('solver') + ' · ' : '') + tr('slip')
  $('#filename').textContent = selected?.name || 'walk.mp4'
  $('#fps').textContent =
    fmtN(info.fps, info.fps % 1 ? 1 : 0) + ' FPS  ·  ' + info.time.length + ' F'
  $('#clipBadge').textContent = tr(
    !selected
      ? 'renderedInput'
      : info.source === 'video'
        ? 'originalVideo'
        : 'track',
  )
  $('#overlay').disabled = info.source === 'track' || video.hidden
  const metrics = $('#metrics')
  metrics.replaceChildren()
  const max = Math.max(0.001, info.before.slip_cm_s, info.motion.slip_cm_s)
  for (const [key, value] of [
    ['baseline', info.before],
    ['stabilized', info.motion],
  ]) {
    const row = element('div')
    row.className = 'metric'
    const bar = element('div')
    bar.className = 'bar'
    const fill = element('i')
    fill.style.width = (100 * value.slip_cm_s) / max + '%'
    bar.append(fill)
    const v = element('b', fmtN(value.slip_cm_s))
    v.append(element('small', ' cm/s'))
    row.append(element('span', tr(key)), bar, v)
    metrics.append(row)
  }
  const source =
    info.measured_on === 'reference' ? 'knownContact' : 'predictedContact'
  hint(metrics, source)
  $('#metricBasis').textContent = tr(source)
  $('#travel').replaceChildren(
    fmtN(info.motion.hip_displacement_m),
    element('small', ' m'),
  )
  hint($('#visible'), 'confidence')
  for (const [id, name] of [
    ['#bvh', 'motion.bvh'],
    ['#glb', 'motion.glb'],
    ['#report', 'report.json'],
  ]) {
    const el = $(id)
    el.href = base + name
    el.download = name
  }
  const file =
    (actor ? actor + '_' : '') +
    (['motion', 'ghost'].includes(mode) ? 'motion' : mode) +
    '.glb'
  $('#glb').href = base + file
  $('#glb').download = file
  $('#glb').title = file
  $('#bvh').title = 'motion.bvh'
  $('.modes [data-mode="loop"]').hidden = !info.stride
  $('#end').textContent = ' / ' + fmt(clipEnd)
  const speed = frameTimes.length > 1 ? clipEnd : 0
  const nt = window.innerWidth < 600 ? 4 : 8
  $('#ticks').replaceChildren(
    ...Array.from({ length: nt }, (_, i) =>
      element('span', fmtN((i * speed) / nt, 1) + 's'),
    ),
  )
}
function timeline() {
  const lanes = $$('.lane')
  for (const lane of lanes) lane.replaceChildren()
  for (let j = 0; j < 2; j++) {
    let start = null
    for (let i = 0; i <= flags.length; i++) {
      const down = Boolean(flags[i]?.[j])
      if (start === null && down) start = frameTimes[i] / clipEnd
      if (start !== null && !down) {
        const seg = element('i')
        const end = (frameTimes[i] ?? clipEnd) / clipEnd
        seg.style.left = start * 100 + '%'
        seg.style.width = (end - start) * 100 + '%'
        lanes[j].append(seg)
        start = null
      }
    }
  }
  const canvas = element('canvas')
  canvas.width = 1300
  canvas.height = 18
  const c = canvas.getContext('2d')
  const offset = mode === 'loop' ? info.stride.source_frames[0] : 0
  for (let f = 0; f < frameTimes.length; f++) {
    const q = confidence(offset + f)
    c.fillStyle = q < 0.35 ? '#c05336' : q < 0.6 ? '#d59937' : '#69869a'
    const x = (canvas.width * frameTimes[f]) / clipEnd
    const end = (canvas.width * (frameTimes[f + 1] ?? clipEnd)) / clipEnd
    c.fillRect(x, 18 - 18 * q, end - x + 0.7, Math.max(3, 18 * q))
  }
  lanes[2].append(canvas)
}
function confidence(i) {
  const v = info.evidence.visibility
  return Math.min(v.body[i], v.LeftLeg[i], v.RightLeg[i])
}
function select(next) {
  if (!ready) return
  const change = mode === 'loop' || next === 'loop'
  mode = next
  const stride = mode === 'loop' ? info.stride : null
  clipStart = stride ? info.time[stride.source_frames[0]] : 0
  frameTimes = stride ? stride.times : info.time
  flags = stride ? stride.contacts : info.contacts
  clipEnd = frameTimes.at(-1)
  stage.select(mode)
  for (const el of $$('.modes button')) {
    el.classList.toggle('on', el.dataset.mode === mode)
    el.setAttribute('aria-pressed', el.dataset.mode === mode)
  }
  bar.max = String(frameTimes.length - 1)
  labels()
  timeline()
  if (change) seek(0)
  drawn = -1
}
async function load(path, file = null) {
  const wasReady = ready
  working('loading')
  setPlaying(false)
  ready = false
  try {
    const [stats, points] = await Promise.all([
      request(path + 'report.json'),
      request(path + 'track.json'),
    ])
    const actors = await request(path + 'cast.json').catch(() => null)
    const preferred = actor || args.get('actor') || 'scout'
    const choose = actors && actors[preferred] ? preferred : ''
    await stage.load(path, stats, choose, actors?.[choose])
    actor = choose
    cast = actors
    $('#cast').hidden = !cast
    activeActor()
    info = stats
    track = points
    selected = file
    base = path
    if (videoURL) {
      URL.revokeObjectURL(videoURL)
      videoURL = null
    }
    video.pause()
    video.removeAttribute('src')
    video.load()
    video.hidden = info.source === 'track'
    if (!video.hidden)
      video.src = file
        ? (videoURL = URL.createObjectURL(file))
        : base + 'walk.mp4'
    video.playbackRate = rate
    ready = true
    working()
    select('motion')
    seek(preferPaused ? Math.min(35, Math.floor(frameTimes.length * 0.38)) : 0)
    setPlaying(!preferPaused)
  } catch (err) {
    ready = wasReady
    throw err
  }
}

function activeActor() {
  for (const btn of $$('#cast button')) {
    btn.classList.toggle('on', btn.dataset.actor === actor)
    btn.setAttribute('aria-pressed', btn.dataset.actor === actor)
    if (btn.dataset.actor) btn.setAttribute('aria-label', btn.title)
  }
}
for (const btn of $$('#cast button'))
  btn.onclick = async () => {
    if (!ready || inFlight || switching || actor === btn.dataset.actor) return
    const resume = running
    switching = true
    setPlaying(false)
    working('loading')
    try {
      const next = btn.dataset.actor
      await stage.load(base, info, next, cast[next])
      actor = next
      activeActor()
      stage.select(mode)
      labels()
      setPlaying(resume)
    } catch (e) {
      console.error(e)
      popup('error')
      note('failed')
    } finally {
      switching = false
      working()
    }
  }
function drawOverlay(f) {
  const canvas = $('#tracking')
  const ctx = canvas.getContext('2d')
  const w = (canvas.width = track.width || 960),
    h = (canvas.height = track.height || 540)
  const row = track.frames[f]
  if (!row || (!showOverlay && !video.hidden)) return
  const joints = row.image?.length
    ? row.image
    : row.world?.map(([x, y, z, c]) => [
        0.5 + (x * 0.4 * h) / w,
        0.49 + y * 0.4,
        z,
        c,
      ])
  if (!joints?.length) return
  const width = Math.max(w, h) / 375
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  const bones = [
    [11, 12],
    [11, 23],
    [12, 24],
    [23, 24],
    [11, 13],
    [13, 15],
    [12, 14],
    [14, 16],
    [23, 25],
    [25, 27],
    [27, 29],
    [29, 31],
    [31, 27],
    [24, 26],
    [26, 28],
    [28, 30],
    [30, 32],
    [32, 28],
  ]
  for (const [a, b] of bones) {
    const p = joints[a],
      q = joints[b]
    const visible = Math.min(p[3], q[3]) > 0.5
    ctx.beginPath()
    ctx.moveTo(w * p[0], h * p[1])
    ctx.lineTo(w * q[0], h * q[1])
    ctx.setLineDash(visible ? [] : [width * 2, width * 2])
    ctx.lineWidth = width * 1.86
    ctx.strokeStyle = '#15293288'
    ctx.stroke()
    ctx.lineWidth = width
    ctx.strokeStyle = visible ? '#a5ffdf' : '#ffc26a'
    ctx.stroke()
  }
  ctx.setLineDash([])
  for (const i of new Set(bones.flat())) {
    const j = joints[i]
    ctx.beginPath()
    ctx.arc(j[0] * w, j[1] * h, width * 1.73, 0, Math.PI * 2)
    ctx.fillStyle = j[3] > 0.5 ? '#fff' : '#ffc26a'
    ctx.fill()
    ctx.lineWidth = width * 0.78
    ctx.strokeStyle = '#173e47'
    ctx.stroke()
  }
}
function updatePlay() {
  $('#play').replaceChildren(icon(running ? 'Pause' : 'Play'))
  hint($('#play'), running ? 'pause' : 'play')
  $('#repeat').classList.toggle('on', repeating)
  $('#repeat').setAttribute('aria-pressed', repeating)
}
function setPlaying(on) {
  running = !!(ready && on)
  if (running && elapsed >= clipEnd - 0.0001) seek(0)
  if (!video.hidden) {
    if (running) video.play().catch(() => {})
    else video.pause()
  }
  updatePlay()
}
function seek(i) {
  if (!ready) return
  index = Math.min(frameTimes.length - 1, Math.max(0, i))
  elapsed = frameTimes[index]
  if (!video.hidden && video.readyState >= 1)
    video.currentTime = clipStart + elapsed
  drawn = -1
}
function step(delta) {
  setPlaying(false)
  seek(index + delta)
}
function showFrame() {
  const f = index + (mode === 'loop' ? info.stride.source_frames[0] : 0)
  drawOverlay(f)
  bar.value = String(index)
  $('#needle').style.left = (100 * frameTimes[index]) / clipEnd + '%'
  $('#cur').textContent = fmt(frameTimes[index])
  $('#frame').textContent =
    tr('frame') +
    ' ' +
    String(index + 1).padStart(String(frameTimes.length).length, '0') +
    ' / ' +
    frameTimes.length
  $('#visible').replaceChildren(
    String(Math.round(confidence(f) * 100)),
    element('small', '%'),
  )
  for (let j = 0; j < 2; j++) {
    const el = $(j ? '#right' : '#left')
    el.classList.toggle('on', !!flags[index][j])
    el.querySelector('strong').textContent = tr(
      flags[index][j] ? 'held' : 'air',
    )
  }
  drawn = index
}
let last = 0
function render(now) {
  requestAnimationFrame(render)
  let dt = Math.min(0.1, (now - last) / 1000)
  last = now
  if (!ready || document.hidden) return
  if (running) {
    elapsed += dt * rate
    if (elapsed >= clipEnd) {
      if (repeating) {
        elapsed %= clipEnd
        index = 0
      } else {
        elapsed = clipEnd
        setPlaying(false)
      }
    }
    if (!video.hidden && video.readyState >= 1) {
      if (Math.abs(video.currentTime - clipStart - elapsed) > 0.059)
        video.currentTime = clipStart + elapsed
      if (running && video.paused) video.play().catch(() => {})
    }
    while (index < frameTimes.length - 1 && frameTimes[index + 1] <= elapsed)
      index++
    while (index > 0 && frameTimes[index] > elapsed) index--
  }
  if (drawn !== index) showFrame()
  stage.paint(elapsed, index, flags[index])
}
for (const btn of $$('.modes button'))
  btn.onclick = () => select(btn.dataset.mode)
for (const btn of $$('[data-view]'))
  btn.onclick = () => stage.setView(btn.dataset.view)
for (const [key, prop] of [
  ['bones', 'bones'],
  ['follow', 'follow'],
  ['trails', 'lines'],
  ['contacts', 'markers'],
]) {
  const btn = $('#' + key)
  btn.setAttribute('aria-pressed', stage[prop])
  btn.onclick = () => {
    stage[prop] = !stage[prop]
    btn.classList.toggle('on', stage[prop])
    btn.setAttribute('aria-pressed', stage[prop])
    if (prop === 'follow') stage.setView('view')
  }
}
$('#overlay').onclick = () => {
  showOverlay = !showOverlay
  $('#overlay').classList.toggle('on', showOverlay)
  drawn = -1
}
$('#expand').onclick = () => {
  const state = document.body.classList.toggle('expanded')
  $('#expand').replaceChildren(icon(state ? 'Minimize' : 'Maximize'))
}
$('#play').onclick = () => setPlaying(!running)
$('#prev').onclick = () => step(-1)
$('#next').onclick = () => step(1)
$('#repeat').onclick = () => {
  repeating = !repeating
  updatePlay()
}
bar.oninput = () => {
  setPlaying(false)
  seek(Number(bar.value))
}
$('#speed').onclick = () => {
  const rates = [1, 0.5, 0.25, 1.5, 2]
  rate = rates[(rates.indexOf(rate) + 1) % rates.length]
  video.playbackRate = rate
  $('#speed').textContent = rate + '×'
}
$('#information').onclick = explain
$('#download').onclick = exportsMenu
$('#upload').onclick = openUpload
$('#file').onchange = () => upload($('#file').files[0])
$('#demo').onclick = () => load('demo/').catch(() => working('failed', true))
$('#lang').onclick = () => {
  language = language === 'en' ? 'zh' : 'en'
  translate()
}
$('#close').onclick = () => modal.close()
modal.onclick = (e) => {
  if (e.target === modal && e.clientX < modal.getBoundingClientRect().left)
    modal.close()
}
video.onloadedmetadata = () => {
  video.currentTime = clipStart + elapsed
}
video.onerror = () => {
  video.hidden = true
  drawn = -1
  $('#clipBadge').textContent = tr('unableToPlay')
}
window.addEventListener('keydown', (ev) => {
  if (ev.altKey || ev.metaKey || ev.ctrlKey || modal.open || !ready) return
  if (ev.key === ' ' && ev.target.tagName !== 'BUTTON') {
    ev.preventDefault()
    setPlaying(!running)
  }
  if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
    ev.preventDefault()
    step(ev.key === 'ArrowRight' ? 1 : -1)
  }
})
document.addEventListener('visibilitychange', () => {
  if (document.hidden) video.pause()
})
window.addEventListener('dragover', (e) => e.preventDefault())
window.addEventListener('drop', (e) => {
  e.preventDefault()
  if (e.dataTransfer.files.length) upload(e.dataTransfer.files[0])
})
translate()
if (['localhost', '127.0.0.1'].includes(location.hostname)) {
  request('/api/config')
    .then((data) => {
      if (data.studio === 'StanceIK') studio = data
    })
    .catch(() => {})
}
requestAnimationFrame(render)
load('demo/').catch((e) => {
  console.error(e)
  working('failed', true)
})
