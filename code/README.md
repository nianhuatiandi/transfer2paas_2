# Qwen 音画联合 Caption 最终管线

当前配置：`flash-video-review10-20261208`。流程：**两次视觉观察与 10 秒窗口争议复核 → 整段音频 + 波形候选 → 音画复审 → 英文联合成稿 → 网页阶段中文翻译**。

当前模型、输入规则、验证范围和文件校验值见 [发布清单](config/flash_video_review_release.json)。`final_pipeline_release.json` 和 `native10_release.json` 是历史版本快照。

视觉观察、文本匹配与视觉争议复核使用 `qwen3.8-flash`，配置见 [visual_flash.json](config/visual_flash.json)。初看与复核均上传无声视频、API `fps=10`；复核每个窗口最多 10 秒，一次回答该窗口内多个争议，不附加逐帧图片。独立音频识别、音画联合复核和成稿仍使用 `qwen3.8-omni-flash`，展示翻译使用 `qwen-flash`。Flash 使用独立 Token Plan 密钥和端点；音频、AV 及翻译保持原按量配置。远端同名模型的服务端版本不由本仓库控制。

## 固定流程

1. **两次独立视觉观察**：按原有镜头/窗口处理无声原生视频，API 请求 `fps=10`，输出人物、每次动作、细节和近似起止时间。两次共有且一致的观察保留。
2. **窗口内逐条争议复核**：仅出现一次或有细节分歧的动作均复核。默认 10 秒窗口、相邻重叠 3 秒；必要时增加窗口以容纳跨边界目标。同窗问题共享一个无声视频片段，并提供该时段的其他动作。保留源分辨率及帧时间，以 API `fps=10` 请求采样。英文 prompt 给出切片 0 秒对应的处理视频时间，返回的证据时间仍使用处理视频时间轴。窗口上限可能使上下文少于前后各 3 秒，差值写入计划。超过 10 秒的目标分段覆盖；仅出现一次的长动作必须所有片段都被确认才保留。最终裁决替换对应描述，不额外调用模型合并裁决。
3. **整段音频与波形候选**：每个源视频使用完整原音轨，转换为 16 kHz 单声道 PCM。本地波形分析提供候选峰值时间，英文 prompt 要求逐次描述可辨认声音。候选仅作定位提示，允许拒绝候选及发现候选外声音。语音保留原文与英文翻译，音乐和环境声保留持续层。音频识别不输入视觉动作答案。
4. **音画联合复审**：逐条音频事件检查其与画面动作/场景的关系，允许动作关联、场景背景、独立声音和无法确定。视觉和音频保留独立时间轴。
5. **英文联合成稿**：输出 `Storyline`、`Action Details`、`Audio Events`、`Reconciliation Notes`，保留事件引用及审计。
6. **网页与中文翻译**：制作网页时才调用 `qwen-flash` 翻译。网页保留英文原文、最终联合稿、两次视觉结果、争议复核、音频和音画复审，各阶段 prompt 可展开。

长视频仍使用原有最长约 28 秒窗口。音频先对完整源音轨推理，再将事件投影到各窗口，跨窗口语音保留完整句子的来源范围。视觉与联合推理按窗口运行，尚无跨窗口全局人物/事件合并。`fps=10` 是 API 请求设置，服务端实际采样未独立测量。

## 安装

需要 Python 3.10+ 和 FFmpeg。在仓库根目录执行：

```powershell
py -3 -m venv .venv
$pythonExe = ".venv/Scripts/python.exe"
& $pythonExe -m pip install -r code/requirements.txt
$env:PYTHONIOENCODING = "utf-8"
```

将 FFmpeg 加入 `PATH`。音频/AV 接口见 [provider.json](config/provider.json)。程序分别从 `QWEN_FLASH_API_KEY`（视觉 Token Plan）和 `QWEN_API_KEY`（音频/AV/翻译按量接口）读取密钥，未设置时提示隐藏输入。选择历史 OpenAI 复核模式才需要 `OPENAI_API_KEY`。不要将密钥写入代码或清单。HD70 清单使用仓库相对路径，运行前须取得对应媒体文件。

## 运行此前的前 10 个 case

发布入口自动开启两次视觉观察和英文音画复审，包含已跑通实验的格式恢复与上传超时处理：

