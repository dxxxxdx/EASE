#!/usr/bin/env bash
# 由当前桌面用户运行。只管理本项目的 Tk 进程，不启动采集。
set -Eeuo pipefail
cd -- "$(dirname -- "$(realpath -- "${BASH_SOURCE[0]}")")"
unit=ease.service
action=${1:-start}
die() { printf 'EASE 启动器：%s\n' "$*" >&2; exit 1; }

case "$action" in
    -h|--help)
        echo "用法：./start.sh [start|status|restart|stop|logs]"
        echo "默认启动或唤回管理台。请用已登录图形桌面的账户运行。"
        exit 0 ;;
    start|status|restart|stop|logs) ;;
    *) die "未知操作 $action，请运行 ./start.sh --help" ;;
esac
(( $# <= 1 )) || die "参数过多"
(( EUID != 0 )) || die "请使用桌面账户运行，不要加 sudo"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$UID}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
ctl=(systemctl --user)
if [[ $action == logs ]]; then
    exec journalctl --user -u "$unit" -n 80 --no-pager
fi
manager_env=$("${ctl[@]}" show-environment) || die "无法连接用户 systemd，请先登录桌面"
state=$("${ctl[@]}" show "$unit" -p LoadState --value)
if [[ $state != not-found ]]; then
    desc=$("${ctl[@]}" show "$unit" -p Description --value)
    [[ $desc == "EASE Tk ($PWD)" ]] || die "$unit 已被占用，未改动现有服务"
    case "$action" in
        status) exec "${ctl[@]}" status "$unit" --no-pager ;;
        stop) exec "${ctl[@]}" stop "$unit" ;;
        start)
            if "${ctl[@]}" is-active --quiet "$unit"; then
                "${ctl[@]}" kill --kill-whom=main --signal=USR1 "$unit"
                echo "已请求显示正在运行的 EASE 管理台"
                exit 0
            elif [[ $("${ctl[@]}" show "$unit" -p ActiveState --value) == activating ]]; then
                echo "EASE 管理台正在启动"
                exit 0
            fi ;;
    esac
elif [[ $action == stop || $action == status ]]; then
    echo "EASE 管理台未运行"
    exit 0
fi

# 优先使用本次桌面终端（包括远程桌面）。SSH 无显示或使用 X11 转发时，
# 从用户管理器读取已登录桌面的环境。只读取需要的变量，不执行其内容。
desktop=
auth=
while IFS='=' read -r key value; do
    case "$key" in
        DISPLAY) desktop=$value ;;
        XAUTHORITY) auth=$value ;;
    esac
done <<< "$manager_env"
if [[ -z ${DISPLAY:-} || ( -n ${SSH_CONNECTION:-} && $DISPLAY != :* ) ]]; then
    export DISPLAY=$desktop XAUTHORITY=${auth:-$HOME/.Xauthority}
elif [[ -z ${XAUTHORITY:-} ]]; then
    if [[ $DISPLAY == "$desktop" && -n $auth ]]; then
        export XAUTHORITY=$auth
    else
        export XAUTHORITY="$HOME/.Xauthority"
    fi
fi
[[ -n $DISPLAY ]] || die "未找到图形桌面，请在已登录的远程桌面终端运行 ./start.sh"
unset PYTHONHOME PYTHONPATH VIRTUAL_ENV
py="$PWD/.venv/bin/python"
if [[ ! -x $py ]] || ! command -v adb >/dev/null; then
    bash ./install.sh
fi
"$py" -I -c 'import sys, tkinter as tk
assert sys.version_info[:2] == (3, 14) and sys.prefix != sys.base_prefix
root = tk.Tk()
root.withdraw()
root.destroy()' || die "请检查 Python 3.14、Tk 和桌面授权（DISPLAY=$DISPLAY）"

if [[ $state != not-found ]]; then
    "${ctl[@]}" stop "$unit"
fi
adb_dir=$(dirname -- "$(command -v adb)")
if ! systemd-run --user --collect --unit="$unit" --description="EASE Tk ($PWD)" \
    --working-directory="$PWD" --service-type=notify \
    --property=PartOf=graphical-session.target --property=Restart=on-failure \
    --property=RestartSec=3s --property=StartLimitIntervalSec=60s --property=StartLimitBurst=3 \
    --property=TimeoutStartSec=25s --property=TimeoutStopSec=35s --property=KillMode=mixed \
    --property="UnsetEnvironment=PYTHONHOME PYTHONPATH" \
    --setenv="DISPLAY=$DISPLAY" --setenv="XAUTHORITY=$XAUTHORITY" \
    --setenv="PATH=$PWD/.venv/bin:$adb_dir:/usr/local/bin:/usr/bin:/bin" \
    --setenv="VIRTUAL_ENV=$PWD/.venv" --setenv=EASE_SYSTEMD=1 \
    "$py" -u "$PWD/main.py"; then
    journalctl --user -u "$unit" -n 15 --no-pager >&2
    die "管理台启动失败"
fi
echo "EASE 管理台已就绪（$unit，桌面 $DISPLAY）"
