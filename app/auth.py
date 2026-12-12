"""登录与用户隔离：pbkdf2 密码哈希 + HMAC 签名 Cookie。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import HTTPException, Request

from . import config, db


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 180_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, dk_hex = stored.split("$", 2)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 180_000)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, TypeError):
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign_session(user_id: int, username: str) -> str:
    payload = _b64(json.dumps({"uid": user_id, "u": username, "ts": int(time.time())}).encode())
    sig = hmac.new(config.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def read_session(token: str) -> dict | None:
    try:
        payload, sig = token.split(".", 1)
        expect = hmac.new(config.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expect):
            return None
        data = json.loads(_unb64(payload))
        if time.time() - int(data.get("ts", 0)) > 30 * 86400:
            return None
        return data
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def current_user(request: Request) -> dict:
    token = request.cookies.get("sjwb_session", "")
    session = read_session(token)
    if not session:
        raise HTTPException(status_code=401, detail="未登录")
    user = db.one("SELECT id,username,role,settings,created_at FROM users WHERE id=?", (session["uid"],))
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    return user


def require_admin(request: Request) -> dict:
    user = current_user(request)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user
