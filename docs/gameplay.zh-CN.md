# 实机动作诊断（O3DE）

[English](gameplay.md) · [README](https://github.com/nanhudev/stanceik/blob/v0.2.0/README.zh-CN.md) · [基准评估](evaluation.md) · [在线画廊](https://nanhudev.github.io/stanceik/?lang=zh)

本文记录基于单一外部视频源的开发期诊断结果，素材取自 Benjamin Jillich / Open 3D Engine 的第三人称手柄控制演示（[Motion Matching 博客文章](https://docs.o3de.org/blog/posts/blog-motionmatching/)，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可），截取并处理为 12 段修改片段。原始视频 URL、许可链接与预期 `sha256` 校验值均记录于 [bench/data/o3de.json](../bench/data/o3de.json)。带完整署名的纯动作结果随 [v0.2.0 发布页](https://github.com/nanhudev/stanceik/releases/tag/v0.2.0) 中的 `StanceIK-O3DE-v0.2.0.zip` 提供。

## 范围与说明

- **序列规模。** 取原片前 1710 帧（30 fps，共 57 秒），划分为 12 段连续截取片段，涵盖 452 帧筛选视觉更新，未知接触状态不计入评分。
- **独立 AI 视觉标注。** 所选图像的视觉接触标注由独立 AI 评审在不接触解算器预测结果的条件下完成，不属于人类标注，也不包含测力台采集或度量级真值。
- **开发调优序列。** 开发者在调参阶段使用过该单源序列，因此本组指标不属于盲测留出测试集，也不作 SOTA 或商业级对等宣称。不同样本的结果存在差异。
- **联合模式对比。** 启用 `--follow-camera` 会同时改变镜头运动估计与后续稳定求解，下表反映两种完整模式的联合结果，不属于单变量消融。各接触区间内仍存在残留滑步。

## 固定机位与跟随镜头指标

| 置信度子集 | 计分整足观测数 | 接触 F1（固定 → 跟随） | 标记点跨度段数 | GLB 水平均速（固定 → 跟随） |
| --- | --- | --- | --- | --- |
| 中 + 高置信度 | 603 | 0.2190 → 0.8576 | 201 | 164.26 → 52.48 cm/s |
| 仅高置信度 | 314 | 0.2262 → 0.8971 | 72 | 166.65 → 20.78 cm/s |

整足接触 F1 独立计算。标记点跨度段指相邻两次已标注更新中，同一脚跟或脚尖在两帧均被判为着地的区间。水平均速以驱动骨架估计尺度在 90 Hz 下采样计算，等于跨度内 GLB 水平总位移除以跨度秒数，直接在已标注跨度上统计，不受解算器预测接触掩码筛选。

## 被拒衔接恢复与高速转镜示例

仅针对主追踪中被拒的帧间衔接，跟随镜头解算器会在原始视频帧上执行第二轮恢复。该步骤比对远景纹理射线或地面梯度以估算偏航角，对齐投影后的地面外观，并验证新提取的角点。算法本身与以下示例均独立于任何可选研究模型。

以高速转镜的 O3DE 片段 10 为例，全程净重建镜头转动幅度约 307 度，第二轮恢复找回了 23 处失败衔接，该片段未生成符合条件的循环动画。

## Godot 4.8 循环验证

12 段纯动作结果中导出的 10 段循环动画在 Godot 4.8 中各自连续运行 10 圈（总计 200 次足部事件），衔接缝隙误差为 0，控制器路径相对导出动画数据的最大误差 `< 0.10 mm`。该指标仅检验导出数据回放一致性，不代表实拍真值精度。

## 复现方式

从 [bench/data/o3de.json](../bench/data/o3de.json) 复制 `origin` 链接获取 `original.mp4` 并核验预期 `sha256`。安装 `.[video]` 扩展依赖并完成 `stanceik setup` 后，在仓库根目录使用全新的输出目录与文件名执行以下命令。

```bash
python -m bench.gameplay out --source original.mp4 --cast > scores.json
python -m bench.bundle original.mp4 out pack.zip
```
