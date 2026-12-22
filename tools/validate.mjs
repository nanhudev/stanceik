import { readFile, readdir } from 'node:fs/promises'
import { join } from 'node:path'
import { validateBytes } from 'gltf-validator'
import assert from 'node:assert/strict'

const demo = 'stanceik/viewer/demo'
const base = ['motion', 'before', 'loop', 'inplace']
const cast = JSON.parse(await readFile(join(demo, 'cast.json')))
const files = [
  ...base,
  'cycle',
  'root',
  ...Object.keys(cast).flatMap((key) => base.map((mode) => key + '_' + mode)),
].map((file) => join(demo, file + '.glb'))
for (const key of Object.keys(cast))
  files.push(join('stanceik', 'characters', key + '.glb'))
const candidates = new Set(files)
for (const item of await readdir(demo))
  if (item.endsWith('.glb')) assert.ok(candidates.has(join(demo, item)), item)
let failed = 0
for (const file of files) {
  const { issues, info } = await validateBytes(
    new Uint8Array(await readFile(file)),
    { uri: file },
  )
  console.log(file, info.animationCount, issues.numErrors, issues.numWarnings)
  if (issues.numErrors || issues.numWarnings) {
    console.error(issues.messages.filter((m) => m.severity < 2).slice(0, 5))
    failed++
  }
  if (file.startsWith(demo)) assert.equal(info.animationCount, 1)
}
assert.equal(failed, 0)
