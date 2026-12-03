# 70 条高清运动与生活音视频及四模型 2 / 5 / 10 FPS 标注

40 条运动 + 30 条日常生活，14 个大类各 5 条；4 个模型分别运行 2、5、10 fps，共 840 条新输出。
所有源文件和节选文件短边至少 720 像素，不放大低清源，保留原视频音轨。时长分布为 <30 秒 42 条、30–60 秒 21 条、>60 秒 7 条。

实际分辨率：63 条 1080p、7 条 720p。总时长约 38.8 分钟；每条 6.60–72.00 秒。70 个独立源视频，逐帧检测共覆盖 65,614 帧。

- [逐条来源和截取时间](manifest.csv) · [机器可读清单](manifest.json)
- [全部标注 JSONL](annotations/all.jsonl) · [CSV](annotations/all.csv)
- [FPS 并排浏览页](review.html)：下载本目录后用浏览器打开，可播放视频并切换模型。
- [完成统计](summary.json) · [输出上限与越界时间提示](output_flags.json)
- [各模型和 FPS 的采样统计](sampling_report.md) · [统计 CSV](sampling_summary.csv)
- [完整性核验](verification.json) · [文件校验和](SHA256SUMS)
- [实际提示词及推理参数](inference_protocols.json) · [运行协议](protocol.json) · [结果来源](provenance.jsonl)

## 采样与比较方法

同一模型的总视觉 token 上限保持固定：AVoCaDO / DiaDem 为 25,600，TimeChat 为 20,000，Avowed 为 45,000。提高 FPS 可能降低单帧分辨率，因此这不是仅改变 FPS、保持空间分辨率不变的实验。实际 FPS、帧数和尺寸均随每条标注保存。

保留各模型原始提示词及输出预算：AVoCaDO / DiaDem 2,048；TimeChat 8,192；Avowed 8,196。finish_reason=length 的结果保留完整已生成文本，不伪装为自然结束。

本批 70 条视频全部重新运行，840 条结果无旧数据复用。人数筛选采用逐帧 YOLO11l 检测及助手抽帧目视复核；背景人物计入上限，误检与重复框的复核记录见 quality/。这不是逐帧人工人数真值，也不是人工核验后的描述真值。本目录不包含随后停止的 Qwen3.8-Omni-Flash 多阶段管道试验。

## 视频来源

