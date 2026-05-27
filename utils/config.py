"""
Configuration management for The 559 Newsletter.
"""

import os
from pathlib import Path
from typing import Any

import yaml


_config: dict[str, Any] | None = None


def get_config_path() -> Path:
    """Get the configuration file path."""
    # Check for environment variable override
    if env_path := os.environ.get('NEWSLETTER_CONFIG'):
        return Path(env_path).expanduser()

    # Default path
    return Path.home() / "local-newsletter" / "config.yaml"


def load_config(config_path: Path | str | None = None) -> dict[str, Any]:
    """
    Load configuration from YAML file.

    Args:
        config_path: Optional path to config file

    Returns:
        Configuration dictionary

    Raises:
        FileNotFoundError: If config file doesn't exist
        yaml.YAMLError: If config file is invalid
    """
    global _config

    if config_path:
        path = Path(config_path).expanduser()
    else:
        path = get_config_path()

    if not path.exists():
        # Check for example config
        example_path = path.parent / "config.example.yaml"
        if example_path.exists():
            raise FileNotFoundError(
                f"Config file not found at {path}\n"
                f"Please copy {example_path} to {path} and fill in your values."
            )
        raise FileNotFoundError(f"Config file not found at {path}")

    with open(path, 'r') as f:
        _config = yaml.safe_load(f)

    # Expand paths
    _config = _expand_paths(_config)

    return _config


def get_config() -> dict[str, Any]:
    """
    Get the current configuration, loading it if necessary.

    Returns:
        Configuration dictionary
    """
    global _config

    if _config is None:
        _config = load_config()

    return _config


def _expand_paths(config: dict[str, Any], parent_key: str = '') -> dict[str, Any]:
    """Recursively expand ~ in path values."""
    for key, value in config.items():
        if isinstance(value, dict):
            config[key] = _expand_paths(value, key)
        elif isinstance(value, str) and ('path' in key.lower() or parent_key == 'paths'):
            config[key] = str(Path(value).expanduser())
    return config


def get_nested(config: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """
    Safely get a nested configuration value.

    Args:
        config: Configuration dictionary
        *keys: Keys to traverse
        default: Default value if not found

    Returns:
        Configuration value or default

    Example:
        >>> get_nested(config, 'beehiiv', 'api_key')
        'your_api_key'
    """
    current = config
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current
