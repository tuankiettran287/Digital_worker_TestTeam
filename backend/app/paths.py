"""Stable workspace paths, independent of the launcher's working directory."""

import os
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = PROJECT_ROOT / 'frontend' / 'public'


def workspace_path(value):
    path = Path(value)
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


def configured_data_directory(override=None):
    return workspace_path(override if override is not None else os.getenv('DW_DATA_DIR') or 'data')
