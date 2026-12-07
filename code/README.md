# Qwen 音画联合 Caption 最终管线

发布配置：`whole-av-two-visual-20261207`。固定用户确认的流程：**两次视觉观察与逐条争议复核 → 整段音频 + 波形候选 → 音画复审 → 英文联合成稿 → 网页阶段中文翻译**。

感知、复核和成稿使用 `qwen3.8-omni-flash`，展示翻译使用 `qwen-flash`。配置及代码校验值见 [final_pipeline_release.json](config/final_pipeline_release.json)。本版固定代码与 prompt，远端同名模型的服务端版本不由本仓库控制。

## 固定流程

1. **两次独立视觉观察**：按原有镜头/窗口处理无声原生视频，API 请求 `fps=10`，输出人物、每次动作、细节和近似起止时间。两次共有且一致的观察保留。
2. **逐条争议复核**：仅出现一次或有细节分歧的动作均复核。每次发送一个争议点、该时段内的动作，以及前后各扩展 3 秒的画面；到源片段边界时截断。使用模型最终判断决定保留与描述。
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

将 FFmpeg 加入 `PATH`。接口见 [provider.json](config/provider.json)。程序从 `QWEN_API_KEY` 读取密钥，未设置时提示隐藏输入。不要将密钥写入代码或清单。HD70 清单使用仓库相对路径，运行前须取得对应媒体文件。

## 运行此前的前 10 个 case

发布入口自动开启两次视觉观察和英文音画复审，包含已跑通实验的格式恢复与上传超时处理：

```powershell
& $pythonExe -u code/evaluation/run_final_pipeline.py --manifest code/config/hd70.json --out output/test/hd70_final_20261207 --cases HD70_0001 HD70_0002 HD70_0003 HD70_0004 HD70_0005 HD70_0006 HD70_0007 HD70_0008 HD70_0009 HD70_0010 --jobs 4 --api-concurrency 8
& $pythonExe code/evaluation/build_final_report.py --batch output/test/hd70_final_20261207 --jobs 8
```

打开 `output/test/hd70_final_20261207/site/index.html`。去掉 `--cases` 及列表可运行全部 70 条；清单中的未运行条目可能仍显示为待处理。相同命令可续跑，已有成功且签名一致的阶段会复用。

基础入口 `run_whole_audio_batch.py` 使用相同感知/成稿流程，但不安装额外的视觉格式恢复包装，需要显式传入 `--visual-vote-review --review-av-english`。推荐使用上面的发布入口。

| 参数 | 作用 |
| --- | --- |
| `--jobs` / `--api-concurrency` | 视频并发数 / 模型请求并发上限 |
| `--cases` | 指定 case ID，省略时运行全部 |
| `--video-root` | 相对媒体路径基准，默认为仓库根目录 |
| `--check-only` | 检查清单、源文件哈希与续跑协议，不调用模型 |
| `--prepare-only` | 只准备媒体 |
| `--report-only` | 刷新基础进度页；完整中文网页用 `build_final_report.py` |
| `--progress-every` / `--verbose` | 进度间隔 / 详细阶段日志 |

修改模型、prompt 或实现后应使用新输出目录。不要用新发布入口修改历史批次；本机 `hd70_whole_av_10_20261206` 保留原有签名和实验包装脚本。发布入口从源视频开始运行，不依赖 `output/test` 中的 Python 模块或已有视觉缓存。

## 输出与可追溯性

批次目录保存 `cases.json`、`dataset_experiment.json`、`batch_summary.json`、`captions.jsonl`、`validation.json` 和用量记录。每个视频保存英文联合稿、视觉/音频观察与窗口计划。窗口内保留两次视觉结果、单项争议复核、完整音频和波形候选来源、音画复审、成稿、请求、原始回答及审计。

`site/` 保存各阶段网页、翻译及翻译 prompt；中文仅用于展示。格式恢复使用独立路径，保留失败回答。鉴权/额度失败不作为普通格式错误重试。

本地生成结果和媒体缓存位于 Git 忽略的 `output/` 中，不随本次代码发布上传。2026-12-06 的前 10 条试跑完成 15 个窗口，不代表模型描述已通过人工核验。该批次使用已有视觉缓存，并对个别失败请求和一条翻译做过有记录的恢复；新发布入口不保证重新采样时逐字复现。

## 当前已知限制

波形峰值不等于声音事件，模型起止时间仍是估计。密集声音可能漏检、重复计数或出现不合理的相同长度。两次视觉一致也不构成人工真值，联合复审仍可能误判同步关系。翻译可能改变次数等语义，事件 ID/时间戳锚点检查不能发现所有翻译错误。

**冻结管线不等于冻结 benchmark GT**。已发现的羽毛球次数翻译和音画时间对应问题仍需人工核验。本次发布保留原始模型行为，没有修改识别规则或修写历史模型结果。

## 代码入口与离线验证

| 路径 | 用途 |
| --- | --- |
| [evaluation/run_final_pipeline.py](evaluation/run_final_pipeline.py) | 推荐入口，固定最终流程开关 |
| [evaluation/run_whole_audio_batch.py](evaluation/run_whole_audio_batch.py) | 整段音频、波形候选与英文 prompt |
| [pipeline/visual_vote.py](pipeline/visual_vote.py) | 两次视觉匹配和逐条复核 |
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
