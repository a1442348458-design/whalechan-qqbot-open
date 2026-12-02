#!/bin/bash
# ============================================================================
# 服务器端更新脚本（在服务器 /root/Whale-Chan-QQbot 下执行）
# 作用：重新构建后端镜像并只重建 backend 容器，不影响 MySQL / Redis 数据
# ============================================================================
set -euo pipefail

PROJECT_DIR="/root/Whale-Chan-QQbot"
DOCKER_DIR="$PROJECT_DIR/docker"

GREEN='\033[0;32m'; BLUE='\033[0;34m'; RED='\033[0;31m'; YELLOW='\033[0;33m'; NC='\033[0m'
log() { echo -e "${2:-$BLUE}[$(date '+%H:%M:%S')] $1${NC}"; }

cd "$DOCKER_DIR"

# 校验关键文件
for f in "$PROJECT_DIR/backend/main.py" "$DOCKER_DIR/backend/Dockerfile" "$DOCKER_DIR/.env"; do
  [ -f "$f" ] || { log "缺少文件: $f" "$RED"; exit 1; }
done

log "1/4 构建后端镜像 ..."
# COMPOSE_BAKE=false：避免 Compose v5 的 bake 会话在无 TTY 的 SSH 会话下报
# "NotFound: forwarding Ping: no such job"
export DOCKER_BUILDKIT=1 COMPOSE_BAKE=false BUILDKIT_PROGRESS=plain
docker compose build backend

log "2/4 重建 backend 容器（不动 mysql/redis）..."
docker compose up -d --no-deps --force-recreate backend

log "3/4 应用 nginx 配置 / 前端静态文件 ..."
docker compose up -d nginx
docker exec nginx nginx -t >/dev/null 2>&1 && docker exec nginx nginx -s reload 2>/dev/null || true

log "4/4 等待就绪并验证 ..."
for i in $(seq 1 40); do
  st=$(docker inspect -f '{{.State.Health.Status}}' backend 2>/dev/null || echo none)
  [ "$st" = "healthy" ] && break
  sleep 3
done
docker compose ps

HEALTH=$(docker exec backend python -c "import urllib.request; req=urllib.request.Request('http://localhost:8001/api/v1/monitor/health/check', headers={'Host':'127.0.0.1','X-Forwarded-Proto':'https'}); print(urllib.request.urlopen(req, timeout=5).read().decode())" 2>/dev/null || echo "health check failed")
echo "健康检查: $HEALTH"

log "✅ 更新完成" "$GREEN"
