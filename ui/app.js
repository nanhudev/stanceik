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
  Gamepad2,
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
  Gamepad2,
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
const onlineSamples = document.documentElement.hasAttribute('data-gameplay')
let gameClip = null
let cameraMode = 'follow'
let changingTake = false
const sampleKeys = ['06', '08', '10', 'walk']
const arcade = () =>
  onlineSamples && gameClip && gameClip !== 'walk' && !selected
function arenaLink() {
  const link = $('#arena')
  const playable =
    onlineSamples &&
    document.documentElement.hasAttribute('data-arena') &&
    ready &&
    !changingTake &&
    !selected &&
    (gameClip === 'walk' ||
      (cameraMode === 'follow' && ['06', '08'].includes(gameClip)))
  link.hidden = !playable
  if (!playable) {
    link.removeAttribute('href')
    return
  }
  const params = new URLSearchParams({
    clip: gameClip,
    actor: actor || 'original',
    lang: language,
  })
  link.href = './play/?' + params
}
function sampleLabels() {
  arenaLink()
  if (!onlineSamples) return
  $('#takeShelf').hidden = false
  $('.appname').hidden = true
  $('#example').value = gameClip || '06'
  $('#cameraChoice').hidden = gameClip === 'walk'
  for (const b of $$('[data-camera]')) {
    const on = b.dataset.camera === cameraMode
    b.classList.toggle('on', on)
    b.setAttribute('aria-pressed', String(on))
    b.disabled = changingTake
  }
  $('#example').disabled = changingTake
  $('#sourceInfo').hidden = !arcade()
  $('#filename').hidden = !!arcade()
  for (const el of $$('#example option')) {
    const id = el.value
    const key = 'clip' + id
    el.textContent =
      id === 'walk'
        ? tr('renderedInput')
        : 'O3DE · ' + id + (copy[language][key] ? '   ' + tr(key) : '')
  }
}
function cameraStats() {
  const retry = info.follow_camera?.calibration?.reacquisition
  const count = (info.diagnostics.bilateral_corrections || []).reduce(
    (n, [a, b]) => n + b - a,
    0,
  )
  const summary = []
  if (retry?.accepted)
    summary.push(
      tr('reacquisition') + '   ' + (retry.range[1] - retry.range[0]),
    )
  if (count) summary.push(tr('bilateral') + '   ' + count)
  if (summary.length) content.append(element('code', summary.join('\n')))
}
function showSource() {
  if (!arcade()) return
  popup('sampleSource')
  credit()
  const rows = info.benchmark
  if (rows) {
    const a = rows.fixed['90'],
      b = rows.follow['90']
    const c = rows.follow
    note('referenceMethod')
    content.append(
      element(
        'code',
        [
          tr('referenceTag') +
            '  ·  ' +
            tr('frame') +
            '  [' +
            info.credits.source_frames.join(', ') +
            ')',
          tr('slip') + '   ·   90 Hz   ·   n = ' + b.spans,
          tr('locked') + '   ' + fmtN(a.slip_cm_s) + ' cm/s',
          tr('tracking') + '   ' + fmtN(b.slip_cm_s) + ' cm/s',
          'F1   ·   ' +
            tr('tracking') +
            ' ' +
            tr('contact') +
            '   ' +
            fmtN(c.feet.f1, 3) +
            '    n = ' +
            c.feet.scored,
        ].join('\n'),
      ),
    )
    cameraStats()
    link('allTakes', 'examples/results.json', 'results.json', 'FileJson')
    link('sampleSource', 'examples/credits.json', 'credits.json', 'FileJson')
  }
}
function credit() {
  const c = info.credits
  content.append(element('p', c.credit))
  link('originalVideo', c.article, 'Open 3D Engine', 'ArrowUpRight', true)
  link('sampleSource', c.license_url, 'CC BY 4.0', 'ArrowUpRight', true)
}
async function changeSample(id, next = 'follow') {
  if (changingTake || inFlight || switching || !sampleKeys.includes(id)) return
  const prior = gameClip,
    view = cameraMode
  const same = id === prior
  const was = running
  const pos = index
  const lastMode = mode
  changingTake = true
  gameClip = id
  cameraMode = next
  sampleLabels()
  try {
    await load(id === 'walk' ? 'demo/' : 'examples/' + id + '/' + next + '/')
    if (same) {
      if (lastMode !== 'loop' || info.stride) select(lastMode)
      seek(pos)
      setPlaying(was)
    }
    const url = new URL(location.href)
    url.searchParams.set('clip', id)
    if (next === 'fixed' && id !== 'walk') url.searchParams.set('camera', next)
    else url.searchParams.delete('camera')
    history.replaceState(null, '', url)
  } catch (ex) {
    console.error(ex)
    gameClip = prior
    cameraMode = view
    if (prior) {
      working()
      popup('error')
      note('failed')
    } else working('failed', true)
  } finally {
    changingTake = false
    sampleLabels()
  }
}
function drawMap() {
  const c = $('#routeMap')
  c.hidden =
    !info?.follow_camera?.applied ||
    !stage.main ||
    !stage.samples?.length ||
    !stage.lines ||
    mode === 'inplace' ||
    mode === 'loop'
  if (c.hidden) return
  const points = stage.samples.map((s) => s.root)
  const xs = points.map((v) => v.x),
    zs = points.map((v) => v.z)
  const mx = (Math.min(...xs) + Math.max(...xs)) * 0.5
  const mz = (Math.min(...zs) + Math.max(...zs)) * 0.5
  const k =
    245 /
    Math.max(
      1.6,
      Math.max(...xs) - Math.min(...xs),
      Math.max(...zs) - Math.min(...zs),
    )
  const ctx = c.getContext('2d')
  ctx.clearRect(0, 0, 300, 300)
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  const stop = Math.min(
    points.length - 1,
    Math.round(((points.length - 1) * elapsed) / Math.max(0.01, clipEnd)),
  )
  const xy = (i) => [150 + (xs[i] - mx) * k, 150 + (zs[i] - mz) * k]
  for (const [last, color] of [
    [points.length - 1, '#a6bac0'],
    [stop, '#087b71'],
  ]) {
    ctx.beginPath()
    for (let i = 0; i <= last; i++) ctx[i ? 'lineTo' : 'moveTo'](...xy(i))
    ctx.lineWidth = 7.5
    ctx.strokeStyle = color
    ctx.stroke()
  }
  for (const [i, color] of [
    [0, '#263e50'],
    [stop, '#f07439'],
  ]) {
    ctx.beginPath()
    ctx.arc(...xy(i), i === stop ? 14 : 10, 0, Math.PI * 2)
    ctx.fillStyle = color
    ctx.fill()
    ctx.strokeStyle = '#fff'
    ctx.lineWidth = 3
    ctx.stroke()
  }
}
$('#sourceInfo').onclick = showSource
$('#example').onchange = (e) => changeSample(e.target.value, cameraMode)
for (const el of $$('[data-camera]'))
  el.onclick = () => {
    if (el.dataset.camera !== cameraMode)
      changeSample(gameClip, el.dataset.camera)
  }
