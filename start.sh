#!/usr/bin/env bash
# 采集常驻用户 systemd。Tk 只在需要时绑定到图形桌面。
set -Eeuo pipefail
cd -- "$(dirname -- "$(realpath -- "${BASH_SOURCE[0]}")")"
action=${1:-start}
die() { printf 'EASE 启动器：%s\n' "$*" >&2; exit 1; }

case "$action" in
    -h|--help)
        echo "用法：./start.sh [start|collector|gui|close|status|restart|stop|logs|enable|disable]"
        echo "默认启动后台并打开管理台。collector 只启动后台，close 只关窗口，stop 停止两者。"
        echo "enable 启用后台自启及当前用户 linger，disable 取消后台自启（保留账户 linger）。"
        exit 0 ;;
    start|collector|gui|close|status|restart|stop|logs|enable|disable) ;;
    *) die "未知操作 $action，请运行 ./start.sh --help" ;;
esac
(( $# <= 1 )) || die "参数过多"
(( EUID != 0 )) || die "请用自己的账户运行，不要加 sudo"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$UID}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
ctl=(systemctl --user)
unit=ease.service
gui=ease-gui.service
file="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$unit"
manager_env=$("${ctl[@]}" show-environment) || die "无法连接用户 systemd"
get() { "${ctl[@]}" show "$1" -p "$2" --value; }

# 只管理本目录的服务。首次升级时识别旧版临时的前后台一体进程。
legacy=false
if [[ $(get "$unit" LoadState) != not-found ]]; then
    case "$(get "$unit" Description)" in
        "EASE Tk ($PWD)") legacy=true ;;
        "EASE Collector ($PWD)") ;;
        *) die "$unit 已被其他项目占用" ;;
    esac
fi
if [[ $(get "$gui" LoadState) != not-found && $(get "$gui" Description) != "EASE Tk ($PWD)" ]]; then
    die "$gui 已被其他项目占用"
fi
close_gui() {
    if [[ $(get "$gui" LoadState) != not-found ]]; then "${ctl[@]}" stop "$gui"; fi
}
case "$action" in
    status)
        for name in "$unit" "$gui"; do
            echo "$name  $(get "$name" ActiveState)  PID=$(get "$name" MainPID)"
        done
        loginctl show-user "$UID" -p Linger
        exit 0 ;;
    logs) exec journalctl --user -u "$unit" -n 80 --no-pager ;;
    close) close_gui; exit 0 ;;
    stop)
        close_gui
        if [[ $(get "$unit" LoadState) != not-found ]]; then "${ctl[@]}" stop "$unit"; fi
        exit 0 ;;
    disable) exec "${ctl[@]}" disable "$unit" ;;
esac

unset PYTHONHOME PYTHONPATH VIRTUAL_ENV
py="$PWD/.venv/bin/python"
if [[ ! -x $py ]] || ! command -v adb >/dev/null; then bash ./install.sh; fi
if $legacy; then "${ctl[@]}" stop "$unit"; fi

# 生成持久单元，路径来自本机检出目录。仅在配置改变时重载。
mkdir -p "$(dirname "$file")"
if [[ -e $file ]] && ! grep -Fqx "# EASE managed: $PWD" "$file"; then
    die "已有非本项目的 $file，未覆盖"
fi
tmp=$(mktemp "$file.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
"$py" -I - "$(dirname "$(command -v adb)")" > "$tmp" <<'PY'
import sys
from pathlib import Path

root = str(Path.cwd())
def escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")

print(f"""# EASE managed: {root}
[Unit]
Description=EASE Collector ({root.replace('%', '%%')})
StartLimitIntervalSec=0

[Service]
Type=notify
WorkingDirectory={root.replace('%', '%%')}
ExecStart=:"{escape(root)}/.venv/bin/python" -u main.py collector
Environment="PATH={escape(root)}/.venv/bin:{escape(sys.argv[1])}:/usr/local/bin:/usr/bin:/bin"
Environment="VIRTUAL_ENV={escape(root)}/.venv"
UnsetEnvironment=DISPLAY WAYLAND_DISPLAY XAUTHORITY PYTHONHOME PYTHONPATH
Restart=always
RestartSec=3s
TimeoutStartSec=30s
TimeoutStopSec=35s
KillMode=mixed
UMask=0077

[Install]
WantedBy=default.target""")
PY
if ! cmp -s "$tmp" "$file"; then
    mv "$tmp" "$file"
    "${ctl[@]}" daemon-reload
fi
if [[ $action == enable ]]; then
    loginctl enable-linger "$(id -un)"
    "${ctl[@]}" enable "$unit"
fi
if [[ $action == restart ]]; then
    "${ctl[@]}" restart "$unit"
else
    "${ctl[@]}" start "$unit"
fi
echo "采集服务已就绪（$unit，PID=$(get "$unit" MainPID)）"
case "$action" in collector|enable|restart) exit 0 ;; esac

if "${ctl[@]}" is-active --quiet "$gui"; then
    "${ctl[@]}" kill --kill-whom=main --signal=USR1 "$gui"
    echo "已请求显示现有管理台"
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
if [[ -z $DISPLAY ]]; then
    echo "未检测到桌面，后台仍在运行。登录桌面后执行 ./start.sh gui"
    exit 0
fi
systemd-run --user --collect --unit="$gui" --description="EASE Tk ($PWD)" \
    --working-directory="$PWD" --service-type=notify \
    --property=PartOf=graphical-session.target --property=TimeoutStartSec=25s \
    --property="UnsetEnvironment=PYTHONHOME PYTHONPATH" \
    --setenv="DISPLAY=$DISPLAY" --setenv="XAUTHORITY=$XAUTHORITY" \
    --setenv="VIRTUAL_ENV=$PWD/.venv" --setenv=EASE_SYSTEMD=1 \
    "$py" -u "$PWD/main.py" gui || die "打开管理台失败，后台采集不受影响"
echo "管理台已就绪（$gui，桌面 $DISPLAY）"
