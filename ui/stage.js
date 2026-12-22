import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

const vector = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z)
const colors = [0x008978, 0xd76529]
const edges = ['Left', 'Right']

function dispose(node) {
  node.traverse((o) => {
    o.geometry?.dispose()
    o.material?.map?.dispose()
    o.material?.dispose()
    o.skeleton?.dispose()
  })
  node.removeFromParent()
}
function path(points, color, thickness = 0.009, opacity = 1) {
  if (points.length < 2) return new T.Group()
  const tube = new T.TubeGeometry(
    new T.CatmullRomCurve3(points),
    Math.min(500, Math.max(4, points.length * 2)),
    thickness,
    6,
    false,
  )
  return new T.Mesh(
    tube,
    new T.MeshBasicMaterial({
      color,
      transparent: true,
      opacity,
      depthWrite: false,
    }),
  )
}
function softShadow() {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 128
  const c = canvas.getContext('2d'),
    g = c.createRadialGradient(64, 64, 2, 64, 64, 64)
  g.addColorStop(0, 'rgba(19,34,52,.56)')
  g.addColorStop(0.48, 'rgba(20,32,48,.23)')
  g.addColorStop(1, 'rgba(19,34,52,0)')
  c.fillStyle = g
  c.fillRect(0, 0, 128, 128)
  const m = new T.Mesh(
    new T.PlaneGeometry(1, 1),
    new T.MeshBasicMaterial({
      map: new T.CanvasTexture(canvas),
      transparent: true,
      depthWrite: false,
    }),
  )
  m.rotation.x = -Math.PI / 2
  return m
}
function stamp(i) {
  const group = new T.Group()
  const disk = new T.Mesh(
    new T.RingGeometry(0.125, 0.143, 48),
    new T.MeshBasicMaterial({ color: colors[i], side: T.DoubleSide }),
  )
  const fill = new T.Mesh(
    new T.CircleGeometry(0.125, 48),
    new T.MeshBasicMaterial({
      color: colors[i],
      side: T.DoubleSide,
      opacity: 0.17,
      transparent: true,
      depthWrite: false,
    }),
  )
  disk.rotation.x = fill.rotation.x = -Math.PI / 2
  group.add(disk, fill)
  return group
}
function sample(item, t) {
  item.action.paused = false
  item.action.enabled = true
  item.mixer.setTime(Math.min(item.duration, Math.max(0, t)))
  item.model.updateMatrixWorld(true)
}
function fromGLTF(data, key, character) {
  const model = new T.Group()
  model.add(data.scene)
  const anim = data.animations[0]
  const mixer = new T.AnimationMixer(data.scene)
  const action = mixer.clipAction(anim)
  action.setLoop(T.LoopOnce, 1)
  action.clampWhenFinished = true
  action.play()
  const parts = []
  model.traverse((node) => {
    if (node.isSkinnedMesh) {
      parts.push([node, node.material])
      node.castShadow = true
      node.frustumCulled = false
    }
  })
  const bones = parts[0][0].skeleton.bones
  const joints = Object.fromEntries(bones.map((o) => [o.name, o]))
  if (character) {
    for (const [name, label] of Object.entries(character.bones)) {
      joints[name] = joints[T.PropertyBinding.sanitizeNodeName(label)]
      if (!joints[name]) throw Error(label)
    }
    const basis = new T.Matrix3().set(...character.basis.flat()).transpose()
    const inverse = new T.Matrix4().setFromMatrix3(basis)
    data.scene.quaternion.setFromRotationMatrix(inverse)
    data.scene.updateMatrixWorld(true)
    for (const side of edges) {
      const ankle = joints[side + 'Ankle']
      for (const [j, label] of ['Heel', 'Toe'].entries()) {
        const marker = new T.Object3D()
        const goal = ankle
          .getWorldPosition(vector())
          .add(vector(...character.soles[side][j]))
        marker.position.copy(ankle.worldToLocal(goal))
        ankle.add(marker)
        joints[side + label] = marker
      }
    }
  }
  const root = joints.Hips
  const overlay = new T.Group()
  const jointsMat = new T.MeshBasicMaterial({
    color: 0xfafcef,
    depthTest: false,
  })
  const dots = bones
    .filter((b) => b.name !== 'Root')
    .map((b) => {
      const p = new T.Mesh(new T.SphereGeometry(0.018, 10, 8), jointsMat)
      overlay.add(p)
      p.renderOrder = 8
      return { p, b }
    })
  const lines = bones
    .filter((b) => b.parent.isBone && b.parent.name !== 'Root')
    .map((b) => {
      const p = new T.Mesh(
        new T.CylinderGeometry(0.006, 0.009, 1, 5),
        new T.MeshBasicMaterial({
          color: b.name.startsWith('Right') ? 0xf9873b : 0x02b295,
          depthTest: false,
        }),
      )
      overlay.add(p)
      p.renderOrder = 7
      return { p, b }
    })
  model.add(overlay)

  const ghost = new T.MeshBasicMaterial({
    color: 0xe56225,
    transparent: true,
    opacity: 0.22,
    depthWrite: false,
    side: T.FrontSide,
  })
  const updateBones = () => {
    if (!overlay.visible) return
    const a = vector(),
      d = vector()
    for (const { p, b } of dots) b.getWorldPosition(p.position)
    for (const { p, b } of lines) {
      b.parent.getWorldPosition(a)
      b.getWorldPosition(d)
      p.position.lerpVectors(a, d, 0.5)
      p.scale.y = d.sub(a).length()
      p.quaternion.setFromUnitVectors(vector(0, 1, 0), d.normalize())
    }
  }
  return {
    key,
    model,
    mixer,
    action,
    parts,
    overlay,
    joints,
    root,
    ghost,
    duration: anim.duration,
    updateBones,
  }
}

