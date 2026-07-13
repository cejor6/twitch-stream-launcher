"""
Logging configuration for Twitch Stream Monitor.
Single rotating log file so long uptimes can't grow unbounded:
5 MB per file, 5 backups kept (~30 MB total cap, self-maintaining).
"""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def setup_logging() -> logging.Logger:
    """
    Set up logging with:
    - Console handler: INFO level (simple messages)
    - File handler: DEBUG level, rotating (logs/twitch_monitor.log)

    Returns the configured logger.
    """
    # Anchor to the script directory so logs land in the same place
    # regardless of the current working directory
    logs_dir = Path(__file__).resolve().parent / 'logs'
    logs_dir.mkdir(exist_ok=True)
    log_path = logs_dir / 'twitch_monitor.log'

    logger = logging.getLogger('twitch_monitor')
    logger.setLevel(logging.DEBUG)

    # Remove existing handlers to avoid duplicates
    logger.handlers.clear()

    # File formatter: detailed with timestamps
    file_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    # Console formatter: simpler, no timestamp
    console_formatter = logging.Formatter('%(message)s')

    file_handler = RotatingFileHandler(
        log_path, maxBytes=5 * 1024 * 1024, backupCount=5, encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(file_formatter)

    logger.addHandler(file_handler)

    # No console under pythonw (sys.stderr is None) - file logging only
    if sys.stderr is not None:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(console_formatter)
        logger.addHandler(console_handler)

    # Banner so separate runs are easy to find within the rotating file
    logger.info('=' * 60)
    logger.info(f'New run started. Logging to {log_path} (rotating: 5 MB x 5 backups)')

    return logger
