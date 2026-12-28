#!/usr/bin/env bash
# EASE 安装器，面向 Ubuntu 24.04 / 26.04。只安装和验证，不启动采集。
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
unset VIRTUAL_ENV PYTHONHOME PYTHONPATH
export PIP_DISABLE_PIP_VERSION_CHECK=1
trap 'echo "安装失败（第 $LINENO 行），请检查上方错误。" >&2' ERR
die() { printf '安装失败：%s\n' "$*" >&2; exit 1; }

case "${1:-}" in
    --rebuild) rebuild=1 ;;
    "") rebuild=0 ;;
    -h|--help)
        echo "用法：bash install.sh [--rebuild]"
        echo "默认复用兼容的 .venv。--rebuild 会保留原环境的备份并重建。"
        exit 0 ;;
    *) die "未知选项 $1，请运行 bash install.sh --help" ;;
esac
[[ $# -le 1 ]] || die "参数过多"
[[ -f requirements.txt && -f main.py && -f ease/vision/home.npz ]] || die "请把脚本放在完整的 EASE 项目根目录下"
[[ ! -L .venv ]] || die "检测到 .venv 是软链接，请先检查路径"
if [[ -e .venv ]]; then
    [[ -d .venv && -f .venv/pyvenv.cfg ]] || die "已有 .venv 不是标准虚拟环境，请手动检查"
    if (( ! rebuild )); then
        [[ -x .venv/bin/python ]] && .venv/bin/python -I - <<'PY' || die "旧环境不兼容。请停止 EASE 后执行 bash install.sh --rebuild"
import sys
from pathlib import Path
from importlib.metadata import distributions
assert sys.version_info[:2] == (3, 14) and Path(sys.prefix).resolve() == Path(".venv").resolve()
conflicts = {"rapidocr-onnxruntime", "opencv-python", "opencv-contrib-python"}
for dist in distributions():
    if dist.name.lower() in conflicts:
        sys.exit("发现与新版 OCR 或 headless OpenCV 冲突的包：" + dist.name)
PY
    fi
fi

echo "[1/4] 检查系统依赖"
command -v apt-get >/dev/null || die "当前脚本支持 Ubuntu 的 apt 环境"
arch=$(dpkg --print-architecture)
packages=(ca-certificates "libgomp1:$arch" "libatomic1:$arch" python3-venv)
command -v adb >/dev/null || packages+=(adb)
if [[ -x /usr/bin/python3.14 ]]; then
    packages+=(python3.14-venv)
    /usr/bin/python3.14 -c "import tkinter" 2>/dev/null || packages+=(python3-tk)
fi
missing=()
for pkg in "${packages[@]}"; do
    if [[ $(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null || true) != installed ]]; then
        missing+=("$pkg")
    fi
done
if (( ${#missing[@]} )); then
    elevate=()
    if (( EUID != 0 )); then
        command -v sudo >/dev/null || die "请管理员安装：${missing[*]}"
        elevate=(sudo)
    fi
    "${elevate[@]}" apt-get update
    "${elevate[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"
fi

echo "[2/4] 准备 Python 3.14 和项目虚拟环境"
if (( rebuild )) && [[ -d .venv ]]; then
    backup=".venv.backup-$(date +%Y%m%d-%H%M%S)-$$"
    mv -T -- .venv "$backup"
    echo "旧环境已备份到 $backup，回退时请将它移回 .venv"
fi
if [[ ! -d .venv ]]; then
    if [[ -x /usr/bin/python3.14 ]]; then
        /usr/bin/python3.14 -m venv .venv
    else
        # Ubuntu 24.04 系统 Python 仍保留原样。将 uv 和独立解释器放在项目内。
        export UV_PYTHON_INSTALL_DIR="$PWD/.runtime/python"
        if command -v uv >/dev/null; then
            uv_bin=$(command -v uv)
        else
            /usr/bin/python3 -m venv .runtime/bootstrap
            .runtime/bootstrap/bin/python -m pip install --only-binary=:all: 'uv==0.12.19'
            uv_bin="$PWD/.runtime/bootstrap/bin/uv"
        fi
        "$uv_bin" venv --no-project --seed --python 3.14 .venv
    fi
fi
py="$PWD/.venv/bin/python"
"$py" -I -c 'import sys; assert sys.version_info[:2] == (3, 14) and sys.prefix != sys.base_prefix; print(sys.version)'
echo "[3/4] 安装 OpenCV、ONNX Runtime 和 RapidOCR"
"$py" -m pip install --only-binary=:all: --timeout 60 --retries 3 -r requirements.txt
"$py" -m pip check

echo "[4/4] 离线自检（不连接手机）"
"$py" -B - <<'PY'
import sys, sqlite3
from importlib.metadata import version
import cv2, numpy as np, onnxruntime
from ease.vision.recognizer import Recognizer

r = Recognizer()
sample = np.zeros((200, 720, 3), np.uint8)
cv2.putText(sample, "EASE 2026", (35,125), cv2.FONT_HERSHEY_SIMPLEX, 2, (255,255,255), 4)
_, rejected = r._read_chat(sample)
if not rejected:
    raise SystemExit("OCR 自检失败，测试文字没有返回识别结果")
print("OpenCV", cv2.__version__, "RapidOCR", version("rapidocr"), "ONNX Runtime", onnxruntime.__version__)
try:
    import tkinter
except ImportError:
    print("当前环境不含 Tk，仅命令行可用", file=sys.stderr)
else:
    print("Tk", tkinter.TkVersion)
PY
"$py" -B main.py --help >/dev/null
if [[ -d tests ]]; then
    "$py" -B -m unittest discover -s tests -q
fi
echo "安装完成。请在项目目录运行："
echo "  .venv/bin/python main.py devices       # 查看设备"
echo "  .venv/bin/python main.py screenshot    # 命令行持续采集，Ctrl+C 停止"
echo "  .venv/bin/python main.py               # 管理台，需图形桌面"
