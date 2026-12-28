import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ease.core import logger


class LoggerTest(unittest.TestCase):
    def test_local_log(self):
        with TemporaryDirectory() as tmp, patch.object(logger, "LOG_DIR", Path(tmp)):
            log = logging.Logger("test")
            with patch.object(logger.logging, "getLogger", return_value=log):
                try:
                    logger.get_logger()
                    logger.get_logger().info("连接成功")
                    text = (Path(tmp) / "ease.log").read_text(encoding="utf-8")
                    self.assertEqual(text.count("连接成功"), 1)
                finally:
                    for handler in log.handlers:
                        handler.close()
