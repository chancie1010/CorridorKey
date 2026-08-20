# 牵手视频 CorridorKey 批次交接

> 新同事复现新素材时，请优先阅读 [`HYBRID_RGB_MATTING_HANDOFF_ZH.md`](HYBRID_RGB_MATTING_HANDOFF_ZH.md)。本文保留 2026-08-06 至 2026-08-11 批次历史、数量和旧版 release 细节。

## 2026-08-11 当前正式版本：Hybrid RGB v1

当前 CBT 的 58 个正式牵手角色已经全部切换到 release `corridorkey-hybrid-rgb-v1-20260811`。这版保留 CorridorKey 的发丝和半透明 Alpha，只在安全实心区域恢复源绿幕视频的清晰 RGB；最终仍封装为 App 现有的左右 RGB+Alpha Packed MP4，因此没有改变接口、播放器、shader 或发布包。

完整流程：

```text
绿幕源视频
  -> BiRefNet General 生成粗 AlphaHint
  -> CorridorKey 时序推理生成 FG EXR + Matte EXR
  -> 边缘残绿评分：默认中档，超过阈值自动切强档
  -> Hybrid RGB：边缘沿用 CorridorKey FG，安全实心区恢复源 RGB
  -> straight RGB + Alpha、H.264 yuv420p、CRF 10 左右分屏 MP4
  -> Asset Manager 上传内容寻址 OSS 对象并切换 CBT character_assets 绑定
```

“straight RGB”不能改成预乘 Alpha：现有 App shader 会在合成时执行一次 `RGB × Alpha`。如果封装阶段先乘一次，端上会再次相乘，发丝和软边会变成近似 `Alpha²` 而发暗。

全批结果：

| 项目 | 结果 |
|---|---:|
| 正式角色 | 58 |
| Hybrid RGB 生成完成 | 58 / 58 |
| 生成失败 | 0 |
| 输出媒体参数与上一正式版一致 | 58 / 58 |
| CBT 绑定发布 | 58 / 58 |
| CBT 数据库 SHA 与 release 一致 | 58 / 58 |
| 源角色 / 正式角色映射一致 | 58 / 58 |
| OSS/CDN HEAD 与文件大小一致 | 58 / 58 |
| 正式清单外历史记录 | 2 |

两条清单外记录仍是已删除角色留下的历史孤儿资产。本次没有删除旧数据库记录、旧 release 或旧 OSS 内容寻址对象，以便随时按清单回滚。

单条正式成品位于开发环境 NAS：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/<clip-id>/corridorkey_hybrid_rgb_v1/
```

每条包含 Packed MP4、透明动画 WebP、首帧 WebP、残绿评分、基础 manifest 和 Hybrid manifest。批次汇总与输出验收：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/_corridorkey_hybrid_rgb_v1_batch_summary.json
/data/nas/tuzidong-video-matting/outputs/bond-matting/_corridorkey_hybrid_rgb_v1_verification.json
```

