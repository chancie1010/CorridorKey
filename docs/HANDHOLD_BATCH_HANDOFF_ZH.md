# 牵手视频 CorridorKey 批次交接

## 交接结论

截至 2026-08-06 22:40 CST，本批牵手视频的 **CorridorKey 模型推理已经完成**：

| 项目 | 结果 |
|---|---:|
| 本批输入视频 | 56 条 |
| AlphaHint 总帧数 | 6,799 帧 |
| FG 总帧数 | 6,799 帧 |
| Matte 总帧数 | 6,799 帧 |
| FG 完整 | 56 条 |
| Matte 完整 | 56 条 |
| 合成预览 MP4 | 56 条 |
| 帧数不一致 | 0 条 |
| 推理报错 | 0 条 |
| 推理结束时间 | 2026-08-06 17:03:07 CST |

这里的“完成”指每条视频均已生成 CorridorKey 的前景 EXR 和 Alpha EXR。最终 Packed MP4、透明 WebP 是否全部交付，应以文末所列批次汇总 JSON 的实时 `status` 和数量为准。

### 2026-08-10 最终封装任务

全批自适应去绿与运行时资产封装已于 2026-08-10 完成：

| 项目 | 结果 |
|---|---:|
| 批次总数 | 56 条 |
| 本次新完成 | 55 条 |
| 复用既有完整结果 | 1 条 |
| 失败 | 0 条 |
| 完成时间 | 2026-08-10 14:50:12 CST |
| 封装耗时 | 2,217.811 秒 |

```text
tmux session: corridor_hand_package_20260810
log: /data/yanye_matting/experiments/corridorkey_ab_20260805/corridor_hand_package_20260810.log
historical dev summary (removed after NAS verification): /data/yanye_matting/outputs/bond-matting/_corridorkey_adaptive_v1_batch_summary.json
canonical NAS summary: /data/nas/tuzidong-video-matting/outputs/bond-matting/_corridorkey_adaptive_v1_batch_summary.json
```

任务支持断点续跑；已经存在且通过 manifest 完整性检查的目录会自动跳过。接手时先读取汇总 JSON，不要仅凭 `tmux` 会话是否存在判断成功。

## NAS 正式交付位置

长期使用的正式产物已经从开发机同步到可写阿里云 NAS。后续 App 接入、跨机器交接和长期保留均以 NAS 为准：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/
```

对应 NFS 挂载：

```text
0322204wbddcx0xs679-bqs12.cn-shanghai.nas.aliyuncs.com:/
  -> /data/nas
```

NAS 迁移校验结果：`1,828` 个文件、`488` 个目录、`32,518,840,604` 字节；源端与 NAS 全量元数据差异为 `0`，批次汇总及分布抽取的 MP4/WebP SHA-256 均一致。

开发机上的下列目录只视为临时计算缓存，不得作为唯一交付位置：

```text
/data/yanye_matting/outputs/bond-matting/
```

## 开发机和主目录

- 开发机：`tzd-ali-sh-dev-all-gpu-1`
- 登录方式：通过 `dujinxuan@relay.bilibili.co` 跳板机连接
- CorridorKey 工作目录：

```text
/data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey
```

- 本批 56 条视频的结果根目录：

```text
/data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/ClipsForInference
```

复核时该目录总占用约 `84G`。

## 原始视频位置

原始素材位于：

```text
/data/yanye_matting/work/<clip-id>/main_video.mp4
```

每条 CorridorKey 任务目录中的 `Input.mp4` 是指向原始视频的软链接。例如：

```text
ClipsForInference/hold_hand_4001859418cd49ce85968b9784058cd6_20260730/Input.mp4
  -> /data/yanye_matting/work/hold_hand_4001859418cd49ce85968b9784058cd6_20260730/main_video.mp4
```

不要移动或删除 `/data/yanye_matting/work` 下的源视频，否则这些软链接会失效。

## 单条视频的目录结构

```text
ClipsForInference/<clip-id>/
├── Input.mp4                         # 指向原始视频的软链接
├── AlphaHint/                        # BiRefNet 粗遮罩 PNG 序列
├── VideoMamaMaskHint/                # 中间提示目录
└── Output/
    ├── FG/                           # CorridorKey straight foreground EXR
    ├── Matte/                        # CorridorKey Alpha EXR
    ├── Comp/                         # 上游预览合成帧
    ├── Processed/                    # 上游中间结果
    └── <clip-id>_comp.mp4             # 上游合成预览
