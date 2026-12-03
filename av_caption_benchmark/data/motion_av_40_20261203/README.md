# 40 条运动音视频及四模型 2 / 5 / 10 FPS 标注

8 个大类各 5 条，共 40 条完整音视频；4 个模型各运行 2、5、10 fps，共 480 条模型输出。
这是固定抽样后的模型推理结果，尚无人工核验真值。所有片段小于 30 秒，保留源视频音轨。

- [逐条来源和截取时间](manifest.csv) · [机器可读清单](manifest.json)
- [全部标注 JSONL](annotations/all.jsonl) · [CSV](annotations/all.csv)
- [FPS 并排浏览页](review.html)：下载本目录后用浏览器打开，可播放视频并切换模型。
- [完成统计](summary.json) · [输出上限与越界时间提示](output_flags.json)
- [完整性核验](verification.json) · [文件校验和](SHA256SUMS)
- [实际提示词及推理参数](inference_protocols.json) · [运行协议](protocol.json) · [结果来源](provenance.jsonl)

## 采样与比较方法

同一模型的总视觉 token 上限保持固定：AVoCaDO / DiaDem 为 25,600，TimeChat 为 20,000，Avowed 为 45,000。提高 FPS 可能降低单帧分辨率，因此这不是仅改变 FPS、保持空间分辨率不变的实验。实际 FPS、帧数和尺寸均随每条标注保存。

保留各模型原始提示词及输出预算：AVoCaDO / DiaDem 2,048；TimeChat 8,192；Avowed 8,196。finish_reason=length 的结果保留完整已生成文本，不伪装为自然结束。

MOTION_AV_0001 的 12 条结果复用已验证的同协议实验，其余 39 条新跑 468 次；未用旧的 2 fps 基线替代本次 FPS 对照。本目录不包含随后停止的 Qwen3.8-Omni-Flash 多阶段管道试验。

## 视频来源

