"""T4: "is a line waiting on stdin?" without blocking, on Mac, Linux and Windows. Does not import paths.py.

select.select() only works on sockets on Windows, so it crashed apply.py there. Windows checks the console
with msvcrt.kbhit(), or a pipe (the web app starts apply.py with one) with PeekNamedPipe. If a check
fails for any reason it answers False: the run still goes on by itself, only the "s + Enter" skip is lost.
"""
import os
import sys


def _windows(stream):
    import msvcrt
    if stream.isatty():
        return bool(msvcrt.kbhit())
    import ctypes
    from ctypes import wintypes
    handle = msvcrt.get_osfhandle(stream.fileno())
    avail = wintypes.DWORD(0)
    ok = ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None)
    return bool(ok) and avail.value > 0


def line_ready(stream=None):
    stream = stream or sys.stdin
    try:
        if os.name == "nt":
            return _windows(stream)
        import select
        return bool(select.select([stream], [], [], 0)[0])
    except Exception:
        return False


def skip_typed(stream=None):
    """True when the person typed s + Enter. Reads a line only when one is waiting."""
    stream = stream or sys.stdin
    return line_ready(stream) and stream.readline().strip().lower() == "s"
