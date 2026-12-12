"""从 data/tcj/articles.jsonl 生成汤臣杰逊文章库 HTML + CSV 索引。"""
from __future__ import annotations

import csv
import html
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "tcj"
HTML_OUT = OUT / "汤臣杰逊文章库.html"
CSV_OUT = OUT / "汤臣杰逊文章索引.csv"

TEMPLATE = Path(__file__).resolve().parent / "_reader_template.html"


def classify(title: str, body: str) -> tuple[str, str]:
    """（主题, 形态）分类。"""
    text = title + " " + body[:3000]
    themes = {
        "品牌战略咨询": ["品牌战略", "战略咨询", "品类战略", "品牌定位", "价值锚点", "品牌超级体系",
                   "品牌力", "品牌升级", "心智", "认知", "品类话语权", "品牌策略", "战略大单品",
                   "超级单品", "品牌资产"],
        "品牌新视觉": ["新视觉", "视觉", "VI", "包装", "符号", "标志", "色彩", "字体", "超级符号",
                  "形象设计", "插画", "IP形象", "设计"],
        "产品与爆品": ["爆品", "大单品", "产品", "爆款", "产品矩阵", "卖点", "系列", "单品"],
        "营销与内容": ["种草", "内容", "投放", "达人", "KOL", "KOC", "小红书", "抖音", "直播",
                 "全域", "私域", "追剧", "广告", "营销"],
        "理论与方法论": ["方法论", "底层逻辑", "认知方法论", "增长", "模型", "体系", "法则",
                  "战略思维", "商业逻辑", "超级体系"],
        "行业与研究": ["研究院", "行业", "洞察", "调研", "数据", "白皮书", "报告", "研究"],
    }
    ts = {k: sum(text.count(w) for w in ws) for k, ws in themes.items()}
    theme = max(ts, key=ts.get) if max(ts.values()) else "其他"

    types = {
        "品牌案例拆解": ["x", "X", "×", "丨", "|"],
        "研究院深度": ["研究院", "10000字", "12000字", "深度", "方法论", "万字"],
        "行业洞察": ["行业", "趋势", "赛道", "市场", "观察", "解析", "拆解"],
        "活动/课程": ["峰会", "大会", "课程", "公开日", "预告", "战报", "讲座"],
        "理论/研究": ["理论", "认知", "模型", "研究"],
    }
    tt = {k: sum(title.count(w) for w in ws) for k, ws in types.items()}
    ttype = max(tt, key=tt.get) if max(tt.values()) else "其他"
    return theme, ttype


def main() -> int:
    recs = [json.loads(l) for l in (OUT / "articles.jsonl").read_text(encoding="utf-8").splitlines()
            if l.strip()]
    items = []
    for r in recs:
        if r.get("tier") == "C" or not r.get("body"):
            continue
        theme, ttype = classify(r["title"], r["body"])
        items.append({"title": r["title"], "date": r["published_at"], "chars": r["chars"],
                      "url": r["url"], "biz": r["biz"], "theme": theme, "type": ttype,
                      "body": re.sub(r"[ \t]+", " ", r["body"]).strip()})
    items.sort(key=lambda x: (x.get("date") or ""), reverse=True)

    years = sorted({(i.get("date") or "????")[:4] for i in items}, reverse=True)
    themes = Counter(i["theme"] for i in items)
    types = Counter(i["type"] for i in items)

    compact = [{"t": i["title"], "d": (i.get("date") or "")[:10], "n": i["chars"],
                 "u": i["url"], "g": i["theme"], "p": i["type"], "b": i["body"]} for i in items]
    payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    total = sum(i["chars"] for i in items)
    span = f"{(items[-1].get('date') or '????')[:4]}-{(items[0].get('date') or '????')[:4]}"

    page = (TEMPLATE.read_text(encoding="utf-8")
            .replace("__TITLE__", "汤臣杰逊品牌新策略 文章库")
            .replace("__SUB__", html.escape(
                f"{len(items)} 篇 · {total:,} 字 · 覆盖 {span} · "
                f"公众号原文（主号「汤臣杰逊品牌新策略」+ 研究院号「汤臣战略研究院」）"))
            .replace("__PAYLOAD__", payload)
            .replace("__YEAR_OPTS__", "".join(f'<option value="{y}">{y}</option>' for y in years))
            .replace("__THEME_OPTS__", "".join(
                f'<option value="{html.escape(t)}">{html.escape(t)}（{n}）</option>'
                for t, n in themes.most_common()))
            .replace("__TYPE_OPTS__", "".join(
                f'<option value="{html.escape(t)}">{html.escape(t)}（{n}）</option>'
                for t, n in types.most_common()))
            .replace("__SRC_OPTS__", '<option value="mp">公众号原文</option>'))
    HTML_OUT.write_text(page, encoding="utf-8")

    with CSV_OUT.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["序号", "标题", "日期", "主题", "形态", "字数", "原文链接"])
        for i, a in enumerate(items, 1):
            w.writerow([i, a["title"], (a.get("date") or "")[:19], a["theme"], a["type"],
                        a["chars"], a["url"]])

    print(f"HTML 文章库 -> {HTML_OUT}  ({HTML_OUT.stat().st_size/1024/1024:.1f} MB)")
    print(f"CSV 索引    -> {CSV_OUT}  ({len(items)} 行)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
