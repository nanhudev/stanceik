import { build } from 'esbuild'
import { mkdir, copyFile, readFile, writeFile } from 'node:fs/promises'
const out = 'stanceik/viewer/'
const packages = [
  'three',
  'lucide',
  '@fontsource-variable/inter',
  '@fontsource/ibm-plex-mono',
]
const assets = {
  'index.html': 'ui/index.html',
  'mark.svg': 'ui/mark.svg',
  'style.css': 'ui/style.css',
  'inter.woff2':
    'node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2',
  'plex.woff2':
    'node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-500-normal.woff2',
}
await mkdir(out, { recursive: true })
for (const [name, src] of Object.entries(assets))
  await copyFile(src, out + name)
const notices = []
for (const name of packages)
  notices.push(
    name +
      '\n\n' +
      (await readFile('node_modules/' + name + '/LICENSE', 'utf8')),
  )
await writeFile(out + 'NOTICES.txt', notices.join('\n\n'))
await build({
  entryPoints: ['ui/app.js'],
  bundle: true,
  outfile: out + 'app.js',
  format: 'esm',
  target: ['es2022'],
  minify: true,
  legalComments: 'inline',
  banner: { js: '/*! StanceIK | MIT | Third-party notices: ./NOTICES.txt */' },
})