function translate() {
  document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en'
  document.title = tr(onlineSamples ? 'gameDemo' : 'title')
  for (const el of $$('[data-i]')) el.textContent = tr(el.dataset.i)
  for (const el of $$('[data-t]')) hint(el, el.dataset.t)
  $('#lang').textContent = language === 'zh' ? 'EN' : '中文'
  hint($('#lang'), 'language')
  hint($('#upload'), 'runMine')
  hint($('#demo'), 'importDemo')
  hint($('#download'), 'export')
  $('.appname').textContent = tr('pitch')
  sampleLabels()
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
  if (onlineSamples) {
    const release = repo + '/releases/download/v0.2.0/'
    link(
      'gamePack',
      release + 'StanceIK-O3DE-v0.2.0.zip',
      'ZIP',
      'ArrowUpRight',
      true,
    )
    link(
      'godotKit',
      release + 'StanceIK-Godot-v0.2.0.zip',
      'ZIP',
      'ArrowUpRight',
      true,
    )
  }
  if (actor) {
    for (const key of ['motion', 'inplace', ...(info.stride ? ['loop'] : [])]) {
      const file = actor + '_' + key + '.glb'
      link(key === 'inplace' ? 'loopInPlace' : key, base + file, file, 'Box')
      const sidecar = actor + '_' + key + '.json'
      link('diagnostics', base + sidecar, sidecar, 'FileJson')
    }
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
    ...(info.follow_camera?.applied || info.assistance
      ? [['raw', 'observed.json']]
      : []),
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
  if (arcade()) credit()
  else if (!selected) note('captureNote')
  note('slipMetric')
  note('contactHint')
  if (arcade()) note('referenceMethod')
  else if (!info?.follow_camera?.applied && !info?.assistance)
    note('cameraHint')
  if (ready) {
    note('detectorNote')
    if (info?.follow_camera?.applied === false) note('followDeclined')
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
    if (info.follow_camera?.applied) {
      cameraStats()
      const cal = info.follow_camera.calibration
      content.append(
        element(
          'code',
          [
            tr('tracking') + '   ' + tr('estimated'),
            tr('trajectory') +
              '   ' +
              fmtN(info.diagnostics.path_length_m) +
              ' m',
            tr('residual') +
              '   ' +
              fmtN(cal.validation_median_px) +
              ' px  ·  P90 ' +
              fmtN(cal.validation_p90_px) +
              ' px',
            tr('frame') +
              '   ' +
              cal.supported_moving_pairs +
              ' / ' +
              cal.moving_pairs,
            'f   ' +
              fmtN(info.diagnostics.focal_px) +
              ' px  ' +
              (cal.focal_supplied ? '' : tr('estimated')),
          ].join('\n'),
        ),
      )
    }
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
function captureOptions() {
  const panel = element('div')
  panel.className = 'captureOptions'
  const tabs = element('div')
  tabs.className = 'takeTabs'
  const one = element('button', '①  ' + tr('mono'))
  const two = element('button', '① + ②  ' + tr('paired'))
  one.id = 'monoMode'
  two.id = 'twoMode'
  tabs.append(one, two)
  panel.append(tabs)
  const controls = element('div')
  controls.className = 'takeControls'
  panel.append(controls)
  const fileField = (prefix, id, title, accept, callback) => {
    const row = element('button'),
      pick = element('input')
    pick.type = 'file'
    pick.id = id
    pick.accept = accept
    pick.hidden = true
    row.className = 'pickTake'
    const caption = element('span', title)
    const index = element('small', prefix)
    row.append(index, caption, icon('Upload'))
    row.onclick = () => pick.click()
    pick.onchange = () => {
      const file = pick.files[0]
      if (file) caption.textContent = file.name
      row.classList.toggle('present', !!file)
      callback()
    }
    controls.append(row, pick)
    return pick
  }
  function numberField(container, label, id, value, min, max, step) {
    const node = element('label', label)
    const input = element('input')
    input.type = 'number'
    Object.assign(input, { id, min, max, step, value })
    input.placeholder = '—'
    node.append(input)
    container.append(node)
    return input
  }
  function view(pair) {
    controls.replaceChildren()
    for (const [btn, on] of [
      [one, !pair],
      [two, pair],
    ]) {
      btn.classList.toggle('on', on)
      btn.setAttribute('aria-pressed', String(on))
    }
    if (!pair) {
      const follow = element('label', tr('autoFollow'))
      const toggle = element('input')
      toggle.type = 'checkbox'
      toggle.checked = true
      toggle.id = 'followInput'
      follow.prepend(toggle)
      follow.className = 'autoFollow'
      controls.append(follow, element('p', tr('followHint')))
      numberField(controls, tr('focalHint'), 'focal', '', 1, 1e6, 'any')
      const choose = element('button', tr('dropMP4'))
      choose.prepend(icon('Upload'))
      choose.className = 'solid solveAction'
      choose.onclick = () => $('#file').click()
      controls.append(choose)
      return
    }
    const solve = element('button', tr('process'))
    solve.id = 'solvePair'
    solve.className = 'solid solveAction'
    const check = () => {
      solve.disabled = !source.files[0] || !assistant.files[0]
    }
    controls.append(element('p', tr('pairHint')))
    const source = fileField(
      '①',
      'primary',
      tr('dropMP4'),
      $('#file').accept,
      check,
    )
    const assistant = fileField(
      '②',
      'partner',
      tr('dropMP4'),
      $('#file').accept,
      check,
    )
    const setup = fileField(
      'K',
      'calibration',
      tr('calibration'),
      '.toml,.json',
      check,
    )
    const offset = numberField(
      controls,
      '② − ①   Δt (s)',
      'offset',
      0,
      -180,
      180,
      0.001,
    )
    const ids = element('div')
    ids.className = 'cameraNames'
    controls.append(ids)
    const names = ['1', '2'].map((name, i) => {
      const label = element('label', i ? '②' : '①'),
        field = element('input')
      field.type = 'text'
      field.value = name
      field.maxLength = 60
      label.append(field)
      ids.append(label)
      return field
    })
    ids.hidden = true
    setup.addEventListener('change', () => {
      ids.hidden = !setup.files[0]?.name.toLowerCase().endsWith('.toml')
    })
    controls.append(solve)
    check()
    solve.onclick = () => {
      if (!offset.reportValidity()) return
      upload(source.files[0], {
        other: assistant.files[0],
        calibration: setup.files[0],
        offset: offset.value || 0,
        names: names.map((n) => n.value),
      })
    }
  }
  one.onclick = () => view(false)
  two.onclick = () => view(true)
  view(false)
  content.append(panel)
}
function openUpload() {
  if (!studio) return install()
  popup('runMine')
  if (studio.cameras) {
    if (!studio.video) note('noModel')
    captureOptions()
    note('temporary')
    return
  }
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
async function upload(file, pair = null) {
  if (!studio) return install()
  if (!file || inFlight || switching) return
  modal.close()
  inFlight = true
  setPlaying(false)
  const ext = file.name.split('.').pop().toLowerCase()
  try {
    working('working')
    const params = new URLSearchParams({ type: ext })
    let body = file
    if (pair) {
      params.set('camera', 'pair')
      params.set('offset_s', pair.offset)
      params.set('primary', pair.names[0])
      params.set('secondary', pair.names[1])
      body = new FormData()
      body.append('source', file)
      body.append('assist', pair.other)
      if (pair.calibration) body.append('calibration', pair.calibration)
    } else if (studio.cameras) {
      params.set(
        'camera',
        $('#followInput')?.checked === false ? 'fixed' : 'auto',
      )
      if ($('#focal')?.value) params.set('focal_px', $('#focal').value)
    }
    const job = await request('/api/jobs?' + params, {
      method: 'POST',
      body,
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
  sampleLabels()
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
  if (arcade()) $('#clipBadge').textContent = tr('locked')
  if (info.follow_camera?.applied) $('#clipBadge').textContent = tr('tracking')
  if (info.assistance)
    $('#clipBadge').textContent =
      info.assistance.mode === 'primary' ? '①' : '① + ②'
  $('#overlay').disabled = info.source === 'track' || video.hidden
  const metrics = $('#metrics')
  metrics.replaceChildren()
  const comparison =
    arcade() && info.benchmark && info.benchmark.follow['90'].spans
  const comparisons = comparison
    ? [
        ['locked', info.benchmark.fixed['90']],
        ['tracking', info.benchmark.follow['90']],
      ]
    : [
        ['baseline', info.before],
        ['stabilized', info.motion],
      ]
  const max = Math.max(0.001, ...comparisons.map(([, v]) => v.slip_cm_s))
  for (const [key, value] of comparisons) {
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
  $('#metricBasis').textContent = comparison
    ? '90 Hz · n=' + comparison
    : tr(source)
  if (comparison) {
    hint(metrics, 'sampleSource')
    $('.insight h2 span').textContent = tr('slip')
  }
  $('#information').onclick = comparison ? showSource : explain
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
async function bundledClip(url) {
  // Some static hosts ignore HTTP Range and silently seek back to zero.
  // Only the short bundled examples go through this whole-file path.
  const response = await fetch(url)
  if (!response.ok) throw Error('sample_video')
  return response.blob()
}

async function load(path, file = null) {
  const wasReady = ready
  working('loading')
  setPlaying(false)
  ready = false
  try {
    const preview = file
      ? ''
      : onlineSamples && gameClip !== 'walk'
        ? 'examples/' + gameClip + '/clip.mp4'
        : path + 'walk.mp4'
    const [stats, points, actors, media] = await Promise.all([
      request(path + 'report.json'),
      request(path + 'track.json'),
      request(path + 'cast.json').catch(() => null),
      file || bundledClip(preview),
    ])
    const preferred = cast ? actor : args.get('actor') || 'scout'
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
    video.dataset.preview = preview
    if (!video.hidden) {
      videoURL = URL.createObjectURL(media)
      video.src = videoURL
    }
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
  arenaLink()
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
  drawMap()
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
  const where = new URL(location.href)
  where.searchParams.set('lang', language)
  history.replaceState(null, '', where)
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
  if (['INPUT', 'SELECT', 'TEXTAREA'].includes(ev.target?.tagName)) return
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
if (!onlineSamples && ['localhost', '127.0.0.1'].includes(location.hostname)) {
  request('/api/config')
    .then((data) => {
      if (data.studio === 'StanceIK') studio = data
    })
    .catch(() => {})
}
requestAnimationFrame(render)
if (onlineSamples)
  changeSample(
    sampleKeys.includes(args.get('clip')) ? args.get('clip') : '06',
    args.get('camera') === 'fixed' ? 'fixed' : 'follow',
  )
else
  load('demo/').catch((e) => {
    console.error(e)
    working('failed', true)
  })
