"""配置外置：所有密钥、地址、路径均来自环境变量或项目根目录 .env。

本地与腾讯云使用同一份代码，只换 .env / 环境变量，不改业务代码。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env() -> None:
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()


def get(key: str, default: str = "") -> str:
    return os.environ.get(key, default) or default


DATA_DIR = Path(get("DATA_DIR", str(ROOT / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / get("DB_NAME", "sjwb.db")
WEB_DIR = ROOT / "web"

SECRET_KEY = get("SECRET_KEY", "dev-only-change-this-secret")
HOST = get("HOST", "127.0.0.1")
PORT = int(get("PORT", "8000"))

# 待读队列参数（需求 D9）
EXPIRE_DAYS = int(get("EXPIRE_DAYS", "30"))
QUEUE_LIMIT = int(get("QUEUE_LIMIT", "100"))
# 分类评审触发（D8 / D15）
REVIEW_ARTICLES = int(get("REVIEW_ARTICLES", "100"))
REVIEW_WEEKS = int(get("REVIEW_WEEKS", "8"))
REVIEW_OTHER_RATIO = float(get("REVIEW_OTHER_RATIO", "0.15"))
# 周报（D10）：周五 20:00 生成，错峰发送，避开飞书整点限流
REPORT_WEEKDAY = int(get("REPORT_WEEKDAY", "4"))       # 0=Mon ... 4=Fri
REPORT_HOUR = int(get("REPORT_HOUR", "20"))
REPORT_MINUTE = int(get("REPORT_MINUTE", "0"))
SEND_JITTER_MINUTES = int(get("SEND_JITTER_MINUTES", "5"))

# 邮件：必须用 465/SSL 或 587/STARTTLS，不使用本机 MTA（云上 25 端口被限制）
SMTP_HOST = get("SMTP_HOST", "")
SMTP_PORT = int(get("SMTP_PORT", "465"))
SMTP_USER = get("SMTP_USER", "")
SMTP_PASSWORD = get("SMTP_PASSWORD", "")
SMTP_FROM = get("SMTP_FROM", "")
SMTP_USE_TLS = get("SMTP_USE_TLS", "ssl")  # ssl | starttls

# 模型：留空则使用本地规则降级模式（明确标注，不冒充 AI）
LLM_BASE_URL = get("LLM_BASE_URL", "https://api.deepseek.com")
LLM_API_KEY = get("LLM_API_KEY", "")
LLM_MODEL_ID = get("LLM_MODEL_ID", "deepseek-chat")
LLM_TIMEOUT = int(get("LLM_TIMEOUT", "45"))

# 抓取
FETCH_TIMEOUT = int(get("FETCH_TIMEOUT", "15"))
WORKER_POLL_SECONDS = int(get("WORKER_POLL_SECONDS", "20"))

PUBLIC_BASE_URL = get("PUBLIC_BASE_URL", f"http://{HOST}:{PORT}")
