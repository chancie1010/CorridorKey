# CorridorKey Hybrid RGB 抠图方案完整交接

> - 文档状态：2026-08-20 已按开发机、CBT、两套 NAS 和当前代码回读核对。
> - 适用范围：角色绿幕视频，当前已在 CBT 的“牵手”视频上全量使用。微动立绘尚未全量接入，不要未经单独验收直接批量替换。
> - 当前生产版本：`corridorkey_hybrid_rgb_v1`。
> - 当前 CBT release：`corridorkey-hybrid-rgb-v1-20260811`，58 个正式角色，DB / 角色映射 / CDN 均为 58/58。

## 1. 一句话结论

这不是单纯的传统色键，也不是直接把 CorridorKey 输出的视频交给 App。完整方案是：

```text
绿幕源视频
  -> BiRefNet General 生成粗 AlphaHint
  -> CorridorKey 时序推理，生成 straight FG EXR + Alpha Matte EXR
  -> Hybrid RGB：边缘保留 CorridorKey，安全实心区恢复源视频清晰 RGB
  -> 自动残绿检测：默认中档，超过阈值自动切强档
  -> H.264 左右分屏 Packed MP4：左边 straight RGB，右边灰度 Alpha
  -> Asset Manager 上传内容寻址 OSS 对象
  -> 替换 CBT character_assets 的 interaction_video / hold_hand 绑定
  -> App 继续使用现有左右分屏 shader 合成透明角色
```

新方案没有改变 App 播放协议。App 不直接播放透明 WebP，也不需要增加新的播放器：仍从 `GET /api/v1/bonds/touch-config` 取得 `items[handhold].alpha_packed_url`，再用现有 shader 将左半边 RGB 与右半边 Alpha 合成。

## 2. 代码、机器和存储职责

### 2.1 代码仓库

| 项目 | 位置 |
|---|---|
| GitHub Fork | <https://github.com/chancie1010/CorridorKey> |
| 生产分支 | `codex/adaptive-matting-workflow` |
| Mac 本地项目 | `/Users/bilibili/Documents/tuzidong/CorridorKey-matting` |
| 2026-08-11 全批使用的基础提交 | `4b0e113` 及该分支后续修正 |

新任务开始前必须记录实际代码版本：

```bash
git status --short
git rev-parse HEAD
```

不要只复制 2026-08-11 开发机上的零散脚本作为长期代码源。那台机器的历史工作目录是一次性代码快照，不带 `.git`，而 Hybrid 工具当时还单独放在 `hybrid-tools-20260811/`。新任务应从 Fork 的生产分支创建独立运行目录。

### 2.2 执行机器

| 阶段 | 主机 | 登录用户 | 已核对配置 | 用途 |
|---|---|---|---|---|
| 抠图与封装 | `tzd-ali-sh-dev-all-gpu-1`（`10.202.78.89`） | `root` | RTX 5090 32607 MiB；驱动 610.43.02 | BiRefNet、CorridorKey、Hybrid RGB、FFmpeg 封装、开发 NAS release 构建 |
| CBT 发布与回读 | `tzd-ali-sh-cbt-all-gs-01`（`10.207.113.129`） | `dev` | Asset Manager + CBT MySQL + CBT NAS | 上传 OSS、切换 `character_assets`、DB/CDN 验收 |
| 操作端 | 用户 Mac | 当前用户 | 全局跳板 helper | 管理代码、进入两台机器、查看文档 |

跳板统一使用：

```bash
/Users/bilibili/jump --status
```

只有状态确实断开时才执行一次：

```bash
/Users/bilibili/jump --start
```

不要新建每个任务自己的 `/tmp` 跳板脚本，不要在聊天或文档中记录密码、TOTP、Cookie、签名 secret、OSS key 或数据库密码。

### 2.3 两套 NAS

两台机器都把各自 NAS 挂在 `/data/nas`，但背后不是同一个盘。只写逻辑路径会造成误判，交接时必须同时写 NFS 地址。

| NAS | NFS | 挂载机器 | 职责 |
|---|---|---|---|
| 开发环境 NAS | `0322204wbddcx0xs679-bqs12.cn-shanghai.nas.aliyuncs.com:/` | GPU 开发机 | 绿幕源素材长期归档、最终抠图母版、完整 release 主备份 |
| CBT NAS | `0321abikkigklvh5oon-ifh11.cn-shanghai.nas.aliyuncs.com:/` | CBT GS01 | CBT 就近 release、发布进度、最终绑定和回滚审计 |

确认自己看到的是哪套 NAS：

```bash
findmnt -T /data/nas -o SOURCE,TARGET,FSTYPE,OPTIONS -n
```

大文件、跨机器使用的文件和需要长期恢复的文件必须进入 NAS。`/data/yanye_matting` 只作为开发机计算缓存，不能成为唯一副本。

## 3. 当前已运行批次的真实路径

### 3.1 2026-08-11 历史计算目录

