# Qwen 10 FPS 三阶段音视频 Caption 管道

发布版：`native10-three-stage-20261204`。所有模型阶段使用 `qwen3.8-omni-flash`。核心实现和 prompt 来自当前 HD70 批次的固定快照；批量调度已整理成可移植入口，不导入 `output/test` 或历史 `sports_annotation` 中的代码。

## 与此前仓库版本的区别

| 项目 | 2026-12-02 已上传版 | 当前发布版 |
| --- | --- | --- |
| 视觉输入 | 带时间戳图片，目标10 FPS，每段最多120张，尺寸上限1280×960 | 原生无声视频，API `fps=10`，默认像素预算；不本地降帧或缩小分辨率 |
| 联合输入 | 带原声视频，API `fps=10` | 保持这一方式 |
| 音频 | v4识别、分段、复听 | 沿用框架，加入格式容错与待审记录 |
| 长视频 | 核心限30秒 | 最长约28秒的连续窗口，展示稿恢复源视频时间 |
| 批量调度 | 基础批量入口 | 可调并发、动态ETA、断点续跑、批次锁、日志及JSONL导出 |

未加入后续试验中的 GPT 复核、独立视觉复核、逐动作放大或完整重写。

## 三阶段流程

1. **视觉**：检测镜头，短于3秒的镜头并入相邻处理段。每段输入无声原生视频，以通用原子动作规则输出人物、动作简述、详细描述和近似时间。
2. **音频**：独立进行整段与重叠片段识别、语音分段、短促声音局部复听和背景声整理。保留原音频分支的同步画面辅助策略；不输入视觉动作答案或预期次数。
3. **联合**：输入带原声视频及两份观察，先生成音画关系，再生成英文 Storyline、Action Details、Audio Events、Reconciliation Notes，以及同次生成的中文展示稿。

视觉和联合附件的 API `fps` 均为10，服务端实际采样未独立核验。短片段裁剪可能重新编码；完整处理段移除音轨时复制视频码流。推荐批量模式关闭专业词表，使用普通语言描述可见动作。

原子动作是当前证据下可独立辨认的最小有意义视觉动作，不等于每个关节变化；允许动作并发、重复执行及保持状态。音画关系允许多对多，也允许声音独立存在。

## 安装和运行70条视频

需要 Python 3.10+、FFmpeg。以下命令在仓库根目录执行：

```powershell
py -3 -m venv .venv
$pythonExe = ".venv/Scripts/python.exe"
& $pythonExe -m pip install -r code/requirements.txt
$env:PYTHONIOENCODING = "utf-8"
& $pythonExe -u code/evaluation/run_batch.py --manifest code/config/hd70.json --out output/test/hd70_native10 --jobs 8 --api-concurrency 12 --progress-every 15
```

将 FFmpeg 加入 `PATH`。模型和接口见 [config/provider.json](config/provider.json)，沿用实验中已配置的接口；请确认密钥与接口匹配。密钥从 `QWEN_API_KEY` 读取，未设置时终端提示隐藏输入，不写入仓库或日志。

HD70清单使用仓库内视频的相对路径。全新环境须同时获取清单引用的视频；只有 `code/` 不能代替媒体文件。

| 参数 | 作用 |
| --- | --- |
| `--jobs 8` | 同时处理8条视频 |
| `--api-concurrency 12` | 最多12个同时进行的模型请求；单条视频的音频分支可包含多个请求 |
| `--progress-every 15` | 每15秒显示完成视频/窗口、API并发、耗时和剩余时间 |
| `--cases HD70_0001 HD70_0010` | 只运行指定条目 |
| `--video-root <目录>` | 相对视频路径的基准，默认仓库根目录 |
| `--check-only` | 检查输入与断点兼容性，不调用模型 |
| `--prepare-only` / `--report-only` | 只准备媒体 / 离线刷新结果页 |
| `--verbose` | 终端显示所有阶段日志；默认日志写入 `execution_runs/<时间>/stages.log` |

完成两个新窗口后开始估算ETA，依据本次已完成视频时长的吞吐量；音频复杂度、重试和已有缓存会使估计波动。

