"""
core/logger.py
Единая настройка логирования для всего пайплайна.
Все этапы пишут в logs/pipeline.log и одновременно в консоль.
"""
import logging
import os
import sys


def setup_logger(name: str = "tatarsky_nerv", log_dir: str = "logs",
                  level: str = "INFO") -> logging.Logger:
    """Создаёт (или возвращает существующий) логгер с файловым и консольным хендлером."""
    os.makedirs(log_dir, exist_ok=True)
    logger = logging.getLogger(name)

    if logger.handlers:
        return logger

    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(
        os.path.join(log_dir, "pipeline.log"), encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    # Консоль Windows (cp1251) часто ломается на Unicode — безопасный write
    stream = sys.stdout
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    console_handler = logging.StreamHandler(stream)
    console_handler.setFormatter(fmt)
    logger.addHandler(console_handler)

    return logger