```text
/data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/
```

其中：

```text
ClipsForInference/       57 条正式 CorridorKey 任务
ClipsForInference_ab/     1 条江逾白清晰度 A/B 任务
```

58 条 Hybrid 任务最终实际读取分布：

```text
57 条 -> /data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/ClipsForInference/<clip-id>/
 1 条 -> /data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/ClipsForInference_ab/hold_hand_0d04..._clarity_ab/
```

历史 Hybrid 工具副本：

```text
/data/yanye_matting/experiments/corridorkey_ab_20260805/hybrid-tools-20260811/
```

历史 Hybrid 辅助 Python：

```text
/data/yanye_matting/experiments/corridorkey_ab_20260805/hybrid-runtime/bin/python
```

上述目录用于追溯本批，不是新任务的代码真源。

### 3.2 历史绿幕源素材

2026-08-11 批次从开发机缓存读取：

```text
/data/yanye_matting/work/<clip-id>/main_video.mp4
```

CorridorKey 任务中的 `Input.mp4` 是软链接，例如：

```text
/data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/ClipsForInference/
  hold_hand_4001859418cd49ce85968b9784058cd6_20260730/Input.mp4
    -> /data/yanye_matting/work/
       hold_hand_4001859418cd49ce85968b9784058cd6_20260730/main_video.mp4
```

`/data/yanye_matting/work` 是历史素材缓存，不是长期归档位置。当前机器下有其他历史实验和废弃角色，不能通过遍历该目录来决定正式批次。

### 3.3 新素材的标准来源路径

从本交接开始，新绿幕源视频应先归档到开发环境 NAS，再从计算目录建立软链接：

```text
/data/nas/tuzidong-video-matting/inputs/green-screen/handhold/<clip-id>/main_video.mp4
```

如果源文件最初由其他任务写到：

```text
/data/yanye_matting/work/<clip-id>/main_video.mp4
```

先复制到上述 NAS 目录并核对 SHA-256，不能只留下开发机副本。对微动立绘应使用独立类型目录：

```text
/data/nas/tuzidong-video-matting/inputs/green-screen/portrait-motion/<clip-id>/main_video.mp4
```

不要把牵手和微动立绘混在同一正式 inventory 中。

### 3.4 最终抠图成品路径

开发环境 NAS 单条成品：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/
  <clip-id>/corridorkey_hybrid_rgb_v1/
```

每条必须有六个文件：

```text
main_video_alpha_packed_corridorkey.mp4
main_video_alpha_animation_corridorkey.webp
frame_001_corridorkey.webp
residual_green_score.json
manifest.json
hybrid_manifest.json
```

版本目录不要混用：

| 路径 | 含义 | 是否作为当前新成品 |
|---|---|---|
| `/data/yanye_matting/outputs/bond-matting/<clip-id>/v3/` | 开发机历史 `bond_matting_v4 / v3` 缓存 | 否 |
| `/data/nas/tuzidong-video-matting/outputs/bond-matting/<clip-id>/corridorkey_adaptive_v1/` | 2026-08-10 CorridorKey + 自适应去绿旧正式版 | 仅回滚/对比 |
| `/data/nas/tuzidong-video-matting/outputs/bond-matting/<clip-id>/corridorkey_hybrid_rgb_v1/` | 当前清晰版 | 是 |

新任务必须写入独立 version 目录，不能用同名文件覆盖 `v3` 或 `corridorkey_adaptive_v1`。

批次汇总：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/
  _corridorkey_hybrid_rgb_v1_batch_summary.json
/data/nas/tuzidong-video-matting/outputs/bond-matting/
  _corridorkey_hybrid_rgb_v1_verification.json
```

### 3.5 Release 路径

开发环境 NAS 与 CBT NAS 使用相同逻辑路径，但属于不同 NFS：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/<release-id>/
```

当前 release：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/
  corridorkey-hybrid-rgb-v1-20260811/
```

当前 release 含 58 个角色、348 个运行时文件、`1,201,282,645` bytes。开发 NAS 保存完整媒体和构建审计；CBT NAS 额外保存实际发布时产生的：

```text
publication_progress.json
cbt_binding_manifest.json
cbt_handhold_catalog_before.jsonl
publication.log
```

其中 `cbt_binding_manifest.json` 是恢复当前角色绑定和构建下一次替换 release 的关键输入。不要假设两套 NAS 上同名目录的文件集合完全相同。

## 4. 算法与参数

### 4.1 BiRefNet：只负责粗 AlphaHint

使用：

```text
模型用途: General
dilate_radius: 0
设备: CUDA
```

BiRefNet 的输出只作为 CorridorKey 的提示，不是最终 Alpha。提示应覆盖完整人物，但不应向外过度膨胀。最终发丝和半透明区域由 CorridorKey 重新求解。

输出：

```text
<clip>/AlphaHint/*.png
```

