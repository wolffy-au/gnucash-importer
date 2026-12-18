#!/usr/bin/env python3
"""Thin wrapper: runs frictionless-architect's `modelling_specification.viewpoints`
module in the architecture/ Poetry env (see architecture/pyproject.toml).

    python viewpoints.py list
    python viewpoints.py show value_stream
    python viewpoints.py check MODEL.xml --view "Name" --viewpoint value_stream

The standard-viewpoint tables and conformance logic live in that package, shared
with its build-time viewpoint check, so the skill and the build never diverge.

Exit 0 = conformant / info printed, 1 = non-conformant, 2 = bad input.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TOOLS = ROOT / "architecture"


def tools_env() -> dict[str, str]:
    """Environment for the architecture/ Poetry env, pointed at this repo's model.

    VIRTUAL_ENV is dropped so a nested `poetry run` picks architecture/'s own venv
    (where `modelling_specification` lives) rather than the app's. The FRICTIONLESS_*
    defaults match scripts/model.sh; anything already exported wins.
    """
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    env.setdefault("FRICTIONLESS_MODEL_DIR", str(TOOLS / "model"))
    env.setdefault("FRICTIONLESS_MODEL_NAME", "gnucash-importer")
    env.setdefault("FRICTIONLESS_C4_SYSTEM", "SDD Cash Manager")
    return env


def run_module(module: str, args: list[str]) -> int:
    cmd = ["poetry", "run", "--directory", str(TOOLS), "python", "-m", module, *args]
    return subprocess.run(cmd, env=tools_env()).returncode


def main() -> int:
    return run_module("modelling_specification.viewpoints", sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
