#!/usr/bin/env python3
"""Railway web entry: Volume dirs + board_server."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)

os.environ.setdefault("HOST", "0.0.0.0")
os.environ.setdefault("NERV_HOME", "/data")
os.environ.setdefault("NERV_ENV", "production")

home = os.environ["NERV_HOME"]
for sub in ("data", "output", "logs"):
    os.makedirs(os.path.join(home, sub), exist_ok=True)

# проброс в argv board_server
sys.argv = [
    "board_server.py",
    "--no-open",
    "--host", os.environ.get("HOST", "0.0.0.0"),
    "--port", os.environ.get("PORT", "8080"),
    "--config", os.environ.get("NERV_CONFIG", "config/config.yaml"),
]
from board_server import main  # noqa: E402

if __name__ == "__main__":
    main()