AlphaHint 帧数必须与输入视频帧数一致。

### 4.2 CorridorKey：前景颜色与 Alpha 分离

生产参数：

| 参数 | 值 |
|---|---|
| backend | `torch` |
| device | `cuda` |
| colorspace | `--srgb` |
| image size | `2048` |
| built-in despill | `5` |
| despeckle | 关闭 |
| refiner | `1.0` |
| comp preview | 开启 |
| post process | GPU |
| tiled inference | 关闭 |
| screen color | 明确 `green` |
| max frames | 不设置，必须跑完整视频 |

核心输出：

```text
<clip>/Output/FG/*.exr       # straight foreground RGB
<clip>/Output/Matte/*.exr    # Alpha
```

`Output/<clip-id>_comp.mp4` 只是上游快速预览，不带独立可采样 Alpha，不能直接替换 App 资产。

### 4.3 Hybrid RGB：解决“发丝好但人物变糊”

CorridorKey 对发丝、透明材质、运动模糊和绿色光污染的求解较好，但如果整个人物 RGB 都使用模型重建结果，脸部和衣服实心纹理可能变软。因此 Hybrid RGB 只在安全实心区域恢复源视频 RGB。

默认参数来自 `scripts/build_hybrid_rgb_clip.py`：

| 参数 | 值 | 含义 |
|---|---:|---|
| `alpha_start` | `0.90` | Alpha 低于此值绝不恢复源 RGB |
| `alpha_full` | `0.995` | Alpha 到此值时透明度置信权重达到 1 |
| `core_start_px` | `4.0` | 距边缘小于 4 px 保持 CorridorKey RGB |
| `core_full_px` | `12.0` | 距边缘达到 12 px 时可完全使用源 RGB |
| `source_despill_strength` | `0.85` | 源 RGB 非模糊去绿强度 |
| `source_despill_tolerance_255` | `3.0` | 源 RGB 绿色超额容差 |

混合权重为：

```text
smoothstep(0.90, 0.995, Alpha)
  × smoothstep(4px, 12px, 到非实心边缘的距离)
```

结果：

- 发丝、轮廓、指缝、运动模糊、半透明材质：继续使用 CorridorKey FG；
- 脸部、衣服、身体等可靠实心区域：逐渐恢复源视频清晰 RGB；
- 4–12 px 过渡带：smoothstep 平滑混合，不产生硬接缝；
- Alpha：完全沿用 CorridorKey Matte，不重新猜边界。

### 4.4 自动中档 / 强档去绿

封装脚本会在最多 24 个均匀采样帧上检查 Alpha 边缘残绿。

中档默认值：

```text
edge_iterations = 5
edge_gain = 5.0
strength = 0.90
tolerance = 1/255
```

强档：

```text
edge_iterations = 7
edge_gain = 6.0
strength = 1.00
tolerance = 0
```

满足任一条件时自动切强档：

```text
fraction_over_8_255 >= 0.08 且 p95_255 >= 10
或 weighted_mean_255 >= 4
```

判定结果写入 `residual_green_score.json`。正常情况下不需要给每个角色单独调参；如果强档仍明显发绿，应回到绿幕、灯光、颜色空间或 AlphaHint 排查，而不是连续重复去绿。

### 4.5 App 封装契约

正式 MP4：

```text
容器/编码: MP4 / H.264
像素格式: yuv420p
宽度: 单画面宽度 × 2
高度: 与源画面相同
左半边: straight RGB
右半边: 灰度 Alpha
帧率: 与源视频一致
CRF: 10
faststart: 开启
```

`straight RGB` 很重要。现有 App shader 会执行一次 `RGB × Alpha`。如果封装阶段提前预乘，端上再次相乘后软边会接近 `Alpha²`，发丝和透明轮廓会额外发黑、发细。

透明 WebP 是预览和其他接入的辅助交付，不是当前 App 牵手播放主路径：

```text
动画 WebP: 18 fps, quality 75
首帧 WebP: quality 90
```

## 5. 新素材端到端复现

下面命令以单条牵手素材为例。批量任务也遵守同样目录和验收规则，只是 inventory 中包含多条。

### 5.1 定义任务变量

```bash
RUN_DATE=20260820
CLIP_ID=hold_hand_<source-character-id>_${RUN_DATE}
SOURCE_CHARACTER_ID=<创作侧源角色ID>
TARGET_CHARACTER_ID=<CBT正式character_id>
TARGET_PROJECT_ID=<CBT正式project_id>
CHARACTER_NAME=<角色名>

RUN_ROOT=/data/yanye_matting/experiments/corridorkey_${RUN_DATE}
REPO_ROOT=${RUN_ROOT}/CorridorKey
CLIP_ROOT=${REPO_ROOT}/ClipsForInference/${CLIP_ID}
SOURCE_ROOT=/data/nas/tuzidong-video-matting/inputs/green-screen/handhold
SOURCE_VIDEO=${SOURCE_ROOT}/${CLIP_ID}/main_video.mp4
OUTPUT_ROOT=/data/nas/tuzidong-video-matting/outputs/bond-matting
FINAL_DIR=${OUTPUT_ROOT}/${CLIP_ID}/corridorkey_hybrid_rgb_v1
INTERMEDIATE_ROOT=${RUN_ROOT}/hybrid-intermediate
```

