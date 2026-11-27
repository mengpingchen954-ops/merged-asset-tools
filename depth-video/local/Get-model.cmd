@echo off
setlocal
cd /d "%~dp0"
if not exist "models" mkdir "models"
set "MODEL=models\video-depth-anything-small"
echo Downloading Video Depth Anything Small (116 MB)...
curl.exe -fL --retry 2 --connect-timeout 12 -o "%MODEL%.download" "https://modelscope.cn/models/depth-anything/Video-Depth-Anything-Small/resolve/master/video_depth_anything_vits.pth?download=true"
if errorlevel 1 curl.exe -fL --retry 2 --connect-timeout 12 -o "%MODEL%.download" "https://huggingface.co/depth-anything/Video-Depth-Anything-Small/resolve/main/video_depth_anything_vits.pth?download=true"
if errorlevel 1 goto failed
powershell.exe -NoProfile -NonInteractive -Command "if ((Get-FileHash -LiteralPath 'models/video-depth-anything-small.download' -Algorithm SHA256).Hash -ne '13379300B739E659F076A59D52E9801BD8D38C541A7E71F73BBCA4DCFB013609') { exit 1 }"
if errorlevel 1 goto failed
move /Y "%MODEL%.download" "%MODEL%.pth" >nul
exit /b %ERRORLEVEL%
:failed
echo The model download failed verification. See README.md.
pause
exit /b 1
