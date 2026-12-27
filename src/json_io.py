"""JSON file helpers shared by pipeline state and run artefacts."""
import json
import pathlib
import sys


def read_json(path, default):
    path = pathlib.Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    pathlib.Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json_or_default(path, default):
    """Report read: missing/non-file paths use default; malformed JSON warns."""
    path = pathlib.Path(path)
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"[warn] {path}: {exc}", file=sys.stderr)
        return default
