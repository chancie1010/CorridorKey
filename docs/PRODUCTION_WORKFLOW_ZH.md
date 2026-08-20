# CorridorKey 角色视频生产流程（RTX 5090 / Web 运行时）

> 本文侧重算法参数。机器、素材来源、两套 NAS、CBT 替换路径、从新素材到发布回滚的完整操作请见 [`HYBRID_RGB_MATTING_HANDOFF_ZH.md`](HYBRID_RGB_MATTING_HANDOFF_ZH.md)。

本文记录本 Fork 在角色绿幕视频上的实际生产方案。目标是保留发丝、半透明边缘和轻微运动模糊，同时把结果打包成前端可以直接使用的两类资产：

- 左侧前景色、右侧灰度 Alpha 的 H.264 MP4；
- 带透明通道的动画 WebP。

## 先读许可证

本仓库保留上游 `CorridorKey` 名称及原始许可证。当前许可证不是普通的宽松开源许可证：

- 允许把工具用于商业项目中的图像处理，但仍受 CC BY-NC-SA 4.0 和附加条款约束；
- 禁止把工具重新打包或作为独立产品转售；
- 禁止用它提供收费 API 或收费推理服务；
- 集成进商业软件或商业推理服务前，需要取得 Corridor Digital 的单独书面许可；
- 公开发布 Fork 或衍生版本时必须保留名称、署名与相同或实质等价的许可条款。

这里仅概述仓库内的许可证，不构成法律意见。部署前请完整阅读 [`LICENSE`](../LICENSE)。

## 生产参数

我们验证过的默认参数如下：

| 项目 | 参数 |
|---|---|
| GPU | NVIDIA RTX 5090（32 GB） |
| 输入 | sRGB / Rec.709 绿幕视频 |
| AlphaHint | BiRefNet `General`，`dilate_radius=0` |
| CorridorKey 后端 | Torch / CUDA |
| 推理尺寸 | 2048 |
| 内置 despill | 5/10 |
| despeckle | 关闭 |
| refiner | 1.0 |
| tiled inference | 关闭 |
| screen color | 明确指定 `green` |
| WebP | 18 fps，quality 75 |
| Packed MP4 | 源帧率，`yuv420p`；基线版 CRF 15，Hybrid 清晰版 straight RGB + CRF 10 |

对于约 5 秒、121 帧的 1080×1920 输入，RTX 5090 上 CorridorKey 模型阶段实测约 3 分钟。不同分辨率、驱动和并发负载会改变耗时。

## 1. 安装

按上游文档安装 CUDA 环境：

```bash
uv sync --extra cuda
```

还需要系统可执行的 `ffmpeg`，且构建中包含：

- OpenEXR 解码；
- `libx264`；
- `libwebp` 和 `libwebp_anim`。

首次运行会下载 CorridorKey 模型。若环境禁止联网，请提前把模型放进 `CorridorKeyModule/checkpoints/`。

## 2. 素材目录

每条视频使用独立目录：

```text
ClipsForInference/
└── example_character_handhold/
    ├── Input.mp4
    └── AlphaHint/
```

同一批次可以放多条视频。不要把测试片、历史废弃角色或多个清晰度版本同时放进生产批次。

## 3. 生成 AlphaHint

上游 CLI 的 `generate-alphas` 使用 GVM；本方案使用较轻量的 BiRefNet `General` 生成粗遮罩。AlphaHint 不需要精修，关键是主体覆盖完整、不要过度膨胀。

如果使用仓库的 Python API：

```python
from clip_manager import run_birefnet, scan_clips

run_birefnet(
    scan_clips(),
    device="cuda",
    usage="General",
    dilate_radius=0,
)
```

生成后，每条视频的 `AlphaHint/` 帧数必须与输入视频帧数一致。

## 4. CorridorKey 完整推理

不要设置较小的 `--max-frames`，否则只会得到测试片段。下面的命令不限制帧数：

```bash
OPENCV_IO_ENABLE_OPENEXR=1 \
CORRIDORKEY_SKIP_COMPILE=1 \
uv run python corridorkey_cli.py \
  --device cuda \
  run-inference \
  --backend torch \
  --srgb \
  --despill 5 \
  --no-despeckle \
  --image-size 2048 \
  --refiner 1.0 \
  --comp \
  --gpu-post \
  --no-tile \
  --screen-color green
```

核心输出位于：

```text
<clip>/Output/FG/*.exr
<clip>/Output/Matte/*.exr
```

`FG` 是 straight foreground，`Matte` 是 Alpha。生产打包以前不要只检查预览合成视频；必须核对两组 EXR 的数量。

## 5. 自动中档 / 强档去绿与打包

运行本 Fork 的辅助脚本：

```bash
uv run python scripts/package_adaptive_web_assets.py \
  --clip-dir ClipsForInference/example_character_handhold \
  --source-video ClipsForInference/example_character_handhold/Input.mp4 \
  --output-dir Output/example_character_handhold/corridorkey
```