```powershell
& $pythonExe -u code/evaluation/run_final_pipeline.py --manifest code/config/hd70.json --out output/test/hd70_flash_grouped10_new --cases HD70_0001 HD70_0002 HD70_0003 HD70_0004 HD70_0005 HD70_0006 HD70_0007 HD70_0008 HD70_0009 HD70_0010 --jobs 4 --api-concurrency 8
& $pythonExe code/evaluation/build_final_report.py --batch output/test/hd70_flash_grouped10_new --jobs 8
```

打开 `output/test/hd70_flash_grouped10_new/site/index.html`。去掉 `--cases` 及列表可运行全部 70 条；清单中的未运行条目可能仍显示为待处理。相同代码版本和命令可续跑，已有成功且签名一致的阶段会复用。代码或 prompt 版本改变后使用新输出目录，历史试跑保留其实现快照。

清单内所有视频均完成后，可运行 `code/evaluation/audit_flash_grouped_run.py --batch 输出目录` 核对完整性并生成费用页。仅跑前 10 个时，可使用仅含这 10 条的清单；完整性或音画一致性检查未通过时，审计以非零状态结束并保留错误记录。

基础入口 `run_whole_audio_batch.py` 保留历史 Omni 视觉流程，不启用 Flash 专属配置，需要显式传入 `--visual-vote-review --review-av-english`。当前 Flash 管线使用上面的发布入口。

| 参数 | 作用 |
| --- | --- |
| `--jobs` / `--api-concurrency` | 视频并发数 / 模型请求并发上限 |
| `--cases` | 指定 case ID，省略时运行全部 |
| `--visual-review-provider flash-grouped` / `openai` / `qwen` | 默认 Flash 两次视觉 + 10 秒分组复核；其他选项保留历史配置 |
| `--reuse-observations-from` | 复用历史批次的两次视觉观察、完整音频和文本匹配；逐条复核、音画复核、联合成稿重新运行 |
| `--video-root` | 相对媒体路径基准，默认为仓库根目录 |
| `--check-only` | 检查清单、源文件哈希与续跑协议，不调用模型 |
| `--prepare-only` | 只准备媒体 |
| `--report-only` | 刷新基础进度页；完整中文网页用 `build_final_report.py` |
| `--progress-every` / `--verbose` | 进度间隔 / 详细阶段日志 |

修改模型、prompt 或实现后应使用新输出目录。不要用新发布入口修改历史批次；本机 `hd70_whole_av_10_20261206` 保留原有签名和实验包装脚本。发布入口从源视频开始运行，不依赖 `output/test` 中的 Python 模块或已有视觉缓存。

历史 GPT 控制变量实验的命令如下，已停止的昂贵批次不应自动续跑。复制缓存前核对源视频及窗口哈希，调用时再次核对请求签名；旧的争议判定不输入 GPT。

```powershell
& $pythonExe code/evaluation/run_final_pipeline.py --visual-review-provider openai --manifest output/test/hd70_whole_av_10_20261206/cases.json --out output/test/hd70_gpt61sol_visual_review_10_20261207 --reuse-observations-from output/test/hd70_whole_av_10_20261206 --jobs 3 --api-concurrency 6
& $pythonExe code/evaluation/build_final_report.py --batch output/test/hd70_gpt61sol_visual_review_10_20261207 --jobs 6
& $pythonExe code/evaluation/summarize_review_run.py --batch output/test/hd70_gpt61sol_visual_review_10_20261207 --source output/test/hd70_whole_av_10_20261206
```

`cost_summary.html` 给出逐视频成本及旧/新复核结果。费用按 API 返回的用量估算，美元和人民币分别列示；缓存写入、缓存命中、输出分开计费，重复 response ID 去重。复用调用不计入本次新增费用，但保留其历史用量，以估算当前各阶段总成本。该估算并非账户账单，也不保证下一次全新运行价格相同。

当前 Flash Token Plan 调用消耗套餐 Credits。`cost.json` 将其按量等价金额单列，不能当作额外现金扣费；实际 Credits 以平台用量为准。音频、AV 与网页翻译的按量费用单独汇总。

## 输出与可追溯性

批次目录保存 `cases.json`、`dataset_experiment.json`、`batch_summary.json`、`captions.jsonl`、`validation.json` 和用量记录。每个视频保存英文联合稿、视觉/音频观察与窗口计划。窗口内保留两次视觉结果、单项争议复核、完整音频和波形候选来源、音画复审、成稿、请求、原始回答及审计。

`site/` 保存各阶段网页、翻译及翻译 prompt；中文仅用于展示。格式恢复使用独立路径，保留失败回答。鉴权/额度失败不作为普通格式错误重试。

