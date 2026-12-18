#!/usr/bin/env python3
"""Thin wrapper: runs frictionless-architect's `modelling_specification.puml`
module in the architecture/ Poetry env.

    python model_to_puml.py MODEL[.archimate|.xml] [--view NAME]
        [--no-direction TYPE ...] [--context CTX] [--max-width PX] > OUT.puml

Emits PlantUML using the bundled `<archimate/Archimate>` stdlib; see that
module for the full flag reference. Prints to stdout. Exit 0 = generated,
2 = load/lookup error.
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
    args = sys.argv[1:]
    if not args:
        sys.stderr.write("usage: model_to_puml.py MODEL [--view NAME] ...\n")
        return 2
    args[0] = str(Path(args[0]).resolve())
    return run_module("modelling_specification.puml", args)


if __name__ == "__main__":
    raise SystemExit(main())
