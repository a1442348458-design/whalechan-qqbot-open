#!/bin/bash
# ==========================================================================
# WhaleChan 后端 · 传统部署脚本（非 Docker）
# 适用：2H2G 低内存服务器，减少 Docker 开销
# ==========================================================================
set -e

PROJECT_DIR="/root/Whale-Chan-QQbot"
BACKEND_DIR="$PROJECT_DIR/backend"
VENV_DIR="$BACKEND_DIR/.venv"
LOG_DIR="$BACKEND_DIR/logs"

if [ ! -f "$BACKEND_DIR/env/.env.prod" ]; then
    echo "请根据 backend/env/.env.example 准备 backend/env/.env.prod 后再安装。" >&2
    exit 1
fi

echo "=========================================="
echo "WhaleChan 后端 · 传统部署"
echo "=========================================="

# 1. 检查 Python
echo "[1/6] 检查 Python 环境..."
python3 --version || { echo "错误: 未找到 python3"; exit 1; }

# 2. 创建虚拟环境
echo "[2/6] 创建虚拟环境..."
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
fi

# 3. 安装依赖（分批安装避免内存溢出）
echo "[3/6] 安装依赖（分3批，避免内存不足）..."

# 第一批：核心框架
$VENV_DIR/bin/pip install --no-cache-dir \
    fastapi==0.138.2 uvicorn==0.49.0 sqlalchemy==2.0.51 alembic==1.18.4 \
    pydantic-settings pymysql aiomysql redis click typer loguru \
    2>&1 | tail -5

# 第二批：业务依赖
$VENV_DIR/bin/pip install --no-cache-dir \
    apscheduler aiofiles httpx jinja2 pyjwt websockets \
    pillow openpyxl psutil python-multipart bleach croniter \
    2>&1 | tail -5

# 第三批：AI + 其他
$VENV_DIR/bin/pip install --no-cache-dir \
    openai langchain langchain-openai agno==2.5.8 \
    wordcloud jieba matplotlib numpy \
    2>&1 | tail -5

echo "依赖安装完成"

echo "[4/6] 使用预先准备的生产配置"

# 5. 确保日志目录
echo "[5/6] 创建日志目录..."
mkdir -p "$LOG_DIR"

# 6. 启动后端
echo "[6/6] 启动后端..."
cd "$BACKEND_DIR"
nohup "$VENV_DIR/bin/python" main.py run --env=prod > "$LOG_DIR/backend.log" 2>&1 &
BACKEND_PID=$!
echo "后端已启动，PID: $BACKEND_PID"
sleep 5

# 检查是否正常运行
if ps -p $BACKEND_PID > /dev/null 2>&1; then
    echo "✅ 后端运行正常"
    echo "访问地址: http://$(curl -s ifconfig.me):8001/"
else
    echo "❌ 后端启动失败，查看日志: $LOG_DIR/backend.log"
    exit 1
fi

echo ""
echo "=========================================="
echo "部署完成！"
echo "后端 PID: $BACKEND_PID"
echo "日志文件: $LOG_DIR/backend.log"
echo "=========================================="
echo ""
echo "常用命令:"
echo "  查看日志: tail -f $LOG_DIR/backend.log"
echo "  停止后端: kill $BACKEND_PID"
echo "  重启后端: kill $BACKEND_PID && cd $BACKEND_DIR && nohup $VENV_DIR/bin/python main.py run --env=prod > $LOG_DIR/backend.log 2>&1 &"
