"""资讯收集与分析网站 — FastAPI 入口。

启动： python run.py   （或 uvicorn app.main:app）
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth, config, db, scheduler, services
from .plugins import llm, push

app = FastAPI(title="资讯收集与分析网站", version="0.5.0")


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    changed = services.migrate_snapshots()
    if changed:
        print(f"快照排版迁移：已按 v2 语义重排 {changed} 条历史正文（AI 文本未改动）")
    scheduler.start()


def _uid(request: Request) -> int:
    return auth.current_user(request)["id"]


# ---------------------------------------------------------------- 认证

@app.post("/api/auth/register")
def register(data: dict = Body(...)) -> JSONResponse:
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if len(username) < 2 or len(password) < 6:
        raise HTTPException(400, "用户名至少 2 字，密码至少 6 位")
    if db.one("SELECT id FROM users WHERE username=?", (username,)):
        raise HTTPException(400, "用户名已存在")
    is_first = db.one("SELECT COUNT(*) n FROM users")["n"] == 0
    uid = db.execute("INSERT INTO users(username,password_hash,role,settings,created_at) VALUES(?,?,?,?,?)",
                     (username, auth.hash_password(password), "admin" if is_first else "user",
                      "{}", db.now()))
    token = auth.sign_session(uid, username)
    # session 同时放 body：小程序等无 cookie jar 的客户端在部分真机读不到 Set-Cookie 响应头，用 body 兜底
    resp = JSONResponse({"ok": True, "user": {"id": uid, "username": username,
                                               "role": "admin" if is_first else "user"},
                         "session": token})
    resp.set_cookie("sjwb_session", token,
                    httponly=True, samesite="lax", max_age=30 * 86400)
    return resp


@app.post("/api/auth/login")
def login(data: dict = Body(...)) -> JSONResponse:
    username = str(data.get("username", "")).strip()
    user = db.one("SELECT * FROM users WHERE username=?", (username,))
    if not user or not auth.verify_password(str(data.get("password", "")), user["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    token = auth.sign_session(user["id"], username)
    resp = JSONResponse({"ok": True, "user": {"id": user["id"], "username": username, "role": user["role"]},
                         "session": token})
    resp.set_cookie("sjwb_session", token,
                    httponly=True, samesite="lax", max_age=30 * 86400)
    return resp


@app.post("/api/auth/logout")
def logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("sjwb_session")
    return resp


@app.get("/api/me")
def me(request: Request) -> dict:
    u = auth.current_user(request)
    return {"id": u["id"], "username": u["username"], "role": u["role"],
            "channels": push.enabled_channels(u["id"])}


@app.get("/api/health")
def health() -> dict:
    report = config.DATA_DIR / "p0_report.json"
    p0 = json.loads(report.read_text(encoding="utf-8"))["summary"] if report.exists() else None
    return {"ok": True, "version": app.version, "p0": p0,
            "model_mode": "model" if llm.active_model() else "local_rules"}


# ---------------------------------------------------------------- 资讯

@app.get("/api/stats")
def get_stats(request: Request) -> dict:
    return services.stats(_uid(request))


@app.get("/api/articles")
def get_articles(request: Request, state: str = "", category: str = "", usage: str = "",
                 q: str = "", limit: int = 100) -> list[dict]:
    return services.list_articles(_uid(request), state, category, usage, q, min(limit, 300))


@app.post("/api/articles")
def add_article(request: Request, data: dict = Body(...)) -> dict:
    result = services.create_article(_uid(request), str(data.get("url", "")))
    if "error" in result:
        raise HTTPException(400, result["error"])
    return result


@app.get("/api/articles/{aid}")
def get_article(aid: int, request: Request) -> dict:
    a = db.one("SELECT * FROM articles WHERE id=? AND user_id=?", (aid, _uid(request)))
    if not a:
        raise HTTPException(404, "条目不存在")
    return a


@app.delete("/api/articles/{aid}")
def delete_article(aid: int, request: Request) -> dict:
    db.execute("DELETE FROM articles WHERE id=? AND user_id=?", (aid, _uid(request)))
    return {"ok": True}


@app.post("/api/articles/{aid}/triage")
def triage(aid: int, request: Request, data: dict = Body(...)) -> dict:
    r = services.set_triage(_uid(request), aid, str(data.get("decision", "")))
    if "error" in r:
        raise HTTPException(400, r["error"])
    return r


@app.post("/api/articles/{aid}/usage")
def usage(aid: int, request: Request, data: dict = Body(...)) -> dict:
    r = services.set_usage(_uid(request), aid, str(data.get("tag", "")))
    if "error" in r:
        raise HTTPException(400, r["error"])
    return r


@app.post("/api/articles/{aid}/done")
def done(aid: int, request: Request) -> dict:
    return services.mark_done(_uid(request), aid)


@app.post("/api/articles/{aid}/body")
def patch_body(aid: int, request: Request, data: dict = Body(...)) -> dict:
    r = services.patch_body(_uid(request), aid, str(data.get("body", "")),
                            str(data.get("title", "")), str(data.get("author", "")),
                            str(data.get("published_at", "")))
    if "error" in r:
        raise HTTPException(400, r["error"])
    return r


@app.post("/api/articles/{aid}/recompute")
def recompute(aid: int, request: Request) -> dict:
    r = services.recompute(_uid(request), aid)
    if "error" in r:
        raise HTTPException(400, r["error"])
    return r


@app.post("/api/articles/{aid}/refetch")
def refetch_snapshot(aid: int, request: Request) -> dict:
    r = services.refetch_snapshot(_uid(request), aid)
    if "error" in r:
        raise HTTPException(400, r["error"])
    return r


# ---------------------------------------------------------------- 分类

@app.get("/api/categories")
def categories(request: Request) -> list[dict]:
    auth.current_user(request)
    return db.query("SELECT code,display_name,description,active,sort_order FROM categories ORDER BY sort_order")


@app.get("/api/categories/review")
def review(request: Request) -> dict:
    return services.category_review(_uid(request))


@app.post("/api/categories/apply")
def apply(request: Request, data: dict = Body(...)) -> dict:
    r = services.apply_recategory(_uid(request), dict(data.get("mapping") or {}))
    if "error" in r:
        raise HTTPException(400, r["error"])
    return r


@app.post("/api/categories/rollback")
def rollback(request: Request, data: dict = Body(...)) -> dict:
    r = services.rollback_recategory(_uid(request), str(data.get("run_id", "")))
    if "error" in r:
        raise HTTPException(400, r["error"])
    return r


# ---------------------------------------------------------------- 周报

@app.get("/api/digests")
def digests(request: Request) -> list[dict]:
    return db.query("SELECT id,period_start,period_end,article_ids,channels,sent_at,send_status,created_at "
                    "FROM digests WHERE user_id=? ORDER BY id DESC LIMIT 30", (_uid(request),))


@app.get("/api/digests/{did}")
def digest_detail(did: int, request: Request) -> dict:
    d = db.one("SELECT * FROM digests WHERE id=? AND user_id=?", (did, _uid(request)))
    if not d:
        raise HTTPException(404, "周报不存在")
    return d


@app.post("/api/digests/preview")
def digest_preview(request: Request) -> dict:
    return services.build_digest(_uid(request), send=False)


@app.post("/api/digests/{did}/send")
def digest_send(did: int, request: Request) -> dict:
    uid = _uid(request)
    d = db.one("SELECT id FROM digests WHERE id=? AND user_id=?", (did, uid))
    if not d:
        raise HTTPException(404, "周报不存在")
    services.send_digest_job({"id": -1, "user_id": uid, "payload": db.dumps({"digest_id": did})})
    return db.one("SELECT id,send_status,channels,sent_at FROM digests WHERE id=?", (did,))


# ---------------------------------------------------------------- 模型 / 渠道配置（admin）

@app.get("/api/models")
def models(request: Request) -> list[dict]:
    auth.current_user(request)
    rows = db.query("SELECT provider_code,protocol,base_url,model_id,api_key_ref,capabilities,enabled,cost_hint "
                    "FROM model_registry ORDER BY rowid")
    for r in rows:
        ref0 = r["api_key_ref"] or ""
        r["has_key"] = bool(ref0) and (not ref0.startswith("env:") or bool(config.get(ref0[4:], "")))
        r["api_key_ref"] = "***" if r["api_key_ref"] else ""
        r["capabilities"] = json.loads(r["capabilities"] or "{}")
    return rows


@app.post("/api/models")
def save_model(request: Request, data: dict = Body(...)) -> dict:
    auth.require_admin(request)
    code = str(data.get("provider_code", "")).strip()
    if not code:
        raise HTTPException(400, "provider_code 不能为空")
    existing = db.one("SELECT * FROM model_registry WHERE provider_code=?", (code,))
    api_key = str(data.get("api_key", ""))
    if api_key:
        ref = "enc:" + push.encrypt_config(api_key)
    else:
        ref = (existing or {}).get("api_key_ref", "") or ""
    enabled = 1 if data.get("enabled", True) else 0
    protocol = str(data.get("protocol", "openai_compatible"))
    caps = db.dumps(data.get("capabilities") or {"json_mode": True, "max_context": 32000})
    if enabled and protocol not in ("local", "custom_adapter", ""):
        db.execute("UPDATE model_registry SET enabled=0")  # D6：全局只启用一个模型
    if existing:
        db.execute("UPDATE model_registry SET protocol=?,base_url=?,model_id=?,api_key_ref=?,capabilities=?,enabled=? "
                   "WHERE provider_code=?",
                   (protocol, str(data.get("base_url", "")), str(data.get("model_id", "")), ref, caps, enabled, code))
    else:
        db.execute("INSERT INTO model_registry(provider_code,protocol,base_url,model_id,api_key_ref,capabilities,enabled,cost_hint,created_at) "
                   "VALUES(?,?,?,?,?,?,?,?,?)",
                   (code, protocol, str(data.get("base_url", "")), str(data.get("model_id", "")),
                    ref, caps, enabled, str(data.get("cost_hint", "")), db.now()))
    return {"ok": True, "provider_code": code, "enabled": enabled}


@app.delete("/api/models/{code}")
def delete_model(code: str, request: Request) -> dict:
    auth.require_admin(request)
    db.execute("DELETE FROM model_registry WHERE provider_code=?", (code,))
    return {"ok": True}


@app.post("/api/models/test")
def test_model(request: Request) -> dict:
    auth.current_user(request)
    model = llm.active_model()
    if not model:
        return {"ok": False, "mode": "degraded", "error": "当前为本地规则降级模式，未配置可用模型"}
    result = llm.analyze("测试标题", "这是一条用于验证模型连通性与输出结构的测试正文。" * 3)
    return {"ok": result["ai_mode"] == "model", "mode": result["ai_mode"],
            "note": result["note"], "sample": result["data"]["one_line_verdict"]}


@app.get("/api/channels")
def channels(request: Request) -> list[dict]:
    uid = _uid(request)
    rows = db.query("SELECT code,enabled,label FROM push_channels")
    for r in rows:
        cfg = push.channel_config(uid, r["code"])
        r["configured"] = bool(cfg)
        r["user_enabled"] = bool(cfg.get("enabled"))
        r["masked"] = {k: ("***" if any(s in k for s in ("password", "secret", "webhook", "key")) else v)
                       for k, v in cfg.items()}
    return rows


@app.post("/api/channels/{code}/config")
def save_channel(code: str, request: Request, data: dict = Body(...)) -> dict:
    uid = _uid(request)
    if code not in push.CHANNEL_CODES:
        raise HTTPException(400, "未知渠道")
    if code == "wechat":
        raise HTTPException(400, "微信通道按 D14 仅预留接口，暂不可配置")
    cfg = dict(data.get("config") or {})
    cfg["enabled"] = bool(data.get("enabled", True))
    enc = push.encrypt_config(db.dumps(cfg))
    db.execute(
        "INSERT INTO user_channel_configs(user_id,channel_code,encrypted_config,enabled,updated_at) "
        "VALUES(?,?,?,?,?) ON CONFLICT(user_id,channel_code) DO UPDATE SET "
        "encrypted_config=excluded.encrypted_config,enabled=excluded.enabled,updated_at=excluded.updated_at",
        (uid, code, enc, 1 if cfg["enabled"] else 0, db.now()))
    if cfg["enabled"]:
        db.execute("UPDATE push_channels SET enabled=1 WHERE code=?", (code,))
    return {"ok": True, "code": code, "enabled": cfg["enabled"]}


@app.post("/api/channels/{code}/test")
def test_channel(code: str, request: Request) -> dict:
    uid = _uid(request)
    if code not in push.CHANNELS:
        raise HTTPException(400, "未知渠道")
    return push.CHANNELS[code].send(uid, "资讯库通道测试", "如果你看到这条消息，说明推送通道配置成功。")


@app.get("/api/p0")
def p0_report(request: Request) -> dict:
    auth.current_user(request)
    f = config.DATA_DIR / "p0_report.json"
    if not f.exists():
        raise HTTPException(404, "尚未运行 P0 实测")
    return json.loads(f.read_text(encoding="utf-8"))


# 静态站点放在最后，避免遮蔽 /api 路由
app.mount("/", StaticFiles(directory=str(config.WEB_DIR), html=True), name="web")
