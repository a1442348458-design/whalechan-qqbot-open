#!/bin/bash
# WhaleChan 后端 · 启动脚本（传统部署）
PROJECT_DIR="/root/Whale-Chan-QQbot"
BACKEND_DIR="$PROJECT_DIR/backend"
VENV_DIR="$BACKEND_DIR/.venv"
LOG_DIR="$BACKEND_DIR/logs"

cd "$BACKEND_DIR"
mkdir -p "$LOG_DIR"

echo "启动 WhaleChan 后端..."
nohup "$VENV_DIR/bin/python" main.py run --env=prod > "$LOG_DIR/backend.log" 2>&1 &
echo "PID: $!"
sleep 3
echo "日志: tail -f $LOG_DIR/backend.log"
