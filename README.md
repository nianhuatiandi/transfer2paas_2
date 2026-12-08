# Sports audio-visual caption research and video results

本仓库保存运动视频实验、生成结果，以及专业原子动作音视频 caption benchmark 的研究记录。

**2026-11-23 研究归档入口：[av_caption_benchmark](av_caption_benchmark/README.md)。** 当前处于任务设计、案例实验和文献调研阶段，尚未发布完整 benchmark 或人工核验 GT。

| 内容 | 入口 |
| --- | --- |
| 当前 Qwen 音视频 Caption 管道 | [代码、prompt、安装与运行说明](code/README.md) |
| 2026-12-08：前 20 条模型生成 GT，用于开源模型测试 | [GT JSONL、完整阶段网页、原始记录和用量](av_caption_benchmark/data/hd70_flash_video_gt20_20261208/README.md) |
| 2026-12-08：Flash 两次视觉，10 秒窗口视频复核 | [当前运行入口](code/evaluation/run_final_pipeline.py) · [Flash 配置](code/config/visual_flash.json) · [当前发布清单](code/config/flash_video_review_release.json) |
| 2026-12-07：最终管线，两次视觉与整段音频波形候选 | [固定流程入口](code/evaluation/run_final_pipeline.py) · [分阶段网页](code/evaluation/build_final_report.py) · [发布配置](code/config/final_pipeline_release.json) |
| 2026-12-04：10 FPS 三阶段与并发批量标注 | [批量入口、断点续跑与预计剩余时间](code/evaluation/run_batch.py) · [HD70清单](code/config/hd70.json) |
| 40 条运动音视频与四模型 2 / 5 / 10 FPS 对照 | [视频、480 条标注、来源清单和并排浏览页](av_caption_benchmark/data/motion_av_40_20261203/README.md) |
| 最新 8 个运动样例，含 3 个原生 1080p 视频 | [视频、英文 caption、时间戳与实际 prompt](av_caption_benchmark/sports_atomic_av/v08_multisport_min4s/README.md) |
| 教师汇报：专业原子动作音视频描述评测 | [PPT、PDF、逐页讲稿与素材包](av_caption_benchmark/idea_talk/README.md) |
| 当前确认的研究想法、评测边界与候选贡献 | [CURRENT_PROPOSAL.md](av_caption_benchmark/CURRENT_PROPOSAL.md) |
| 已有实验、Qwen 原始输出、FPS 对照及视频结果 | [RESULTS.md](av_caption_benchmark/RESULTS.md) |
| 方案演变与历史材料的适用范围 | [DECISIONS.md](av_caption_benchmark/DECISIONS.md) |
| ACL 路线报告与 80 篇文献索引 | [研究报告](av_caption_benchmark/research/acl_publication_roadmap_20261123/report.txt) · [文献索引](av_caption_benchmark/research/acl_publication_roadmap_20261123/bibliography.txt) |
| 羽毛球 caption 与生成结果 | [badminton_captions](badminton_captions/) · [badminton_t2v](badminton_t2v/) |
| 立定跳远 caption | [standing_long_jump_captions](standing_long_jump_captions/) |
| 原有 Humocam M3/S2 素材与结果 | [humocam_m3_s2_contortion](humocam_m3_s2_contortion/) |

归档保留历版 prompt、脚本、模型响应、调研与来源校验清单。模型输出不等于人工 GT，实验计划不等于已完成实验；阅读时以当前方案和结果说明为准。

## Audio-visual benchmark

[Audio-visual benchmark snapshot](av_caption_benchmark/data/README.md)