类别和动作区间来自 [ActivityNet v1.3 官方标注](https://github.com/activitynet/ActivityNet/blob/master/Evaluation/data/activity_net.v1-3.min.json)，视频文件从 [TornadoLabs/activitynet 镜像](https://huggingface.co/datasets/TornadoLabs/activitynet)取得，原始来源为 YouTube。每个原视频 ID 只选取一条片段，来源链接、节选区间和 SHA-256 见清单。

若将这 70 条用作微调后的测试集，可用 [源视频隔离清单](holdout_source_ids.txt) 排除训练数据中来自同一原视频的所有片段。ActivityNet 原始 split 已保留在清单中，不代表这些公开视频未出现在模型既有训练数据里。

视频权利及使用条款沿用原上传者与来源数据的规定；本目录不重新授予视频许可。保留原先 40 条版本，本目录为新增高清与生活扩展版本。

## 类别分布

| 大类 | 数量 |
|---|---:|
| 羽毛球 | 5 |
| 舞蹈 | 5 |
| 体操 | 5 |
| 武术与搏击 | 5 |
| 其他球拍运动 | 5 |
| 滑板与骑行运动 | 5 |
| 乐器演奏 | 5 |
| 精细手部操作 | 5 |
| 厨房与饮食制作 | 5 |
| 清洁与家务 | 5 |
| 衣物处理与穿戴 | 5 |
| 洗漱与个人护理 | 5 |
| 维修与组装 | 5 |
| 园艺与宠物照料 | 5 |

## 逐条视频与结果

| ID | 大类 / 活动 | 时长 | 视频 | 12 条标注 |
|---|---|---:|---|---|
| HD70_0001 | 羽毛球 / Playing badminton | 24.00s | [MP4](videos/HD70_0001.mp4) | [结果](cases/HD70_0001.md) |
| HD70_0002 | 羽毛球 / Playing badminton | 24.00s | [MP4](videos/HD70_0002.mp4) | [结果](cases/HD70_0002.md) |
| HD70_0003 | 羽毛球 / Playing badminton | 6.60s | [MP4](videos/HD70_0003.mp4) | [结果](cases/HD70_0003.md) |
| HD70_0004 | 羽毛球 / Playing badminton | 42.00s | [MP4](videos/HD70_0004.mp4) | [结果](cases/HD70_0004.md) |
| HD70_0005 | 羽毛球 / Playing badminton | 42.01s | [MP4](videos/HD70_0005.mp4) | [结果](cases/HD70_0005.md) |
| HD70_0006 | 舞蹈 / Tango | 24.00s | [MP4](videos/HD70_0006.mp4) | [结果](cases/HD70_0006.md) |
| HD70_0007 | 舞蹈 / Belly dance | 24.00s | [MP4](videos/HD70_0007.mp4) | [结果](cases/HD70_0007.md) |
| HD70_0008 | 舞蹈 / Breakdancing | 24.00s | [MP4](videos/HD70_0008.mp4) | [结果](cases/HD70_0008.md) |
| HD70_0009 | 舞蹈 / Zumba | 42.00s | [MP4](videos/HD70_0009.mp4) | [结果](cases/HD70_0009.md) |
| HD70_0010 | 舞蹈 / Ballet | 71.53s | [MP4](videos/HD70_0010.mp4) | [结果](cases/HD70_0010.md) |
| HD70_0011 | 体操 / Using parallel bars | 24.00s | [MP4](videos/HD70_0011.mp4) | [结果](cases/HD70_0011.md) |
| HD70_0012 | 体操 / Tumbling | 24.00s | [MP4](videos/HD70_0012.mp4) | [结果](cases/HD70_0012.md) |
| HD70_0013 | 体操 / Using uneven bars | 14.17s | [MP4](videos/HD70_0013.mp4) | [结果](cases/HD70_0013.md) |
| HD70_0014 | 体操 / Using the pommel horse | 42.01s | [MP4](videos/HD70_0014.mp4) | [结果](cases/HD70_0014.md) |
| HD70_0015 | 体操 / Using parallel bars | 41.78s | [MP4](videos/HD70_0015.mp4) | [结果](cases/HD70_0015.md) |
| HD70_0016 | 武术与搏击 / Tai chi | 24.00s | [MP4](videos/HD70_0016.mp4) | [结果](cases/HD70_0016.md) |
| HD70_0017 | 武术与搏击 / Doing fencing | 24.00s | [MP4](videos/HD70_0017.mp4) | [结果](cases/HD70_0017.md) |
| HD70_0018 | 武术与搏击 / Doing karate | 24.00s | [MP4](videos/HD70_0018.mp4) | [结果](cases/HD70_0018.md) |
| HD70_0019 | 武术与搏击 / Capoeira | 42.00s | [MP4](videos/HD70_0019.mp4) | [结果](cases/HD70_0019.md) |
| HD70_0020 | 武术与搏击 / Doing kickboxing | 72.00s | [MP4](videos/HD70_0020.mp4) | [结果](cases/HD70_0020.md) |
| HD70_0021 | 其他球拍运动 / Tennis serve with ball bouncing | 14.98s | [MP4](videos/HD70_0021.mp4) | [结果](cases/HD70_0021.md) |
| HD70_0022 | 其他球拍运动 / Playing squash | 24.00s | [MP4](videos/HD70_0022.mp4) | [结果](cases/HD70_0022.md) |
| HD70_0023 | 其他球拍运动 / Playing squash | 24.00s | [MP4](videos/HD70_0023.mp4) | [结果](cases/HD70_0023.md) |
| HD70_0024 | 其他球拍运动 / Playing racquetball | 42.01s | [MP4](videos/HD70_0024.mp4) | [结果](cases/HD70_0024.md) |
| HD70_0025 | 其他球拍运动 / Ping-pong | 42.00s | [MP4](videos/HD70_0025.mp4) | [结果](cases/HD70_0025.md) |
| HD70_0026 | 滑板与骑行运动 / BMX | 24.00s | [MP4](videos/HD70_0026.mp4) | [结果](cases/HD70_0026.md) |
| HD70_0027 | 滑板与骑行运动 / Skateboarding | 24.00s | [MP4](videos/HD70_0027.mp4) | [结果](cases/HD70_0027.md) |
| HD70_0028 | 滑板与骑行运动 / Rollerblading | 24.00s | [MP4](videos/HD70_0028.mp4) | [结果](cases/HD70_0028.md) |
| HD70_0029 | 滑板与骑行运动 / Rollerblading | 42.01s | [MP4](videos/HD70_0029.mp4) | [结果](cases/HD70_0029.md) |
| HD70_0030 | 滑板与骑行运动 / Snowboarding | 42.00s | [MP4](videos/HD70_0030.mp4) | [结果](cases/HD70_0030.md) |
| HD70_0031 | 乐器演奏 / Playing congas | 24.00s | [MP4](videos/HD70_0031.mp4) | [结果](cases/HD70_0031.md) |
| HD70_0032 | 乐器演奏 / Playing violin | 24.00s | [MP4](videos/HD70_0032.mp4) | [结果](cases/HD70_0032.md) |
| HD70_0033 | 乐器演奏 / Playing drums | 24.00s | [MP4](videos/HD70_0033.mp4) | [结果](cases/HD70_0033.md) |
| HD70_0034 | 乐器演奏 / Playing piano | 42.01s | [MP4](videos/HD70_0034.mp4) | [结果](cases/HD70_0034.md) |
| HD70_0035 | 乐器演奏 / Playing guitarra | 72.00s | [MP4](videos/HD70_0035.mp4) | [结果](cases/HD70_0035.md) |
| HD70_0036 | 精细手部操作 / Preparing salad | 24.00s | [MP4](videos/HD70_0036.mp4) | [结果](cases/HD70_0036.md) |
| HD70_0037 | 精细手部操作 / Assembling bicycle | 24.00s | [MP4](videos/HD70_0037.mp4) | [结果](cases/HD70_0037.md) |
| HD70_0038 | 精细手部操作 / Preparing salad | 24.00s | [MP4](videos/HD70_0038.mp4) | [结果](cases/HD70_0038.md) |
| HD70_0039 | 精细手部操作 / Braiding hair | 42.01s | [MP4](videos/HD70_0039.mp4) | [结果](cases/HD70_0039.md) |
| HD70_0040 | 精细手部操作 / Knitting | 72.00s | [MP4](videos/HD70_0040.mp4) | [结果](cases/HD70_0040.md) |
| HD70_0041 | 厨房与饮食制作 / Making a lemonade | 24.00s | [MP4](videos/HD70_0041.mp4) | [结果](cases/HD70_0041.md) |
| HD70_0042 | 厨房与饮食制作 / Making a sandwich | 24.00s | [MP4](videos/HD70_0042.mp4) | [结果](cases/HD70_0042.md) |
| HD70_0043 | 厨房与饮食制作 / Making an omelette | 24.00s | [MP4](videos/HD70_0043.mp4) | [结果](cases/HD70_0043.md) |
| HD70_0044 | 厨房与饮食制作 / Peeling potatoes | 36.15s | [MP4](videos/HD70_0044.mp4) | [结果](cases/HD70_0044.md) |
| HD70_0045 | 厨房与饮食制作 / Preparing salad | 72.00s | [MP4](videos/HD70_0045.mp4) | [结果](cases/HD70_0045.md) |
| HD70_0046 | 清洁与家务 / Cleaning windows | 24.00s | [MP4](videos/HD70_0046.mp4) | [结果](cases/HD70_0046.md) |
| HD70_0047 | 清洁与家务 / Vacuuming floor | 24.00s | [MP4](videos/HD70_0047.mp4) | [结果](cases/HD70_0047.md) |
| HD70_0048 | 清洁与家务 / Mooping floor | 24.00s | [MP4](videos/HD70_0048.mp4) | [结果](cases/HD70_0048.md) |
| HD70_0049 | 清洁与家务 / Cleaning sink | 42.01s | [MP4](videos/HD70_0049.mp4) | [结果](cases/HD70_0049.md) |
| HD70_0050 | 清洁与家务 / Washing dishes | 69.48s | [MP4](videos/HD70_0050.mp4) | [结果](cases/HD70_0050.md) |
| HD70_0051 | 衣物处理与穿戴 / Cleaning shoes | 24.00s | [MP4](videos/HD70_0051.mp4) | [结果](cases/HD70_0051.md) |
| HD70_0052 | 衣物处理与穿戴 / Cleaning shoes | 18.20s | [MP4](videos/HD70_0052.mp4) | [结果](cases/HD70_0052.md) |
| HD70_0053 | 衣物处理与穿戴 / Polishing shoes | 24.00s | [MP4](videos/HD70_0053.mp4) | [结果](cases/HD70_0053.md) |
| HD70_0054 | 衣物处理与穿戴 / Hand washing clothes | 42.01s | [MP4](videos/HD70_0054.mp4) | [结果](cases/HD70_0054.md) |
| HD70_0055 | 衣物处理与穿戴 / Ironing clothes | 42.01s | [MP4](videos/HD70_0055.mp4) | [结果](cases/HD70_0055.md) |
| HD70_0056 | 洗漱与个人护理 / Brushing hair | 24.00s | [MP4](videos/HD70_0056.mp4) | [结果](cases/HD70_0056.md) |
| HD70_0057 | 洗漱与个人护理 / Brushing teeth | 24.00s | [MP4](videos/HD70_0057.mp4) | [结果](cases/HD70_0057.md) |
| HD70_0058 | 洗漱与个人护理 / Washing face | 20.54s | [MP4](videos/HD70_0058.mp4) | [结果](cases/HD70_0058.md) |
| HD70_0059 | 洗漱与个人护理 / Washing hands | 42.00s | [MP4](videos/HD70_0059.mp4) | [结果](cases/HD70_0059.md) |
| HD70_0060 | 洗漱与个人护理 / Braiding hair | 42.01s | [MP4](videos/HD70_0060.mp4) | [结果](cases/HD70_0060.md) |
| HD70_0061 | 维修与组装 / Painting furniture | 24.00s | [MP4](videos/HD70_0061.mp4) | [结果](cases/HD70_0061.md) |
| HD70_0062 | 维修与组装 / Installing carpet | 24.00s | [MP4](videos/HD70_0062.mp4) | [结果](cases/HD70_0062.md) |
| HD70_0063 | 维修与组装 / Painting furniture | 24.00s | [MP4](videos/HD70_0063.mp4) | [结果](cases/HD70_0063.md) |
| HD70_0064 | 维修与组装 / Assembling bicycle | 42.01s | [MP4](videos/HD70_0064.mp4) | [结果](cases/HD70_0064.md) |
| HD70_0065 | 维修与组装 / Fixing bicycle | 63.10s | [MP4](videos/HD70_0065.mp4) | [结果](cases/HD70_0065.md) |
| HD70_0066 | 园艺与宠物照料 / Bathing dog | 24.00s | [MP4](videos/HD70_0066.mp4) | [结果](cases/HD70_0066.md) |
| HD70_0067 | 园艺与宠物照料 / Cutting the grass | 24.00s | [MP4](videos/HD70_0067.mp4) | [结果](cases/HD70_0067.md) |
| HD70_0068 | 园艺与宠物照料 / Cutting the grass | 24.00s | [MP4](videos/HD70_0068.mp4) | [结果](cases/HD70_0068.md) |
| HD70_0069 | 园艺与宠物照料 / Raking leaves | 42.00s | [MP4](videos/HD70_0069.mp4) | [结果](cases/HD70_0069.md) |
| HD70_0070 | 园艺与宠物照料 / Trimming branches or hedges | 38.51s | [MP4](videos/HD70_0070.mp4) | [结果](cases/HD70_0070.md) |
