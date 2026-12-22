# StanceIK Web Arena

[English](README.md) | [进入试玩](https://nanhudev.github.io/stanceik/play/?clip=06&actor=scout&lang=zh)

单线程 Godot 4.8 WebGL2 网页导出版本，在包含 6 个标记点的测试跑道上运行预计算 3D 移动动画，选用三组内置移动循环（`06`、`08`、`walk`）之一驱动三个角色骨架（`scout`、`hauler`、`original`）。网页试玩场地不包含视频上传与姿态检测功能。

## 操作方式

| 输入 | 功能 |
| --- | --- |
| `WASD`、方向键、手柄或虚拟摇杆 | 移动 |
| `Shift` | 加速 |
| `Tab` | 切换角色 |
| `C` | 切换视角（跟随与俯视） |
| `Space` | 暂停 |

触屏设备使用屏幕虚拟摇杆与界面按钮操作。无头集成检查验证场景加载与核心移动路径。物理手柄、音频与硬件设备表现需在目标环境单独验证。

## 无障碍与回退

所有核心操作均支持纯键盘完成，同时支持指针、手柄与触屏输入。界面标签通过 `lang` 在英文与简体中文之间切换，点击「返回画廊」可返回静态画廊页面。

运行试玩场地需要支持 WebGL2 与 WebAssembly 的浏览器。缺少 WebGL2 支持时，加载提示会说明需支持 WebGL2，静态画廊页面与独立 Godot 源码包可作为回退入口继续访问。

## URL 参数与深链接

| 参数 | 可选值 | 说明 |
| --- | --- | --- |
| `clip` | `06`、`08`、`walk` | 选择 O3DE 06 跟随镜头循环、O3DE 08 跟随镜头循环或内置原始行走循环 |
| `actor` | `scout`、`hauler`、`original` | 选择当前角色骨架 |
| `lang` | `en`、`zh` | 选择英文或简体中文界面标签 |

### 深链接示例

- [O3DE 06 与 Scout（简体中文）](https://nanhudev.github.io/stanceik/play/?clip=06&actor=scout&lang=zh)
- [O3DE 08 与 Hauler（简体中文）](https://nanhudev.github.io/stanceik/play/?clip=08&actor=hauler&lang=zh)
- [内置原始行走与 Original（简体中文）](https://nanhudev.github.io/stanceik/play/?clip=walk&actor=original&lang=zh)

## 动作来源与许可

动作改编自 [Benjamin Jillich / Open 3D Engine](https://docs.o3de.org/blog/posts/blog-motionmatching/)（*Motion Matching in O3DE, a Data-Driven Animation Technique*），采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可。

## 可复现构建

所有命令均在仓库根目录使用 Python 3.12 执行，前提为已完成 `npm ci && npm run build` 并安装 `.[video]`。发布 wheel 包保持不变。所有暂存、模板与测试文件均放在 `public` 目录之外。

### 步骤 1 — 构建画廊

按 [docs/gameplay.zh-CN.md](../../docs/gameplay.zh-CN.md) 生成 `original.mp4` 与 `out`，再将画廊输出到 `public`。

```sh
python -m bench.gallery original.mp4 out public
```

### 步骤 2 — 准备 Godot 4.8 导出文件

从 [v0.2.0 发布页](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0) 下载 `StanceIK-Godot-v0.2.0.zip`，并将官方 Godot 4.8 稳定版编辑器以 `godot` 命令加入 `PATH`。

在仓库根目录创建 `templates/`，放入官方 Godot 4.8 导出模板中的 `web_nothreads_release.zip`，并按 [templates.json](templates.json) 中的准确文件名与上游链接放入所需声明文件。构建脚本会自动校验 [templates.json](templates.json) 中固定的 SHA-256 哈希值。

| `templates/` 中的文件名 | 上游链接 |
| --- | --- |
| `LICENSE.txt` | https://raw.githubusercontent.com/godotengine/godot/4.8-stable/LICENSE.txt |
| `COPYRIGHT.txt` | https://raw.githubusercontent.com/godotengine/godot/4.8-stable/COPYRIGHT.txt |
| `EMSCRIPTEN_LICENSE.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/LICENSE |
| `libc.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/libc/musl/COPYRIGHT |
| `libcxx.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/libcxx/LICENSE.TXT |
| `compiler-rt.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/compiler-rt/LICENSE.TXT |
| `libcxxabi.txt` | https://raw.githubusercontent.com/emscripten-core/emscripten/6.0.12/system/lib/libcxxabi/LICENSE.TXT |

### 步骤 3 — 导出、关联画廊并启动服务

在仓库根目录执行构建并启动本地 HTTP 服务。

```sh
python engine/browser/build.py --source-zip StanceIK-Godot-v0.2.0.zip --templates templates --godot "$(command -v godot)" --gallery public --out public/play --results arena-results --audit --check --link
python -m http.server 8000 --bind 127.0.0.1 --directory public
```

当 `--out` 设为 `<gallery>/play` 时，可按需开启 `--link`。该参数会向站点首页注入 `data-arena` 属性以启用试玩入口按钮。

托管该导出产物时，HTTP 服务需将 `.wasm` 文件的响应类型设为 `application/wasm`。单线程版本无需配置跨源隔离请求头。通过 `127.0.0.1` 8000 端口的 HTTP 地址访问页面，直接打开本地文件路径不受支持。

## 可选验证

以下可选测试命令假设本地可解析 Playwright 1.62.1 与 Chrome，必要时可通过 `PLAYWRIGHT_PATH` 与 `CHROME` 指定本地路径。`arena-temp` 与 `arena-results` 均保持在 `public` 目录之外。

```sh
ARENA_ROOT="$PWD/arena-temp" ARENA_OUT="$PWD/public/play" ARENA_RESULTS="$PWD/arena-results" node engine/browser/verify.cjs
ARENA_ROOT="$PWD/arena-temp" ARENA_OUT="$PWD/public/play" ARENA_RESULTS="$PWD/arena-results" node engine/browser/links.cjs public
```

`verify.cjs` 校验归档完整性、场景加载与核心移动路径。`links.cjs public` 校验画廊入口链接及从试玩场地返回画廊的跳转。
