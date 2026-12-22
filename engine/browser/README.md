# StanceIK Web Arena

[简体中文](README.zh-CN.md) | [Play Arena](https://nanhudev.github.io/stanceik/play/?clip=06&actor=scout&lang=en)

Single-threaded Godot 4.8 WebGL2 export running precomputed 3D locomotion from one of three built-in cycles (`06`, `08`, `walk`) across three rigs (`scout`, `hauler`, `original`) on a test track with six markers. The web arena excludes video uploading and pose detection.

## Controls

| Input | Action |
| --- | --- |
| `WASD`, arrow keys, gamepad, or virtual joystick | Move |
| `Shift` | Boost |
| `Tab` | Switch character |
| `C` | Switch camera (follow and overhead) |
| `Space` | Pause |

Touch devices use the on-screen virtual joystick and interface buttons. Headless integration checks verify scene loading and core locomotion paths. Physical controllers, audio, and hardware device behavior remain outside headless coverage.

## Accessibility and Fallback

All core actions work with a keyboard alone alongside pointer, gamepad, and touch input. Interface labels switch between English and Simplified Chinese through `lang`, and the `To Gallery` button returns to the static gallery.

The arena requires a browser with WebGL2 and WebAssembly enabled. When WebGL2 is unavailable, the loading notice states that WebGL2 is required, and the static gallery remains available as a fallback alongside the standalone Godot archive.

## URL Parameters and Deep Links

| Key | Values | Purpose |
| --- | --- | --- |
| `clip` | `06`, `08`, `walk` | Selects the O3DE 06 follow-camera cycle, O3DE 08 follow-camera cycle, or built-in original walk cycle |
| `actor` | `scout`, `hauler`, `original` | Selects the active rig |
| `lang` | `en`, `zh` | Selects English or Simplified Chinese labels |

### Deep Links

- [O3DE 06 with Scout (English)](https://nanhudev.github.io/stanceik/play/?clip=06&actor=scout&lang=en)
- [O3DE 08 with Hauler (English)](https://nanhudev.github.io/stanceik/play/?clip=08&actor=hauler&lang=en)
- [Built-in walk with Original (English)](https://nanhudev.github.io/stanceik/play/?clip=walk&actor=original&lang=en)

## Motion Credit

Motion adapted from [Benjamin Jillich / Open 3D Engine](https://docs.o3de.org/blog/posts/blog-motionmatching/) (*Motion Matching in O3DE, a Data-Driven Animation Technique*) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Reproducible Build

Run all commands from the repository root with Python 3.12 after `npm ci && npm run build` and installing `.[video]`. Release wheels remain unchanged. Keep all staging, template, and test files outside `public`.

### Step 1 — Build the Gallery

Follow [docs/gameplay.md](../../docs/gameplay.md) to obtain `original.mp4` and `out`, then build the gallery into `public`.

```sh
python -m bench.gallery original.mp4 out public
```

### Step 2 — Gather Godot 4.8 Export Inputs

Download `StanceIK-Godot-v0.2.0.zip` from the [v0.2.0 release](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0) and place the official Godot 4.8 stable editor on `PATH` as `godot`.

Create `templates/` at the repository root and place `web_nothreads_release.zip` from the official Godot 4.8 export templates inside it along with the required upstream notice files listed in [templates.json](templates.json). The build verifies the pinned SHA-256 hashes from [templates.json](templates.json) automatically.

| File in `templates/` | Upstream URL |
| --- | --- |
| `LICENSE.txt` | https://raw.githubusercontent.com/godotengine/godot/4.8-stable/LICENSE.txt |
| `COPYRIGHT.txt` | https://raw.githubusercontent.com/godotengine/godot/4.8-stable/COPYRIGHT.txt |
| `EMSCRIPTEN_LICENSE.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/LICENSE |
| `libc.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/libc/musl/COPYRIGHT |
| `libcxx.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/libcxx/LICENSE.TXT |
| `compiler-rt.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/compiler-rt/LICENSE.TXT |
| `libcxxabi.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/libcxxabi/LICENSE.TXT |

### Step 3 — Export, Link, and Serve

From the repository root, build the arena and start a local HTTP server.

```sh
python engine/browser/build.py --source-zip StanceIK-Godot-v0.2.0.zip --templates templates --godot "$(command -v godot)" --gallery public --out public/play --results arena-results --audit --check --link
python -m http.server 8000 --bind 127.0.0.1 --directory public
```

Passing `--link` is opt-in when `--out` is `<gallery>/play`. It injects `data-arena` into the site index to enable launch buttons.

Configure HTTP hosting to serve `.wasm` files as `application/wasm`. Cross-origin isolation headers are unnecessary for this single-threaded build. Access the export over HTTP on `127.0.0.1` port 8000. Opening local file paths directly is unsupported.

## Optional Verification

The optional test commands assume locally resolvable Playwright 1.62.1 and Chrome. Set `PLAYWRIGHT_PATH` and `CHROME` to specify custom local paths when needed. Keep `arena-temp` and `arena-results` outside `public`.

```sh
ARENA_ROOT="$PWD/arena-temp" ARENA_OUT="$PWD/public/play" ARENA_RESULTS="$PWD/arena-results" node engine/browser/verify.cjs
ARENA_ROOT="$PWD/arena-temp" ARENA_OUT="$PWD/public/play" ARENA_RESULTS="$PWD/arena-results" node engine/browser/links.cjs public
```

`verify.cjs` checks archive integrity, scene loading, and core locomotion paths. `links.cjs public` checks gallery launch links and returning from the arena back to the gallery.
