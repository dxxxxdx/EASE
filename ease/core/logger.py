"""EASE 的本地日志。"""

import logging
from logging.handlers import RotatingFileHandler

from .paths import LOG_DIR


def get_logger() -> logging.Logger:
    logger = logging.getLogger("ease")
    if logger.handlers:
        return logger

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    file = RotatingFileHandler(
        LOG_DIR / "ease.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(file)
    logger.addHandler(logging.StreamHandler())
    return logger
