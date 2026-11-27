#!/usr/bin/env bash
# ============================================================================
# 一键启动脚本（macOS / Linux）
# ============================================================================
# 用法：
#   ./start.sh
#
# 会分别启动后端（8000）与前端（5173），按 Ctrl + C 同时停止两者。
#
# 首次使用前请先安装依赖：
#   cd academic-translator/backend  && pip install -r requirements.txt
#   cd academic-translator/frontend && npm install
# ============================================================================

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT/academic-translator/backend"
FRONTEND_DIR="$ROOT/academic-translator/frontend"

if [ ! -f "$ROOT/.env" ]; then
  echo "[提示] 未找到 .env 文件。"
  echo "       可以复制 .env.example 为 .env 并填入 DEEPSEEK_API_KEY，"
  echo "       也可以启动后在界面右上角「设置」中填写。"
  echo
fi

# ---- 选择 Python 解释器 ----
if [ -x "$BACKEND_DIR/.venv/bin/python" ]; then
  PYTHON="$BACKEND_DIR/.venv/bin/python"
else
  PYTHON="$(command -v python3 || command -v python)"
fi

if [ -z "$PYTHON" ]; then
  echo "[错误] 未找到 Python，请先安装 Python 3.10+。" >&2
  exit 1
fi

# ---- 清理函数 ----
cleanup() {
  echo
  echo "正在停止服务 ..."
  [ -n "${BACKEND_PID:-}" ] && kill "$BACKEND_PID" 2>/dev/null || true
  [ -n "${FRONTEND_PID:-}" ] && kill "$FRONTEND_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# ---- 启动后端 ----
echo "[1/2] 使用 Python: $PYTHON"
echo "[1/2] 启动后端 (http://127.0.0.1:8000) ..."
( cd "$BACKEND_DIR" && "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 ) &
BACKEND_PID=$!

# ---- 启动前端 ----
echo "[2/2] 启动前端 (http://localhost:5173) ..."
( cd "$FRONTEND_DIR" && npm run dev ) &
FRONTEND_PID=$!

# ---- 等待后端就绪 ----
READY=0
for _ in $(seq 1 30); do
  sleep 0.7
  if curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    READY=1
    break
  fi
done

echo
if [ "$READY" -eq 1 ]; then
  echo "=============================================================="
  echo " 已启动完成，请在浏览器打开： http://localhost:5173"
  echo " 后端接口文档：              http://127.0.0.1:8000/docs"
  echo "=============================================================="
else
  echo "后端在 15 秒内未就绪，请查看上方后端日志排查。"
fi
echo "按 Ctrl + C 停止服务。"

wait
