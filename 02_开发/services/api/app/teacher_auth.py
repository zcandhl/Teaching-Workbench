"""教师身份校验：账号密码 + HMAC token + 默认账号引导。

默认账号由环境变量控制：WB_TEACHER_USER（默认 teacher）/
WB_TEACHER_PWD（默认 scsh1234）。首次登录强制改密。
"""
import base64
import hashlib
import hmac
import json
import os
import time
from typing import Optional

from app import store
from app.student_auth import hash_pwd, verify_pwd

DEFAULT_USER = os.environ.get("WB_TEACHER_USER", "teacher")
DEFAULT_PWD = os.environ.get("WB_TEACHER_PWD", "scsh1234")
DEFAULT_NAME = os.environ.get("WB_TEACHER_NAME", "教师账号")
SECRET = os.environ.get("WB_TEACHER_SECRET", "wb-teacher-local-secret-2026").encode()
TTL = 12 * 3600


def ensure_default() -> None:
    """首次运行建默认教师账号；已有账号不动。"""
    if store.teacher_count():
        return
    store.teacher_save(DEFAULT_USER, DEFAULT_NAME, hash_pwd(DEFAULT_PWD), 1)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(username: str) -> str:
    payload = _b64(json.dumps({"u": username, "r": "teacher", "exp": int(time.time()) + TTL}).encode())
    sig = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())[:32]
    return f"{payload}.{sig}"


def read_token(token: str) -> Optional[str]:
    try:
        payload, sig = token.split(".")
        want = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())[:32]
        if not hmac.compare_digest(sig, want):
            return None
        data = json.loads(_unb64(payload))
        if data.get("r") != "teacher" or int(data.get("exp") or 0) < time.time():
            return None
        return str(data.get("u") or "") or None
    except Exception:
        return None


def user_of(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split()
    token = parts[1] if len(parts) == 2 and parts[0].lower() == "bearer" else authorization.strip()
    return read_token(token)
