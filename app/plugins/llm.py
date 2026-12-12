"""模型注册表 + 协议适配 + 输出 schema 校验 + 降级。

- 模型不限于三家：后台可新增任意条目（protocol / base_url / model_id / 密钥 / capabilities）
- 不假设都兼容 OpenAI 格式；能力不满足时降级为纯文本解析
- 所有模型输出统一过 schema 校验，不合法则重试或标「待重算」，绝不入库脏数据
- 未配置密钥时走 local_rules 降级，并在 ai_mode 里明确标注，不冒充 AI 输出
"""
from __future__ import annotations

import json
import re
from typing import Any

import requests

from .. import config, db

PROMPT_VERSION = "analysis-v1"
REQUIRED_FIELDS = ("one_line_verdict", "summary", "interpretation", "worth_reading",
                   "read_minutes", "category_code", "suggested_category", "tags", "usage_tag")
VALID_USAGE = {"", "todo", "reference", "outdated", "doubt"}

CATEGORY_KEYWORDS = [
    ("policy_regulation", ("政策", "法规", "监管", "条例", "通知", "标准", "部委", "国务院")),
    ("data_report", ("报告", "白皮书", "榜单", "数据", "统计", "调研", "研究显示", "指数")),
    ("company", ("公司", "企业", "财报", "融资", "并购", "上市", "营收", "CEO", "创始人")),
    ("product_tech", ("发布", "产品", "技术", "模型", "算法", "开源", "芯片", "论文", "工具")),
    ("people", ("访谈", "专访", "对话", "人物", "他说", "教授")),
    ("opinion", ("认为", "观点", "评论", "应该", "争议", "反驳", "笔者")),
    ("practice", ("实践", "复盘", "方法论", "怎么做", "落地", "经验", "教程")),
    ("industry", ("行业", "赛道", "产业链", "格局", "趋势", "市场", "竞争")),
    ("macro_market", ("宏观", "GDP", "通胀", "利率", "汇率", "央行", "资本市场", "A股")),
]

SYSTEM_PROMPT = """你是一个资讯分析助手。只依据用户提供的原文内容输出结构化 JSON，不得编造事实、作者或日期。
字段：
- one_line_verdict: 一句话结论（不超过 40 字）
- summary: 摘要（不超过 150 字）
- interpretation: 智能解读：这条资讯值得关注的原因、适用读者、与常识的出入（不超过 150 字）
- worth_reading: 整数 0/1，是否值得读全文
- read_minutes: 整数，全文预计阅读分钟数
- category_code: 从给定分类 code 中选一个，以原文主体为准
- suggested_category: 若给定分类都不合适，提议一个新类目名；否则空字符串
- tags: 2-5 个关键词字符串数组
- usage_tag: todo / reference / outdated / doubt 之一
只输出 JSON，不要输出解释文字。"""


def active_model() -> dict | None:
    return db.one("SELECT * FROM model_registry WHERE enabled=1 AND protocol!='local' ORDER BY rowid LIMIT 1")


def valid_categories() -> set[str]:
    return {r["code"] for r in db.query("SELECT code FROM categories WHERE active=1")}


def validate_output(obj: Any) -> tuple[dict | None, str]:
    if not isinstance(obj, dict):
        return None, "输出不是 JSON 对象"
    missing = [k for k in REQUIRED_FIELDS if k not in obj]
    if missing:
        return None, f"缺少字段: {','.join(missing)}"
    if obj.get("category_code") not in valid_categories():
        return None, "category_code 不在受控枚举内"
    if obj.get("usage_tag") not in VALID_USAGE:
        return None, "usage_tag 不在受控枚举内"
    out = dict(obj)
    out["worth_reading"] = 1 if str(obj["worth_reading"]) in ("1", "true", "True", "是") else 0
    try:
        out["read_minutes"] = max(1, min(180, int(obj["read_minutes"])))
    except (ValueError, TypeError):
        out["read_minutes"] = 3
    if not isinstance(out["tags"], list):
        out["tags"] = []
    out["tags"] = [str(t)[:30] for t in out["tags"][:5]]
    for k in ("one_line_verdict", "summary", "interpretation", "suggested_category"):
        out[k] = str(out.get(k) or "")[:600]
    return out, ""


def _extract_json(text: str) -> Any:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.M)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            return json.loads(m.group(0))
        raise


