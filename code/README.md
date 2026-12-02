# Qwen 音视频 Caption 管道

当前管道全部使用 Qwen3.8-Omni-Flash，输出英文标注和同次生成的中文展示稿。代码、配置与 prompt 都在 `code/`，不导入历史 `sports_annotation/` 或运行结果中的代码。

本次发布包括当前管道、prompt、依赖清单、批量入口和测试。输入视频、API 密钥及历史运行目录需在运行环境中自行准备。

## 当前流程与规则

1. 可选领域词表：`--terminology-mode domain` 输入完整视频生成领域参考词表；`none` 跳过。
2. 视觉：检测镜头，短于 3 秒的镜头并入相邻处理段。每段输入带时间戳的源帧，单次输出人物、动作简述、详细描述和近似时间；没有新增视觉复核。
3. 音频：以完整原始音轨为基准，识别、分段并复听语音和声音。语音可以跨越切镜，独立声音可单独保留。
4. 联合：完整带音频视频加两份观察，在一次响应中先输出音画关系，再生成 Storyline、Action Details、Audio Events、Reconciliation Notes 和中文展示稿。

每条视觉记录描述一个可独立辨认的动作或状态，允许并发及重复执行。当前普通语言模式不强求专业术语，不把所有关节变化拆成独立动作。

按数据前提，声音与视频内容相关；清楚的音画对应直接描述，不要求逐帧锁定触球时刻。声音也可以只有自己的时间、内容和音频 ID，不强配动作。空 matches 本身不算漏标。关系允许多对多，区分独立音频、场景层和真正存在的歧义。

当前输入上限为 30 秒。视觉目标 10 fps，每个处理段最多 120 张源帧，尺寸上限 1280×960；较长段实际采样密度会下降。联合视频请求设置 `fps=10`，服务端实际采样未独立验证。

## 安装与单视频运行

需要 Python 3.10 或兼容版本，并将 FFmpeg 加入 PATH。以下 PowerShell 命令从仓库根目录执行：

~~~powershell
py -3 -m venv .venv
$pythonExe = ".venv/Scripts/python.exe"
& $pythonExe -m pip install -r code/requirements.txt
& $pythonExe code/pipeline/8_shotwise_caption.py --video "path/to/input.mp4" --out output/test/my_case --terminology-mode none --visual-granularity atomic
~~~

密钥从环境变量 `QWEN_API_KEY` 读取；未设置时终端提示隐藏输入，不保存密钥。接口地址、模型和请求参数见 [provider.json](config/provider.json)，请使用自己的可用接口和密钥。

以上模式参数对应当前五条实验。省略时保留历史默认 `domain` 和 `operation`；`atomic` 使用最小可独立辨认动作定义，`operation` 使用连续操作定义。入口文件的 `8_` 是历史编号，不代表当前有八个模型阶段。

## 批量运行与复用

默认清单 [test_cases.json](config/test_cases.json) 包含羽毛球、立定跳远、架子鼓、缝纫和水果制作。先将视频放到清单指定路径，或用 `--manifest` 提供自己的 JSON：

~~~json
{"cases":[{"case_id":"example","name":"示例视频","video":"video/example.mp4"}]}
~~~

视频路径可以相对仓库根目录，也可以是绝对路径。批量运行：

~~~powershell
& $pythonExe code/evaluation/run_shotwise_cases.py --manifest code/config/test_cases.json --out output/test/my_batch --case-jobs 2 --terminology-mode none --visual-granularity atomic
~~~

只修改联合规则时，可加 `--reuse-observations-from output/test/previous_batch`。按案例复用完全一致的视觉/音频请求，联合阶段仍重新调用。源视频、模型参数、prompt、媒体字节及时间元数据必须一致；不把旧最终 caption 或 GT 当作新输入。

单视频入口另支持 `--reuse-initial-from <旧案例目录>` 和 `--reuse-audio-from <旧案例目录...>`。配置或 prompt 改动后使用新输出目录；`--prepare-only` 仅准备媒体，批量 `--report-only` 仅刷新浏览页。

## 音频分支

音频逻辑沿用此前 v4，来源和 prompt 校验值见 [audio_restore_source.json](config/audio_restore_source.json)。历史源码不是运行依赖。

