# HD70 前 20 条：Flash 视频复核管道 GT

按本轮约定，将当前管道生成的英文联合成稿作为测试开源模型的参考 GT。本批为模型生成标注，`human_verified=false`；保留全部 case 及检查标记。

- [完整阶段网页](site/index.html)：中文展示、英文原文、两次视觉观察、争议复核、音频、音画复审、联合成稿及可折叠 prompt。
- [GT JSONL](gt.jsonl)：每行一个原视频，使用英文结果评测。
- [视频与质量标记清单](manifest.json) · [用量与费用](cost_summary.html) · [导出检查](publication_validation.json)
- [原视频来源与截取区间](source_provenance.json) · [训练时应隔离的原视频 ID](holdout_source_ids.txt)
- [已有开源模型输出的配对索引](baseline_pairs.jsonl) · [输入视频匹配检查](baseline_pairing.json)
- [冻结运行配置与代码/prompt 哈希](trace/dataset_experiment.json) · [管道检查](trace/flash_grouped_audit.json)

共 20 个视频、30 个处理窗口；原视频总时长 655.965 秒。原视频沿用仓库中 HD70 数据集，未重新上传副本。下载或克隆完整仓库后打开网页即可播放。

## 管道

视觉初看和匹配采用 qwen3.8-flash：无声视频、API fps=10、独立观察两次。不同时出现在两次观察中的事件，以及细节分歧，合并到最长 10 秒的窗口复核；复核同样上传无声视频并设置 API fps=10，窗口重叠 3 秒。

音频沿用整段原声加波形候选时间，qwen3.8-omni-flash 提取事件；逐音频事件的音画复审和英文联合成稿也保持 qwen3.8-omni-flash。最后仅网页展示使用 qwen-flash 翻译为中文。未向生成模型提供其他开源模型的 caption。

个别普通体操描述被 qwen-flash 翻译接口拒绝后，使用 qwen3.8-omni-flash 翻译同一份英文原文；该显示层例外已在网页注明，拒绝与替代翻译的请求均保留。英文 GT 不变。

## 评分时读取哪些字段

| 字段 | 用途 |
| --- | --- |
| `case_id`, `video`, `source_sha256` | 按 ID 对齐模型预测；video 相对于仓库根目录，哈希核对输入视频。 |
| `caption_en` | 最终英文联合成稿，保持管道原文，用于整篇 caption 对比。 |
| `visual_events`, `audio_events` | 视觉复核后的事件与独立音频事件；不是从成稿重新抽取的事实。 |
| `av_reviews`, `av_alignment` | 音画复审及成稿关联；独立声音和不确定关系原样保留。 |
| `quality_flags` | 音画一致性、接缝、格式及时间边界检查结果。 |

顶层事件和动作的 start/end 都是原视频秒数；ID 统一加 W001_ 等窗口前缀。`caption_reference_id` 对应成稿中的实际引用：单窗口成稿保留 V0001/A0001，多窗口成稿使用 W001_V0001/W001_A0001。`raw_observation` 保留原始窗口时间，其中 `whole_source_interval` 本来就是原视频时间，不要再次加偏移。原始文字中的时间与窗口内 prompt 不做改写。长视频逐窗口独立推理，未跨窗口合并人物或重复事件。

部分原始成稿可能包含 `00:00.001.200` 一类异常时间戳写法，在 `quality_flags.caption_timestamp_format_warnings` 中单独列出并保持原文。时间定位任务可读取结构化事件的 start/end；不要把异常文字时间戳当成已校准的时间。

已按 case_id 和输入视频 SHA-256 配对现有 240 条开源模型输出，包含 AVoCaDO、Avowed、DiaDem、TimeChat 的 2/5/10 FPS 结果。配对索引指向原始预测文件的行号，未重跑开源模型或计算分数。比较时请分别统计模型与 FPS，保留原有 finish_reason 和采样尺寸差异。

```python
import json
from pathlib import Path
release = Path(__file__).parent  # or this release directory
gt = {r["case_id"]: r for r in map(json.loads, (release / "gt.jsonl").read_text(encoding="utf8").splitlines())}
reference = gt["HD70_0001"]["caption_en"]
```

音画一致性标记未通过的 case：HD70_0002、HD70_0003、HD70_0004、HD70_0005、HD70_0006、HD70_0011、HD70_0020。它们仍包含在 GT 中；标记及具体检查错误均保留，未通过修改模型事实来消除错误。

## 用量与可追溯性

按量接口费用估算 ¥4.504650；Flash 套餐调用的按量等价参考 ¥8.577151，后者不是新增现金费用，实际 Credits 以服务商账单为准。

`trace/` 保留原始 prompt、请求摘要、模型响应、接受的 JSON 与校验记录；这些文件逐字节保持不变，因此内部历史绝对路径仍指向生成机器。可移植入口是本目录网页与 GT JSONL。网页链接的实际 10 秒复核片段已包含；其他重复中间视频、WAV 未重复打包；`pipeline_snapshot/` 保存一份本次实际使用的代码与 prompt，已逐项核对原始哈希。`trace_original_hashes.json` 记录原始文件哈希，`SHA256SUMS` 记录整个发布包。

复核响应若仅将视频真实首帧时间舍入到边界之前、偏差不超过 5 毫秒，可离线恢复到该首帧时间；不改判断、文字或事件区间。本批该类校正及原始响应均有独立记录，最终检查会从原响应重现接受的 JSON。

个别成稿出现 JSON 缺少闭合符号或详情段缺少事件 ID 时，只对成稿步骤执行一次相同输入重试；原始失败版本和请求保留在 `trace/execution_runs/fusion_format_retry_01/`，视觉、音频和复核结果复用。中文翻译的两处 JSON 缺失引号仅在解析副本中补齐，未改译文，原始响应及恢复记录均保留。

复现运行配置、原视频来源和视频权利说明见 [HD70 数据集](../motion_life_hd70_20261203/README.md) 与 [管道代码](../../../code/README.md)。

## Prompt 中文译文

20 条视频的 691 处 Prompt 展示已补齐中文译文，共 404 份不同请求。在各阶段的“请求与 Prompt”中展开对应请求，再查看“Prompt · 中文译文”；英文原文同时保留。译文覆盖完整任务说明、输入描述和输出约束，JSON 字段、状态值、ID 与数字保留。

本次仅更新展示，英文 GT 和原始生成记录未变。追加翻译模型：qwen-flash、qwen3.8-omni-flash，按量费用估算 ¥2.004657；[完整性与费用记录](site/prompt_translations/validation.json)及翻译请求、响应保存在 `site/prompt_translations/`。