def _call_openai_compatible(model: dict, title: str, body: str, categories: list[str], api_key: str) -> Any:
    base = (model["base_url"] or "").rstrip("/")
    url = base + "/chat/completions"
    payload = {
        "model": model["model_id"],
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"可选分类 code: {', '.join(categories)}\n"
                f"标题：{title}\n\n原文（截断）：\n{body[:6000]}"
            )},
        ],
        "temperature": 0.2,
        "stream": False,
    }
    caps = json.loads(model["capabilities"] or "{}")
    if caps.get("json_mode"):
        payload["response_format"] = {"type": "json_object"}
    # DeepSeek V4.1 Flash 默认开启思考模式，会先吐推理再给 JSON，既贵又干扰结构化解析；
    # 用 chat_template_kwargs 显式关闭。仅当能力声明里显式给出该键时才下发，避免对其它兼容服务发未知参数。
    if "enable_thinking" in caps:
        payload["chat_template_kwargs"] = {"enable_thinking": bool(caps["enable_thinking"])}
    r = requests.post(url, json=payload, timeout=config.LLM_TIMEOUT,
                      headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    r.raise_for_status()
    data = r.json()
    return _extract_json(data["choices"][0]["message"]["content"])


def local_degrade(title: str, body: str) -> dict:
    """规则降级：只用原文已有句子，不编造事实；明确返回 ai_mode=degraded。"""
    # 去掉图片/列表/引用标记与署名行，摘要只取正文句子（快照 v2 为语义化段落）
    plain = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
    lines = [re.sub(r"^(?:#{1,6}|>|[-*])\s*", "", ln.strip())
             for ln in plain.splitlines() if ln.strip()]
    lines = [ln for ln in lines
             if not re.match(r"^(?:来源|作者|编辑|责编|校对|排版|图片来源|原文链接)\s*[:：]", ln)]
    clean = re.sub(r"\s+", " ", " ".join(lines)).strip()
    sentences = [s.strip() for s in re.split(r"(?<=[。！？!?；;])", clean) if len(s.strip()) > 8]
    first = sentences[0][:60] if sentences else (title or "暂无正文")
    summary = "".join(sentences[:3])[:150] or (title or "正文待补全")
    low = (clean or body).lower()
    category, best_score = "other", 0
    for code, words in CATEGORY_KEYWORDS:
        score = sum(1 for w in words if w.lower() in low)
        if score > best_score:
            category, best_score = code, score
    tags = []
    for _, words in CATEGORY_KEYWORDS:
        for w in words:
            if w in clean and w not in tags:
                tags.append(w)
        if len(tags) >= 4:
            break
    return {
        "one_line_verdict": first[:40],
        "summary": summary,
        "interpretation": "【本地规则降级】未配置可用模型，摘要取原文前几句，分类由关键词判定；配置模型并手动重算可获得完整智能解读。",
        "worth_reading": 1 if len(clean) > 500 else 0,
        "read_minutes": max(1, min(180, len(clean) // 400)),
        "category_code": category,
        "suggested_category": "",
        "tags": tags[:4],
        "usage_tag": "reference",
    }


def analyze(title: str, body: str) -> dict:
    """返回 {data: 校验后的结果, ai_mode, provider_code, model_id, needs_recompute}。"""
    model = active_model()
    if not model:
        return {"data": local_degrade(title, body), "ai_mode": "degraded",
                "provider_code": "local_rules", "model_id": "local-rules-v1",
                "needs_recompute": 0, "note": "未配置可用模型，已走本地规则降级"}

    ref = str(model["api_key_ref"] or "")
    if ref.startswith("enc:"):
        from .push import decrypt_config
        api_key = decrypt_config(ref[4:])
    elif ref.startswith("env:"):
        api_key = config.get(ref[4:], "")
    else:
        api_key = ref
    categories = sorted(valid_categories())
    last_error = ""
    for attempt in range(2):
        try:
            raw = _call_openai_compatible(model, title, body, categories, api_key)
            data, err = validate_output(raw)
            if data:
                return {"data": data, "ai_mode": "model", "provider_code": model["provider_code"],
                        "model_id": model["model_id"], "needs_recompute": 0, "note": ""}
            last_error = err
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {str(exc)[:160]}"
    # 输出结构不合法 / 调用失败：不入库 AI 脏数据，用规则结果占位并标记待重算
    return {"data": local_degrade(title, body), "ai_mode": "degraded",
            "provider_code": model["provider_code"], "model_id": model["model_id"],
            "needs_recompute": 1, "note": f"模型输出未通过校验或调用失败（{last_error}），已标待重算"}
