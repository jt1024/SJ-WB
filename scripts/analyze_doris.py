"""合并两路采集数据，做分类统计与主题脉络分析。"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "doris"

# 主题分类词典（按刀姐doris 的实际内容体系归纳）
# 打分：标题命中权重 3，正文命中权重 1，避免泛词主导
THEMES = {
    "品牌战略与人战略": ["人群战略", "人群", "心智", "品牌大变天", "营销大变天", "品牌定位",
                    "原点人群", "锚定人群", "窄门", "宽门", "价值上探", "品牌势能",
                    "相对价值", "价值锚点", "品牌时刻", "消费者任务", "心智锚点",
                    "品牌资产", "差异化价值", "品类VS人群", "超级小心智", "新品类"],
    "内容与全域运营": ["内容", "全域", "种草", "小红书", "抖音", "快手", "天猫",
                "视频号", "私域", "达人", "KOC", "直播", "爆款", "超级小内容", "超级小渗透",
                "投放", "渠道", "电商", "流量", "广告", "内容策略", "全域营销"],
    "AI 与技术变革": ["AI", "人工智能", "智能体", "Agent", "GPT", "大模型", "算法",
                "提示词", "Prompt", "DeepSeek", "豆包", "瓴羊", "机器学习", "数智"],
    "组织与管理": ["组织", "团队", "CEO", "CMO", "创始人", "管理", "激励", "招聘",
              "人才", "高管", "战略咨询", "刀法", "组织力", "中层", "协作", "砍向"],
    "创业与个人成长": ["创业", "女性", "成长", "自我", "焦虑", "人生", "感悟", "职业",
                "身份", "中年危机", "生育", "妈妈", "内耗", "能量", "和解",
                "对话", "对谈", "专访", "自我接纳", "自由", "人生下半场"],
    "消费与品类洞察": ["新消费", "品类", "消费", "DTC", "国货", "美妆", "母婴",
                "食品", "茶饮", "白牌", "用户", "消费者", "护城河", "复利",
                "国潮", "新锐品牌", "线下", "门店", "涨价", "定价"],
    "出海与全球化": ["出海", "全球", "海外", "国际", "欧美", "东南亚", "跨境", "世界市场",
                "走向世界", "中国品牌"],
    "商业方法论与案例拆解": ["复盘", "拆解", "案例", "方法论", "底层逻辑", "新范式",
                   "五步", "模型", "打法", "增长飞轮", "生意", "商业", "底层"],
}

TYPE_HINTS = {
    "对谈/访谈": ["对谈", "对话", "访谈", "专访", "聊聊", "问答"],
    "复盘/感悟": ["复盘", "感悟", "memo", "条思考", "来信", "信", "年度"],
    "方法论/理论": ["方法论", "底层逻辑", "新范式", "理论", "模型", "战略", "五步", "心法"],
    "峰会/活动预告": ["预告", "议程", "峰会", "直播", "公开日", "报名"],
    "品牌案例拆解": ["拆解", "复盘", "案例", "如何", "怎么", "为什么", "？"],
}


def classify(title: str, body: str) -> tuple[str, str]:
    body_head = body[:4000]
    theme_scores = {}
    for k, ws in THEMES.items():
        s = sum(title.count(w) * 3 + body_head.count(w) for w in ws)
        theme_scores[k] = s
    theme = max(theme_scores, key=theme_scores.get) if theme_scores else "其他"
    if theme_scores.get(theme, 0) == 0:
        theme = "其他"
    tscore = {k: sum(title.count(w) for w in ws) for k, ws in TYPE_HINTS.items()}
    ttype = max(tscore, key=tscore.get) if max(tscore.values()) else "其他"
    return theme, ttype


def load() -> list[dict]:
    items = []
    for line in (OUT / "articles.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("chars", 0) > 400 and r.get("body"):
                items.append({"title": r["title"], "date": r["published_at"], "chars": r["chars"],
                              "url": r["url"], "src": "mp", "no": r.get("no"), "body": r["body"]})
    for line in (OUT / "netease.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("chars", 0) > 400 and r.get("body"):
                items.append({"title": r["title"], "date": r.get("published_at", ""), "chars": r["chars"],
                              "url": r["url"], "src": "netease", "no": None, "body": r["body"]})
    # 按标题去重（同一文章可能两个源都有）
    seen, out = set(), []
    for it in sorted(items, key=lambda x: (x["date"] or ""), reverse=True):
        key = re.sub(r"[\s｜|丨]", "", it["title"])[:40]
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def main() -> int:
    items = load()
    print(f"有效文章 {len(items)} 篇")
    themes, types = Counter(), Counter()
    for it in items:
        th, tp = classify(it["title"], it["body"])
        it["theme"], it["type"] = th, tp
        themes[th] += 1
        types[tp] += 1
    (OUT / "dataset.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")

    years = Counter((it["date"] or "????")[:4] for it in items)
    print("\n== 年份分布 ==")
    for y, n in sorted(years.items()):
        print(f"  {y}: {n}")
    print("\n== 主题分布 ==")
    for t, n in themes.most_common():
        print(f"  {t}: {n} ({n/len(items):.0%})")
    print("\n== 类型分布 ==")
    for t, n in types.most_common():
        print(f"  {t}: {n}")
    print(f"\n总字数 {sum(i['chars'] for i in items):,}，均篇 {sum(i['chars'] for i in items)//len(items):,}")
    print(f"数据集 -> {OUT / 'dataset.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