脚本先在最多 24 个均匀采样帧上评估发丝和轮廓边缘的残余绿色。

### 默认中档

- 边缘环：Alpha 膨胀 5 次减腐蚀 5 次，增益 5；
- 去绿强度：0.90；
- 绿色容差：1/255。

### 自动切强档

满足任一条件时切换强档：

```text
边缘像素中残绿 > 8/255 的比例 >= 8%，且 P95 >= 10/255
或
边缘残绿加权均值 >= 4/255
```

强档扩大边缘环并提高去绿强度。判定结果保存在 `residual_green_score.json`，不需要给每个角色手工配置。

### 输出

```text
<output>/
├── main_video_alpha_packed_corridorkey.mp4
├── main_video_alpha_animation_corridorkey.webp
├── frame_001_corridorkey.webp
├── residual_green_score.json
└── manifest.json
```

Packed MP4 的左半边是已经去绿的 RGB，右半边是灰度 Alpha。前端按左右各一半采样，使用右半边控制左半边透明度。透明 WebP 可直接叠在任意背景上播放。

## 5.1 清晰度优化：Hybrid RGB

CorridorKey 的 Alpha 对发丝、半透明边缘和运动模糊更可靠，但模型重建整个人物的 RGB 时可能软化脸部与衣服纹理。牵手视频的清晰版采用 Hybrid RGB：

1. Alpha 完全沿用 CorridorKey 的 `Matte`，不重新猜边界；
2. 发丝、轮廓和半透明区域继续使用 CorridorKey 的 `FG`；
3. 仅在 `Alpha >= 0.90` 且距离轮廓足够远的安全实心区域逐渐恢复原始绿幕视频 RGB；
4. 4–12 像素的过渡带使用 smoothstep 平滑混合，避免出现硬接缝；
5. 原始 RGB 先做非模糊型去绿，再沿用自动中档 / 强档边缘去绿；
6. 最终 Packed MP4 使用 straight RGB + Alpha、H.264 CRF 10。

对应脚本：

```bash
python scripts/build_hybrid_rgb_clip.py \
  --source-video <clip>/Input.mp4 \
  --corridorkey-fg-dir <clip>/Output/FG \
  --matte-dir <clip>/Output/Matte \
  --output-clip-dir <temporary-hybrid-clip>

python scripts/package_adaptive_web_assets.py \
  --clip-dir <temporary-hybrid-clip> \
  --source-video <clip>/Input.mp4 \
  --output-dir <nas-output>/corridorkey_hybrid_rgb_v1 \
  --packed-alpha-mode straight \
  --packed-crf 10
```

这里的 `straight` 很重要：当前端上 shader 会在合成阶段执行一次 `RGB × Alpha`。如果打包时提前把 RGB 乘过 Alpha，端上再次相乘会使边缘近似变成 `Alpha²`，细发丝和软边会被额外压暗。

批量发布时使用正式角色审计清单驱动 `scripts/package_hybrid_handhold_batch.py`，不要直接遍历历史素材目录。Hybrid EXR 只作为开发机临时计算数据；最终 MP4、WebP、manifest、发布清单和回滚清单必须保存到 NAS。

## 6. 每条视频的验收项

必须逐条检查：

1. 输入帧数、`FG` 帧数、`Matte` 帧数和 Packed MP4 帧数一致；
2. Packed MP4 宽度是单画面宽度的两倍，高度不变；
3. Packed MP4 使用 `yuv420p`，帧率与源视频一致；
4. WebP 是 RGBA，Alpha 最小值与最大值不是同一个值；
5. `manifest.json`、`residual_green_score.json` 和三个媒体文件都存在且非空；
6. 在深色、浅色和高饱和背景上各抽查至少一帧；
7. 重点查看发丝、衣服透明装饰、手指缝隙和运动模糊；
8. 强档比例异常升高时暂停批次，先排查绿幕或颜色空间是否变化。

## 7. 批处理建议

- 先固化源视频清单，再生成目录；不要直接遍历包含历史文件的素材盘；
- 模型阶段放在 `tmux` 等持久会话中运行；
- 先集中生成 AlphaHint，再加载一次 CorridorKey 模型顺序处理整批视频；
- 每条成品写入独立输出目录，保留旧算法版本，避免覆盖后无法 A/B；
- 对失败项使用上游 `--skip-existing` 从已有帧继续；
- 批次结束后输出成功、失败、强档数量和路径清单。

## 8. 与上游的差异

上游 CorridorKey 负责高质量 foreground/alpha 分离。本 Fork 增加的是生产侧约定：

- BiRefNet `General` 的 AlphaHint 配置；
- RTX 5090 上验证过的非交互参数；
- 默认中档、超阈值强档的自动去绿规则；
- 前端左右分布 MP4 与透明 WebP 打包；
- 面向批量任务的验收清单和 manifest。

这些逻辑不是上游模型能力的一部分，修改阈值或输出格式时应保留版本记录并重新做背景合成测试。
