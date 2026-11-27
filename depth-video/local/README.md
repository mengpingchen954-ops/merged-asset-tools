# 深度视频工作台

在这台 Windows 电脑上，双击 **Start.cmd**，网页会打开 <http://127.0.0.1:18757/>。使用时保留启动窗口。

拖入视频，点「开始转换」，右侧可播放结果和下载 MP4。勾选「只转换前 5 秒试效果」可以先检查效果。长视频可能需要几分钟。

使用 [Video Depth Anything Small](https://github.com/DepthAnything/Video-Depth-Anything) 按镜头估算全场景深度，保留人物、地面和背景。录屏上下边栏可设为黑色，保留整个画幅。可关闭边栏处理以保留画面边缘。保留原声时，AAC 音轨会尽量直接复制。

转换只在本机执行。首次启动如果缺少模型，启动器会下载并校验官方 Small 模型（约 116 MB）。启动器会尝试使用现有的 CUDA Python 环境。另需 NVIDIA 显卡、[CUDA 版 PyTorch 与 torchvision](https://pytorch.org/get-started/locally/)、numpy、opencv-python、einops、tqdm、easydict、可在命令行调用的 [FFmpeg 和 FFprobe](https://ffmpeg.org/download.html)。若环境不在 PATH，可在启动前把环境变量 `DEPTH_PYTHON` 设为该环境的 Python 路径。

普通视频的自动分镜和边栏识别取决于原画面。输出表示相对深度。
