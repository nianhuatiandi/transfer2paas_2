# 数据与时间戳约定

本文约定中间产物，不提供实现代码。JSON 示例中的动作、时间与文本只演示字段，不作为任何视频的标注答案。

## 1. 源视频、窗口和证据

每条视频记录 `case_id`、源文件 SHA256、时长、解码时钟和 `windows`。窗口记录 `window_id`、全片 `source_start/source_end`、窗口媒体哈希和原始 PTS 映射。

所有模型请求记录：阶段、模型名、prompt 及其哈希、媒体哈希、请求时间、采样参数、原始响应、finish_reason、用量、重试与验证结果。密钥和鉴权头不写入日志。

视觉 core 证据帧记录 `frame_id`、源 PTS、窗口局部秒数和 `role=core|context`。模型只复制帧 ID，时刻由证据映射恢复；context 只能帮助识别人，不能替代 core 内动作证据。

## 2. 视觉清单

对应 `01_visual_inventory.txt` 的输出：

```json
{
  "people": [{"id": "P1", "appearance": "Visible appearance."}],
  "events": [{
    "id": "V0001", "actor_id": "P1", "actor": "Visible appearance.",
    "kind": "motion", "label": "Raises an arm",
    "brief": "The person raises one arm.",
    "detail": "The arm moves from beside the torso to above the shoulder.",
    "start": 1.0, "end": 2.0,
    "sequence_group": 1, "execution_time": 1.5
  }],
  "concurrent_pairs": [], "uncertainties": []
}
```

保留 prompt 要求的其余字段，例如 body_parts、phases、visible_text 和 evidence_frames。时间使用当前处理片段的时钟；合并为窗口清单时只做已知偏移，源局部值和片段 ID 另存。

局部核验另存 `decision`、`original_event`、`blind_observation`、`evidence_frame_ids`、理由和未确认细节。保留清单 ID，不因排序、拒绝或修订而静默换号。

## 3. 音频清单与候选

整段音频观察对应 `02_audio_inventory.txt`：

```json
{
  "events": [{
    "id": "A0001", "kind": "speech", "actor": "voice descriptor",
    "label": "Spoken instruction", "text": "原始逐字语音",
    "english": "Faithful English translation.",
    "layer": "foreground", "start": 1.2, "end": 2.6,
    "evidence": "Auditory evidence."
  }]
}
```

`kind` 可为 speech/sound/music/ambience。`text` 中原文、断词、原语言及内部字面时间码不得被展示程序改写。模型不明确词边界时不能按字符比例分配时间。

每个候选另有稳定 `candidate_id`、波形锚点、来源、局部片段范围、两次听辨、扩大上下文听辨、当前决定及待审优先级。例如：

```json
{
  "candidate_id": "P0001", "peak_time": 1.53,
  "decision": {"status": "pending", "acoustic_type": "uncertain", "type_disputed": false},
  "source_status": "unresolved", "human_verified": false,
  "overlaps_speech": true, "review_priority": "high"
}
```

存在性有支持、但类别有分歧时保留 `type_disputed=true` 和宽泛声学标签。写入 A 清单的声音仍标为模型提议；`pending` 只进入待审候选，不冒充已听清事件。

固定区间扫描单独保留 `source_interval`、audibility、speech_present、music_present、description 和请求状态；没有精确定位前不强制分配瞬态 A ID。

## 4. 局部复核与有效关系表

`06_local_av_review.txt` 的返回包含：visual_id/null、phase、observed_action_start/end、contact_visible 和 evidence。这些时间在局部片段内；必须保存 `source_clip_start` 等映射，恢复至窗口坐标。

融合使用的关系表：

```json
{
  "audio_links": [{
    "audio_id": "A0001",
    "matches": [{
      "visual_id": "V0001", "temporal_relation": "overlap",
      "occurrence_status": "uncertain", "phase": "uncertain",
      "phase_status": "uncertain", "source_status": "unresolved",
      "timing_conflict": false, "evidence": "Evidence and remaining ambiguity."
    }],
    "unmatched_reason": ""
  }]
}
```

每个输入 A ID 恰好一行；matches 可以为空、单个或多个不同 V ID。独立语音、环境和音乐允许不绑定动作，不因此删除声音。枚举遵循 prompt 07。

原始模型关系表和受局部证据约束后的有效关系表分别保存。若程序降级了关系，必须检查正文是否仍写着确定因果；不能只改 JSON 就宣布整条 Caption 已修好。

## 5. 整体正文和保留检查

先固定段落计划：段落 ID、窗口内 start/end、分配的事件 ID。段落用于连贯组织内容，不代替动作边界。旧写作计划优先尊重镜头，较长范围再约按11秒分组。

`08_storyline_write.txt` 返回：

```json
{"paragraphs":{"P001":{"text":"The person raises an arm [V0001] while a voice is heard [A0001]."}}}
```

每个保留 ID 在指定段落中出现，并由附近具体语义表达。一个 ID 引句应确实位于正文中；不能把 ID 本身当作描述，不能用明细区替代正文覆盖。

`09_storyline_retention_review.txt` 返回：

```json
{
  "events": {"V0001":{"status":"covered","reason":"","quote":"The person raises an arm [V0001]"}},
  "global_issues": []
}
```

实际输出需包含本轮所有保留事件，示例不是允许省略 A ID。status 为 covered/partial/missing/contradicted；理由与 quote 保留。复核说 covered 但引句在正文找不到时降为 partial，不自动采信标签。

## 最终导出

每条视频至少有以下内容：

| 产物 | 内容 |
| --- | --- |
| 整体英文正文 | 自然连贯的时间顺序描写；事件编号旁直接显示全片起止时间 |
| Action Details | 每个保留 V ID 的人物、标签、原始详细描述、源时间与复核状态 |
| Audio Events | 每个保留 A ID 的源时间、原始逐字语音或声学描述 |
| 音画关系 | 原始和有效关系、时间／来源分歧 |
| pending_audio | 未解决存在性的候选，以及未精确定位的扫描线索 |
| quality | 正文复核、关系一致性检查、剩余疑点、修复轮数 |
| run_status | 原生完成／观察清单回退／失败状态、调用用量与耗时 |

全片导出 ID 可写成 `W002_V0001`；人物身份仍默认窗口局部。源时钟换算为：全片事件时刻 = 窗口起点 + 事件窗口局部时刻。局部复核的时刻还要先加其局部片段起点。

**正文时间戳是确定性展示字段。** 例如某个事件已有窗口时间 1.300–2.500，窗口在全片10秒开始，那么引用展示为 `W002_V0001 · 00:11.300–00:12.500`。从事件字段插入，不能根据正文句子的长度猜测时间。段落头可展示计划范围，但它不是每个动作的精确边界。

原文语音、可见文字及其内部字面时间字符串保持不变；只转换结构化时间字段和程序生成的展示标签。原始模型正文另存，以便区分生成内容与后处理格式。

验收应分开记录：所有窗口是否完成、正文 ID 覆盖、明细原文保留、关系结构／时间一致、剩余语义疑点、是否经过人工事实验收。任何自动结构检查通过都不能替代最后一项。
