import json
from pathlib import Path
from typing import Any

import yaml


def read(path: str | Path) -> dict[str, Any]:
    """Read a mapping from a `.yaml` / `.yml`, `.json` or `.jsonnet` file (jsonnet needs `eznet[jsonnet]`)."""
    path = Path(path)
    match path.suffix:
        case ".yaml" | ".yml":
            data = yaml.safe_load(path.read_text())
        case ".json":
            data = json.loads(path.read_text())
        case ".jsonnet":
            try:
                import _jsonnet  # optional dependency: eznet[jsonnet]
            except ImportError as exc:
                raise ModuleNotFoundError(
                    f"{path}: jsonnet is not installed (install eznet[jsonnet])", name="_jsonnet"
                ) from exc
            data = json.loads(_jsonnet.evaluate_file(str(path)))
        case _:
            raise ValueError(f"{path}: unknown file format (expected .yaml, .yml, .json or .jsonnet)")
    if not isinstance(data, dict):
        raise TypeError(f"{path}: expected a mapping at top level, got {type(data).__name__}")
    return data
