"""学生端账号：学号 + 密码，首次登录强制改密。

密码用 PBKDF2 存储；登录态用 HMAC 签名的轻量 token（12 小时），
前端放 localStorage，请求时带 Authorization: Bearer <token>。
"""
import base64
import hashlib
import hmac
import json
import os
import time
from typing import Optional

INIT_PWD = "scsh1234"
TEST_SID = "TEST001"
SECRET = os.environ.get("WB_TOKEN_SECRET", "wb-student-local-secret-2026").encode()
TTL = 12 * 3600
MIN_LEN = 6


def hash_pwd(pwd: str, salt: Optional[str] = None) -> str:
    salt = salt or hashlib.sha256(os.urandom(16)).hexdigest()[:24]
    dk = hashlib.pbkdf2_hmac("sha256", pwd.encode(), salt.encode(), 120000).hex()
    return f"pbkdf2${salt}${dk}"


def verify_pwd(pwd: str, stored: str) -> bool:
    try:
        algo, salt, dk = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2":
        return False
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pwd.encode(), salt.encode(), 120000).hex(), dk)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(sid: str) -> str:
    payload = _b64(json.dumps({"sid": sid, "exp": int(time.time()) + TTL}).encode())
    sig = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())[:32]
    return f"{payload}.{sig}"


def read_token(token: str) -> Optional[str]:
    try:
        payload, sig = token.split(".")
        want = _b64(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())[:32]
        if not hmac.compare_digest(sig, want):
            return None
        data = json.loads(_unb64(payload))
        if int(data.get("exp") or 0) < time.time():
            return None
        return str(data.get("sid") or "") or None
    except Exception:
        return None


def sid_of(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split()
    token = parts[1] if len(parts) == 2 and parts[0].lower() == "bearer" else authorization.strip()
    return read_token(token)


def pwd_error(pwd: str) -> str:
    pwd = (pwd or "").strip()
    if len(pwd) < MIN_LEN:
        return f"密码至少 {MIN_LEN} 位"
    if pwd == INIT_PWD:
        return "新密码不能继续使用初始密码"
    if pwd.isdigit() and len(pwd) <= 6:
        return "不要用纯数字短密码，建议字母+数字"
    return ""