`SOURCE_CHARACTER_ID` 与 `TARGET_CHARACTER_ID` 不是同一类 ID，不能互换：

- `SOURCE_CHARACTER_ID`：素材生成或创作侧使用的源角色 ID；
- `TARGET_CHARACTER_ID`：CBT `characters.character_id`，也是 App 请求触摸配置时使用的正式 ID。

在 CBT 上核对映射，不能凭角色名猜：

```sql
SELECT
  m.source_character_id,
  m.target_character_id,
  c.name AS character_name,
  c.project_id
FROM asset_manager_source_characters AS m
JOIN characters AS c
  ON c.character_id = m.target_character_id
WHERE m.active = 1
  AND (
    m.source_character_id = '<SOURCE_CHARACTER_ID>'
    OR m.target_character_id = '<TARGET_CHARACTER_ID>'
  );
```

### 5.2 归档并检查绿幕源视频

源视频先进入开发 NAS：

```bash
mkdir -p "${SOURCE_ROOT}/${CLIP_ID}"
rsync --archive --partial \
  "/data/yanye_matting/work/${CLIP_ID}/main_video.mp4" \
  "${SOURCE_VIDEO}"

sha256sum \
  "/data/yanye_matting/work/${CLIP_ID}/main_video.mp4" \
  "${SOURCE_VIDEO}"
```

检查媒体参数：

```bash
ffprobe -v error \
  -show_entries stream=codec_name,width,height,pix_fmt,r_frame_rate,nb_frames \
  -show_entries format=duration \
  -of json \
  "${SOURCE_VIDEO}"
```

必须确认：

- 是完整绿幕成片，不是两秒测试片；
- 画面方向和比例正确；
- 帧率稳定；
- 没有损坏帧；
- 人物、手部和衣角没有被源画面裁掉；
- `SOURCE_CHARACTER_ID`、`TARGET_CHARACTER_ID`、角色名和项目映射一致。

### 5.3 准备独立代码目录

```bash
mkdir -p "${RUN_ROOT}"
git clone https://github.com/chancie1010/CorridorKey.git "${REPO_ROOT}"
cd "${REPO_ROOT}"
git checkout codex/adaptive-matting-workflow
git rev-parse HEAD
```

安装 RTX 5090 CUDA 环境：

```bash
/root/.local/bin/uv sync --extra cuda
```

当前 Fork 将 CUDA PyTorch 固定为 2.8.0 / cu128 系列。验证：

```bash
/root/.local/bin/uv run python -c \
  'import torch; print(torch.__version__, torch.version.cuda, torch.cuda.get_device_name(0))'
ffmpeg -version | head -n 2
```

模型文件：

```text
CorridorKeyModule/checkpoints/CorridorKey_v1.0.safetensors
BiRefNetModule/checkpoints/BiRefNet/
```

2026-08-11 历史 CorridorKey 权重路径：

```text
/data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/
  CorridorKeyModule/checkpoints/CorridorKey_v1.0.safetensors
```

BiRefNet 历史缓存：

```text
/home/dev/yanye_matting/hf-cache/hub/
  models--ZhengPeng7--BiRefNet/snapshots/
  e2bf8e4460fc8fa32bba5ea4d94b3233d367b0e4/
```

可以从已验证路径复制或建立只读软链接，但 release 和 run manifest 中要记录最终解析路径及 SHA-256。离线环境使用 `HF_HUB_OFFLINE=1`，不要让生产任务在中途临时下载不同模型版本。

### 5.4 创建 CorridorKey 输入目录

```bash
mkdir -p "${CLIP_ROOT}/AlphaHint"
ln -s "${SOURCE_VIDEO}" "${CLIP_ROOT}/Input.mp4"
readlink -f "${CLIP_ROOT}/Input.mp4"
```

每个运行目录只放本批正式素材。不要把测试片、废弃角色、旧清晰度版本和本批新素材混在一起。

### 5.5 生成 BiRefNet AlphaHint

在 `${REPO_ROOT}` 执行：

```bash
export CLIP_ID
HF_HUB_OFFLINE=1 /root/.local/bin/uv run python - <<'PY'
import os
from clip_manager import run_birefnet, scan_clips

clip_id = os.environ["CLIP_ID"]
clips = [clip for clip in scan_clips() if clip.name == clip_id]
if len(clips) != 1:
    raise SystemExit(f"expected exactly one clip named {clip_id}, got {len(clips)}")
run_birefnet(clips, device="cuda", usage="General", dilate_radius=0)
PY
```

核对：

