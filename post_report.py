"""Thin CLI wrapper: reporting logic lives in src/reporting.py."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "src"))

if __name__ == "__main__":
    from reporting import main

    sys.exit(main())
