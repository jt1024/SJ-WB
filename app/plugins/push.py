"""推送渠道插件：邮件 / 飞书 / 微信（预留）。

统一契约 PushChannel.send(user_id, subject, content, link) -> dict。
飞书按官方文档实现 webhook + HMAC-SHA256 签名、20 KB 分片、失败重试。
注意：本地加密仅用于避免明文落库，生产上云应换成云 KMS / 密钥管理。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import smtplib
import time
from email.mime.text import MIMEText
from email.header import Header
from typing import Any

import requests

from .. import config, db

CHANNEL_CODES = ("email", "feishu", "wechat")


def _keystream(n: int) -> bytes:
    key = hashlib.sha256(config.SECRET_KEY.encode()).digest()
    out, i = b"", 0
    while len(out) < n:
        out += hashlib.sha256(key + str(i).encode()).digest()
        i += 1
    return out[:n]


def encrypt_config(text: str) -> str:
    raw = text.encode("utf-8")
    ks = _keystream(len(raw))
    return base64.urlsafe_b64encode(bytes(a ^ b for a, b in zip(raw, ks))).decode()


def decrypt_config(token: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        ks = _keystream(len(raw))
        return bytes(a ^ b for a, b in zip(raw, ks)).decode("utf-8")
    except Exception:  # noqa: BLE001
        return ""


def channel_config(user_id: int, code: str) -> dict:
    row = db.one("SELECT * FROM user_channel_configs WHERE user_id=? AND channel_code=?", (user_id, code))
    if not row:
        return {}
    try:
        return json.loads(decrypt_config(row["encrypted_config"]) or "{}")
    except json.JSONDecodeError:
        return {}


def enabled_channels(user_id: int) -> list[str]:
    out = []
    for code in CHANNEL_CODES:
        ch = db.one("SELECT enabled FROM push_channels WHERE code=?", (code,))
        cfg = channel_config(user_id, code)
        if ch and ch["enabled"] and cfg.get("enabled"):
            out.append(code)
    return out


class PushChannel:
    code = "base"

    def send(self, user_id: int, subject: str, content: str, link: str = "") -> dict:
        raise NotImplementedError


class EmailChannel(PushChannel):
    code = "email"

    def send(self, user_id: int, subject: str, content: str, link: str = "") -> dict:
        cfg = channel_config(user_id, self.code)
        host = cfg.get("host") or config.SMTP_HOST
        user = cfg.get("user") or config.SMTP_USER
        pwd = cfg.get("password") or config.SMTP_PASSWORD
        port = int(cfg.get("port") or config.SMTP_PORT)
        sender = cfg.get("from") or config.SMTP_FROM or user
        to = cfg.get("to") or ""
        if not (host and user and pwd and to):
            return {"ok": False, "error": "邮件配置不完整（需 host/user/password/to/from）"}
        text = content + (f"\n\n在线查看：{link}" if link else "")
        msg = MIMEText(text, "plain", "utf-8")
        msg["Subject"] = Header(subject, "utf-8")
        msg["From"], msg["To"] = sender, to
        try:
            use_tls = (cfg.get("use_tls") or config.SMTP_USE_TLS) == "starttls"
            if use_tls:
                with smtplib.SMTP(host, port, timeout=20) as s:
                    s.starttls()
                    s.login(user, pwd)
                    s.sendmail(sender, [to], msg.as_string())
            else:
                with smtplib.SMTP_SSL(host, port, timeout=20) as s:
                    s.login(user, pwd)
                    s.sendmail(sender, [to], msg.as_string())
            return {"ok": True, "detail": f"已发送至 {to}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


class FeishuChannel(PushChannel):
    code = "feishu"
    MAX_BYTES = 18_000  # 官方上限 20 KB，留余量

    @staticmethod
    def _sign(secret: str) -> tuple[str, str]:
        ts = str(int(time.time()))
        string_to_sign = f"{ts}\n{secret}"
        h = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
        return ts, base64.b64encode(h).decode()

    @staticmethod
    def _chunks(text: str, limit: int = MAX_BYTES) -> list[str]:
        parts, cur = [], ""
        for para in text.split("\n"):
            piece = para + "\n"
            if len((cur + piece).encode("utf-8")) > limit:
                if cur:
                    parts.append(cur)
                cur = piece
                if len(cur.encode("utf-8")) > limit:
                    parts.append(cur.encode("utf-8")[:limit].decode("utf-8", "ignore"))
                    cur = ""
            else:
                cur += piece
        if cur:
            parts.append(cur)
        return parts[:5]

    def send(self, user_id: int, subject: str, content: str, link: str = "") -> dict:
        cfg = channel_config(user_id, self.code)
        url, secret = cfg.get("webhook", ""), cfg.get("secret", "")
        if not url:
            return {"ok": False, "error": "未配置飞书 webhook"}
        full = f"{subject}\n\n{content}" + (f"\n\n在线查看：{link}" if link else "")
        chunks = self._chunks(full)
        if len(full.encode("utf-8")) > self.MAX_BYTES * 5:
            chunks = [f"{subject}\n\n内容较长，请到站内查看完整周报。\n{link}"]
        results = []
        for i, part in enumerate(chunks, 1):
            body: dict[str, Any] = {"msg_type": "text",
                                    "content": {"text": part if len(chunks) == 1 else f"({i}/{len(chunks)})\n{part}"}}
            if secret:
                ts, sign = self._sign(secret)
                body["timestamp"], body["sign"] = ts, sign
            last_error = ""
            for attempt in range(3):
                try:
                    r = requests.post(url, json=body, timeout=15)
                    data = r.json()
                    if r.status_code == 200 and data.get("code", data.get("StatusCode", 0)) == 0:
                        results.append(True)
                        break
                    last_error = f"HTTP {r.status_code} {str(data)[:120]}"
                except Exception as exc:  # noqa: BLE001
                    last_error = f"{type(exc).__name__}: {str(exc)[:100]}"
                time.sleep(1.5 * (attempt + 1))  # 11232 限流退避
            else:
                return {"ok": False, "error": f"第 {i} 片发送失败：{last_error}"}
            time.sleep(0.3)  # 5 次/秒限流
        return {"ok": True, "detail": f"飞书发送成功（{len(chunks)} 条）"}


class WechatChannel(PushChannel):
    """D14：暂无可用主体，只保留接口与开关，不实现。"""
    code = "wechat"

    def send(self, user_id: int, subject: str, content: str, link: str = "") -> dict:
        return {"ok": False, "error": "微信通道未启用：等待可用主体后实现（接口已预留）"}


CHANNELS: dict[str, PushChannel] = {
    "email": EmailChannel(), "feishu": FeishuChannel(), "wechat": WechatChannel(),
}


def send_digest(user_id: int, subject: str, content: str, link: str = "") -> dict:
    codes = enabled_channels(user_id)
    if not codes:
        return {"ok": False, "channels": {}, "error": "用户未启用任何推送渠道"}
    out, ok_any = {}, False
    for code in codes:
        ch = CHANNELS.get(code)
        if not ch:
            continue
        result = ch.send(user_id, subject, content, link)
        out[code] = result
        ok_any = ok_any or bool(result.get("ok"))
    return {"ok": ok_any, "channels": out}
