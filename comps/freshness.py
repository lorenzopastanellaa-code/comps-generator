"""Keep a long-running server on the code that is on disk.

The hosted app is updated by pulling new files into a server that is already running. Streamlit then
runs `app.py` again from disk, but every module imported earlier stays in memory in its old version.
New `app.py` plus old modules is a broken mix: a name added in the new version cannot be imported,
or, worse, an old rule keeps running without any error (D-064).

`app.py` calls these helpers at the top of every run:
  * `code_changed` compares the newest modification time of the project's Python files with the
    one seen on the previous run of this process;
  * `drop_project_modules` forgets the project's modules, so the imports that follow load them
    again from disk.

Nothing here imports Streamlit, so it can be tested without a server.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

PACKAGE = "comps"
STATE = "_comps_runtime"    # a holder in sys.modules: it survives dropping the project's own modules


def code_stamp(root: Path) -> float:
    """Newest modification time among `app.py` and the package's Python files (0.0 if none exist)."""
    files = [root / "app.py", *(root / PACKAGE).rglob("*.py")]
    return max((f.stat().st_mtime for f in files if f.is_file()), default=0.0)


def code_changed(root: Path, state: str = STATE) -> bool:
    """True when the project's files changed since this process last looked; remembers the new stamp.

    The first look in a process is never a change: there is nothing older in memory to replace.
    """
    holder = sys.modules.setdefault(state, types.ModuleType(state))
    stamp = code_stamp(root)
    changed = getattr(holder, "stamp", stamp) != stamp
    holder.stamp = stamp
    return changed


def drop_project_modules(package: str = PACKAGE) -> list[str]:
    """Forget every loaded module of the package, so the next import reads it from disk again."""
    names = [m for m in sys.modules if m == package or m.startswith(package + ".")]
    for name in names:
        del sys.modules[name]
    return names