类别和动作区间来自 [ActivityNet v1.3 官方标注](https://github.com/activitynet/ActivityNet/blob/master/Evaluation/data/activity_net.v1-3.min.json)，视频文件从 [TornadoLabs/activitynet 镜像](https://huggingface.co/datasets/TornadoLabs/activitynet)取得，原始来源为 YouTube。每个原视频 ID 只选取一条片段，来源链接、节选区间和 SHA-256 见清单。

视频权利及使用条款沿用原上传者与来源数据的规定；本目录不重新授予视频许可。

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

## 逐条视频与结果

| ID | 大类 / 活动 | 时长 | 视频 | 12 条标注 |
|---|---|---:|---|---|
| MOTION_AV_0001 | 羽毛球 / Playing badminton | 24.02s | [MP4](videos/MOTION_AV_0001.mp4) | [结果](cases/MOTION_AV_0001.md) |
| MOTION_AV_0086 | 舞蹈 / Tango | 24.00s | [MP4](videos/MOTION_AV_0086.mp4) | [结果](cases/MOTION_AV_0086.md) |
| MOTION_AV_0165 | 体操 / Using the balance beam | 24.02s | [MP4](videos/MOTION_AV_0165.mp4) | [结果](cases/MOTION_AV_0165.md) |
| MOTION_AV_0237 | 武术与搏击 / Doing kickboxing | 24.02s | [MP4](videos/MOTION_AV_0237.mp4) | [结果](cases/MOTION_AV_0237.md) |
| MOTION_AV_0263 | 其他球拍运动 / Ping-pong | 22.82s | [MP4](videos/MOTION_AV_0263.mp4) | [结果](cases/MOTION_AV_0263.md) |
| MOTION_AV_0317 | 滑板与骑行运动 / Skateboarding | 24.02s | [MP4](videos/MOTION_AV_0317.mp4) | [结果](cases/MOTION_AV_0317.md) |
| MOTION_AV_0344 | 乐器演奏 / Playing drums | 24.02s | [MP4](videos/MOTION_AV_0344.mp4) | [结果](cases/MOTION_AV_0344.md) |
| MOTION_AV_0373 | 精细手部操作 / Assembling bicycle | 24.02s | [MP4](videos/MOTION_AV_0373.mp4) | [结果](cases/MOTION_AV_0373.md) |
| MOTION_AV_0019 | 羽毛球 / Playing badminton | 24.00s | [MP4](videos/MOTION_AV_0019.mp4) | [结果](cases/MOTION_AV_0019.md) |
| MOTION_AV_0080 | 舞蹈 / Cumbia | 24.00s | [MP4](videos/MOTION_AV_0080.mp4) | [结果](cases/MOTION_AV_0080.md) |
| MOTION_AV_0187 | 体操 / Using uneven bars | 14.20s | [MP4](videos/MOTION_AV_0187.mp4) | [结果](cases/MOTION_AV_0187.md) |
| MOTION_AV_0232 | 武术与搏击 / Doing karate | 24.02s | [MP4](videos/MOTION_AV_0232.mp4) | [结果](cases/MOTION_AV_0232.md) |
| MOTION_AV_0283 | 其他球拍运动 / Tennis serve with ball bouncing | 24.00s | [MP4](videos/MOTION_AV_0283.mp4) | [结果](cases/MOTION_AV_0283.md) |
| MOTION_AV_0323 | 滑板与骑行运动 / Snowboarding | 24.02s | [MP4](videos/MOTION_AV_0323.mp4) | [结果](cases/MOTION_AV_0323.md) |
| MOTION_AV_0356 | 乐器演奏 / Playing violin | 24.02s | [MP4](videos/MOTION_AV_0356.mp4) | [结果](cases/MOTION_AV_0356.md) |
| MOTION_AV_0376 | 精细手部操作 / Braiding hair | 24.02s | [MP4](videos/MOTION_AV_0376.mp4) | [结果](cases/MOTION_AV_0376.md) |
| MOTION_AV_0012 | 羽毛球 / Playing badminton | 11.08s | [MP4](videos/MOTION_AV_0012.mp4) | [结果](cases/MOTION_AV_0012.md) |
| MOTION_AV_0065 | 舞蹈 / Breakdancing | 24.00s | [MP4](videos/MOTION_AV_0065.mp4) | [结果](cases/MOTION_AV_0065.md) |
| MOTION_AV_0151 | 体操 / Using parallel bars | 24.02s | [MP4](videos/MOTION_AV_0151.mp4) | [结果](cases/MOTION_AV_0151.md) |
| MOTION_AV_0222 | 武术与搏击 / Capoeira | 24.02s | [MP4](videos/MOTION_AV_0222.mp4) | [结果](cases/MOTION_AV_0222.md) |
| MOTION_AV_0273 | 其他球拍运动 / Playing racquetball | 16.22s | [MP4](videos/MOTION_AV_0273.mp4) | [结果](cases/MOTION_AV_0273.md) |
| MOTION_AV_0302 | 滑板与骑行运动 / BMX | 24.02s | [MP4](videos/MOTION_AV_0302.mp4) | [结果](cases/MOTION_AV_0302.md) |
| MOTION_AV_0343 | 乐器演奏 / Playing congas | 19.69s | [MP4](videos/MOTION_AV_0343.mp4) | [结果](cases/MOTION_AV_0343.md) |
| MOTION_AV_0382 | 精细手部操作 / Making a sandwich | 24.02s | [MP4](videos/MOTION_AV_0382.mp4) | [结果](cases/MOTION_AV_0382.md) |
| MOTION_AV_0018 | 羽毛球 / Playing badminton | 24.00s | [MP4](videos/MOTION_AV_0018.mp4) | [结果](cases/MOTION_AV_0018.md) |
| MOTION_AV_0071 | 舞蹈 / Cheerleading | 24.02s | [MP4](videos/MOTION_AV_0071.mp4) | [结果](cases/MOTION_AV_0071.md) |
| MOTION_AV_0143 | 体操 / Tumbling | 24.02s | [MP4](videos/MOTION_AV_0143.mp4) | [结果](cases/MOTION_AV_0143.md) |
| MOTION_AV_0241 | 武术与搏击 / Tai chi | 24.02s | [MP4](videos/MOTION_AV_0241.mp4) | [结果](cases/MOTION_AV_0241.md) |
| MOTION_AV_0275 | 其他球拍运动 / Playing squash | 24.02s | [MP4](videos/MOTION_AV_0275.mp4) | [结果](cases/MOTION_AV_0275.md) |
| MOTION_AV_0312 | 滑板与骑行运动 / Rollerblading | 24.02s | [MP4](videos/MOTION_AV_0312.mp4) | [结果](cases/MOTION_AV_0312.md) |
| MOTION_AV_0348 | 乐器演奏 / Playing guitarra | 24.00s | [MP4](videos/MOTION_AV_0348.mp4) | [结果](cases/MOTION_AV_0348.md) |
| MOTION_AV_0387 | 精细手部操作 / Preparing salad | 24.00s | [MP4](videos/MOTION_AV_0387.mp4) | [结果](cases/MOTION_AV_0387.md) |
| MOTION_AV_0005 | 羽毛球 / Playing badminton | 24.00s | [MP4](videos/MOTION_AV_0005.mp4) | [结果](cases/MOTION_AV_0005.md) |
| MOTION_AV_0056 | 舞蹈 / Belly dance | 24.02s | [MP4](videos/MOTION_AV_0056.mp4) | [结果](cases/MOTION_AV_0056.md) |
| MOTION_AV_0173 | 体操 / Using the pommel horse | 24.02s | [MP4](videos/MOTION_AV_0173.mp4) | [结果](cases/MOTION_AV_0173.md) |
| MOTION_AV_0228 | 武术与搏击 / Doing fencing | 24.02s | [MP4](videos/MOTION_AV_0228.mp4) | [结果](cases/MOTION_AV_0228.md) |
| MOTION_AV_0262 | 其他球拍运动 / Ping-pong | 24.02s | [MP4](videos/MOTION_AV_0262.mp4) | [结果](cases/MOTION_AV_0262.md) |
| MOTION_AV_0314 | 滑板与骑行运动 / Skateboarding | 24.02s | [MP4](videos/MOTION_AV_0314.mp4) | [结果](cases/MOTION_AV_0314.md) |
| MOTION_AV_0352 | 乐器演奏 / Playing piano | 19.76s | [MP4](videos/MOTION_AV_0352.mp4) | [结果](cases/MOTION_AV_0352.md) |
| MOTION_AV_0379 | 精细手部操作 / Knitting | 24.02s | [MP4](videos/MOTION_AV_0379.mp4) | [结果](cases/MOTION_AV_0379.md) |