export class Stage {
  constructor(host) {
    this.host = host
    const renderer = (this.renderer = new T.WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance',
    }))
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = T.PCFSoftShadowMap
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1))
    renderer.domElement.id = 'viewport'
    host.prepend(renderer.domElement)
    const scene = (this.scene = new T.Scene())
    scene.background = new T.Color('#e8ebed')
    scene.fog = new T.FogExp2('#e8ebed', 0.061)
    const camera = (this.camera = new T.PerspectiveCamera(29, 1, 0.025, 135))
    const controls = (this.controls = new OrbitControls(
      camera,
      renderer.domElement,
    ))
    controls.minDistance = 1.15
    controls.maxDistance = 18
    controls.maxPolarAngle = Math.PI * 0.497
    controls.target.set(0, 0.84, 0)
    controls.enableDamping = true
    controls.dampingFactor = 0.19
    controls.screenSpacePanning = true
    const sun = (this.sun = new T.DirectionalLight(0xfff9ed, 2.19))
    sun.castShadow = true
    sun.shadow.mapSize.set(1536, 1536)
    Object.assign(sun.shadow.camera, {
      left: -2.25,
      right: 2.25,
      top: 2.25,
      bottom: -2.25,
      near: 0.2,
      far: 15,
    })
    sun.shadow.normalBias = 0.012
    sun.shadow.bias = -0.00025
    const rim = new T.DirectionalLight('#ccedff', 1.8)
    rim.position.set(-2, 2.3, -3.2)
    scene.add(
      sun,
      sun.target,
      new T.HemisphereLight('#eff7ff', '#f6ebd6', 1.78),
      rim,
    )
    const floor = (this.floor = new T.Mesh(
      new T.PlaneGeometry(250, 250),
      new T.MeshBasicMaterial({ color: '#e8ebed' }),
    ))
    floor.rotation.x = -Math.PI / 2
    floor.position.y = -0.072
    const shadows = new T.Mesh(
      new T.PlaneGeometry(250, 250),
      new T.ShadowMaterial({ opacity: 0.16, color: 0x283f56 }),
    )
    shadows.rotation.x = -Math.PI / 2
    shadows.position.y = -0.002
    shadows.receiveShadow = true
    scene.add(floor, shadows)
    this.grids = [
      new T.GridHelper(160, 400, 0x84949a, 0x99a6af),
      new T.GridHelper(160, 80, 0x778792, 0x8c98a1),
    ]
    for (let i = 0; i < 2; i++) {
      const grid = this.grids[i]
      grid.position.y = -0.004 - i * 0.001
      grid.material.transparent = true
      grid.material.opacity = i ? 0.26 : 0.28
      grid.material.depthWrite = false
      scene.add(grid)
    }
    this.feet = edges.map((_, j) => {
      const mark = stamp(j),
        shadow = softShadow()
      scene.add(mark, shadow)
      return { mark, shadow }
    })
    this.bodyShadow = softShadow()
    this.bodyShadow.scale.set(1.2, 0.65, 1)
    this.bodyShadow.material.opacity = 0.45
    scene.add(this.bodyShadow)
    this.follow = true
    this.anchor = vector()
    this.items = {}
    this.paths = new T.Group()
    scene.add(this.paths)
    this.followTo = vector()
    this.markers = true
    this.lines = true
    this.bones = false
    this.setView('view')
    this.resize = () => {
      const w = host.clientWidth,
        h = host.clientHeight
      if (w < 2 || h < 2) return
      camera.aspect = w / h
      // Keep raised soles and headgear clear of both control rows on narrow screens.
      const safeHeight = Math.max(0.59, 1 - 144 / h)
      const margin = Math.max(1, 0.835 / safeHeight, 0.78 / camera.aspect)
      camera.fov = T.MathUtils.radToDeg(
        2 * Math.atan(Math.tan(T.MathUtils.degToRad(14.5)) * margin),
      )
      camera.updateProjectionMatrix()
      renderer.setSize(w, h, false)
    }
    new ResizeObserver(this.resize).observe(host)
    this.resize()
  }

  async load(base, report, actor = '', character = null) {
    const loader = new GLTFLoader()
    const files = [
      'motion',
      'before',
      'inplace',
      ...(report.stride ? ['loop'] : []),
    ]
    const items = await Promise.all(
      files.map(async (key) =>
        fromGLTF(
          await loader.loadAsync(
            base + (actor ? actor + '_' : '') + key + '.glb',
          ),
          key,
          character,
        ),
      ),
    )
    for (const item of Object.values(this.items)) {
      item.mixer.stopAllAction()
      for (const [, mat] of item.parts) mat.dispose()
      item.ghost.dispose()
      dispose(item.model)
    }
    this.items = {}
    this.report = report
    this.actor = actor
    this.scale = actor === 'scout' ? 1.3 : actor === 'hauler' ? 0.88 : 1
    for (const item of items) {
      this.items[item.key] = item
      this.scene.add(item.model)
      const times = item.key === 'loop' ? report.stride.times : report.time
      item.samples = []
      for (
        let i = 0;
        i < times.length;
        i += Math.max(1, Math.floor(times.length / 420))
      ) {
        sample(item, times[i])
        const point = (name) => item.joints[name].getWorldPosition(vector())
        const feet = edges.map((s) =>
          point(s + 'Heel').lerp(point(s + 'Toe'), 0.5),
        )
        item.samples.push({ feet, root: point('Hips') })
      }
      sample(item, 0)
    }
    this.select('motion')
    this.setView('view')
  }
  select(mode) {
    this.mode = mode
    const main = (this.main = this.items[mode === 'ghost' ? 'motion' : mode])
    this.samples = main.samples
    for (const item of Object.values(this.items)) {
      const ghost = mode === 'ghost' && item.key === 'before'
      item.model.visible = ghost || item === main
      for (const [part, mat] of item.parts) {
        part.material = ghost ? item.ghost : mat
        part.castShadow = !ghost
      }
    }
    for (const child of [...this.paths.children]) dispose(child)
    const route = this.samples.map((o) => vector(o.root.x, 0.004, o.root.z))
    if (route.length > 1 && route.at(-1).distanceTo(route[0]) > 0.1) {
      this.paths.add(path(route, 0x627781, 0.005, 0.66))
      for (let j = 0; j < 2; j++) {
        const line = this.samples.map((o) =>
          o.feet[j].clone().setY(Math.max(0.009, o.feet[j].y)),
        )
        this.paths.add(path(line, colors[j], 0.007, 0.68))
      }
    }
  }
  setView(name) {
    let facing = vector(0.8, 0, 0.6)
    if (this.report) {
      const offset = this.report.diagnostics.root_displacement_m
      if (Math.hypot(offset[0], offset[2]) > 0.2)
        facing = vector(offset[0], 0, offset[2]).normalize()
    }
    const side = vector(-facing.z, 0, facing.x)
    const direction =
      name === 'side'
        ? side
        : name === 'front'
          ? facing
          : name === 'top'
            ? vector(0.001, 1, 0.001)
            : side.clone().multiplyScalar(0.78).addScaledVector(facing, 0.68)
    direction.y = name === 'top' ? 1 : name === 'side' ? 0.082 : 0.245
    const scale = this.scale || 1
    const pos = this.anchor.clone().setY(0.89 * scale)
    this.controls.target.copy(pos)
    this.camera.position
      .copy(pos)
      .addScaledVector(
        direction.normalize(),
        (this.follow ? 4.43 : 7.55) * scale,
      )
    this.controls.update()
  }
  paint(t, frame, contacts) {
    const { camera, controls, main, scene, renderer, sun } = this
    if (!main) return
    for (const item of Object.values(this.items)) {
      if (!item.model.visible) continue
      sample(item, t)
      item.overlay.visible = this.bones && item === main
      item.updateBones()
    }
    const root = main.root.getWorldPosition(vector())
    const location = this.follow
      ? root.clone()
      : this.samples[this.samples.length >> 1].root.clone()
    location.y = 0
    const step = location.clone().sub(this.anchor)
    this.anchor.copy(location)
    controls.target.add(step)
    camera.position.add(step)
    sun.position.copy(root).add(vector(3.5, 5.7, 3.2))
    sun.target.position.copy(root).setY(0)
    this.bodyShadow.position.copy(root).setY(0.002)
    this.paths.visible = this.lines
    for (let j = 0; j < 2; j++) {
      const { mark, shadow } = this.feet[j]
      const heel = main.joints[edges[j] + 'Heel'].getWorldPosition(vector()),
        toe = main.joints[edges[j] + 'Toe'].getWorldPosition(vector())
      const mid = heel.clone().lerp(toe, 0.5)
      mark.position.copy(mid).setY(0.012)
      mark.visible = Boolean(this.markers && contacts[j])
      shadow.position.copy(mid).setY(0.002)
      shadow.material.opacity = 0.86 * Math.exp(-Math.max(0, mid.y) * 9)
      shadow.rotation.order = 'YXZ'
      shadow.rotation.y = Math.atan2(toe.x - heel.x, toe.z - heel.z)
      shadow.scale.set(0.35, 0.55, 1)
    }
    controls.update()
    renderer.render(scene, camera)
  }
}