1. 整段音频识别，加约 4 秒步长、边缘重叠的分段识别。
2. 完整音频与稀疏源帧整合观察，避免把切镜当作语音中断。
3. 语音附近输入同步视频/源帧和音频，结合低能量间隙候选分段；保留逐字转写和跨镜头连续话语。
4. 稀疏短语独立复听，只在文字顺序保持且各段不重复时采用拆分。
5. 从波形一阶差分能量提出短促声音候选，分别听约 ±0.55 秒和 ±1 秒上下文；有分歧时再听约 ±0.3 秒，至少两次支持才保留。
6. 合并局部声音与较粗观察、去除重复；对已有音乐和环境声层做分段及整段复听。

瞬态检测仅在初始结果已有前景声音且没有音乐时运行，这是当前覆盖限制。声音检测不接收视觉动作、GT 或预期次数；声学峰不是精确触球时间。语音分段可以使用同步画面。

## 目录和关键 prompt

| 路径 | 用途 |
| --- | --- |
| [pipeline/8_shotwise_caption.py](pipeline/8_shotwise_caption.py) | 单视频入口 |
| [evaluation/run_shotwise_cases.py](evaluation/run_shotwise_cases.py) | 批量入口、汇总浏览页 |
| [pipeline/runtime/](pipeline/runtime/) | 媒体、请求、音频流程、关系及检查 |
| [prompt/sequence/atomic_inventory.txt](prompt/sequence/atomic_inventory.txt) | 原子动作、简述和详述 |
| [prompt/shotwise_caption/official_merge_adapter.txt](prompt/shotwise_caption/official_merge_adapter.txt) | 联合 caption 及中文展示规则 |
| [prompt/shotwise_caption/av_alignment.txt](prompt/shotwise_caption/av_alignment.txt) | 音画对应、独立音频及直接描述 |
| [prompt/sequence/](prompt/sequence/) | 音频识别、分段和复听 |
| [prompt/baselines/](prompt/baselines/) | 官方 caption prompt 及出处 |
| [prompt/terminology/](prompt/terminology/) | 可选领域词表 |
| [config/](config/) | 模型配置、案例清单、移植来源 |
| [tests/](tests/) | 本地验证 |

原子动作定义参考 OmniCapBench 公开 prompt，出处见 [atomic_inventory.source.json](prompt/sequence/atomic_inventory.source.json)。没有固定动作数量或时长配额。

## 输出和验证

每条结果位于指定输出目录，批量目录另有可切换案例的 `review.html`：

- `review.html`、`caption_zh.txt`、`caption_en.txt`：视频浏览页和双语正文。
- `visual_global.json`、`audio_global.json`：输入联合阶段的两份观察。
- `av_interval_candidates.json`：区间候选，不是已确认关系。
- `av_alignment_raw.json`、`av_alignment.json`：原始关系和整理后的关系。
- `caption_bilingual_raw.txt`：原始回复；`caption_render_audit.json`：展示整理记录。
- `fusion_audit.json`、`av_alignment_raw_audit.json`、`av_alignment_audit.json`、`translation_audit.json`：格式、区间相容性、引用和翻译序列检查。
- `audio_legacy/`、`C001/`、`fusion/`：音频、分镜视觉和联合阶段的媒体、prompt、响应及记录。
- `experiment.json`、`implementation_snapshot/`：配置、代码和 prompt 快照。
- `cost.json`：新增调用及复用响应的用量费用估算，非平台账单。

展示整理不调用模型：已声明不确定的暂定阶段保留为 `model_proposed_phase`，主 `phase` 为 `uncertain`；按模型关系表补齐仅含音频 ID 的正文引用。正文措辞和观察时间不改，原始回复完整保留。检查通过不等于事实正确，独立音频不因没有动作链接而被判错。

~~~powershell
& $pythonExe -m unittest discover -s code/tests -v
~~~

发布前 41 项本地测试通过。若本地已有完整运行记录，可以禁止联网回放：

~~~powershell
& $pythonExe code/evaluation/validate_offline.py --source-runs output/test/my_batch --out output/test/my_replay --cases badminton
~~~

回放核对媒体、请求签名和导出结果一致性，不衡量模型准确率。案例 ID 需在默认测试清单中，回放目录须为新目录。

2026-12-02 的五条短视频实验均已生成联合结果。新增 5 次联合调用估算合计约 0.1904 元；此前五条从头运行估算约 0.6282 元。费用取决于视频、响应长度和复听次数。

当前仍有模型输出问题：立定跳远和架子鼓出现时间关系字段矛盾，水果制作详情漏写事件 ID，部分动作名称和次序需审阅。实验结果是模型候选，不是已验收 GT；历史结果未随本次管道代码提交。
