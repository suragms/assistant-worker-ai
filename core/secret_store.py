"""API keys on disk: encrypted for the signed-in Windows user (DPAPI).

This keeps them from other accounts and from a copied disk, not from a program that
runs as the same user. Elsewhere than Windows they are stored as they are.
"""
import base64
import os

PREFIX = "dpapi:"
AVAILABLE = os.name == "nt"


def protect(value: str) -> str:
    """How a key is written to a settings file."""
    if not AVAILABLE or not value or value.startswith(PREFIX):
        return value
    return PREFIX + base64.b64encode(_crypt(value.encode("utf-8"), True)).decode("ascii")


def reveal(value: str) -> str:
    """The key itself. "" if it was stored for another Windows user or is damaged."""
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return value
    try:
        return _crypt(base64.b64decode(value[len(PREFIX):], validate=True), False).decode("utf-8")
    except Exception:
        return ""


def _crypt(data: bytes, protect_it: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    held = ctypes.create_string_buffer(data, len(data))
    source, result = Blob(len(data), ctypes.cast(held, ctypes.c_void_p)), Blob()
    call = ctypes.windll.crypt32.CryptProtectData if protect_it else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(result)):  # 0x1: no window
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(result.data)
