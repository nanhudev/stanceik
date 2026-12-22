import * as T from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

const renderer = new T.WebGLRenderer({
  antialias: true,
  preserveDrawingBuffer: true,
  alpha: false,
})
renderer.setSize(960, 540)
document.body.style = 'margin:0'
document.body.append(renderer.domElement)
renderer.shadowMap.enabled = true
renderer.shadowMap.type = T.PCFSoftShadowMap
renderer.outputColorSpace = T.SRGBColorSpace
const camera = new T.PerspectiveCamera(29.5, 960 / 540, 0.05, 100)
camera.position.set(2.03, 1.19, 6.91)
camera.lookAt(1.94, 0.918, 1.03)
if (location.search.includes('center')) {
  camera.position.set(0, 1.23, 6.24)
  camera.lookAt(0, 0.93, 0)
}
const scene = new T.Scene()
scene.background = new T.Color('#e8e9e7')
scene.fog = new T.Fog('#f4eee4', 7, 17)
const light = new T.DirectionalLight('#fff3dc', 2.05)
light.position.set(-1.7, 6, 4)
light.target.position.set(1.75, 0.9, 1)
light.castShadow = true
light.shadow.mapSize.set(1536, 1536)
Object.assign(light.shadow.camera, {
  left: -3,
  right: 3,
  top: 3,
  bottom: -3,
  near: 0.3,
  far: 16,
})
light.shadow.normalBias = 0.006
light.shadow.bias = -0.0004
scene.add(light, light.target, new T.HemisphereLight('#e6f6ff', '#eadbc9', 1.9))
const edge = new T.DirectionalLight('#ffdfb3', 1.15)
edge.position.set(5, 2, -3)
scene.add(edge)
function box(x, y, z, w, h, d, color, rough = 0.92) {
  const mesh = new T.Mesh(
    new T.BoxGeometry(w, h, d),
    new T.MeshStandardMaterial({ color, roughness: rough }),
  )
  mesh.position.set(x, y, z)
  mesh.receiveShadow = true
  scene.add(mesh)
  return mesh
}
box(1, -0.05, 0, 40, 0.1, 23, '#b9bcb6')
box(1, 3, -2.76, 30, 6, 0.25, '#dad8cf')
box(1, 0.13, -2.55, 30, 0.25, 0.15, '#737d7d')
for (let i = -11; i <= 14; i++) {
  box(i * 0.91, 0.0006, 0, 0.005, 0.001, 15, '#9b9b91')
  box(0, 0.0005, i * 0.91, 25, 0.001, 0.005, '#9b9b91')
}
for (let i = -8; i <= 13; i++) {
  const x = i * 0.94
  box(x, 2, -2.588, 0.015, 4, 0.008, '#bbbcb8')
}
for (const x of [-2.3, 5.4]) {
  box(x, 2, -2.4, 0.32, 4, 0.32, '#c4c5bd')
  box(x, 0.11, -2.37, 0.34, 0.22, 0.42, '#6a706f')
}
for (let i = 0; i < 3; i++) {
  const mark = box(
    2 + 4.18,
    0.83 + i * 0.4,
    -2.55,
    1.42,
    0.2,
    0.042,
    i === 2 ? '#de542e' : '#43615b',
  )
  mark.rotation.z = 0.31
}
const mat = new T.MeshStandardMaterial({ color: '#f7f4dd' })
const line = box(1.75, 0.002, 1.02, 24, 0.002, 0.037, '#f6eed9')
line.rotation.y = -Math.PI / 6
for (const dz of [-0.7, 0.7]) {
  const line = box(1.75, 0.002, 1.02 + dz, 24, 0.002, 0.032, '#f5efd8')
  line.rotation.y = -Math.PI / 6
}
const model = await new GLTFLoader().loadAsync('actor.glb')
model.scene.traverse((o) => {
  if (o.isMesh) {
    o.castShadow = true
    o.receiveShadow = true
    o.frustumCulled = false
  }
})
scene.add(model.scene)
const mixer = new T.AnimationMixer(model.scene)
const action = mixer.clipAction(model.animations[0])
action.setLoop(T.LoopOnce, 1)
action.clampWhenFinished = true
action.play()
window.frame = (n) => {
  action.paused = false
  action.enabled = true
  mixer.setTime(n / 30)
  renderer.render(scene, camera)
}
window.frame(0)