```bash
find "${CLIP_ROOT}/AlphaHint" -maxdepth 1 -type f -name '*.png' | wc -l
ffprobe -v error -count_frames \
  -select_streams v:0 \
  -show_entries stream=nb_read_frames \
  -of default=nw=1:nk=1 \
  "${SOURCE_VIDEO}"
```

两个帧数必须相同。

### 5.6 执行 CorridorKey 完整推理

```bash
OPENCV_IO_ENABLE_OPENEXR=1 \
CORRIDORKEY_SKIP_COMPILE=1 \
/root/.local/bin/uv run python corridorkey_cli.py \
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

不要加较小的 `--max-frames`。中断续跑时可以加 `--skip-existing`，但续跑后仍必须重新逐条核对帧数。

```bash
find "${CLIP_ROOT}/Output/FG" -maxdepth 1 -type f -name '*.exr' | wc -l
find "${CLIP_ROOT}/Output/Matte" -maxdepth 1 -type f -name '*.exr' | wc -l
```

源视频、AlphaHint、FG、Matte 四个帧数必须完全一致。

### 5.7 生成 Hybrid RGB 临时母版

```bash
HYBRID_CLIP=${INTERMEDIATE_ROOT}/${CLIP_ID}

OPENCV_IO_ENABLE_OPENEXR=1 \
/root/.local/bin/uv run python scripts/build_hybrid_rgb_clip.py \
  --source-video "${SOURCE_VIDEO}" \
  --corridorkey-fg-dir "${CLIP_ROOT}/Output/FG" \
  --matte-dir "${CLIP_ROOT}/Output/Matte" \
  --output-clip-dir "${HYBRID_CLIP}"
```

此目录中的 Hybrid FG EXR 是开发机临时计算数据；Matte 软链接回 CorridorKey 母版。最终运行时文件必须写 NAS。

### 5.8 封装运行时资产

先从 `ffprobe` 取得真实源帧率。下面以 24 fps 为例；如果源视频不是 24 fps，必须把 `--fps` 改为真实值，不能照抄。

```bash
OPENCV_IO_ENABLE_OPENEXR=1 \
/root/.local/bin/uv run python scripts/package_adaptive_web_assets.py \
  --clip-dir "${HYBRID_CLIP}" \
  --source-video "${SOURCE_VIDEO}" \
  --output-dir "${FINAL_DIR}" \
  --fps 24 \
  --webp-fps 18 \
  --packed-alpha-mode straight \
  --packed-crf 10

cp "${HYBRID_CLIP}/hybrid_manifest.json" "${FINAL_DIR}/hybrid_manifest.json"
```

不要省略：

```text
--packed-alpha-mode straight
--packed-crf 10
```

### 5.9 单条验收

```bash
test -s "${FINAL_DIR}/main_video_alpha_packed_corridorkey.mp4"
test -s "${FINAL_DIR}/main_video_alpha_animation_corridorkey.webp"
test -s "${FINAL_DIR}/frame_001_corridorkey.webp"
test -s "${FINAL_DIR}/residual_green_score.json"
test -s "${FINAL_DIR}/manifest.json"
test -s "${FINAL_DIR}/hybrid_manifest.json"

ffprobe -v error \
  -show_entries stream=codec_name,width,height,pix_fmt,r_frame_rate,nb_frames \
  -show_entries format=duration \
  -of json \
  "${FINAL_DIR}/main_video_alpha_packed_corridorkey.mp4"
```

必须满足：

1. Packed 宽度 = 源视频宽度 × 2；高度相同；
2. H.264、`yuv420p`；
3. 帧率、帧数、时长与源视频一致；
4. `manifest.json` 中 `packed_alpha_mode=straight`、`packed_crf=10`；
5. `hybrid_manifest.json` 中 `workflow=corridorkey_hybrid_rgb_v1`；
6. 深色、浅色、高饱和背景各抽查；
7. 重点检查发丝、手指缝隙、衣角、透明装饰和运动模糊；
8. 检查人物实心区域清晰度是否接近绿幕源视频；
9. 不得出现绿色轮廓、Alpha 闪烁、右下衣角缺失或画面比例拉伸。

## 6. 批量处理

批量任务必须使用明确 inventory，不允许遍历 `/data/yanye_matting/work` 或整个 `outputs/bond-matting` 自动认定正式角色。

最小 inventory 结构：

```json
{
  "format": "corridorkey-formal-inventory.v1",
  "expected_formal_assets": 1,
  "items": [
    {
      "clip_id": "hold_hand_<source-character-id>_<date>",
      "source_character_id": "<source-character-id>",
      "character_id": "<CBT target character_id>",
      "character_name": "<角色名>",
      "project_id": "<CBT project_id>"
    }
  ]
}
```

单进程、可断点重跑：

```bash
/root/.local/bin/uv run python scripts/package_hybrid_handhold_batch.py \
  --audit "${RUN_ROOT}/formal_inventory.json" \
  --raw-root "${REPO_ROOT}/ClipsForInference" \
  --output-root /data/nas/tuzidong-video-matting/outputs/bond-matting \
  --intermediate-root "${INTERMEDIATE_ROOT}" \
  --summary /data/nas/tuzidong-video-matting/outputs/bond-matting/\
