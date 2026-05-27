"""
Logging configuration for The 559 Newsletter.
"""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


_loggers: dict[str, logging.Logger] = {}


def setup_logging(
    name: str = 'newsletter',
    level: str = 'INFO',
    log_file: Path | str | None = None,
    max_bytes: int = 10485760,  # 10MB
    backup_count: int = 5,
    also_log_errors: bool = True
) -> logging.Logger:
    """
    Set up logging with both console and file handlers.

    Args:
        name: Logger name
        level: Log level (DEBUG, INFO, WARNING, ERROR)
        log_file: Optional log file path
        max_bytes: Max log file size before rotation
        backup_count: Number of backup files to keep
        also_log_errors: Also log ERROR+ to errors.log

    Returns:
        Configured logger
    """
    logger = logging.getLogger(name)

    # Avoid duplicate handlers
    if name in _loggers:
        return _loggers[name]

    logger.setLevel(getattr(logging, level.upper()))

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)
    console_format = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_format)
    logger.addHandler(console_handler)

    # File handler (if specified)
    if log_file:
        log_path = Path(log_file).expanduser()
        log_path.parent.mkdir(parents=True, exist_ok=True)

        file_handler = RotatingFileHandler(
            str(log_path),
            maxBytes=max_bytes,
            backupCount=backup_count
        )
        file_handler.setLevel(logging.DEBUG)
        file_format = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(name)s | %(filename)s:%(lineno)d | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_format)
        logger.addHandler(file_handler)

        # Also log errors to a central errors.log file
        if also_log_errors:
            errors_path = log_path.parent / 'errors.log'
            error_handler = RotatingFileHandler(
                str(errors_path),
                maxBytes=max_bytes,
                backupCount=backup_count
            )
            error_handler.setLevel(logging.ERROR)
            error_format = logging.Formatter(
                '%(asctime)s | %(levelname)-8s | %(name)s | %(filename)s:%(lineno)d | %(message)s',
                datefmt='%Y-%m-%d %H:%M:%S'
            )
            error_handler.setFormatter(error_format)
            logger.addHandler(error_handler)

    _loggers[name] = logger
    return logger


def get_logger(name: str = 'newsletter') -> logging.Logger:
    """
    Get or create a logger.

    Args:
        name: Logger name

    Returns:
        Logger instance
    """
    if name in _loggers:
        return _loggers[name]

    # Try to load config for log settings
    try:
        from .config import get_config
        config = get_config()
        log_config = config.get('logging', {})
        return setup_logging(
            name=name,
            level=log_config.get('level', 'INFO'),
            log_file=log_config.get('file'),
            max_bytes=log_config.get('max_bytes', 10485760),
            backup_count=log_config.get('backup_count', 5)
        )
    except Exception:
        # Fallback to basic setup
        return setup_logging(name=name)