完整 release 在开发环境 NAS 与 CBT NAS 各保留一份，逻辑路径相同：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/corridorkey-hybrid-rgb-v1-20260811/
```

| 副本 | NFS | 用途 |
|---|---|---|
| 开发环境 NAS | `0322204wbddcx0xs679-bqs12.cn-shanghai.nas.aliyuncs.com:/` | 长期主备份、跨机器恢复和完整交接 |
| CBT NAS | `0321abikkigklvh5oon-ifh11.cn-shanghai.nas.aliyuncs.com:/` | CBT 就近恢复和发布审计 |

release 包含 348 个运行时文件，共 `1,201,282,645` bytes。两份副本已经对关键清单和脚本做 SHA-256 一致性校验，并统一锁为目录 `0755`、文件 `0444`。

关键交接文件：

| 文件 | 用途 |
|---|---|
| `publication_plan.json` | 58 条源 clip、正式角色、旧绑定和新 SHA 的发布计划 |
| `publication_progress.json` | 逐条发布、DB 回读和 CDN 校验记录，支持断点续跑 |
| `cbt_binding_manifest.json` | 最终新旧绑定；逐角色回滚的主依据 |
| `cbt_final_audit.json` | 发布完成后的独立 DB、映射和 CDN 58/58 验收 |
| `output_verification.json` | 新旧媒体宽高、帧率、帧数和时长一致性验收 |
| `publish_cbt_handhold_release.py` | 默认 dry-run、显式确认后才允许写 CBT 的幂等发布脚本 |
| `audit_published_cbt_handhold_release.py` | 可重复执行的最终 CBT 独立验收脚本 |

App 继续通过 `GET /api/v1/bonds/touch-config` 获取 `items[handhold].alpha_packed_url`。后端每次从 `character_assets` 解析当前绑定，不需要更新 App 代码，也不需要把透明 WebP 接进播放器。2026-08-10 的 Adaptive v1 基础 release 和两个补丁继续保留，只作为回滚版本。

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

## 2026-08-10 CBT 发布与恢复副本

本批 56 条牵手视频已作为 release `corridorkey-adaptive-v1-20260810` 接入当前 CBT。App 的播放契约没有改变：后端仍在 `GET /api/v1/bonds/touch-config` 的 `items[handhold].alpha_packed_url` 返回左右分屏的 RGB+Alpha Packed MP4，端上继续使用现有的 Packed MP4 解码与透明合成逻辑，不需要改成 WebP，也不需要另发 App 包。

发布结果：

| 项目 | 结果 |
|---|---:|
| 发布到 CBT OSS | 56 / 56 |
| CBT 正式角色绑定 | 56 / 56 |
| OSS/CDN HEAD 校验 | 56 / 56 |
| CBT `touch-config` 接口回读 | 56 / 56 |
| 接口返回 URL 与发布清单一致 | 56 / 56 |
| 发布错误 | 0 |
| CBT OSS bucket | `tzd-ali-sh-prod-all-oss` |

### 2026-08-10 两个补丁与最终 58 条审计

基础 release 的 56 条发布完成后，又发现两条没有进入基础批次的正式素材：

| 角色 | 原因 | 修正结果 |
|---|---|---|
| 江逾白 | 已人工验收的 CorridorKey 成品只在 `corridorkey/`，没有进入基础批次的 `corridorkey_adaptive_v1/` 和发布清单 | 原文件无重编码提升到标准目录，并通过 Patch 1 切换 CBT 绑定 |
| 凯厄斯 | 仍是公开剧本中的 `ready` 角色，但源视频当时没有被加入 CorridorKey 的 56 条输入目录 | 补跑 121 帧 CorridorKey 推理、自适应去绿与封装，并通过 Patch 2 切换 CBT 绑定 |

江逾白标准成品：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/hold_hand_0d04e232f1df452083a69598c162f015_20260730/corridorkey_adaptive_v1/
Packed SHA-256: d5a8b26ef4702455ba7443b536766d6fb59abef63ac02bc9b9be49b0580f3b48
```

凯厄斯标准成品：

```text
/data/nas/tuzidong-video-matting/outputs/bond-matting/hold_hand_0b546f819dc749659c3962ec7cfe966a_20260730/corridorkey_adaptive_v1/
Packed SHA-256: 3052f341a3f406274aaf4a6b8157336ab6bee3cef0d86d4b612b93e32807a778
```

凯厄斯封装结果为 2160×1920、24 fps、121 帧、5.042 秒。残绿评分的 `weighted_mean_255=1.1091`、`p95_255=2.7272`、`fraction_over_8_255=0.001904`，因此自动保留默认中档去绿，没有触发强档。

两条独立补丁 release：

```text
/data/nas/tuzidong-video-matting/releases/cbt/handhold/corridorkey-adaptive-v1-20260810-patch1-jiangyubai/
/data/nas/tuzidong-video-matting/releases/cbt/handhold/corridorkey-adaptive-v1-20260810-patch2-kaios/
```

上述逻辑路径在开发环境 NAS 和 CBT NAS 上各有一份；完整 5 文件母版在开发环境 NAS，CBT NAS 至少保存正式 Packed MP4、发布清单、回滚绑定和验收报告。最终联合审计以基础 release 56 条、Patch 1 一条、Patch 2 一条组成正式清单：

| 最终审计项 | 结果 |
|---|---:|
| 正式牵手角色 | 58 |
| CBT 数据库 SHA 与 release 一致 | 58 / 58 |
| CBT `touch-config` 实时返回 SHA 与 release 一致 | 58 / 58 |
| 正式清单外的历史记录 | 2 |