_corridorkey_hybrid_rgb_v1_<run-id>_summary.json
```

生产全批可通过 `--shard-count` / `--shard-index` 分片。本次 58 条封装使用 8 个 shard；不要在同一 `clip_id` 上启动多个 shard。每个 shard 把进度 JSON 直接写 NAS，长任务放入 `tmux`，完成项会通过 manifest 校验后跳过。

批处理脚本默认逐条读取源视频 FPS；只有确认整批素材帧率完全相同且源文件 FPS 元数据不可靠时，才使用 `--fps <值>` 做批次级覆盖。

## 7. 构建 CBT Release

### 7.1 先取得当前绑定快照

新 release 的 `previous_binding` 必须是 CBT 当前正在使用的绑定，而不是更早的 Adaptive 或 v3 路径。当前权威文件位于 CBT NAS：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/
  corridorkey-hybrid-rgb-v1-20260811/cbt_binding_manifest.json
```

开发 NAS 的同名 release 目录不保证包含这个发布后文件。构建下一版前，要通过批准的 NAS 同步方式把它复制到 GPU 开发机可读的临时快照目录。只复制 JSON 即可，不需要把整批视频来回传输。

```text
<RUN_ROOT>/previous-binding-snapshot/cbt_binding_manifest.json
```

不得直接编辑这份快照。

### 7.2 构建自包含 release

`scripts/build_hybrid_cbt_release.py` 会：

- 从开发 NAS 复制每条六个运行时文件；
- 逐文件计算 SHA-256；
- 记录源角色、正式角色、项目、旧绑定和新 packed SHA；
- 把 runtime 文件锁为 `0444`；
- 生成 `publication_plan.json` 与 `release_manifest.json`；
- 保存只读 `source_formal_inventory.json`；
- 带上发布脚本和最终独立验收脚本；
- 拒绝覆盖已存在的 release 目录。

```bash
RELEASE_ID=corridorkey-hybrid-rgb-v1-<YYYYMMDD>-<batch-name>
RELEASE_ROOT=/data/nas/tuzidong-video-matting/releases/cbt/handhold/${RELEASE_ID}

/root/.local/bin/uv run python scripts/build_hybrid_cbt_release.py \
  --audit "${RUN_ROOT}/formal_inventory.json" \
  --output-root /data/nas/tuzidong-video-matting/outputs/bond-matting \
  --variant corridorkey_hybrid_rgb_v1 \
  --release-root "${RELEASE_ROOT}" \
  --release-id "${RELEASE_ID}" \
  --previous-release-root "${RUN_ROOT}/previous-binding-snapshot"
```

当前脚本优先按正式 `character_id` 找旧绑定，再兼容按 `clip_id` 查找，因此同一角色换了新的素材 clip 名也可以安全构建；如果角色从未存在过旧绑定，脚本会停止。全新角色不能伪造成“替换”，应先通过 Asset Manager 正式创建 `interaction_video/hold_hand` 资产槽位。

## 8. 同步到 CBT NAS 并替换 CBT

### 8.1 同步原则

