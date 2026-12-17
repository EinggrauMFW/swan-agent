"""Console output that never crashes on characters the console cannot show.

On Windows, when output goes to a pipe or a file (an assistant running the command, a log,
`> out.txt`), Python writes with the ANSI code page (often cp1252), and a single character
outside it (an arrow, a degree sign, a Greek letter) ends the command with
``UnicodeEncodeError`` after its files are written. :func:`safe_console` keeps the
console's encoding but replaces such characters, so no one needs ``PYTHONUTF8=1`` or
``PYTHONIOENCODING=utf-8``. Files are always written as UTF-8 by the workflows themselves.
"""
from __future__ import annotations

import sys


def safe_console() -> None:
    """Make stdout and stderr replace unencodable characters instead of raising. Harmless
    where the console is already UTF-8, and a no-op for streams that cannot be reconfigured."""
    for s in (sys.stdout, sys.stderr):
        enc = (getattr(s, "encoding", None) or "").lower().replace("-", "")
        if enc in ("utf8", "utf8sig") or not hasattr(s, "reconfigure"):
            continue
        try:
            s.reconfigure(errors="replace")
        except (ValueError, OSError):        # detached or closed stream
            pass
