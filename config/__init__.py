"""Shared configuration loading for the project."""

from pathlib import Path

import yaml


ROOT = Path(__file__).parent.parent


def load_yaml(name):
    """Load a YAML file from the project configuration directory."""
    path = Path(__file__).parent / name
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream) or {}


def project_path(value):
    """Resolve a project-relative path from a configuration value."""
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


__all__ = ["ROOT", "load_yaml", "project_path"]
