"""SQLite 存储层。

存储抽象：本地用 SQLite + 文件目录；上云可切换到 PostgreSQL + 对象存储。
所有业务代码只调用本模块的函数，不直接写 SQL 之外的存储细节。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from . import config

CATEGORIES = [
    ("policy_regulation", "政策与监管", "政策文件、法规、监管动作、行业标准"),
    ("data_report", "数据与报告", "研究报告、白皮书、榜单、统计发布"),
    ("company", "公司与组织", "企业动态、财报、人事、融资并购"),
    ("product_tech", "产品与技术", "新产品、技术进展、论文、工具、开源"),
    ("people", "人物与访谈", "以具体人物为主体的报道 / 访谈"),
    ("opinion", "观点与评论", "有明确主张的评论、专栏、争论"),
    ("practice", "案例与实践", "实操复盘、方法论、落地经验"),
    ("industry", "行业动态", "行业趋势、竞争格局、产业链变化"),
    ("macro_market", "宏观经济与市场", "宏观数据、行情、资本市场"),
    ("other", "其他 / 未归类", "兜底，供评审用"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',
  settings TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  raw_url TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  source_tier TEXT NOT NULL DEFAULT 'C',
  adapter_code TEXT NOT NULL DEFAULT 'none',
  source_platform TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  original_published_at TEXT NOT NULL DEFAULT '',
  original_date_precision TEXT NOT NULL DEFAULT '',
  original_date_source TEXT NOT NULL DEFAULT '',
  collected_at TEXT NOT NULL,
  content_markdown TEXT NOT NULL DEFAULT '',
  body_html TEXT NOT NULL DEFAULT '',
  snapshot_status TEXT NOT NULL DEFAULT 'pending',
  category_code TEXT NOT NULL DEFAULT 'other',
  suggested_category TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '[]',
  usage_tag TEXT NOT NULL DEFAULT '',
  usage_tag_source TEXT NOT NULL DEFAULT '',
  one_line_verdict TEXT NOT NULL DEFAULT '',
  worth_reading INTEGER NOT NULL DEFAULT 0,
  read_minutes INTEGER NOT NULL DEFAULT 0,
  summary TEXT NOT NULL DEFAULT '',
  interpretation TEXT NOT NULL DEFAULT '',
  ai_provider_code TEXT NOT NULL DEFAULT '',
  ai_model_id TEXT NOT NULL DEFAULT '',
  prompt_version TEXT NOT NULL DEFAULT '',
  ai_mode TEXT NOT NULL DEFAULT '',
  content_hash TEXT NOT NULL DEFAULT '',
  snapshot_version INTEGER NOT NULL DEFAULT 2,
  triage TEXT NOT NULL DEFAULT 'queue',
  read_state TEXT NOT NULL DEFAULT 'unread',
  todo_carry_count INTEGER NOT NULL DEFAULT 0,
  expires_at TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_articles_user_state ON articles(user_id, read_state);
CREATE INDEX IF NOT EXISTS idx_articles_hash ON articles(user_id, content_hash);
CREATE INDEX IF NOT EXISTS idx_articles_url ON articles(user_id, canonical_url);
CREATE TABLE IF NOT EXISTS categories (
  code TEXT PRIMARY KEY, display_name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS category_alias_map (
  id INTEGER PRIMARY KEY AUTOINCREMENT, old_code TEXT NOT NULL, new_code TEXT NOT NULL,
  run_id TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recategory_runs (
  run_id TEXT PRIMARY KEY, trigger TEXT NOT NULL, article_count_at_run INTEGER NOT NULL,
  before_snapshot TEXT NOT NULL DEFAULT '{}', after_snapshot TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'applied', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS digests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
  period_start TEXT NOT NULL, period_end TEXT NOT NULL, content TEXT NOT NULL DEFAULT '',
  article_ids TEXT NOT NULL DEFAULT '[]', channels TEXT NOT NULL DEFAULT '[]',
  sent_at TEXT NOT NULL DEFAULT '', send_status TEXT NOT NULL DEFAULT 'draft',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_digests_user ON digests(user_id, created_at);
CREATE TABLE IF NOT EXISTS source_adapters (
  code TEXT PRIMARY KEY, url_pattern TEXT NOT NULL, tier TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1, capabilities TEXT NOT NULL DEFAULT '{}',
  notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS model_registry (
  provider_code TEXT PRIMARY KEY, protocol TEXT NOT NULL, base_url TEXT NOT NULL DEFAULT '',
  model_id TEXT NOT NULL DEFAULT '', api_key_ref TEXT NOT NULL DEFAULT '',
  capabilities TEXT NOT NULL DEFAULT '{}', enabled INTEGER NOT NULL DEFAULT 1,
  cost_hint TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_channels (
  code TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0, label TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS user_channel_configs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, channel_code TEXT NOT NULL,
  encrypted_config TEXT NOT NULL DEFAULT '{}', enabled INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL, UNIQUE(user_id, channel_code)
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, article_id INTEGER,
  kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', payload TEXT NOT NULL DEFAULT '{}',
  error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
"""


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=20, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    with db() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def one(sql: str, args: tuple = ()) -> dict[str, Any] | None:
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql: str, args: tuple = ()) -> int:
    with db() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid or cur.rowcount


