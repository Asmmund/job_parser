"""Make `pytest tests/` work without exporting PYTHONPATH.

The application modules import each other by their flat names (`env_file`,
`hh_client`), which is how the pipeline runs with `PYTHONPATH=src:.`; mirror that
here so the test command in README stays a one-liner.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

for path in (ROOT / "src", ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