两条清单外记录都已经没有对应的 `characters` 行，属于“他是龙”已删角色留下的历史孤儿资产；正常角色目录不会引用它们。为保留恢复能力，本次没有删除旧数据库记录或旧 OSS 对象。完整逐角色审计位于 Patch 2 的 `formal_inventory_audit_20260810.json`。

注意：本次替换的是 App 正常场景合成使用的 `interaction_video/hold_hand`（RGB+Alpha Packed MP4）。`interaction_opaque_video/hold_hand` 是没有场景背景时的独立降级素材，江逾白和凯厄斯的旧 opaque fallback 暂时保留；不能把左右分屏 Packed MP4 直接写进 opaque 槽位。正常带背景的牵手场景会走新 Alpha 资产。

OSS 使用内容寻址对象：

```text
/assets/content/sha256/<sha256前2位>/<sha256>.mp4
```

因此本次发布不会覆盖旧视频对象。角色绑定切到新 SHA-256 路径后，旧对象仍可按照回滚清单找回。

### 两份 NAS 副本

两套环境都挂载为 `/data/nas`，但背后是不同的 NAS。交接时必须同时看 NFS 地址，不能只看逻辑路径。

1. 完整恢复母版（开发环境 NAS，长期主备份）

```text
NFS: 0322204wbddcx0xs679-bqs12.cn-shanghai.nas.aliyuncs.com:/
目录: /data/nas/tuzidong-video-matting/releases/cbt/handhold/corridorkey-adaptive-v1-20260810/
内容: 56 条 × 5 个运行时文件 = 280 个文件
大小: 740,913,850 bytes
```

每条包含 Packed MP4、透明 WebP、首帧 WebP、残绿评分和单条 manifest。文件均为独立物理副本，不是软链接或硬链接，并已逐文件做 SHA-256 校验。

2. CBT 就近恢复副本（CBT NAS）

```text
NFS: 0321abikkigklvh5oon-ifh11.cn-shanghai.nas.aliyuncs.com:/
目录: /data/nas/tuzidong-video-matting/releases/cbt/handhold/corridorkey-adaptive-v1-20260810/
内容: 56 个正式 Packed MP4 + 发布、校验和回滚清单
Packed MP4 大小: 243,637,813 bytes
```

CBT NAS 根目录中的关键文件：

| 文件 | 用途 |
|---|---|
| `source_release_manifest.json` | 56 条源文件的大小、SHA-256、媒体参数和完整母版相对路径 |
| `publication_plan.json` | 源 clip、源角色、CBT 正式角色、旧绑定和待发布哈希的一一映射 |
| `publication_progress.json` | 逐条上传、DB 回读与 CDN 校验结果；支持断点续跑 |
| `cbt_binding_manifest.json` | 最终新旧绑定；恢复与回滚的主依据 |
| `cbt_handhold_catalog_before.tsv` | 发布前 CBT 全部 59 条牵手资产快照 |
| `verification_summary.json` | 56 条 CBT 接口端到端验收汇总 |
| `publish_cbt_handhold_release.py` | 本次实际使用并已验证可幂等重跑的发布脚本 |

### 恢复与回滚原则

- 新视频丢失或被工作流覆盖时，优先从 CBT NAS 的 `assets/<clip-id>/main_video_alpha_packed_corridorkey.mp4` 恢复；需要 WebP、评分或重新封装时，从完整恢复母版取回。
- 角色绑定误改时，以 `cbt_binding_manifest.json` 中该角色的 `previous_binding` 恢复旧的 `web_path` 和 `oss_url`。旧 OSS 对象是内容寻址对象，不需要重新抠图或重新编码。
- 沈凛在本次发布前没有正式 `interaction_video/hold_hand` 记录，因此他的 `previous_binding` 为 `null`；其他 55 条均保留了发布前绑定。
- 发布脚本默认只做 dry-run；写入 CBT 必须同时传 `--apply` 和完全一致的 `--confirm corridorkey-adaptive-v1-20260810`。脚本会校验本地 SHA-256、逐条回读 DB 并验证 CDN，失败即停止，重跑会跳过已经验证完成的条目。
- 不要通过 `python -m http.server --bind 0.0.0.0` 或其他临时目录型 HTTP 服务传输、预览这些资产。跨环境传输使用 NAS；用户侧预览优先使用稳定的 `file://` 页面或现有受控服务。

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