def now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def init_db() -> None:
    with db() as c:
        c.executescript(SCHEMA)
        # 旧库补齐快照版本列：已有行标记为 v1，启动时由 services.migrate_snapshots 幂等重排
        cols = {r["name"] for r in c.execute("PRAGMA table_info(articles)")}
        if "snapshot_version" not in cols:
            c.execute("ALTER TABLE articles ADD COLUMN snapshot_version INTEGER NOT NULL DEFAULT 1")
        for i, (code, name, desc) in enumerate(CATEGORIES):
            c.execute("INSERT OR IGNORE INTO categories(code,display_name,description,sort_order) VALUES(?,?,?,?)",
                      (code, name, desc, i))
        for code, enabled, label in (("email", 0, "邮件"), ("feishu", 0, "飞书"), ("wechat", 0, "微信（预留）")):
            c.execute("INSERT OR IGNORE INTO push_channels(code,enabled,label) VALUES(?,?,?)",
                      (code, enabled, label))
        for code, pattern, tier, caps, note in (
            ("weixin", "mp.weixin.qq.com", "A", '{"full_meta":true}',
             "P0 实测：必须保留完整分享参数（含 chksm）+ 移动端 UA"),
            ("toutiao", "toutiao.com", "A", '{"full_meta":true}',
             "P0 实测：www/web 域为 JS 挑战页，canonical 必须用 m. 域 + 移动端 UA"),
            ("generic", "*", "B", '{"body_only":true}',
             "任意未知网页默认走通用解析器；作者与日期不保证"),
        ):
            c.execute("INSERT OR IGNORE INTO source_adapters(code,url_pattern,tier,capabilities,notes) VALUES(?,?,?,?,?)",
                      (code, pattern, tier, caps, note))
        # 模型注册表：配置了密钥就注册 OpenAI 兼容条目；否则注册本地规则降级条目
        if config.LLM_API_KEY:
            c.execute(
                "INSERT OR IGNORE INTO model_registry(provider_code,protocol,base_url,model_id,api_key_ref,capabilities,enabled,cost_hint,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                ("default", "openai_compatible", config.LLM_BASE_URL, config.LLM_MODEL_ID,
                 "env:LLM_API_KEY", '{"json_mode":true,"max_context":32000}', 1, "", now()))
        else:
            c.execute(
                "INSERT OR IGNORE INTO model_registry(provider_code,protocol,base_url,model_id,api_key_ref,capabilities,enabled,cost_hint,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                ("local_rules", "local", "", "local-rules-v1", "",
                 '{"json_mode":false,"max_context":0}', 1, "无需密钥，规则降级模式", now()))
        # 单个用户注册时自动成为 admin
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            c.execute("INSERT OR IGNORE INTO model_registry(provider_code,protocol,enabled,created_at) "
                      "VALUES('wechat_placeholder','local',0,?)", (now(),))
