import ctypes
import os
import tempfile
from ctypes import wintypes
from pathlib import Path
from typing import Optional


CRYPTPROTECT_UI_FORBIDDEN = 0x01


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


_crypt_protect = ctypes.windll.crypt32.CryptProtectData
_crypt_protect.argtypes = [
    ctypes.POINTER(DATA_BLOB),
    wintypes.LPCWSTR,
    ctypes.POINTER(DATA_BLOB),
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(DATA_BLOB),
]
_crypt_protect.restype = wintypes.BOOL

_crypt_unprotect = ctypes.windll.crypt32.CryptUnprotectData
_crypt_unprotect.argtypes = [
    ctypes.POINTER(DATA_BLOB),
    ctypes.POINTER(wintypes.LPWSTR),
    ctypes.POINTER(DATA_BLOB),
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(DATA_BLOB),
]
_crypt_unprotect.restype = wintypes.BOOL

_local_free = ctypes.windll.kernel32.LocalFree
_local_free.argtypes = [wintypes.HLOCAL]
_local_free.restype = wintypes.HLOCAL


def _input_blob(data: bytes) -> tuple[DATA_BLOB, ctypes.Array]:
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


def _copy_and_free(blob: DATA_BLOB) -> bytes:
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        if blob.pbData:
            _local_free(ctypes.cast(blob.pbData, wintypes.HLOCAL))


def _protect(data: bytes) -> bytes:
    source, source_buffer = _input_blob(data)
    protected = DATA_BLOB()
    result = _crypt_protect(
        ctypes.byref(source),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(protected),
    )
    if not result:
        raise ctypes.WinError()
    del source_buffer
    return _copy_and_free(protected)


def _unprotect(data: bytes) -> bytes:
    source, source_buffer = _input_blob(data)
    unprotected = DATA_BLOB()
    result = _crypt_unprotect(
        ctypes.byref(source),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(unprotected),
    )
    if not result:
        raise ctypes.WinError()
    del source_buffer
    return _copy_and_free(unprotected)


def save_api_key(data_dir: Path, api_key: str) -> None:
    api_key = api_key.strip()
    if not api_key:
        raise ValueError("请输入 DeepSeek API Key")
    path = Path(data_dir) / "deepseek.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        protected = _protect(api_key.encode("utf-8"))
    except Exception:
        raise RuntimeError("API Key 加密失败") from None

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(protected)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def load_api_key(data_dir: Path) -> Optional[str]:
    path = Path(data_dir) / "deepseek.key"
    if not path.is_file():
        return None
    try:
        return _unprotect(path.read_bytes()).decode("utf-8")
    except Exception:
        raise RuntimeError("API Key 解密失败") from None


def has_api_key(data_dir: Path) -> bool:
    return (Path(data_dir) / "deepseek.key").is_file()


def delete_api_key(data_dir: Path) -> None:
    (Path(data_dir) / "deepseek.key").unlink(missing_ok=True)
