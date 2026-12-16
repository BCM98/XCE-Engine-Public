"""Windows update interlocks. Handles are released automatically on process exit."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as wt
import os
from pathlib import Path


@contextmanager
def session_lock(path: Path, *, exclusive=False):
    """Use the same existing local file as a lifetime guard for every app instance.

    Open for read with FILE_SHARE_READ in normal clients; deny all sharing while
    applying. Neither mode grants write/delete. No polling or orphan lock files.
    Fail closed on contention or unsupported platforms.
    """
    if os.name != "nt":
        raise OSError("Windows only")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
    create.restype = wt.HANDLE
    close = kernel.CloseHandle
    close.argtypes, close.restype = [wt.HANDLE], wt.BOOL
    handle = create(str(path), 0x80000000, 0 if exclusive else 1, None, 3, 0x80, None)
    if handle == wt.HANDLE(-1).value or handle is None:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        close(handle)


@contextmanager
def locked_setup(path: Path):
    """Prevent writes/deletes from the last hash and signature checks through CreateProcess."""
    with session_lock(path):
        yield