同一命令可续跑，成功且签名一致的阶段会复用。修改模型、prompt、输入或核心实现后应换输出目录；并发和日志参数可调整，每次启动记录实际配置。`Ctrl+C` 请求停止新调用并等待在途请求保存。批次锁防止同一目录被两个进程同时写入。

意外中断的 partial 回答会归档，不作为完整结果使用；尚未返回用量的调用可能已收费，汇总会注明。小格式容错不补写事实：缺失序号保持未知，无效并发引用留作待审，`locomotion` 类型别名映射保留原值。视觉阶段最多一次相同输入重试，音频保留历史规则。

本机正在运行的 `hd70_three_stage_native10_20261204_v01` 批次继续使用其固定入口和快照。不要将新发布入口指向该正在运行的目录；新环境使用上面的新输出目录。

## 自定义输入和单视频

自定义JSON清单，路径相对仓库根目录，也可用绝对路径：

```json
{"cases":[{"case_id":"example","name":"示例","video":"video/example.mp4","duration_seconds":24.0}]}
```

通过 `--manifest path/to/cases.json` 使用。`duration_seconds` 可省略，会本地解码探测；已提供的时长用于ETA，实际切分仍依据源视频。可选 `source_sha256` 用于校验输入。

30秒以内可直接使用核心入口：

```powershell
& $pythonExe code/pipeline/8_shotwise_caption.py --video video/example.mp4 --out output/test/example --terminology-mode none --visual-granularity atomic
```

核心入口历史默认模式仍为 `domain`、`operation`，单独调用时请带上上述两个参数。推荐批量入口固定使用 `none`、`atomic`。文件的 `8_` 为历史编号，不表示八个模型阶段。

## 目录

| 路径 | 用途 |
| --- | --- |
| [pipeline/8_shotwise_caption.py](pipeline/8_shotwise_caption.py) | 三阶段核心入口 |
| [pipeline/runtime/](pipeline/runtime/) | 媒体、请求、音频、音画关系与容错 |
| [evaluation/run_batch.py](evaluation/run_batch.py) | 推荐批量入口、并发、续跑、ETA |
| [evaluation/run_dataset.py](evaluation/run_dataset.py) | 长视频窗口、时间恢复和浏览页 |
| [evaluation/batch_console.py](evaluation/batch_console.py) | 进度、ETA、中断归档 |
| [evaluation/batch_export.py](evaluation/batch_export.py) | 离线检查、JSONL和费用导出 |
| [prompt/sequence/atomic_inventory.txt](prompt/sequence/atomic_inventory.txt) | 原子动作、简述和详述 |
| [prompt/sequence/](prompt/sequence/) | 视觉及音频识别、分段、复听prompt |
| [prompt/baselines/](prompt/baselines/) | 官方caption基础prompt与出处 |
| [prompt/shotwise_caption/](prompt/shotwise_caption/) | 联合成稿、音画对应与中文展示规则 |
| [config/hd70.json](config/hd70.json) | 70条视频清单与校验值 |
| [config/native10_release.json](config/native10_release.json) | 版本来源及核心文件校验值 |

可选词表仍在 `prompt/terminology/`；推荐批量流程不调用它。旧批量与离线回放工具保留，但推荐入口为 `run_batch.py`。

## 输出、限制与验证

批次根目录有 `review.html`、`batch_summary.json`、`progress_live.json`、`dataset_experiment.json`。每条视频有 `caption_en.txt`、`caption_zh.txt`、视觉/音频观察和窗口计划；`W001` 等目录保留请求、原始回答、关系、容错、代码和prompt快照。

结束后自动导出 `captions.jsonl`（只含完整视频）、`usage_summary.json`（去重用量及历史费率估算，非账单）、`validation.json`（哈希、窗口覆盖、模型/FPS和必需文件检查）。可手动重建：

```powershell
& $pythonExe code/evaluation/batch_export.py --out output/test/hd70_native10
& $pythonExe -m unittest discover -s code/tests -v
```

长视频窗口独立推理，接缝可能切开动作或语音，跨窗口人物及事件未自动合并。音频瞬态检测仍受初始前景声音判断与音乐条件限制。时间近似，生成结果需人工核验；格式检查通过不代表动作、转写或音画对应正确。测试不调用付费模型。
