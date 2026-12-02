#!/bin/bash
# WhaleChan 后端 · 重启脚本（传统部署）
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
$SCRIPT_DIR/stop.sh
sleep 1
$SCRIPT_DIR/start.sh
