# StanceIK

[English](README.md) · [在线演示](https://nanhudev.github.io/stanceik/) · [评测说明](docs/evaluation.md)

StanceIK 是一款原创的 MIT 开源接触感知三维动作求解器，可将 33 点姿态轨迹或固定机位视频解算为带落地约束的 GLB 与 BVH 动画。

[![StanceIK 交互演示展示原创程序驱动着装运动员的视频与同步 GLB 预览](docs/walk.webp)](https://nanhudev.github.io/stanceik/)

点击上方动图即可访问[公开交互演示](https://nanhudev.github.io/stanceik/)。演示内容为本项目原创的程序驱动着装运动员视频，并与 Three.js GLB 预览器同步播放，便于在浏览器中直接检查足部接触区间、根节点位移以及优化前后对比。

## 快速开始

从全新克隆仓库开始，使用 Python 3.12 创建虚拟环境并安装视频与本地 Studio 依赖。

```bash
git clone https://github.com/nanhudev/stanceik.git
cd stanceik
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[video,studio]'
```

如需从视频中提取姿态，请先运行一次 `stanceik setup`。该可选命令会经校验下载 Google 公开的 MediaPipe Pose Landmarker full float16 v1 模型（约 9.4 MB），本仓库不重新分发模型权重。

```bash
stanceik setup
stanceik solve stanceik/viewer/demo/walk.mp4 -o result --cast
```

如需在本地回环地址交互式处理自己的视频，可在 7864 端口启动内置 Studio。

```bash
stanceik studio --port 7864
```

视频输入支持 MP4、MOV、AVI、MKV 或 WebM，单文件上限 512 MB，默认以最高 30 fps 采样至多 900 帧，要求固定机位且画面中包含单人全身。

### 独立处理 33 点姿态轨迹

若你已有兼容的 33 点原始 JSON 轨迹，只需安装轻量核心包即可直接解算，无需安装视频或 Studio 依赖。

```bash
python -m pip install -e .
stanceik solve stanceik/viewer/demo/track.json -o track-result
```

### 常用命令行参数

| 参数 | 说明 |
| --- | --- |
| `--focal-px` | 可选的已知相机像素焦距，适用于画面视差较弱的场景 |
| `--fps` | 目标采样与导出帧率（视频输入默认 30 fps，最高 120 fps） |
| `--max-frames` | 视频最大采样帧数（默认 900） |

## 输出文件

每次解算都会新建输出目录，同时保存接触稳定后的结果与未稳定的基线对照文件。

| 文件 | 内容说明 |
| --- | --- |
| `motion.glb` | 绑定于原创参数化运动人物的 glTF 动画，含 21 个关节与单个刚性分区蒙皮网格 |
| `motion.bvh` | 以米为单位并按标称目标帧率重采样的 BVH 骨骼动画 |
| `report.json` | 接触区间、相机模型诊断、地面法向与偏移、腿长及帧覆盖统计 |
| `track.json` | 解算器使用的提取或输入 33 点姿态轨迹 |
| `before.glb` | 未施加落地约束的基线 glTF 动画，用于前后对比 |
| `before.bvh` | 以米为单位的基线 BVH 动画 |
| `root.glb` | 根节点路径 |
| `inplace.glb` | 原地循环 |
| `game.json` | 根节点路径 · 预测接触 |
| `cycle.glb*` | 循环播放 · 根节点路径 |
| `loop.glb*` | 循环播放 · 原地循环 |
| `scout_*.glb, hauler_*.glb` | 绑定 · `--cast` |

`*` `game.json` → `stride != null`

### 绑定 · GLB

![Scout · Hauler](docs/rigs.png)

```bash
stanceik retarget result/motion.glb stanceik/characters/scout.glb -o scout-walk.glb
stanceik retarget result/motion.glb hero.glb -o hero-walk.glb
```

### 视频 × 2

```bash
stanceik solve cam1.mp4 --assist cam2.mp4 --calibration calibration.toml --camera-names 1 2 --offset-s 0 -o take --cast
```

## 求解原理

StanceIK 同时读取 3D 世界关节点、2D 源图像像素坐标及逐点置信度。若某帧最大世界置信度不超过 0.035，该帧会被记为未观测或缺失世界帧，有效图像帧单独统计，全程未超过该阈值的关节点也会在 `report.json` 中标记为未观测关节点，不会当作可靠观测参与拟合。

求解器采用置信度加权的迭代重加权最小二乘在整段序列上拟合单一焦距，并据此选择 `perspective`、`weak_perspective` 或 `world_only` 相机模式。当单目深度透视缩短导致视差病态时，系统会标记 `uncertain_camera`，并在未提供 `--focal-px` 时对焦距估计进行限幅，避免尺度抖动放大为虚假位移。

针对左右脚跟与脚尖共四个标记点，系统通过两状态动态规划识别稳定的接触区间。在固定机位下，落地足部在图像像素中保持近乎静止，即使单目深度难以观测也依然成立，因此当世界深度接触稀疏或相机视差不确定时，求解器会切换到图像空间足部支撑证据。

首轮无地面约束轨迹用于估计相机俯仰并校准 Y 轴向上的平坦地面，无需预设水平机位。随后的稳定解算在接触约束下优化根节点轨迹，并在依赖图像接触时仅保留相机支持的慢变深度趋势，最后执行足部锁定并在 21 关节骨架上通过定长二骨解析 IK 求解下肢姿态。

`before.glb` 与 `before.bvh` 基线使用完全相同的输入序列、关节点滤波平滑、地面校准、固定骨长与二骨 IK，仅去掉足部落地锁定与接触约束下的根节点轨迹调整。

## 评测与局限

各片段指标与评测方法见 [docs/evaluation.md](docs/evaluation.md)，由 `bench/benchmark.py`, `bench/filmed.py` 基于全帧已知支撑标注计算得出。README 正文不展示具体评测数值，以免脱离语境解读。

求解结果基于固定机位、单人全身与单一平坦地面的假设，严重遮挡、剧烈运镜、强透视缩短、多人同框以及手部细节和面部表情均超出当前 21 关节求解器的适用范围。

## 致谢与许可

StanceIK 源码基于 MIT 许可开源。视频姿态提取通过 `stanceik setup` 可选下载 [MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker) 模型，仓库不随附模型文件。视频管线与浏览器预览器依托 [PyAV](https://github.com/PyAV-Org/PyAV)、[Three.js](https://threejs.org/) 与 [Lucide](https://lucide.dev/) 构建，完整第三方声明与许可文本见 [stanceik/viewer/NOTICES.txt](stanceik/viewer/NOTICES.txt)。
