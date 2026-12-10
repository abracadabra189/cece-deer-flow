"""Force UTF-8 stdio in child processes.

The platform locale is not reliable (Windows consoles default to GBK), so a
checker that prints Chinese diagnostics would otherwise be decoded as mojibake
by the parent renderer and by the test harness.
"""

from __future__ import annotations

import os


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env
