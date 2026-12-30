"""Tk 只接收状态快照。窗口关闭时只结束本地轮询，不发送暂停命令。"""

import queue
from threading import Thread

from ease.daemon.ipc import request


class Connection:
    def __init__(self, events):
        self.events = events
        self.commands = queue.Queue()

    def start(self):
        Thread(target=self._poll, name="ease-dashboard", daemon=True).start()

    def submit(self, command, **options):
        self.commands.put((command, options))

    def close(self):
        self.commands.put(None)

    def _poll(self):
        pid, since, frames = None, 0, []
        action = ("status", {})
        while action is not None:
            command, options = action
            try:
                data, frames = request(command, cached=frames, pid=pid, since=since, **options)
            except OSError:
                self.events.put(("offline", None))
            except ValueError as exc:
                self.events.put(("error", str(exc)))
            else:
                if pid != data["pid"]:
                    pid, since = data["pid"], 0
                if data["logs"]:
                    since = data["logs"][-1][0]
                self.events.put(("state" if command == "status" else "ack", (data, frames)))
            try:
                action = self.commands.get(timeout=0.6)
            except queue.Empty:
                action = ("status", {})
