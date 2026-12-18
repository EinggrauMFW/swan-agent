"""R01C-01C: keep SWAN's INPUT file unchanged from the integrity check until the solver exits.

Windows: an open handle with share mode FILE_SHARE_READ only. While it is held, any other
open for writing, deleting or renaming the file fails with a sharing violation (enforced by
the OS, for every process of every account), while SWAN can still open it for reading.

POSIX: no mandatory lock exists. The file is made read-only (0o444), so an ordinary write
fails with EACCES, and its inode and ctime are recorded; ctime changes on any write, chmod
or rename onto the path and cannot be set back by an unprivileged process, so a change that
is later restored is still detected. Root, or a process that chmods the file back and writes,
then restores, defeats the read-only bit but still moves ctime.

Not a security boundary against code running inside this Python process with arbitrary
control: it protects the file between check and solver exit, nothing more.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path


class GuardError(RuntimeError):
    pass


class InputGuard:
    def __init__(self, path):
        self.path = Path(path)
        self._h = None
        self._sig = None
        self._mode = None
        if sys.platform == "win32":
            self._h = _win_open_deny_write(self.path)
        else:
            st = os.lstat(self.path)
            if not stat.S_ISREG(st.st_mode):         # R01C-03D: only a regular file is guardable
                raise GuardError(f"{self.path.name} is not a regular file")
            self._mode = stat.S_IMODE(st.st_mode)
            os.chmod(self.path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            self._sig = _sig(self.path)

    def intact(self) -> bool:
        """False if the guard was lost or the file was changed, even if since restored."""
        if sys.platform == "win32":
            return self._h is not None and _win_same_file(self._h, self.path)
        try:
            return _sig(self.path) == self._sig
        except OSError:
            return False

    def release(self) -> None:
        h, self._h = getattr(self, "_h", None), None
        if h is not None:
            _win_close(h)
        mode, self._mode = getattr(self, "_mode", None), None
        if mode is not None:                     # POSIX: give a data copy its mode back
            try:
                os.chmod(self.path, mode)
            except OSError:
                pass

    __del__ = release


def _sig(p: Path):
    st = os.stat(p)
    return st.st_ino, st.st_dev, st.st_ctime_ns, st.st_size, stat.S_IMODE(st.st_mode)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
    _INVALID = wintypes.HANDLE(-1).value

    class _Info(ctypes.Structure):
        _fields_ = [("attr", wintypes.DWORD), ("c", wintypes.FILETIME), ("a", wintypes.FILETIME),
                    ("w", wintypes.FILETIME), ("vol", wintypes.DWORD), ("sizeh", wintypes.DWORD),
                    ("sizel", wintypes.DWORD), ("links", wintypes.DWORD), ("idxh", wintypes.DWORD),
                    ("idxl", wintypes.DWORD)]

    def _win_open_deny_write(p: Path):
        GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING = 0x80000000, 0x1, 3
        h = _k32.CreateFileW(str(p), GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, 0, None)
        if h == _INVALID or h is None:
            raise GuardError(f"could not lock INPUT against writes (Windows error {ctypes.get_last_error()})")
        return h

    def _win_id(h):
        i = _Info()
        if not _k32.GetFileInformationByHandle(h, ctypes.byref(i)):
            return None
        return i.vol, i.idxh, i.idxl, i.w.dwLowDateTime, i.w.dwHighDateTime, i.sizel

    def _win_same_file(h, p: Path) -> bool:
        """The held handle still names the file at `p` (no replacement) and it was not written."""
        a = _win_id(h)
        try:
            h2 = _k32.CreateFileW(str(p), 0, 0x7, None, 3, 0, None)   # query only, share all
        except OSError:
            return False
        if h2 == _INVALID or h2 is None:
            return False
        try:
            return a is not None and a == _win_id(h2)
        finally:
            _k32.CloseHandle(h2)

    def _win_close(h):
        _k32.CloseHandle(h)
else:                                            # pragma: no cover - POSIX path
    def _win_open_deny_write(p):
        raise GuardError("not Windows")

    def _win_same_file(h, p):
        return False

    def _win_close(h):
        pass
