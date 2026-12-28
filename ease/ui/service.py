"""由 start.sh 启动时，把 systemd 信号交给 Tk 主线程处理。"""

import os
import signal
import socket


def attach(root, events):
    address = os.environ.pop("NOTIFY_SOCKET")
    if address.startswith("@"):
        address = "\0" + address[1:]

    # CPython SimpleQueue 支持重入，信号处理器中不直接调用 Tk。
    signal.signal(signal.SIGUSR1, lambda *_: events.put(("present", None)))
    signal.signal(signal.SIGTERM, lambda *_: events.put(("shutdown", None)))

    def ready():
        if not root.winfo_ismapped():
            root.after(100, ready)
            return
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
            channel.sendto(b"READY=1", address)

    root.after(100, ready)