将整个 release 目录从开发 NAS 同步到 CBT NAS 同一逻辑路径：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/<release-id>/
```

同步后逐文件比较：

```text
相对路径
文件大小
SHA-256
```

确认无差异后再发布。不要在开发机或 CBT 主机本地磁盘留下唯一 release 副本，不要用临时 `python -m http.server --bind 0.0.0.0` 传输或预览。

### 8.2 CBT Asset Manager 路径

发布主机：

```text
tzd-ali-sh-cbt-all-gs-01
```

固定运行时路径：

```text
Asset Manager PID: /data/app/cbt-runtime/asset-manager/runtime/asset-manager.pid
Asset Manager Python: /data/app/cbt-runtime/asset-manager/venv/bin/python
MySQL client config: /data/app/cbt-runtime/asset-manager/mysql.cnf
本机服务: http://127.0.0.1:8192
```

Asset Manager 代码 release 会升级，不能长期写死数字目录。2026-08-11 发布时是：

```text
/data/publish/manage/code/116142/manage
```

2026-08-20 回读时已经是：

```text
/data/publish/manage/code/117099/manage
```

每次发布前从当前进程只读解析 `main.py` 路径：

```bash
AM_PID=$(cat /data/app/cbt-runtime/asset-manager/runtime/asset-manager.pid)
AM_MAIN=$(tr '\0' '\n' < "/proc/${AM_PID}/cmdline" | sed -n '/\/main.py$/p')
AM_ROOT=$(dirname "${AM_MAIN}")
printf '%s\n' "${AM_ROOT}"
```

不要读取或打印 `/proc/<pid>/environ`，不要把认证值写进脚本、日志或文档。

### 8.3 实际替换对象

Asset Manager slot：

```text
motion.hold_hand.android
```

数据库目标：

```text
table: character_assets
character_id: CBT 正式 target character_id
asset_type: interaction_video
interaction_key: hold_hand
pose_id: hold_hand
```

不要替换：

```text
interaction_opaque_video / hold_hand
```

opaque 资产是没有场景背景时的独立降级素材，不能写入左右 RGB+Alpha Packed MP4。

OSS 目标 bucket：

```text
tzd-ali-sh-prod-all-oss
```

对象使用内容寻址路径：

```text
oss://tzd-ali-sh-prod-all-oss/assets/content/sha256/<前2位>/<sha256>.mp4
/assets/content/sha256/<前2位>/<sha256>.mp4
```

因此新发布不会覆盖旧 MP4 对象，只会把该角色的数据库绑定切换到新的 SHA 路径；回滚时旧对象仍在。

### 8.4 发布认证与命令

发布脚本要求与当前 Asset Manager 一致的受控签名环境。认证信息由运维环境注入，不能把 secret、密码 hash 或 Cookie 复制到 release。没有受控发布环境时，脚本会返回 HTTP 401；这不是跳板失效，也不应该通过反复登录跳板解决。

发布前必须：

1. 确认 release dry-run 成功；
2. 确认当前 CBT 绑定仍等于 `publication_plan.json.previous_binding`；
3. 确认有 Asset Manager 发布权限；
4. 在受控签名环境中运行；
5. `--confirm` 必须与 release ID 完全一致。

先在 CBT GS01 执行 dry-run，只校验 release，不修改 CBT：

```bash
RELEASE_ID=<release-id>
RELEASE_ROOT=/data/nas/tuzidong-video-matting/releases/cbt/handhold/${RELEASE_ID}

/data/app/cbt-runtime/asset-manager/venv/bin/python \
  "${RELEASE_ROOT}/publish_cbt_handhold_release.py" \
  --release-root "${RELEASE_ROOT}" \
  --asset-manager-root "${AM_ROOT}" \
  --mysql-config /data/app/cbt-runtime/asset-manager/mysql.cnf
```

dry-run 返回的 `release_id`、`item_count`、`total_bytes` 和 `integrity_errors=[]` 正确后，才进入 apply：

```bash
RELEASE_ID=<release-id>
RELEASE_ROOT=/data/nas/tuzidong-video-matting/releases/cbt/handhold/${RELEASE_ID}

/data/app/cbt-runtime/asset-manager/venv/bin/python \
  "${RELEASE_ROOT}/publish_cbt_handhold_release.py" \
  --release-root "${RELEASE_ROOT}" \
  --asset-manager-root "${AM_ROOT}" \
  --mysql-config /data/app/cbt-runtime/asset-manager/mysql.cnf \
  --service-url http://127.0.0.1:8192 \
  --slot-key motion.hold_hand.android \
  --apply \
  --confirm "${RELEASE_ID}"
```

脚本的安全保护：

- 默认 dry-run；
- 发布前重新校验每个本地文件大小和 SHA-256；
- 如果 CBT 当前绑定既不是 planned previous，也不是 planned new，立即停止，避免覆盖同事刚做的修改；
- 每条上传后回读 DB；
- 每条验证 OSS/CDN HEAD 和文件大小；
- 进度持续写入 NAS；
- 重跑时跳过已成功且 DB 仍为目标 SHA 的条目。

## 9. 发布后验收

在 CBT GS01 执行：

```bash
/data/app/cbt-runtime/asset-manager/venv/bin/python \
  "${RELEASE_ROOT}/audit_published_cbt_handhold_release.py" \
  --release-root "${RELEASE_ROOT}" \
  --mysql-config /data/app/cbt-runtime/asset-manager/mysql.cnf
