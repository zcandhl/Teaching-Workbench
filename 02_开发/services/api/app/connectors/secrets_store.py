# -*- coding: utf-8 -*-
"""本机小密钥仓库：用 Windows DPAPI 加密后再落盘。

为什么用它：校友邦登录要账号密码，明文落盘风险太大；DPAPI 的密钥由 Windows 按
「当前用户 + 当前机器」派生，别人拷走文件也解不开（换机器/换用户即失效）。

只在本机（Windows）可用；其他平台直接返回不支持，不做降级明文。
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes

_IS_WIN = hasattr(ctypes, "windll") and hasattr(ctypes.windll, "crypt32")


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _in_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _take_blob(blob: "_BLOB") -> bytes:
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob.pbData)


def available() -> bool:
    return bool(_IS_WIN)


def protect(text: str) -> str:
    """明文 -> base64(DPAPI 密文)"""
    if not text:
        return ""
    if not _IS_WIN:
        raise RuntimeError("当前系统不支持 DPAPI 加密，拒绝明文保存")
    src, _keep = _in_blob(text.encode("utf-8"))
    dst = _BLOB()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(src), "workbench", None, None, None, 0, ctypes.byref(dst)
    )
    if not ok:
        raise RuntimeError("DPAPI 加密失败")
    return base64.b64encode(_take_blob(dst)).decode("ascii")


def unprotect(token: str) -> str:
    """base64(DPAPI 密文) -> 明文"""
    if not token:
        return ""
    if not _IS_WIN:
        raise RuntimeError("当前系统不支持 DPAPI 解密")
    raw = base64.b64decode(token)
    src, _keep = _in_blob(raw)
    dst = _BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)
    )
    if not ok:
        raise RuntimeError("DPAPI 解密失败（可能换了 Windows 用户或机器）")
    return _take_blob(dst).decode("utf-8", "replace")
