#!/bin/bash
# ============================================================================
# 一键更新部署脚本（在【本地电脑】项目根目录执行，Git Bash）
#
# 用法：
#   ./deploy/deploy-update.sh            # 更新后端 + 配置（默认，快）
#   ./deploy/deploy-update.sh --web      # 同时重新构建前端并更新
#   ./deploy/deploy-update.sh --all      # 前端 + 后端 + 配置 全量更新
#
# 做了什么：
#   1. （可选）本地构建前端 dist
#   2. 打包 Git 跟踪的项目文件和本次构建的 Web 产物
#   3. scp 上传到服务器 /root/
#   4. 服务器解压覆盖 + 重建 backend 镜像 + 重启 backend（MySQL/Redis 数据不动）
#   5. 打印验证结果
# ============================================================================
set -euo pipefail

# ---------------- 配置 ----------------
SERVER_HOST="${FA_HOST:?Set FA_HOST to the deployment server}"
SERVER_USER="${FA_USER:-root}"
SERVER_PORT="${FA_SSH_PORT:-22}"
REMOTE_DIR="/root/Whale-Chan-QQbot"
KEY="${FA_KEY:-$(cd "$(dirname "$0")" && pwd)/fa_deploy}"
# --------------------------------------

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

GREEN='\033[0;32m'; BLUE='\033[0;34m'; RED='\033[0;31m'; YELLOW='\033[0;33m'; NC='\033[0m'
log() { echo -e "${2:-$BLUE}[$(date '+%H:%M:%S')] $1${NC}"; }

BUILD_WEB=0
for arg in "$@"; do
  case "$arg" in
    --web|--all) BUILD_WEB=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) log "未知参数: $arg" "$RED"; exit 1 ;;
  esac
done

[ -f "$KEY" ] || { log "找不到 SSH 私钥: $KEY（可用 FA_KEY 指定）" "$RED"; exit 1; }
SSH_OPTS=(-i "$KEY" -p "$SERVER_PORT" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes)
# 注意：scp 的端口参数是大写 -P（小写 -p 表示保留时间戳）
SCP_OPTS=(-i "$KEY" -P "$SERVER_PORT" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes)

log "测试服务器连通性 ..."
ssh "${SSH_OPTS[@]}" "$SERVER_USER@$SERVER_HOST" 'echo 连接正常' >/dev/null || { log "SSH 连接失败" "$RED"; exit 1; }

# ---------- 1. 可选构建前端 ----------
if [ "$BUILD_WEB" = "1" ]; then
  log "1/5 构建前端（pnpm build:prod）..."
  cd "$PROJECT_DIR/frontend/web"
  pnpm install --reporter=append-only
  pnpm build:prod
  rm -rf "$PROJECT_DIR/docker/nginx/web/dist"
  mkdir -p "$PROJECT_DIR/docker/nginx/web/dist"
  cp -r "$PROJECT_DIR/frontend/web/dist/." "$PROJECT_DIR/docker/nginx/web/dist/"
  log "前端构建完成 → docker/nginx/web/dist" "$GREEN"
else
  log "1/5 跳过前端构建（如需更新前端请加 --web）"
fi

# ---------- 2. 打包 ----------
log "2/5 打包项目源码 ..."
cd "$PROJECT_DIR"
TARBALL="$SCRIPT_DIR/upload/update.tar.gz"
mkdir -p "$SCRIPT_DIR/upload"
rm -f "$TARBALL"
(
  set -o pipefail
  {
    git ls-files -z --cached -- ':!.agents/**' || exit $?
    if [ "$BUILD_WEB" = "1" ]; then
      printf 'docker/nginx/web/dist\0'
    fi
  } | tar --null -czf "$TARBALL" --files-from=-
)
log "包大小: $(du -h "$TARBALL" | cut -f1)"

# ---------- 3. 上传 ----------
log "3/5 上传到服务器 ..."
scp "${SCP_OPTS[@]}" "$TARBALL" "$SERVER_USER@$SERVER_HOST:/root/update.tar.gz"
scp "${SCP_OPTS[@]}" "$SCRIPT_DIR/server-update.sh" "$SERVER_USER@$SERVER_HOST:/root/server-update.sh"

# ---------- 4. 解压 + 更新 ----------
log "4/5 服务器解压并重建 ..."
ssh "${SSH_OPTS[@]}" "$SERVER_USER@$SERVER_HOST" bash -s <<EOF
set -e
mkdir -p "$REMOTE_DIR"
tar -xzf /root/update.tar.gz -C "$REMOTE_DIR"
mkdir -p "$REMOTE_DIR/docker/mysql/data" "$REMOTE_DIR/docker/redis/data" \
         "$REMOTE_DIR/docker/nginx/web/dist" "$REMOTE_DIR/backend/static/upload" "$REMOTE_DIR/backend/logs"
chmod +x /root/server-update.sh
bash /root/server-update.sh
EOF

# ---------- 5. 验证 ----------
log "5/5 公网验证 ..."
sleep 3
echo "--- 容器状态 ---"
ssh "${SSH_OPTS[@]}" "$SERVER_USER@$SERVER_HOST" 'cd /root/Whale-Chan-QQbot/docker && docker compose ps'
log "✅ 部署完成：https://$SERVER_HOST/web/" "$GREEN"
