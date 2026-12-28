"""Names from a request or a template that become a folder or a file name.

``unsafe_name`` holds the rules in one place; the caller stops with its own message before it
writes or deletes anything."""
from __future__ import annotations

import re

_FORBIDDEN = r'[<>:"/\\|?*\x00-\x1f]'
_WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL", *(f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10))}


def unsafe_name(name) -> str | None:
    """Why ``name`` cannot be a folder or file name of its own on every system, or None if it can.
    Whether two names are the same (Windows ignores upper and lower case) is for the caller."""
    s = str(name)
    if not s.strip() or s in (".", ".."):
        return "is not a folder name"
    if re.search(_FORBIDDEN, s):
        return 'has a control character or one of < > : " / \\ | ? *'
    if s[-1] in ". ":
        return "ends in a dot or a blank, which Windows drops"
    if s.upper() in _WINDOWS_DEVICES:
        return "is a Windows device name"
    return None


def file_tag(name) -> str:
    """``name`` in lower case as a part of a file name: characters that cannot be there become ``_``."""
    return re.sub(_FORBIDDEN, "_", str(name).lower())
