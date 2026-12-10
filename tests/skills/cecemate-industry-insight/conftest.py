"""Pytest bootstrap for the cecemate-industry-insight skill tests.

The skill scripts are not a package, so the scripts directory is put on
``sys.path``. Bytecode writing is disabled so importing the vendored modules
never leaves ``__pycache__`` inside the committed skill trees.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
SKILL_SCRIPTS = REPO_ROOT / "skills" / "public" / "cecemate-industry-insight" / "scripts"

sys.dont_write_bytecode = True
for candidate in (str(HERE), str(SKILL_SCRIPTS)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)
