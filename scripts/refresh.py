#!/usr/bin/env python3
"""Rebuild board.json and slate.json."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(script: str) -> None:
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / script)], check=False)
    if result.returncode != 0:
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    run("build_board.py")
    run("build_slate.py")