当前视频复核的证据时间是模型估计，只校验其位于实际上传视频对应的时间范围内；不将它假定为已知服务端采样帧。历史传帧模式保留 25 毫秒以内、唯一帧引用的规范规则。动作起止时间、裁决和描述均不由规则改写。网页翻译若省略重复引用，会使用受保护占位符重新翻译，再还原原编号和时间。

本地生成结果和媒体缓存位于 Git 忽略的 `output/` 中，不随本次代码发布上传。2026-12-06 的前 10 条试跑完成 15 个窗口，不代表模型描述已通过人工核验。该批次使用已有视觉缓存，并对个别失败请求和一条翻译做过有记录的恢复；新发布入口不保证重新采样时逐字复现。

2026-12-08 的 Flash 试跑保存在 `output/test/hd70_flash_video_grouped10_20261208/site/index.html`：前 10 个视频、15 个分段全部生成；34 份完整视觉观察产生 276 个争议，分配到 43 个复核窗口，含一次格式重试共 44 次复核调用。输入与覆盖检查通过；第 2、4、5 个视频的 4 个分段存在音画关联一致性错误，保留原始结果及页面标记。另有一次视觉观察流式超时未返回用量，不能按零消耗计。试跑实现快照保留，最终帧引用规范代码对全部 43 份已接受回答离线回放一致，记录在 `post_run_parser_validation.json`。

上述 2026-12-08 的已完成网页和费用来自历史传帧复核试跑。当前视频复核方案应写入新的输出目录，不覆盖旧结果；本次输入方式修改仅做本地验证，尚无新的模型效果和用量结论。

## 当前已知限制

波形峰值不等于声音事件，模型起止时间仍是估计。密集声音可能漏检、重复计数或出现不合理的相同长度。两次视觉一致也不构成人工真值，联合复审仍可能误判同步关系。翻译可能改变次数等语义，事件 ID/时间戳锚点检查不能发现所有翻译错误。

**冻结管线不等于冻结 benchmark GT**。已发现的羽毛球次数翻译和音画时间对应问题仍需人工核验。本次发布保留原始模型行为，没有修改识别规则或修写历史模型结果。

## 代码入口与离线验证

| 路径 | 用途 |
| --- | --- |
| [evaluation/run_final_pipeline.py](evaluation/run_final_pipeline.py) | 推荐入口，固定最终流程开关 |
| [evaluation/run_whole_audio_batch.py](evaluation/run_whole_audio_batch.py) | 整段音频、波形候选与英文 prompt |
| [pipeline/visual_vote.py](pipeline/visual_vote.py) | 两次视觉匹配和逐条复核 |
| [pipeline/runtime/grouped_visual_review.py](pipeline/runtime/grouped_visual_review.py) | 最多 10 秒的视频复核、争议覆盖与替换 |
| [pipeline/runtime/review_video.py](pipeline/runtime/review_video.py) | 无声切片、源帧时间保留与切片时间映射 |
| [config/visual_flash.json](config/visual_flash.json) | Flash 模型、独立密钥环境变量及输入参数 |
| [pipeline/av_event_review.py](pipeline/av_event_review.py) | 音画复审与成稿约束 |
| [evaluation/visual_response_recovery.py](evaluation/visual_response_recovery.py) | 既有视觉格式/上传恢复 |
| [evaluation/av_review_resume.py](evaluation/av_review_resume.py) | 音画复审遗漏恢复 |
| [evaluation/build_final_report.py](evaluation/build_final_report.py) | 完整中文网页与翻译遗漏恢复 |
| [evaluation/build_av_report.py](evaluation/build_av_report.py) | 网页和翻译基础实现 |
| [evaluation/run_batch.py](evaluation/run_batch.py) | 并发、断点、进度和 ETA |
| [pipeline/8_shotwise_caption.py](pipeline/8_shotwise_caption.py) | 核心视觉/成稿；历史编号不表示八个阶段 |
| [prompt/shotwise_caption/](prompt/shotwise_caption/) | 争议、复审和成稿 prompt |
| [config/hd70.json](config/hd70.json) | 70 条视频清单 |

```powershell
& $pythonExe -m unittest discover -s code/tests -v
& $pythonExe code/evaluation/run_final_pipeline.py --manifest code/config/hd70.json --out output/test/hd70_final_preflight --check-only
```

以上检查不调用付费模型。结构、覆盖、引用检查通过不等于事实正确。`native10_release.json` 保留为 2026-12-04 历史快照，不用于描述本版流程。
