"""采集服务入口。无 GUI 依赖，不向网络监听任何端口。"""

import os
import signal
import socket
import socketserver

from ease.core.logger import get_logger
from ease.game.store import EggStore
from .collector import Collector
from .ipc import endpoint, receive, send, single_collector


class Handler(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self):
        try:
            self._reply()
        except OSError:
            # 客户端随时可以关窗，即使传输一半断开也不影响采集。
            pass

    def _reply(self):
        collector = self.server.collector
        try:
            args = receive(self.rfile, 8192)
            command = args.pop("command")
            known = args.pop("known", [])
            since = int(args.pop("since", 0))
            pid = args.pop("pid", None)
            if command != "status":
                collector.command(command, **args)
            state = collector.state(since if pid == os.getpid() else 0)
            frames = collector.frames.recent()[:5]
            state["frames"] = [(f.time.isoformat(), 0 if f.time.isoformat() in known else len(f.png),
                                str(f.path) if f.path else None) for f in frames]
        except (ValueError, KeyError, TypeError) as exc:
            send(self.wfile, {"error": str(exc)})
            return
        send(self.wfile, state)
        for frame, (_, size, _) in zip(frames, state["frames"]):
            if size:
                self.wfile.write(frame.png)


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, collector):
        self.collector = collector
        super().__init__(str(path), Handler)
        path.chmod(0o600)
        self.timeout = 0.5


def run():
    path = endpoint()
    stopping = False

    def shutdown(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    with single_collector(path):
        path.unlink(missing_ok=True)
        collector = Collector(EggStore(), get_logger())
        try:
            with Server(path, collector) as server:
                collector.command("capture")
                address = os.environ.pop("NOTIFY_SOCKET", None)
                if address:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
                        channel.sendto(b"READY=1", "\0" + address[1:] if address.startswith("@") else address)
                while not stopping:
                    server.handle_request()
                    if collector.failed.is_set():
                        return 1
        finally:
            collector.close()
            path.unlink(missing_ok=True)
    return 0
