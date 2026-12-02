from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path
from typing import Any

if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_CONFIG_PATH = PROJECT_ROOT / "config.example.json"
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def ensure_config(path: str | Path | None = None) -> Path:
    target = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        if not EXAMPLE_CONFIG_PATH.exists():
            raise FileNotFoundError(f"Missing example config: {EXAMPLE_CONFIG_PATH}")
        shutil.copyfile(EXAMPLE_CONFIG_PATH, target)
    return target


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    target = ensure_config(path)
    with target.open("r", encoding="utf-8") as handle:
        user_config = json.load(handle)
    with EXAMPLE_CONFIG_PATH.open("r", encoding="utf-8") as handle:
        defaults = json.load(handle)
    return _deep_merge(defaults, user_config)


def resolve_project_path(value: str | Path) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return (PROJECT_ROOT / path).resolve()


def outputs_dir(config: dict[str, Any]) -> Path:
    path = resolve_project_path(config.get("paths", {}).get("outputs_dir", "outputs"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def work_dir(config: dict[str, Any]) -> Path:
    path = resolve_project_path(config.get("paths", {}).get("work_dir", "work"))
    path.mkdir(parents=True, exist_ok=True)
    return path
