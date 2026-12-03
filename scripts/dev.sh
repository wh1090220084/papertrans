#!/usr/bin/env bash
#
# PaperTrans 一键启动（Linux / macOS）
#
#   ./scripts/dev.sh
#
# 后端在后台跑（日志落 logs/api.log），前端输出仍显示在终端（同时落 logs/web.log），
# Ctrl+C 或 kill 都会把两边一起收掉。前端是脚本拉起的后台任务，vite 自己的 r/q
# 快捷键用不了（stdin 已断开），停止请按 Ctrl+C。
# 可用环境变量：
#   PAPERTRANS_PYTHON     指定解释器，默认按 conda 环境 / .venv / python3.12 顺序找
#   PAPERTRANS_HOST       监听地址，默认 127.0.0.1；远程服务器用 0.0.0.0
#   PAPERTRANS_API_PORT   API 端口，默认 8000
#   PAPERTRANS_WEB_PORT   前端端口，默认 5173
#   PAPERTRANS_DEV_RELOAD 设为 0 关闭后端热重载
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ROOT}"

HOST="${PAPERTRANS_HOST:-127.0.0.1}"
if [[ "${HOST}" == "0.0.0.0" || "${HOST}" == "::" ]]; then
  DISPLAY_HOST="127.0.0.1"
else
  DISPLAY_HOST="${HOST}"
fi
API_PORT="${PAPERTRANS_API_PORT:-8000}"
WEB_PORT="${PAPERTRANS_WEB_PORT:-5173}"
RELOAD="${PAPERTRANS_DEV_RELOAD:-1}"
LOG_DIR="${ROOT}/logs"

info() { printf '\033[36m[papertrans]\033[0m %s\n' "$*"; }
warn() { printf '\033[33m[papertrans]\033[0m %s\n' "$*" >&2; }
fail() { printf '\033[31m[papertrans]\033[0m %s\n' "$*" >&2; exit 1; }

# Python 3.12 且装好了 fastapi/uvicorn 才算可用
usable_python() {
  [[ -n "${1:-}" && -x "$1" ]] || return 1
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)' \
    >/dev/null 2>&1 || return 1
  "$1" -c 'import fastapi, uvicorn' >/dev/null 2>&1 || return 1
}

pick_python() {
  if [[ -n "${PAPERTRANS_PYTHON:-}" ]]; then
    usable_python "${PAPERTRANS_PYTHON}" \
      || fail "PAPERTRANS_PYTHON=${PAPERTRANS_PYTHON} 不是可用的 Python 3.12（或缺少 fastapi/uvicorn）"
    printf '%s' "${PAPERTRANS_PYTHON}"
    return 0
  fi

  local candidates=()
  [[ -n "${CONDA_PREFIX:-}" ]] && candidates+=("${CONDA_PREFIX}/bin/python")
  candidates+=(
    "${ROOT}/.venv/bin/python"
    "${HOME}/miniconda3/envs/paper2trans/bin/python"
    "${HOME}/anaconda3/envs/paper2trans/bin/python"
    "/opt/conda/envs/paper2trans/bin/python"
    "$(command -v python3.12 || true)"
    "$(command -v python3 || true)"
  )

  local candidate
  for candidate in "${candidates[@]}"; do
    if usable_python "${candidate}"; then
      printf '%s' "${candidate}"
      return 0
    fi
  done
  return 1
}

port_in_use() {
  "${PYTHON}" - "$1" <<'PY' >/dev/null 2>&1
import socket
import sys

sock = socket.socket()
sock.settimeout(0.3)
busy = sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0
sock.close()
raise SystemExit(0 if busy else 1)
PY
}

http_ready() {
  "${PYTHON}" - "$1" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

try:
    with urllib.request.urlopen(sys.argv[1], timeout=1) as response:
        raise SystemExit(0 if response.status == 200 else 1)
except Exception:
    raise SystemExit(1)
PY
}

