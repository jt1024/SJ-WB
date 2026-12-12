"""生成自包含的本地文章库 HTML（可搜索/筛选/展开正文），并导出 CSV 索引。"""
from __future__ import annotations

import csv
import html
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "doris"
HTML_OUT = OUT / "刀姐doris文章库.html"
CSV_OUT = OUT / "刀姐doris文章索引.csv"

TEMPLATE = (Path(__file__).resolve().parent / "_reader_template.html").read_text(encoding="utf-8")


def build() -> None:
    items = json.loads((OUT / "dataset.json").read_text(encoding="utf-8"))
    items.sort(key=lambda x: (x.get("date") or ""), reverse=True)

    years = sorted({(i.get("date") or "????")[:4] for i in items}, reverse=True)
    themes = Counter(i.get("theme", "其他") for i in items)
    types = Counter(i.get("type", "其他") for i in items)

    compact = []
    for i in items:
        body = re.sub(r"[ \t]+", " ", i.get("body", "")).strip()
        compact.append({
            "t": i.get("title", ""),
            "d": (i.get("date") or "")[:10],
            "n": i.get("chars", 0),
            "u": i.get("url", ""),
            "s": i.get("src", ""),
            "g": i.get("theme", "其他"),
            "p": i.get("type", "其他"),
            "b": body,
        })
    payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))

    total_chars = sum(i.get("chars", 0) for i in items)
    span = f"{(items[-1].get('date') or '????')[:4]}-{(items[0].get('date') or '????')[:4]}"
    sub = (f"{len(items)} 篇 · {total_chars:,} 字 · 覆盖 {span} · "
           f"公众号原文 + 网易号官方转载同步号")

    page = (TEMPLATE
            .replace("__SUB__", html.escape(sub))
            .replace("__PAYLOAD__", payload)
            .replace("__YEAR_OPTS__", "".join(f'<option value="{y}">{y}</option>' for y in years))
            .replace("__THEME_OPTS__", "".join(
                f'<option value="{html.escape(t)}">{html.escape(t)}（{n}）</option>'
                for t, n in themes.most_common()))
            .replace("__TYPE_OPTS__", "".join(
                f'<option value="{html.escape(t)}">{html.escape(t)}（{n}）</option>'
                for t, n in types.most_common())))
    HTML_OUT.write_text(page, encoding="utf-8")

    with CSV_OUT.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["序号", "标题", "日期", "主题", "形态", "字数", "来源", "原文链接"])
        for i, a in enumerate(items, 1):
            w.writerow([i, a.get("title", ""), (a.get("date") or "")[:19], a.get("theme", ""),
                        a.get("type", ""), a.get("chars", 0),
                        "公众号原文" if a.get("src") == "mp" else "网易转载", a.get("url", "")])

    print(f"HTML 文章库 -> {HTML_OUT}  ({HTML_OUT.stat().st_size/1024/1024:.1f} MB)")
    print(f"CSV 索引    -> {CSV_OUT}  ({len(items)} 行)")


if __name__ == "__main__":
    build()
