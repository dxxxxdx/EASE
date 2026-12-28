"""报警扩展入口。只对实时采集生效。回调在后台执行，勿直接操作 Tk 控件。"""

import logging

from .game.events import DisconnectEvent, EggEvent

log = logging.getLogger("ease")


def on_sacred_egg(event: EggEvent) -> None:
    """每次新神圣蛋播报调用一次。可在这里接入消息推送。"""
    log.warning("神圣蛋提醒 · %s · %s", event.time.strftime("%F %T"), event.region)


def on_disconnect(event: DisconnectEvent) -> None:
    """同一次异常仅通知一次。恢复识别到回家按钮后，允许下次触发。"""
    log.warning("挂机异常 · %s · %s", event.time.strftime("%F %T"), event.detail)
