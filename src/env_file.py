"""Load local secrets from a git-ignored .env file.

The scheduled runs start from a bare shell, so nothing is exported by hand any
more: scripts call `load_env()` before reading a secret. Real environment
variables always win, which keeps CI and ad-hoc `export` runs working.
"""
import os
import pathlib

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_env(path=None):
    """Read KEY=VALUE lines into os.environ; return the file used, or None."""
    env_path = pathlib.Path(path) if path else PROJECT_ROOT / ".env"
    if not env_path.is_file():
        return None
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")
    return env_path