# 取进程组号：GNU ps 用 -o，BSD/MSYS 的 ps 不支持 -o，退回 -l（PID PPID PGID ...）
pgid_of() {
  local pid="$1" pgid
  pgid="$(ps -o pgid= -p "${pid}" 2>/dev/null | tr -d ' ')"
  if [[ -z "${pgid}" ]]; then
    pgid="$(ps -l 2>/dev/null | awk -v p="${pid}" '$1 == p { print $3; exit }')"
  fi
  printf '%s' "${pgid}"
}

# 没有独立进程组可用时（ps 读不到 PGID）的兜底：
# 先杀子进程再杀自己——父进程一退，子进程会被 init 收养，就再也找不回来了。
kill_tree() {
  local pid="$1" sig="$2" kid
  for kid in $(ps -ef 2>/dev/null | awk -v p="${pid}" '$3 == p { print $2 }'); do
    kill_tree "${kid}" "${sig}"
  done
  kill "-${sig}" "${pid}" 2>/dev/null || true
}

SELF_PGID="$(pgid_of $$)"

API_PID=""
API_PGID=""
WEB_PID=""
WEB_PGID=""

# 有独立进程组就整组发信号（一次覆盖 uvicorn --reload、npm + vite），
# 否则退化成按父子关系递归，两种方式都不会只清掉一半。
signal_job() {
  local pgid="$1" pid="$2" sig="$3"
  if [[ -n "${pgid}" && "${pgid}" != "${SELF_PGID}" ]]; then
    kill "-${sig}" "-${pgid}" 2>/dev/null || kill_tree "${pid}" "${sig}"
  else
    kill_tree "${pid}" "${sig}"
  fi
}

job_port_free() {
  local port="$1"
  [[ -n "${port}" && -n "${PYTHON:-}" ]] || return 0
  ! port_in_use "${port}"
}

stop_job() {
  local pgid="$1" pid="$2" label="$3" port="${4:-}"
  [[ -n "${pid}" ]] || return 0
  # 不能因为主进程已经退出就跳过：npm 退了 vite 还可能在跑，uvicorn 的
  # reload 子进程也会在主进程死后继续占端口。
  info "正在停止${label}（pid ${pid}）"
  signal_job "${pgid}" "${pid}" TERM

  local i
  for i in $(seq 1 10); do
    sleep 0.3
    if ! kill -0 "${pid}" 2>/dev/null && job_port_free "${port}"; then
      break
    fi
  done

  if kill -0 "${pid}" 2>/dev/null || ! job_port_free "${port}"; then
    warn "${label}没有在 3 秒内退出，强制结束"
    signal_job "${pgid}" "${pid}" KILL
    sleep 0.2
  fi

  if ! job_port_free "${port}"; then
    warn "${label}仍占用端口 ${port}，请手动检查：ps -ef | grep ${port}"
  fi
  wait "${pid}" 2>/dev/null || true
}

CLEANED=0
cleanup() {
  local code=$?
  # TERM/INT 触发一次后 exit 又会触发 EXIT trap，这里只让第一次真正干活
  if [[ "${CLEANED}" == "1" ]]; then
    exit "${code}"
  fi
  CLEANED=1
  stop_job "${WEB_PGID}" "${WEB_PID}" "前端" "${WEB_PORT}"
  stop_job "${API_PGID}" "${API_PID}" "后端" "${API_PORT}"
  exit "${code}"
}
trap cleanup EXIT INT TERM HUP

PYTHON="$(pick_python || true)"
if [[ -z "${PYTHON}" ]]; then
  warn "找不到可用的 Python 3.12 环境。"
  cat >&2 <<'EOF'
先创建环境并安装依赖：

  conda create -n paper2trans python=3.12 -y
  conda activate paper2trans
  python -m pip install -e "backend[inference,ppstructure,test]"

或者直接指定解释器：

  PAPERTRANS_PYTHON=/path/to/python3.12 ./scripts/dev.sh
EOF
  exit 1
fi
info "Python: ${PYTHON}"

command -v npm >/dev/null 2>&1 || fail "没有找到 npm，请先安装 Node.js 20 或更高版本"
if [[ ! -d "${ROOT}/frontend/node_modules" ]]; then
  fail "前端依赖未安装，先执行：npm --prefix frontend install"