```

真正用于后续打包的是：

```text
Output/FG/*.exr
Output/Matte/*.exr
```

`<clip-id>_comp.mp4` 只是快速验收预览，不带可供前端采样的独立 Alpha，不应直接作为透明视频交付。

## 新旧成品不要混用

服务器上已有历史算法 `v3` 成品，例如：

```text
/data/yanye_matting/outputs/bond-matting/<clip-id>/v3/
├── main_video_alpha_packed_v3.mp4
├── main_video_alpha_animation_v3.webp
├── frame_001_v3.webp
└── manifest.json
```

这些文件是旧的 `bond_matting_v4 / v3` 流程，不是本次 CorridorKey 批次产物。历史 `manifest.json` 中还可能保留 `/home/dev/...` 路径；实际读取时以 `/data/yanye_matting/...` 为准。

为避免覆盖旧版本，本次 CorridorKey 最终成品在 NAS 中写到独立目录：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/<clip-id>/corridorkey_adaptive_v1/
```

建议每条最终包含：

```text
main_video_alpha_packed_corridorkey.mp4
main_video_alpha_animation_corridorkey.webp
frame_001_corridorkey.webp
residual_green_score.json
manifest.json
```

## 最终封装方法

封装脚本位于本 Fork：

```text
scripts/package_adaptive_web_assets.py
```

GitHub：

- Fork：<https://github.com/chancie1010/CorridorKey>
- 当前生产化 PR：<https://github.com/chancie1010/CorridorKey/pull/1>

单条示例：

```bash
uv run python scripts/package_adaptive_web_assets.py \
  --clip-dir "ClipsForInference/<clip-id>" \
  --source-video "ClipsForInference/<clip-id>/Input.mp4" \
  --output-dir "/data/nas/tuzidong-video-matting/outputs/bond-matting/<clip-id>/corridorkey_adaptive_v1"
```

脚本默认使用中档边缘去绿；检测到残余绿色超过阈值时自动切换强档，并把判定依据写入 `residual_green_score.json`。

全批断点续跑命令：

```bash
python scripts/package_adaptive_web_batch.py \
  --clips-root /data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/ClipsForInference \
  --output-root /data/nas/tuzidong-video-matting/outputs/bond-matting \
  --variant corridorkey_adaptive_v1
```

进度与最终汇总写入：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/_corridorkey_adaptive_v1_batch_summary.json
```

## 接手验收命令

在开发机执行：

```bash
BASE=/data/yanye_matting/experiments/corridorkey_ab_20260805/CorridorKey/ClipsForInference

find "$BASE" -mindepth 1 -maxdepth 1 -type d | wc -l
find "$BASE" -mindepth 3 -maxdepth 3 -path '*/AlphaHint/*.png' | wc -l
find "$BASE" -mindepth 4 -maxdepth 4 -path '*/Output/FG/*.exr' | wc -l
find "$BASE" -mindepth 4 -maxdepth 4 -path '*/Output/Matte/*.exr' | wc -l
find "$BASE" -mindepth 3 -maxdepth 3 -name '*_comp.mp4' | wc -l
```

上述五组核心期望值依次是 `56`、`6799`、`6799`、`6799`、`56`。

仅比较全批总帧数不足以发现单条错配。正式交付前仍应逐目录比较 `AlphaHint`、`Output/FG` 和 `Output/Matte` 的文件数。本次复核结果为 56 条全部相等、0 条错配。

## 存储注意事项

- 本批原始 EXR 约占 `84G`，不要在完成最终封装和抽查前删除。
- `FG`、`Matte` 是重做不同去绿强度和输出格式的母版，应优先保留。
- 大体积、长期使用、跨机器访问或需要交接的资源必须存 NAS；开发机磁盘仅用于临时计算与缓存。
- App 接入和交接只引用 `/data/nas/tuzidong-video-matting/outputs/bond-matting/`，不要引用开发机缓存路径。
- 最终封装必须写入新版本目录，不要覆盖现有 `v3`。
- Packed MP4 和透明 WebP 全批验收通过后，再决定是否归档 `Comp`、`Processed` 和 AlphaHint。
- CorridorKey 的许可证并非普通宽松开源许可证，商业软件集成、收费推理服务等场景需再次核对仓库 `LICENSE`。
