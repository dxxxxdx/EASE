"""所有运行数据都相对于项目根目录。"""

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
DATABASE_PATH = PROJECT_DIR / "data" / "ease.db"
LOG_DIR = PROJECT_DIR / "logs"
SCREENSHOT_DIR = PROJECT_DIR / "screenshots"
