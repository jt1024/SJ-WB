"""业务逻辑：收录流水线、消化状态机、周报、分类评审。

关键口径：
- 原文日期只来自页面显式字段；本站收录日期由系统生成，两者独立
- C 级兜底只留链接 + 待补全状态，绝不让 AI 编造正文
- 分类全量替换是「结构化码映射」，不调模型、不改摘要解读
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from . import config, db
from .plugins import llm, push
from .plugins.sources import SNAPSHOT_VERSION, html_fragment_to_text, normalize_url, parse_source

DATE_FMT = "%Y-%m-%d %H:%M:%S"


def _now() -> datetime:
    return datetime.now()


def _fmt(dt: datetime) -> str:
    return dt.strftime(DATE_FMT)


def enqueue(user_id: int, kind: str, article_id: int | None = None,
            payload: dict | None = None, send_after: str = "") -> int:
    data = dict(payload or {})
    if send_after:
        data["send_after"] = send_after
    return db.execute(
        "INSERT INTO jobs(user_id,article_id,kind,status,payload,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
        (user_id, article_id, kind, "pending", db.dumps(data), _fmt(_now()), _fmt(_now())))


# ---------------------------------------------------------------- 收录

def create_article(user_id: int, raw_url: str) -> dict:
    url = normalize_url(raw_url)
    if not url:
        return {"error": "链接为空"}
    exist = db.one("SELECT id,title,status FROM articles WHERE user_id=? AND canonical_url=?", (user_id, url))
    if exist:
        return {"duplicate": True, "article": exist}
    ts = _fmt(_now())
    expires = _fmt(_now() + timedelta(days=config.EXPIRE_DAYS))
    aid = db.execute(
        "INSERT INTO articles(user_id,raw_url,canonical_url,collected_at,expires_at,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (user_id, raw_url.strip(), url, ts, expires, "pending", ts, ts))
    enqueue(user_id, "ingest", aid, {"url": url})
    return {"duplicate": False, "article": db.one("SELECT * FROM articles WHERE id=?", (aid,))}


def process_ingest(job: dict) -> None:
    aid, uid = job["article_id"], job["user_id"]
    article = db.one("SELECT * FROM articles WHERE id=?", (aid,))
    if not article:
        return
    try:
        r = parse_source(article["raw_url"], timeout=config.FETCH_TIMEOUT)
        ts = _fmt(_now())
        if r.tier == "C" or not r.body:
            # C 级兜底：只留链接与已拿到的标题，绝不编造正文
            db.execute(
                "UPDATE articles SET source_tier='C',adapter_code=?,source_platform=?,title=?,"
                "snapshot_status='missing',status='needs_body',one_line_verdict=?,updated_at=? WHERE id=?",
                (r.adapter_code, r.platform, r.title or article["raw_url"],
                 "【待补全】未能自动获取正文，请粘贴原文后重试", ts, aid))
            db.execute("UPDATE jobs SET status='done',error=?,updated_at=? WHERE id=?",
                       (r.reason or "C 级兜底", ts, job["id"]))
            return

        dup = db.one(
            "SELECT id,title FROM articles WHERE user_id=? AND content_hash=? AND id!=? AND content_hash!=''",
            (uid, r.content_hash, aid))
        if dup:
            db.execute("UPDATE articles SET status='duplicate',updated_at=? WHERE id=?", (ts, aid))
            db.execute("UPDATE jobs SET status='done',error=?,updated_at=? WHERE id=?",
                       (f"与 #{dup['id']} 内容重复", ts, job["id"]))
            return

        result = llm.analyze(r.title or article["raw_url"], r.body)
        d = result["data"]
        db.execute(
            "UPDATE articles SET source_tier=?,adapter_code=?,source_platform=?,title=?,author=?,"
            "original_published_at=?,original_date_precision=?,original_date_source=?,"
            "content_markdown=?,body_html=?,snapshot_status='saved',"
            "category_code=?,suggested_category=?,tags=?,usage_tag=?,usage_tag_source='ai',"
            "one_line_verdict=?,worth_reading=?,read_minutes=?,summary=?,interpretation=?,"
            "ai_provider_code=?,ai_model_id=?,prompt_version=?,ai_mode=?,content_hash=?,"
            "snapshot_version=?,status='ready',updated_at=? WHERE id=?",
            (r.tier, r.adapter_code, r.platform, r.title or article["raw_url"], r.author,
             r.published_at, r.date_precision, r.date_source, r.body, r.body_html,
             d["category_code"], d["suggested_category"], db.dumps(d["tags"]), d["usage_tag"],
             d["one_line_verdict"], d["worth_reading"], d["read_minutes"], d["summary"], d["interpretation"],
             result["provider_code"], result["model_id"], llm.PROMPT_VERSION, result["ai_mode"],
             r.content_hash, SNAPSHOT_VERSION, ts, aid))
        db.execute("UPDATE jobs SET status='done',error=?,updated_at=? WHERE id=?",
                   (result.get("note", ""), ts, job["id"]))
    except Exception as exc:  # noqa: BLE001
        db.execute("UPDATE articles SET status='failed',updated_at=? WHERE id=?", (_fmt(_now()), aid))
        db.execute("UPDATE jobs SET status='failed',error=?,updated_at=? WHERE id=?",
                   (f"{type(exc).__name__}: {exc}"[:300], _fmt(_now()), job["id"]))


def patch_body(user_id: int, aid: int, body: str, title: str = "", author: str = "",
               published_at: str = "") -> dict:
    a = db.one("SELECT * FROM articles WHERE id=? AND user_id=?", (aid, user_id))
    if not a:
        return {"error": "条目不存在"}
    if not body.strip():
        return {"error": "正文不能为空"}
    enqueue(user_id, "analyze", aid, {"body": body, "title": title, "author": author,
                                      "published_at": published_at})
    return {"ok": True, "status": "pending"}


def process_analyze(job: dict) -> None:
    aid, uid = job["article_id"], job["user_id"]
    a = db.one("SELECT * FROM articles WHERE id=? AND user_id=?", (aid, uid))
    if not a:
        return
    payload = json.loads(job["payload"] or "{}")
    body = payload.get("body", "")
    title = payload.get("title") or a["title"]
    result = llm.analyze(title, body)
    d = result["data"]
    import hashlib
    h = hashlib.sha256("".join(body.split()).encode("utf-8")).hexdigest()
    db.execute(
        "UPDATE articles SET title=?,author=?,original_published_at=?,content_markdown=?,"
        "content_hash=?,snapshot_status='manual',source_tier='C',"
        "category_code=?,suggested_category=?,tags=?,usage_tag=?,usage_tag_source='ai',"
        "one_line_verdict=?,worth_reading=?,read_minutes=?,summary=?,interpretation=?,"
        "ai_provider_code=?,ai_model_id=?,prompt_version=?,ai_mode=?,snapshot_version=?,"
        "status='ready',updated_at=? WHERE id=?",
        (title, payload.get("author") or a["author"], payload.get("published_at") or a["original_published_at"],
         body, h, d["category_code"], d["suggested_category"], db.dumps(d["tags"]), d["usage_tag"],
         d["one_line_verdict"], d["worth_reading"], d["read_minutes"], d["summary"], d["interpretation"],
         result["provider_code"], result["model_id"], llm.PROMPT_VERSION, result["ai_mode"],
         SNAPSHOT_VERSION, _fmt(_now()), aid))
    db.execute("UPDATE jobs SET status='done',error=?,updated_at=? WHERE id=?",
               (result.get("note", ""), _fmt(_now()), job["id"]))


def recompute(user_id: int, aid: int) -> dict:
    """D12 手动单条重算（不自动批量重算）。"""
    a = db.one("SELECT * FROM articles WHERE id=? AND user_id=?", (aid, user_id))
    if not a:
        return {"error": "条目不存在"}
    if not a["content_markdown"]:
        return {"error": "无正文，请先补录"}
    enqueue(user_id, "analyze", aid, {"body": a["content_markdown"]})
    return {"ok": True, "status": "pending"}


def migrate_snapshots() -> int:
    """启动时幂等：用已存 body_html 按 v2 语义重排历史快照。

    只改 content_markdown / snapshot_version，不触碰摘要、解读、分类等 AI 字段
    （对应 D6「切换不重算」/ D12「仅手动单条重算」），也不联网。
    """
    rows = db.query(
        "SELECT id,body_html FROM articles WHERE body_html!='' "
        "AND (snapshot_version IS NULL OR snapshot_version < ?)", (SNAPSHOT_VERSION,))
    changed = 0
    for row in rows:
        text = html_fragment_to_text(row["body_html"])
        if not text:
            continue
        db.execute("UPDATE articles SET content_markdown=?,snapshot_version=?,updated_at=? WHERE id=?",
                   (text, SNAPSHOT_VERSION, _fmt(_now()), row["id"]))
        changed += 1
    return changed


def refetch_snapshot(user_id: int, aid: int) -> dict:
    """手动重新抓取原文快照：只刷新正文与来源分级，不重算任何 AI 文本。"""
    a = db.one("SELECT * FROM articles WHERE id=? AND user_id=?", (aid, user_id))
    if not a:
        return {"error": "条目不存在"}
    r = parse_source(a["raw_url"], timeout=config.FETCH_TIMEOUT)
    if r.tier == "C" or not r.body:
        return {"error": "重新抓取失败（" + (r.reason or "未获取到正文") + "）；已保留原快照"}
    db.execute(
        "UPDATE articles SET content_markdown=?,body_html=?,content_hash=?,source_tier=?,"
        "adapter_code=?,source_platform=?,snapshot_status='saved',snapshot_version=?,"
        "updated_at=? WHERE id=?",
        (r.body, r.body_html, r.content_hash, r.tier, r.adapter_code, r.platform,
         SNAPSHOT_VERSION, _fmt(_now()), aid))
    return {"ok": True, "chars": len(r.body), "images": r.body.count("!["),
            "snapshot_version": SNAPSHOT_VERSION, "ai_fields_unchanged": True}


# ---------------------------------------------------------------- 消化状态机

def set_triage(user_id: int, aid: int, decision: str) -> dict:
    if decision not in ("now", "queue", "drop"):
        return {"error": "无效分流值"}
    state = {"now": "reading", "queue": "unread", "drop": "dropped"}[decision]
    db.execute("UPDATE articles SET triage=?,read_state=?,updated_at=? WHERE id=? AND user_id=?",
               (decision, state, _fmt(_now()), aid, user_id))
    return {"ok": True}


def set_usage(user_id: int, aid: int, tag: str) -> dict:
    if tag not in ("", "todo", "reference", "outdated", "doubt"):
        return {"error": "无效用途标签"}
    db.execute("UPDATE articles SET usage_tag=?,usage_tag_source='user',updated_at=? WHERE id=? AND user_id=?",
               (tag, _fmt(_now()), aid, user_id))
    return {"ok": True}


def mark_done(user_id: int, aid: int) -> dict:
    db.execute("UPDATE articles SET read_state='done',updated_at=? WHERE id=? AND user_id=?",
               (_fmt(_now()), aid, user_id))
    return {"ok": True}


def expire_due() -> int:
    """30 天到期 / 待读超 100 篇 → 降级为周报候选；todo 例外，不静默降级。"""
    ts = _fmt(_now())
    n = db.execute(
        "UPDATE articles SET read_state='expired',updated_at=? "
        "WHERE read_state='unread' AND (usage_tag IS NULL OR usage_tag!='todo') "
        "AND expires_at!='' AND expires_at<=?", (ts, ts))
    for uid, in [(r["user_id"],) for r in db.query("SELECT DISTINCT user_id FROM articles")]:
        rows = db.query(
            "SELECT id,usage_tag FROM articles WHERE user_id=? AND read_state='unread' "
            "AND (usage_tag IS NULL OR usage_tag!='todo') ORDER BY collected_at ASC", (uid,))
        overflow = rows[config.QUEUE_LIMIT:]
        if overflow:
            ids = [r["id"] for r in overflow]
            db.execute(f"UPDATE articles SET read_state='expired',updated_at=? WHERE id IN ({','.join('?' * len(ids))})",
                       (ts, *ids))
            n += len(ids)
    return n


def list_articles(user_id: int, state: str = "", category: str = "", usage: str = "",
                  q: str = "", limit: int = 100, offset: int = 0) -> list[dict]:
    sql = "SELECT * FROM articles WHERE user_id=?"
    args: list[Any] = [user_id]
    if state:
        sql += " AND read_state=?"
        args.append(state)
    if category:
        sql += " AND category_code=?"
        args.append(category)
    if usage:
        sql += " AND usage_tag=?"
        args.append(usage)
    if q:
        sql += " AND (title LIKE ? OR summary LIKE ? OR one_line_verdict LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY collected_at DESC LIMIT ? OFFSET ?"
    args += [limit, offset]
    return db.query(sql, tuple(args))


def stats(user_id: int) -> dict:
    rows = db.query("SELECT read_state,COUNT(*) n FROM articles WHERE user_id=? GROUP BY read_state", (user_id,))
    by_state = {r["read_state"]: r["n"] for r in rows}
    cats = db.query(
        "SELECT a.category_code,c.display_name,COUNT(*) n FROM articles a "
        "LEFT JOIN categories c ON c.code=a.category_code WHERE a.user_id=? GROUP BY a.category_code", (user_id,))
    tiers = db.query("SELECT source_tier,COUNT(*) n FROM articles WHERE user_id=? GROUP BY source_tier", (user_id,))
    modes = db.query("SELECT ai_mode,COUNT(*) n FROM articles WHERE user_id=? GROUP BY ai_mode", (user_id,))
    return {
        "total": sum(by_state.values()), "by_state": by_state,
        "unread": by_state.get("unread", 0),
        "digest_rate": round(1 - by_state.get("unread", 0) / max(sum(by_state.values()), 1), 3),
        "categories": [{"code": r["category_code"], "name": r["display_name"] or r["category_code"], "n": r["n"]} for r in cats],
        "tiers": {r["source_tier"]: r["n"] for r in tiers},
        "ai_modes": {r["ai_mode"] or "-": r["n"] for r in modes},
    }


# ---------------------------------------------------------------- 周报

def build_digest(user_id: int, period_days: int = 7, send: bool = True) -> dict:
    end, start = _now(), _now() - timedelta(days=period_days)
    rows = db.query(
        "SELECT * FROM articles WHERE user_id=? AND status IN ('ready','needs_body') "
        "AND collected_at>=? AND read_state IN ('unread','expired','reading') "
        "ORDER BY collected_at DESC", (user_id, _fmt(start)))
    todo = [r for r in rows if r["usage_tag"] == "todo"]
    normal = [r for r in rows if r["usage_tag"] != "todo"]
    cats: dict[str, list[dict]] = {}
    for r in normal:
        cats.setdefault(r["category_code"], []).append(r)
    name = {c["code"]: c["display_name"] for c in db.query("SELECT code,display_name FROM categories")}

    lines = [f"资讯周报（{start.strftime('%Y-%m-%d')} — {end.strftime('%Y-%m-%d')}）",
             f"本期共 {len(rows)} 条，其中待跟进 {len(todo)} 条。", ""]
    threads = []
    if todo:
        lines.append("【待跟进 · 需你显式处置】")
        for r in todo:
            lines.append(f"  · {r['title']}｜{r['one_line_verdict'] or '（无结论）'}")
            db.execute("UPDATE articles SET todo_carry_count=todo_carry_count+1 WHERE id=?", (r["id"],))
        lines.append("")
    for code, items in sorted(cats.items(), key=lambda kv: -len(kv[1])):
        label = name.get(code, code)
        lines.append(f"【{label}】{len(items)} 条")
        threads.append({"code": code, "name": label, "count": len(items)})
        for r in items[:8]:
            verdict = r["one_line_verdict"] or "（暂无结论）"
            lines.append(f"  · {r['title'][:48]}｜{verdict[:60]}")
        if len(items) > 8:
            lines.append(f"  · 另有 {len(items) - 8} 条，站内查看")
        lines.append("")
    if not rows:
        lines.append("本周没有待消化的资讯——待读区是空的。")
    lines += ["", "说明：脉络按内容分类聚合；每条结论可回溯原文，AI 解读与原文事实已在站内区分展示。"]

    content = "\n".join(lines)
    ids = [r["id"] for r in rows]
    did = db.execute(
        "INSERT INTO digests(user_id,period_start,period_end,content,article_ids,created_at) VALUES(?,?,?,?,?,?)",
        (user_id, _fmt(start), _fmt(end), content, db.dumps(ids), _fmt(_now())))
    # 20:00 生成，错峰发送（避开飞书整点限流）；关机后补发由 worker 处理
    send_after = ""
    if send:
        jitter = (user_id * 37) % max(config.SEND_JITTER_MINUTES, 1)
        send_after = _fmt(_now() + timedelta(minutes=jitter))
        enqueue(user_id, "send_digest", None, {"digest_id": did, "jitter_minutes": jitter}, send_after)
    return {"id": did, "content": content, "article_count": len(rows), "threads": threads,
            "todo_count": len(todo), "send_after": send_after}


def send_digest_job(job: dict) -> None:
    payload = json.loads(job["payload"] or "{}")
    did, uid = payload.get("digest_id"), job["user_id"]
    d = db.one("SELECT * FROM digests WHERE id=? AND user_id=?", (did, uid))
    if not d:
        return
    subject = f"资讯周报 {d['period_start'][:10]} — {d['period_end'][:10]}"
    link = f"{config.PUBLIC_BASE_URL}/#/digest/{did}"
    result = push.send_digest(uid, subject, d["content"], link)
    channels = [c for c, v in result.get("channels", {}).items() if v.get("ok")]
    db.execute("UPDATE digests SET sent_at=?,send_status=?,channels=? WHERE id=?",
               (_fmt(_now()), "sent" if result.get("ok") else "failed", db.dumps(channels), did))
    db.execute("UPDATE jobs SET status=?,error=?,updated_at=? WHERE id=?",
               ("done" if result.get("ok") else "failed", str(result.get("error", ""))[:300],
                _fmt(_now()), job["id"]))
    # 周报发送后清空待读视图（清视图不删数据）
    if result.get("ok"):
        ids = json.loads(d["article_ids"] or "[]")
        if ids:
            db.execute(f"UPDATE articles SET read_state='done',updated_at=? "
                       f"WHERE id IN ({','.join('?' * len(ids))}) AND user_id=? "
                       f"AND usage_tag!='todo'", (_fmt(_now()), *ids, uid))


# ---------------------------------------------------------------- 分类评审 / 替换

def category_review(user_id: int) -> dict:
    rows = db.query("SELECT category_code,suggested_category,collected_at FROM articles WHERE user_id=?", (user_id,))
    total = len(rows)
    dist: dict[str, int] = {}
    suggestions: dict[str, int] = {}
    for r in rows:
        dist[r["category_code"]] = dist.get(r["category_code"], 0) + 1
        if r["suggested_category"]:
            suggestions[r["suggested_category"]] = suggestions.get(r["suggested_category"], 0) + 1
    other_ratio = dist.get("other", 0) / max(total, 1)
    weeks = 0
    if rows:
        first = min(r["collected_at"] for r in rows)
        try:
            weeks = (_now() - datetime.strptime(first[:19], DATE_FMT)).days // 7
        except ValueError:
            weeks = 0
    triggers = []
    if total >= config.REVIEW_ARTICLES:
        triggers.append(f"文章数 {total} ≥ {config.REVIEW_ARTICLES}")
    if weeks >= config.REVIEW_WEEKS:
        triggers.append(f"已积累 {weeks} 周 ≥ {config.REVIEW_WEEKS} 周")
    if other_ratio > config.REVIEW_OTHER_RATIO:
        triggers.append(f"未归类占比 {other_ratio:.0%} > {config.REVIEW_OTHER_RATIO:.0%}")
    name = {c["code"]: c["display_name"] for c in db.query("SELECT code,display_name FROM categories")}
    return {
        "total": total, "weeks": weeks, "other_ratio": round(other_ratio, 3),
        "distribution": [{"code": k, "name": name.get(k, k), "n": v,
                          "candidate_disable": v == 0} for k, v in sorted(dist.items(), key=lambda kv: -kv[1])],
        "suggestions": [{"name": k, "n": v} for k, v in sorted(suggestions.items(), key=lambda kv: -kv[1])[:20]],
        "threshold": {"articles": config.REVIEW_ARTICLES, "weeks": config.REVIEW_WEEKS,
                      "other_ratio": config.REVIEW_OTHER_RATIO},
        "triggered": bool(triggers), "triggers": triggers,
        "note": "确认后按映射表批量替换分类码，不调用模型、不改动摘要与解读文本。",
    }


def apply_recategory(user_id: int, mapping: dict[str, str]) -> dict:
    valid = llm.valid_categories()
    for old, new in mapping.items():
        if new not in valid:
            return {"error": f"目标分类 {new} 不在受控枚举内"}
    run_id = "rc" + _now().strftime("%Y%m%d%H%M%S")
    before = {r["category_code"]: r["n"] for r in db.query(
        "SELECT category_code,COUNT(*) n FROM articles WHERE user_id=? GROUP BY category_code", (user_id,))}
    changed = 0
    with db.db() as c:
        for old, new in mapping.items():
            if old == new:
                continue
            cur = c.execute("UPDATE articles SET category_code=?,updated_at=? WHERE user_id=? AND category_code=?",
                            (new, _fmt(_now()), user_id, old))
            changed += cur.rowcount
            c.execute("INSERT INTO category_alias_map(old_code,new_code,run_id,created_at) VALUES(?,?,?,?)",
                      (old, new, run_id, _fmt(_now())))
        c.execute("INSERT INTO recategory_runs(run_id,trigger,article_count_at_run,before_snapshot,after_snapshot,status,created_at) "
                  "VALUES(?,?,?,?,?,?,?)",
                  (run_id, "manual", sum(before.values()), db.dumps(before), db.dumps(mapping),
                   "applied", _fmt(_now())))
    return {"ok": True, "run_id": run_id, "changed": changed, "mapping": mapping,
            "note": "仅更新结构化分类码，未调用模型、未改动摘要/解读；可用 run_id 回滚。"}


def rollback_recategory(user_id: int, run_id: str) -> dict:
    run = db.one("SELECT * FROM recategory_runs WHERE run_id=?", (run_id,))
    if not run or run["status"] != "applied":
        return {"error": "该次替换不可回滚"}
    pairs = db.query("SELECT old_code,new_code FROM category_alias_map WHERE run_id=?", (run_id,))
    with db.db() as c:
        for p in reversed(pairs):
            c.execute("UPDATE articles SET category_code=?,updated_at=? WHERE user_id=? AND category_code=?",
                      (p["old_code"], _fmt(_now()), user_id, p["new_code"]))
        c.execute("UPDATE recategory_runs SET status='rolled_back' WHERE run_id=?", (run_id,))
    return {"ok": True, "run_id": run_id, "restored": len(pairs)}
