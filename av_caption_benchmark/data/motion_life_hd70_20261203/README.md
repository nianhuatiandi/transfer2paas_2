# 70 条高清运动与生活音视频

**视频已先行上传。四模型 2 / 5 / 10 fps 标注正在后台运行，完成校验后补充到本目录。**

40 条运动类 + 30 条日常生活，14 个大类各 5 条。63 条 1080p、7 条 720p；保留原视频音轨，不放大低清源。

时长：小于 30 秒 42 条，30–60 秒 21 条，大于 60 秒 7 条；总时长约 38.8 分钟，视频文件合计约 1.81 GB。

- [70 个 MP4 文件](videos/) · [来源与节选时间 CSV](manifest.csv) · [JSON 清单](manifest.json)
- [筛选规则](selection_policy.json) · [筛选统计](selection_verification.json) · [发布状态](publication_status.json)
- [文件校验和](SHA256SUMS) · [后续微调用源视频隔离清单](holdout_source_ids.txt)

人数按同时可见不超过 3 人筛选，背景人物计入。采用逐帧 YOLO11l 检测与助手抽帧目视复核，逐条记录和抽帧图见 quality/。这不是逐帧人工人数真值。

类别和动作区间来自 [ActivityNet v1.3 官方标注](https://github.com/activitynet/ActivityNet/blob/master/Evaluation/data/activity_net.v1-3.min.json)。视频从 [TornadoLabs/activitynet 镜像](https://huggingface.co/datasets/TornadoLabs/activitynet)取得，原始来源为 YouTube；清单保留原视频链接、截取区间及 SHA-256。原视频权利及使用条款仍适用，本目录不另行授予视频许可。

后续补充 AVoCaDO、Avowed、TimeChat、DiaDem 在 2、5、10 fps 下的 840 条模型输出及对比页。各模型保持原来的提示词和视觉 token 上限，高 fps 时单帧输入分辨率可能降低。

## 类别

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

## 视频列表

| ID | 类别 / 活动 | 时长 | 分辨率 | 视频 | 抽帧复核 |
|---|---|---:|---|---|---|
| HD70_0001 | 羽毛球 / Playing badminton | 24.00s | 1280×720 | [MP4](videos/HD70_0001.mp4) | [查看](quality/HD70_0001.jpg) |
| HD70_0002 | 羽毛球 / Playing badminton | 24.00s | 1920×1080 | [MP4](videos/HD70_0002.mp4) | [查看](quality/HD70_0002.jpg) |
| HD70_0003 | 羽毛球 / Playing badminton | 6.60s | 1920×1080 | [MP4](videos/HD70_0003.mp4) | [查看](quality/HD70_0003.jpg) |
| HD70_0004 | 羽毛球 / Playing badminton | 42.00s | 1280×720 | [MP4](videos/HD70_0004.mp4) | [查看](quality/HD70_0004.jpg) |
| HD70_0005 | 羽毛球 / Playing badminton | 42.01s | 1920×1080 | [MP4](videos/HD70_0005.mp4) | [查看](quality/HD70_0005.jpg) |
| HD70_0006 | 舞蹈 / Tango | 24.00s | 1920×1080 | [MP4](videos/HD70_0006.mp4) | [查看](quality/HD70_0006.jpg) |
| HD70_0007 | 舞蹈 / Belly dance | 24.00s | 1920×1080 | [MP4](videos/HD70_0007.mp4) | [查看](quality/HD70_0007.jpg) |
| HD70_0008 | 舞蹈 / Breakdancing | 24.00s | 1920×1080 | [MP4](videos/HD70_0008.mp4) | [查看](quality/HD70_0008.jpg) |
| HD70_0009 | 舞蹈 / Zumba | 42.00s | 1440×1080 | [MP4](videos/HD70_0009.mp4) | [查看](quality/HD70_0009.jpg) |
| HD70_0010 | 舞蹈 / Ballet | 71.53s | 1280×720 | [MP4](videos/HD70_0010.mp4) | [查看](quality/HD70_0010.jpg) |
| HD70_0011 | 体操 / Using parallel bars | 24.00s | 1920×1080 | [MP4](videos/HD70_0011.mp4) | [查看](quality/HD70_0011.jpg) |
| HD70_0012 | 体操 / Tumbling | 24.00s | 1280×720 | [MP4](videos/HD70_0012.mp4) | [查看](quality/HD70_0012.jpg) |
| HD70_0013 | 体操 / Using uneven bars | 14.17s | 1280×720 | [MP4](videos/HD70_0013.mp4) | [查看](quality/HD70_0013.jpg) |
| HD70_0014 | 体操 / Using the pommel horse | 42.01s | 1920×1080 | [MP4](videos/HD70_0014.mp4) | [查看](quality/HD70_0014.jpg) |
| HD70_0015 | 体操 / Using parallel bars | 41.78s | 1920×1080 | [MP4](videos/HD70_0015.mp4) | [查看](quality/HD70_0015.jpg) |
| HD70_0016 | 武术与搏击 / Tai chi | 24.00s | 1440×1080 | [MP4](videos/HD70_0016.mp4) | [查看](quality/HD70_0016.jpg) |
| HD70_0017 | 武术与搏击 / Doing fencing | 24.00s | 1920×1080 | [MP4](videos/HD70_0017.mp4) | [查看](quality/HD70_0017.jpg) |
| HD70_0018 | 武术与搏击 / Doing karate | 24.00s | 1280×720 | [MP4](videos/HD70_0018.mp4) | [查看](quality/HD70_0018.jpg) |
| HD70_0019 | 武术与搏击 / Capoeira | 42.00s | 1920×1080 | [MP4](videos/HD70_0019.mp4) | [查看](quality/HD70_0019.jpg) |
| HD70_0020 | 武术与搏击 / Doing kickboxing | 72.00s | 1920×1080 | [MP4](videos/HD70_0020.mp4) | [查看](quality/HD70_0020.jpg) |
| HD70_0021 | 其他球拍运动 / Tennis serve with ball bouncing | 14.98s | 1920×1080 | [MP4](videos/HD70_0021.mp4) | [查看](quality/HD70_0021.jpg) |
| HD70_0022 | 其他球拍运动 / Playing squash | 24.00s | 1920×1080 | [MP4](videos/HD70_0022.mp4) | [查看](quality/HD70_0022.jpg) |
| HD70_0023 | 其他球拍运动 / Playing squash | 24.00s | 1920×1080 | [MP4](videos/HD70_0023.mp4) | [查看](quality/HD70_0023.jpg) |
| HD70_0024 | 其他球拍运动 / Playing racquetball | 42.01s | 1920×1080 | [MP4](videos/HD70_0024.mp4) | [查看](quality/HD70_0024.jpg) |
| HD70_0025 | 其他球拍运动 / Ping-pong | 42.00s | 1920×1080 | [MP4](videos/HD70_0025.mp4) | [查看](quality/HD70_0025.jpg) |
| HD70_0026 | 滑板与骑行运动 / BMX | 24.00s | 1920×1080 | [MP4](videos/HD70_0026.mp4) | [查看](quality/HD70_0026.jpg) |
| HD70_0027 | 滑板与骑行运动 / Skateboarding | 24.00s | 1920×1080 | [MP4](videos/HD70_0027.mp4) | [查看](quality/HD70_0027.jpg) |
| HD70_0028 | 滑板与骑行运动 / Rollerblading | 24.00s | 1920×1080 | [MP4](videos/HD70_0028.mp4) | [查看](quality/HD70_0028.jpg) |
| HD70_0029 | 滑板与骑行运动 / Rollerblading | 42.01s | 1920×1080 | [MP4](videos/HD70_0029.mp4) | [查看](quality/HD70_0029.jpg) |
| HD70_0030 | 滑板与骑行运动 / Snowboarding | 42.00s | 1920×1080 | [MP4](videos/HD70_0030.mp4) | [查看](quality/HD70_0030.jpg) |
| HD70_0031 | 乐器演奏 / Playing congas | 24.00s | 1920×1080 | [MP4](videos/HD70_0031.mp4) | [查看](quality/HD70_0031.jpg) |
| HD70_0032 | 乐器演奏 / Playing violin | 24.00s | 1920×1080 | [MP4](videos/HD70_0032.mp4) | [查看](quality/HD70_0032.jpg) |
| HD70_0033 | 乐器演奏 / Playing drums | 24.00s | 1920×1080 | [MP4](videos/HD70_0033.mp4) | [查看](quality/HD70_0033.jpg) |
| HD70_0034 | 乐器演奏 / Playing piano | 42.01s | 960×720 | [MP4](videos/HD70_0034.mp4) | [查看](quality/HD70_0034.jpg) |
| HD70_0035 | 乐器演奏 / Playing guitarra | 72.00s | 1920×1080 | [MP4](videos/HD70_0035.mp4) | [查看](quality/HD70_0035.jpg) |
| HD70_0036 | 精细手部操作 / Preparing salad | 24.00s | 1920×1080 | [MP4](videos/HD70_0036.mp4) | [查看](quality/HD70_0036.jpg) |
| HD70_0037 | 精细手部操作 / Assembling bicycle | 24.00s | 1920×1080 | [MP4](videos/HD70_0037.mp4) | [查看](quality/HD70_0037.jpg) |
| HD70_0038 | 精细手部操作 / Preparing salad | 24.00s | 1920×1080 | [MP4](videos/HD70_0038.mp4) | [查看](quality/HD70_0038.jpg) |
| HD70_0039 | 精细手部操作 / Braiding hair | 42.01s | 1920×1080 | [MP4](videos/HD70_0039.mp4) | [查看](quality/HD70_0039.jpg) |
| HD70_0040 | 精细手部操作 / Knitting | 72.00s | 1920×1080 | [MP4](videos/HD70_0040.mp4) | [查看](quality/HD70_0040.jpg) |
| HD70_0041 | 厨房与饮食制作 / Making a lemonade | 24.00s | 1920×1080 | [MP4](videos/HD70_0041.mp4) | [查看](quality/HD70_0041.jpg) |
| HD70_0042 | 厨房与饮食制作 / Making a sandwich | 24.00s | 1920×1080 | [MP4](videos/HD70_0042.mp4) | [查看](quality/HD70_0042.jpg) |
| HD70_0043 | 厨房与饮食制作 / Making an omelette | 24.00s | 1920×1080 | [MP4](videos/HD70_0043.mp4) | [查看](quality/HD70_0043.jpg) |
| HD70_0044 | 厨房与饮食制作 / Peeling potatoes | 36.15s | 1920×1080 | [MP4](videos/HD70_0044.mp4) | [查看](quality/HD70_0044.jpg) |
| HD70_0045 | 厨房与饮食制作 / Preparing salad | 72.00s | 1920×1080 | [MP4](videos/HD70_0045.mp4) | [查看](quality/HD70_0045.jpg) |
| HD70_0046 | 清洁与家务 / Cleaning windows | 24.00s | 1920×1080 | [MP4](videos/HD70_0046.mp4) | [查看](quality/HD70_0046.jpg) |
| HD70_0047 | 清洁与家务 / Vacuuming floor | 24.00s | 1920×1080 | [MP4](videos/HD70_0047.mp4) | [查看](quality/HD70_0047.jpg) |
| HD70_0048 | 清洁与家务 / Mooping floor | 24.00s | 1920×1080 | [MP4](videos/HD70_0048.mp4) | [查看](quality/HD70_0048.jpg) |
| HD70_0049 | 清洁与家务 / Cleaning sink | 42.01s | 1920×1080 | [MP4](videos/HD70_0049.mp4) | [查看](quality/HD70_0049.jpg) |
| HD70_0050 | 清洁与家务 / Washing dishes | 69.48s | 1920×1080 | [MP4](videos/HD70_0050.mp4) | [查看](quality/HD70_0050.jpg) |
| HD70_0051 | 衣物处理与穿戴 / Cleaning shoes | 24.00s | 1920×1080 | [MP4](videos/HD70_0051.mp4) | [查看](quality/HD70_0051.jpg) |
| HD70_0052 | 衣物处理与穿戴 / Cleaning shoes | 18.20s | 1920×1080 | [MP4](videos/HD70_0052.mp4) | [查看](quality/HD70_0052.jpg) |
| HD70_0053 | 衣物处理与穿戴 / Polishing shoes | 24.00s | 1920×1080 | [MP4](videos/HD70_0053.mp4) | [查看](quality/HD70_0053.jpg) |
| HD70_0054 | 衣物处理与穿戴 / Hand washing clothes | 42.01s | 1920×1080 | [MP4](videos/HD70_0054.mp4) | [查看](quality/HD70_0054.jpg) |
| HD70_0055 | 衣物处理与穿戴 / Ironing clothes | 42.01s | 1920×1080 | [MP4](videos/HD70_0055.mp4) | [查看](quality/HD70_0055.jpg) |
| HD70_0056 | 洗漱与个人护理 / Brushing hair | 24.00s | 1920×1080 | [MP4](videos/HD70_0056.mp4) | [查看](quality/HD70_0056.jpg) |
| HD70_0057 | 洗漱与个人护理 / Brushing teeth | 24.00s | 1920×1080 | [MP4](videos/HD70_0057.mp4) | [查看](quality/HD70_0057.jpg) |
| HD70_0058 | 洗漱与个人护理 / Washing face | 20.54s | 1920×1080 | [MP4](videos/HD70_0058.mp4) | [查看](quality/HD70_0058.jpg) |
| HD70_0059 | 洗漱与个人护理 / Washing hands | 42.00s | 1920×1080 | [MP4](videos/HD70_0059.mp4) | [查看](quality/HD70_0059.jpg) |
| HD70_0060 | 洗漱与个人护理 / Braiding hair | 42.01s | 1920×1080 | [MP4](videos/HD70_0060.mp4) | [查看](quality/HD70_0060.jpg) |
| HD70_0061 | 维修与组装 / Painting furniture | 24.00s | 1920×1080 | [MP4](videos/HD70_0061.mp4) | [查看](quality/HD70_0061.jpg) |
| HD70_0062 | 维修与组装 / Installing carpet | 24.00s | 1920×1080 | [MP4](videos/HD70_0062.mp4) | [查看](quality/HD70_0062.jpg) |
| HD70_0063 | 维修与组装 / Painting furniture | 24.00s | 1920×1080 | [MP4](videos/HD70_0063.mp4) | [查看](quality/HD70_0063.jpg) |
| HD70_0064 | 维修与组装 / Assembling bicycle | 42.01s | 1920×1080 | [MP4](videos/HD70_0064.mp4) | [查看](quality/HD70_0064.jpg) |
| HD70_0065 | 维修与组装 / Fixing bicycle | 63.10s | 1920×1080 | [MP4](videos/HD70_0065.mp4) | [查看](quality/HD70_0065.jpg) |
| HD70_0066 | 园艺与宠物照料 / Bathing dog | 24.00s | 1920×1080 | [MP4](videos/HD70_0066.mp4) | [查看](quality/HD70_0066.jpg) |
| HD70_0067 | 园艺与宠物照料 / Cutting the grass | 24.00s | 1920×1080 | [MP4](videos/HD70_0067.mp4) | [查看](quality/HD70_0067.jpg) |
| HD70_0068 | 园艺与宠物照料 / Cutting the grass | 24.00s | 1920×1080 | [MP4](videos/HD70_0068.mp4) | [查看](quality/HD70_0068.jpg) |
| HD70_0069 | 园艺与宠物照料 / Raking leaves | 42.00s | 1920×1080 | [MP4](videos/HD70_0069.mp4) | [查看](quality/HD70_0069.jpg) |
| HD70_0070 | 园艺与宠物照料 / Trimming branches or hedges | 38.51s | 1920×1080 | [MP4](videos/HD70_0070.mp4) | [查看](quality/HD70_0070.jpg) |
