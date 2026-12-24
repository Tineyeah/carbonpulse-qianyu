@echo off
chcp 65001 >nul
cd /d %~dp0
echo 五城碳脉·千舆 (CarbonPulse-Qianyu) 启动中: http://127.0.0.1:8788
python backend\server.py --port 8788
pause
