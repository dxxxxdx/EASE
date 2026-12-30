"""每个请求使用一条本机 Unix 连接。JSON 行之后只传输客户端缺少的 PNG。"""

import fcntl
import json
import os
import socket
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from ease.capture import Frame


def endpoint() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "ease" / "collector.sock"


@contextmanager
def single_collector(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("采集任务已经在运行，请使用 ./start.sh gui 查看") from None
        yield


def send(stream, data: dict):
    stream.write(json.dumps(data, ensure_ascii=False).encode() + b"\n")
    stream.flush()


def receive(stream, limit: int) -> dict:
    raw = stream.readline(limit + 1)
    if not raw.endswith(b"\n") or len(raw) > limit:
        raise ValueError("采集服务的消息不完整或过长")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("采集服务消息格式错误")
    return data


def request(command="status", *, path=None, cached=(), **options):
    """由 GUI 的通信线程调用。跨帧复用未变化的 Frame 对象和 Tk 缩略图。"""
    known = {frame.time.isoformat(): frame for frame in cached}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(5)
        sock.connect(str(path or endpoint()))
        with sock.makefile("rwb") as stream:
            send(stream, dict(command=command, known=list(known), **options))
            result = receive(stream, 1024 * 1024)
            if "error" in result:
                raise ValueError(result["error"])
            frames = []
            for stamp, size, filename in result.pop("frames", []):
                if not size:
                    frames.append(known[stamp])
                    continue
                png = stream.read(size)
                if len(png) != size:
                    raise OSError("预览帧传输中断")
                frames.append(Frame(png, datetime.fromisoformat(stamp), Path(filename) if filename else None))
            return result, frames
