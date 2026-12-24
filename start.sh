#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
PORT="${1:-8788}"
echo "===================================================="
echo " 碳脉·千舆 (CarbonPulse-Qianyu) 启动中..."
echo " 作者: 高超 (复旦大学 & 长安大学)"
echo " 访问地址: http://127.0.0.1:${PORT}"
echo " 提示: 可在页面右上角填入高德千舆 Key 启用云端实时 MCP"
echo "===================================================="
python3 backend/server.py --port "${PORT}"