```

对当前正式 58 条的已验证结果：

```text
database_matched = 58
mapping_matched = 58
cdn_matched = 58
failed = 0
historical_rows_outside_formal_inventory = 2
```

上面是 2026-08-11 全量 release 已保存的 v1 审计字段。新脚本输出 v2：小批 release 使用 `release_items` 和 `rows_outside_release_scope` 描述本次范围，不会把其他正常角色误称为历史孤儿；判断发布是否成功仍以 `database_matched`、`mapping_matched`、`cdn_matched` 和 `failed` 为准。

发布后关键文件：

| 文件 | 用途 |
|---|---|
| `publication_plan.json` | 新素材、正式角色、旧绑定和目标 SHA 的计划 |
| `release_manifest.json` | release 内所有媒体的大小和 SHA |
| `publication_progress.json` | 逐条上传、DB 回读、CDN 验证和断点续跑状态 |
| `cbt_binding_manifest.json` | 发布后的新旧绑定，是回滚主依据 |
| `cbt_final_audit.json` | 独立 DB、映射、CDN 最终审计 |
| `cbt_handhold_catalog_before.jsonl` | 发布前目录快照 |
| `publication.log` | 发布过程日志，不应含认证 secret |

App 验收：

```text
GET /api/v1/bonds/touch-config?character_id=<TARGET_CHARACTER_ID>
items[handhold].alpha_packed_url
```

返回 URL 的 SHA 必须与 `publication_plan.json` 和 `cbt_binding_manifest.json` 一致。App 已打开过角色页面时，退出页面后重新进入，避免继续使用内存中的旧触摸配置。

## 10. 回滚

回滚以 `cbt_binding_manifest.json` 中每条的：

```text
previous_binding
new_binding
```

为依据。不要凭文件名猜旧版，不要用早于当前发布前状态的历史 release 直接覆盖。

因为 OSS 是内容寻址对象，旧 MP4 不会被新发布覆盖。回滚应通过 Asset Manager 把正式角色的 `interaction_video/hold_hand` 绑定切回 `previous_binding.web_path` / `previous_binding.oss_url`，随后再次做 DB、touch-config 和 CDN 三方回读。

禁止直接删除：

- 旧 OSS 对象；
- 旧 release；
- `cbt_binding_manifest.json`；
- 发布前快照；
- 已确认属于正式角色的源绿幕视频。

## 11. 常见故障定位

| 现象 | 优先检查 | 常见原因 |
|---|---|---|
| 发丝好但脸和衣服糊 | `hybrid_manifest.json`、是否用了 Hybrid FG | 直接使用了全人物 CorridorKey FG，没有恢复安全实心区源 RGB |
| 发丝发黑或变细 | `packed_alpha_mode` | 打包成了 premultiplied，App 又乘了一次 Alpha |
| 绿边明显 | `residual_green_score.json` | 残绿超阈值但没有切强档；或绿幕/颜色空间异常 |
| 衣角闪烁、缺一块 | FG/Matte/源视频逐帧计数和源帧对齐 | 错版素材、帧序列缺失、绑定仍指向旧对象 |
| 视频比例被压扁 | Packed 宽度、播放器是否按一半采样 | 前端把双宽 Packed 当普通视频展示，或源比例读取错误 |
| 新版仍显得旧/糊 | touch-config URL SHA | App 页面缓存旧配置，或 CBT 未切到新 SHA |
| HTTP 401 | Asset Manager 受控签名环境 | 不是跳板问题；当前 shell 没有合法发布认证 |
| release 构建找不到旧绑定 | `TARGET_CHARACTER_ID`、当前 binding manifest | 使用了更早绑定快照，或源/正式角色 ID 填反 |
| 批任务只跑两秒 | CorridorKey 命令 | 错误设置了 `--max-frames` |
| 不同帧率播放变速 | `--fps` 与源视频 | 封装命令照抄 24 fps，未使用真实源帧率 |

## 12. 删除与归档时机

以下条件全部满足前，不得删除开发机中间数据：

1. 最终六个运行时文件已经进入开发 NAS；
2. release 已进入开发 NAS；
3. release 已同步 CBT NAS 并逐文件校验；
4. CBT 数据库、角色映射、CDN 验收通过；
5. App 背景合成抽检通过；
6. `cbt_binding_manifest.json` 与 `cbt_final_audit.json` 已保存；
7. 绿幕源视频在开发 NAS 有长期副本。

满足后，开发机 `/data/yanye_matting/experiments/<run-id>/hybrid-intermediate` 可作为临时缓存清理；CorridorKey FG/Matte 是否归档，应根据是否还要调去绿、重封装或做新清晰度实验决定。任何时候都不能让开发机磁盘成为唯一副本。

## 13. 许可证边界

仓库 `LICENSE` 允许把 CorridorKey 用于商业项目中的图像处理，但同时包含额外限制：不得把工具重新包装或转售为独立/竞品产品，不得提供收费推理 API；若要把工具本身集成进商业软件或商业推理服务，需要取得许可方单独书面协议。

当前方案是在内部离线生产环节处理视频，再把处理后的媒体资产交给 App；不要把 CorridorKey 推理代码、模型或服务直接接入 App 或对外收费推理接口。公开发布 Fork 或改进时必须保留 `CorridorKey` 名称、署名和相应许可证。具体解释以仓库 `LICENSE` 和法务意见为准。

## 14. 当前正式批次的权威交接入口

开发 NAS：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/
  corridorkey-hybrid-rgb-v1-20260811/
```

CBT NAS：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/
  corridorkey-hybrid-rgb-v1-20260811/
```

同一逻辑路径、不同 NFS。最终发布状态以 CBT NAS 的：

```text
cbt_binding_manifest.json
cbt_final_audit.json
publication_progress.json
```

为准；最终媒体母版、批次汇总和重新封装能力以开发 NAS 为准。
