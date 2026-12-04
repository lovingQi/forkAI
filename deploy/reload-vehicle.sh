#!/usr/bin/env bash
# 车上 git pull 之后执行：重新构建前端，并干净重启 forkai-core / forkai-mapping。
# 用法（仓库根目录或任意目录均可）：
#   bash deploy/reload-vehicle.sh
# 不要再手工执行 uvicorn。本脚本会先停掉 systemd 服务，再结束仍占用 19000/19010 的旧进程。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NODE="$ROOT/.node20/bin"
export PATH="$NODE:$PATH"

log() { echo "[reload] $*"; }
die() { echo "[reload] $*" >&2; exit 1; }

[ -f "$ROOT/package.json" ] || die "未找到仓库根目录: $ROOT"
[ -x "$NODE/node" ] || die "缺少 $NODE/node，请先完成 deploy/install.sh"
command -v npm >/dev/null || die "当前 PATH 中没有 npm"

stop_stray() {
  local signal="$1"
  local pid cmd
  while read -r pid cmd; do
    [ -n "${pid:-}" ] || continue
    case "$cmd" in
      *uvicorn\ app.main:app*)
        case "$cmd" in
          *--port\ 19000*|*:19000*|*--port\ 19010*|*:19010*)
            log "结束旧进程 $pid"
            sudo kill "-$signal" "$pid" 2>/dev/null || kill "-$signal" "$pid" 2>/dev/null || true
            ;;
        esac
        ;;
    esac
  done < <(ps -eo pid=,cmd=)
}

log "构建前端"
cd "$ROOT"
npm exec -w @forkai/web -- vite build

log "停止 systemd 服务"
sudo systemctl stop forkai-core forkai-mapping || true
stop_stray TERM
sleep 1
stop_stray KILL
sleep 1

log "启动 systemd 服务"
sudo systemctl start forkai-core forkai-mapping

ok=0
for _ in 1 2 3 4 5 6 7 8 9 10; do
  core="$(systemctl show forkai-core -p ActiveState -p SubState -p MainPID --value | tr '\n' ' ')"
  mapping="$(systemctl show forkai-mapping -p ActiveState -p SubState -p MainPID --value | tr '\n' ' ')"
  if curl -sf -m 2 http://127.0.0.1:19000/api/health >/dev/null && curl -sf -m 2 http://127.0.0.1:19010/api/v1/mapping/status >/dev/null; then
    ok=1
    break
  fi
  sleep 1
done

log "forkai-core    $core"
log "forkai-mapping $mapping"
curl -s -m 3 http://127.0.0.1:19000/api/health || true
echo
curl -s -m 3 http://127.0.0.1:19010/api/v1/mapping/status || true
echo

if [ "$ok" != 1 ]; then
  die "服务没有在 19000/19010 上就绪。请执行 systemctl status forkai-core forkai-mapping"
fi
log "已就绪。浏览器请强制刷新。"
