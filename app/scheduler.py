"""后台 worker：处理收录/重算/推送队列、到期降级、周五 20:00 周报。

本地与云上跑同一份代码；本地关机后重启，pending 任务（含未发送周报）会自动补跑。
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime

from . import config, db, services

_started = False


def _process_jobs() -> None:
    jobs = db.query("SELECT * FROM jobs WHERE status='pending' ORDER BY id LIMIT 20")
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for job in jobs:
        payload = json.loads(job["payload"] or "{}")
        if payload.get("send_after") and now_s < payload["send_after"]:
            continue
        db.execute("UPDATE jobs SET status='running',updated_at=? WHERE id=?", (now_s, job["id"]))
        try:
            kind = job["kind"]
            if kind == "ingest":
                services.process_ingest(job)
            elif kind == "analyze":
                services.process_analyze(job)
            elif kind == "send_digest":
                services.send_digest_job(job)
            elif kind == "test_channel":
                from .plugins import push
                ch = push.CHANNELS.get(payload.get("code", ""))
                if ch:
                    ch.send(job["user_id"], "测试消息", "这是一条来自资讯库的推送通道测试消息。")
                db.execute("UPDATE jobs SET status='done',updated_at=? WHERE id=?",
                           (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), job["id"]))
            else:
                db.execute("UPDATE jobs SET status='done',error='unknown kind',updated_at=? WHERE id=?",
                           (now_s, job["id"]))
        except Exception as exc:  # noqa: BLE001
            db.execute("UPDATE jobs SET status='failed',error=?,updated_at=? WHERE id=?",
                       (f"{type(exc).__name__}: {exc}"[:300], now_s, job["id"]))


def _maybe_weekly_digest() -> None:
    now = datetime.now()
    if now.weekday() != config.REPORT_WEEKDAY or now.hour < config.REPORT_HOUR:
        return
    today = now.strftime("%Y-%m-%d")
    for u in db.query("SELECT id FROM users"):
        exists = db.one("SELECT id FROM digests WHERE user_id=? AND created_at LIKE ? AND send_status!='failed'",
                        (u["id"], today + "%"))
        if not exists:
            try:
                services.build_digest(u["id"])
            except Exception:  # noqa: BLE001
                pass


def _loop() -> None:
    while True:
        try:
            _process_jobs()
            services.expire_due()
            _maybe_weekly_digest()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(max(config.WORKER_POLL_SECONDS, 5))


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    t = threading.Thread(target=_loop, name="sjwb-worker", daemon=True)
    t.start()
