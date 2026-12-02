#!/bin/bash
# WhaleChan 后端 · 停止脚本（传统部署）

echo "查找并停止 WhaleChan 后端进程..."
PIDS=$(pgrep -f "main.py run --env=prod")

if [ -n "$PIDS" ]; then
    echo "发现进程: $PIDS"
    kill $PIDS
    sleep 2
    # 强制终止未退出的
    for pid in $PIDS; do
        if ps -p $pid > /dev/null 2>&1; then
            echo "强制终止 PID $pid"
            kill -9 $pid
        fi
    done
    echo "已停止"
else
    echo "没有找到运行中的后端进程"
fi
