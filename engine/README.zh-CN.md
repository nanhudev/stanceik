# StanceIK Godot 运动沙盒

[English](README.md) · [项目说明](https://github.com/nanhudev/stanceik/blob/v0.2.0/README.zh-CN.md) · [在线画廊](https://nanhudev.github.io/stanceik/?lang=zh)

本独立 Godot 沙盒面向原创角色预览带落脚约束的移动效果，仅包含自带的内置渲染行走片段，不含任何外部录像。

## 在 Godot 4.8 中运行

使用 Godot 4.8 打开 `engine/project.godot` 并点击运行即可开始体验。

## 操作说明

| 按键或输入 | 功能 |
| --- | --- |
| `WASD`、方向键、手柄或虚拟摇杆 | 移动 |
| `Shift` | 加速 |
| `Tab` | 切换角色 |
| `C` | 切换镜头 |
| `F` | 开关诊断视图 |
| `B` | 开关落脚锁地 |
| `T` | 开关足迹轨迹 |
| `R` | 重置 |
| `Space` | 暂停 |
| `M` | 开关声音 |

## 拖入循环动画

可将生成的 `loop.glb` 直接拖入桌面端窗口预览自定义循环动画。使用重定向骨架时，请搭配对应的 JSON 文件。

## 验证范围说明

无头集成检查仅验证场景加载与核心运动逻辑，不对实体手柄、音频输出或具体硬件设备上的表现作保证。