fi

for entry in "backend/app/main.py" "frontend/package.json"; do
  [[ -f "${ROOT}/${entry}" ]] || fail "缺少 ${entry}，请在项目根目录运行"
done

for port in "${API_PORT}" "${WEB_PORT}"; do
  if port_in_use "${port}"; then
    fail "端口 ${port} 已被占用，换个端口或先停掉旧进程（PAPERTRANS_API_PORT / PAPERTRANS_WEB_PORT）"
  fi
done

mkdir -p "${LOG_DIR}"
API_LOG="${LOG_DIR}/api.log"
WEB_LOG="${LOG_DIR}/web.log"
: >"${API_LOG}"

backend_args=(
  -m uvicorn app.main:app
  --app-dir "${ROOT}/backend"
  --host "${HOST}"
  --port "${API_PORT}"
)
if [[ "${RELOAD}" != "0" ]]; then
  # 只监听 backend：默认监听整个工作目录，改 README 或写临时文件都会重启 API，
  # 而重启会把正在跑的任务重新排队（attempts 递增）。
  backend_args+=(--reload --reload-dir "${ROOT}/backend")
fi

info "启动后端：http://${DISPLAY_HOST}:${API_PORT}（日志 logs/api.log）"
# 用作业控制给后台任务单独分一个进程组（set -m 在无终端的脚本里同样生效）。
# 有了进程组，收尾时一条 kill -TERM -PGID 就能连 uvicorn --reload 的子进程一起收掉；
# 主进程即便被 kill -9，只要组里还有成员，组号依然有效。比依赖 setsid 更通用
# （macOS 没有 setsid），也不用担心 setsid 被替换成不建组的实现。
set -m
"${PYTHON}" "${backend_args[@]}" >"${API_LOG}" 2>&1 &
API_PID=$!
set +m
API_PGID="$(pgid_of "${API_PID}")"

for _ in $(seq 1 120); do
  if ! kill -0 "${API_PID}" 2>/dev/null; then
    warn "后端启动失败，最后 20 行日志："
    tail -n 20 "${API_LOG}" >&2
    exit 1
  fi
  if http_ready "http://127.0.0.1:${API_PORT}/api/health"; then
    break
  fi
  sleep 1
done

if ! http_ready "http://127.0.0.1:${API_PORT}/api/health"; then
  warn "等待后端就绪超时，最后 20 行日志："
  tail -n 20 "${API_LOG}" >&2
  exit 1
fi

info "后端就绪"
cat <<EOF

  PaperTrans 已启动
  前端：   http://${DISPLAY_HOST}:${WEB_PORT}
  API：    http://${DISPLAY_HOST}:${API_PORT}
  接口文档：http://${DISPLAY_HOST}:${API_PORT}/docs
  后端日志：logs/api.log    前端输出：终端 / logs/web.log
  按 Ctrl+C 停止

EOF

web_args=(--port "${WEB_PORT}" --strictPort)
if [[ "${HOST}" != "127.0.0.1" ]]; then
  web_args+=(--host "${HOST}")
fi

# 前端输出直接可见，同时存一份到 logs/web.log。
# 放到后台再用 wait 等它：若让管线留在前台，bash 会等前台命令结束才执行 trap，
# 外部 kill（脚本、systemd、kill 命令）只打到 bash 本身，vite 不退出、trap 也不触发。
# set -m 让这组命令自成进程组，收尾时能连 vite 一起收掉；Ctrl+C 由 trap 统一处理。
# stdin 接 /dev/null：后台进程组读终端会被 SIGTTIN 挂起（vite 的 r/q 快捷键就会，
# 脚本启动下用不到），断掉 stdin 后 vite 也不再尝试绑定快捷键。
set -m
VITE_API_TARGET="http://127.0.0.1:${API_PORT}" \
  npm --prefix "${ROOT}/frontend" run dev -- "${web_args[@]}" \
  </dev/null 2>&1 | tee "${WEB_LOG}" &
WEB_PID=$!
WEB_PGID="$(pgid_of "${WEB_PID}")"
wait "${WEB_PID}"
