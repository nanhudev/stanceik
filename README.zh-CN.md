# StanceIK

[English](README.md) · [在线画廊](https://nanhudev.github.io/stanceik/?lang=zh) · [实机诊断](docs/gameplay.zh-CN.md) · [基准评估](docs/evaluation.md) · [Godot 沙盒](engine/README.zh-CN.md) · [v0.2.0 发布包](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0) · [StanceIK Web Arena](engine/browser/README.zh-CN.md)

StanceIK 是一款 MIT 协议的接触感知 3D 动作解算器。v0.2.0 面向带跟随镜头的实机手柄录像、实拍视频与 33 点姿态轨迹，提取带落脚约束的单人 GLB 与 BVH 动画。导出的标准 GLB 与 BVH 文件可通过常规导入直接载入 Blender 或游戏引擎，无需安装 Blender 插件。

[![StanceIK 预览图，左侧为带动画的风格化机器人，右侧嵌入 O3DE 实机片段，底部为足部接触时间线](docs/gameplay.webp)](https://nanhudev.github.io/stanceik/?lang=zh)

[Benjamin Jillich / Open 3D Engine](https://docs.o3de.org/blog/posts/blog-motionmatching/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [StanceIK](https://github.com/nanhudev/stanceik/blob/main/docs/gameplay.md)

打开[公开静态画廊](https://nanhudev.github.io/stanceik/?lang=zh)即可在浏览器中查看预计算结果，涵盖三段 Open 3D Engine 实机片段（06、08、10）以及内置带参考支撑的渲染行走片段。支持拖拽时间轴、对比固定机位假设与跟随镜头解算、查看地面轨迹与落脚时间线，并预览 Scout 和 Hauler 重定向效果。如需处理本地自有素材，请运行本地 Python Studio。

在支持 WebGL2 的浏览器中打开 [Godot 4.8 网页试玩场地](https://nanhudev.github.io/stanceik/play/?clip=06&actor=scout&lang=zh)，支持 WASD 或触屏摇杆移动、Shift 加速、Tab 切换角色、C 切换俯视视角与 6 个标记点（适用于 O3DE 06/08 跟随镜头及内置原始行走）。

## 快速开始

克隆仓库并在 Python 3.12 虚拟环境中安装视频与本地 Studio 扩展依赖。

```bash
git clone https://github.com/nanhudev/stanceik.git
cd stanceik
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[video,studio]'
```

视频姿态提取前需先运行一次 `stanceik setup`。该可选命令会校验并下载 Google 公开的 MediaPipe Pose Landmarker full float16 v1 模型（约 9.4 MB），本仓库不随附模型权重。

```bash
stanceik setup
stanceik solve play.mp4 --follow-camera --cast -o take
```

若已知像素焦距，可附加 `--focal-px FX`。命令行默认按固定机位求解（`stanceik solve stanceik/viewer/demo/walk.mp4 -o result --cast`）。对保留地面观测数据的 `track.json` 重新解算时，同样需要传入 `--follow-camera`。

启动本地回环 Studio 界面即可交互式预览并处理自有视频。

```bash
stanceik studio --port 7864
```

单视频导入时，Studio 界面默认开启镜头追踪，取消勾选即可切换为固定机位。视频输入支持 512 MB 以内的 MP4、MOV、AVI、MKV 或 WebM 文件，默认按最高 30 fps 采样最多 900 帧（支持 `--fps` 最高 120 及 `--max-frames`）。

若已有兼容的 33 点原始 JSON 轨迹，仅安装轻量核心包即可求解，整个核心流程不依赖视频像素或学习模型。

```bash
python -m pip install -e .
stanceik solve stanceik/viewer/demo/track.json -o track-result
```

## v0.2.0 发布文件

[v0.2.0 发布页](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0) 提供以下四个发布文件。

- `StanceIK-O3DE-v0.2.0.zip` 包含 12 段纯动作结果（含 10 段循环动画）、署名信息、评测数据及 Godot 步幅检查器，不含原始视频。
- `StanceIK-Godot-v0.2.0.zip` 为独立可运行的 Godot 4.8 运动沙盒，内置三套原创角色骨架与自带渲染行走片段，不含外部实机录像。按键说明与循环拖入预览见 [engine/README.zh-CN.md](engine/README.zh-CN.md)。
- `stanceik-0.2.0-py3-none-any.whl` 为可直接安装的 v0.2.0 Python wheel 包。
- `SHA256SUMS` 为发布文件的 SHA-256 校验文件。

## 输出文件、重定向与多模式

每次解算都会写入一个新的输出目录。

| 文件 | 说明 |
| --- | --- |
| `motion.glb`、`motion.bvh` | 经落脚稳定的 21 关节参数化人偶动画（BVH 单位为米） |
| `before.glb`、`before.bvh` | 保持相同平滑、地面调平、骨长与二段 IK 的未稳定基线 |
| `report.json` | 接触区间、地面拟合、腿长、覆盖率，以及回退静态机位时的 `follow_camera.applied` 与 `reason` |
| `track.json` | 33 点姿态轨迹及视频提取时保留的地面观测数据 |
| `root.glb`、`inplace.glb`、`game.json` | 含根位移片段、原地片段与预测接触元数据 |
| `cycle.glb`、`loop.glb` | 当 `game.json` 中 `stride != null` 时输出的可循环片段 |
| `scout_*.glb`、`hauler_*.glb` | 使用 `--cast` 时导出的 Scout 与 Hauler 重定向文件 |

![Scout 与 Hauler 角色骨架](docs/rigs.png)

```bash
stanceik retarget take/motion.glb stanceik/characters/scout.glb -o scout-walk.glb
stanceik retarget take/motion.glb hero.glb -o hero-walk.glb
```

外部自定义骨架的重定向支持目前受限。将 `motion.glb`、`motion.bvh` 或重定向后的 GLB 载入 Blender 时，直接通过常规 GLB 或 BVH 导入即可，无需额外插件。

双目时间对齐机位通过 `--assist` 作为独立模式运行，支持 TOML 或 JSON 标定文件（`--camera-names` 用于 TOML），未提供标定时执行纯动作朝向辅助。

```bash
stanceik solve cam1.mp4 --assist cam2.mp4 --calibration calibration.toml --camera-names 1 2 --offset-s 0 -o paired-take --cast
```

`--assist` 与 `--follow-camera` 不可同时使用。`--prior` 为显式可选实验参数，需由用户自行提供文件，仓库不随附也不承诺任何预训练权重。

## 解算说明与局限

核心解算流程在平滑前执行左右侧成对追踪，拟合焦距并完成 Y-up 平面调平，支持停帧处理与可选开场重试，构建允许倒退行走的身体朝向路径，结合支撑相约束求解根节点、膝关节与足部枢轴以及定长二段解析 IK，并导出稀疏 GLB 腿部关键帧以抑制帧间插值漂移。

跟随镜头模式要求画面中存在单一可见直立主体、带纹理的平坦地面以及恒定的焦距与俯仰角。仅针对被拒的帧间衔接，解算器会在原始视频帧上运行第二轮恢复，通过比对远景纹理射线或地面梯度估算偏航角，对齐投影后的地面纹理外观，并验证新提取的角点。该恢复流程独立于任何可选研究模型。若追踪仍无法成立，解算器会回退至静态机位，并在 `report.json` 的 `follow_camera.applied` 与 `reason` 字段写入原因。

单源 O3DE 开发诊断见 [docs/gameplay.zh-CN.md](docs/gameplay.zh-CN.md)（其中高速转镜的 O3DE 片段 10 全程净重建镜头转动幅度约 307 度，恢复了 23 处失败衔接，没有符合条件的循环动画），固定机位基准见 [docs/evaluation.md](docs/evaluation.md)（由 `bench/benchmark.py` 与 `bench/filmed.py` 计算）。不同样本上的表现存在差异，解算结果属于单目运动估计，不构成真值保证。已知局限包括尺度不确定、残留滑步、未消解遮挡、切镜、镜头滚转、多人场景、低纹理或非平面地面、变焦或俯仰角变化、受限的异构骨架适配，以及未涵盖手部与面部动画。

## 致谢与许可

StanceIK 源码采用 MIT 协议发布，不附带模型权重。视频姿态提取通过 `stanceik setup` 按需下载 [MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker)。视频管线与前端预览基于 [PyAV](https://github.com/PyAV-Org/PyAV)、[Three.js](https://threejs.org/) 与 [Lucide](https://lucide.dev/) 构建，第三方许可声明见 [stanceik/viewer/NOTICES.txt](stanceik/viewer/NOTICES.txt).
