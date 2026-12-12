"""刀姐doris 公众号文章采集器。

数据源：
  A. 「原创文章合集」文章正文内嵌 285 条带完整 __biz/mid/sn/chksm 的链接（权威、可直读）
  B. 网易号作者主页 T1662022298053（补充 2024-07 之后的更新）

输出：data/doris/articles.json（原文快照）
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.plugins.sources import parse_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "doris"
COLLECTION_URL = ("http://mp.weixin.qq.com/s?__biz=MzkwNTQxNjk5OA==&mid=2247486397&idx=1"
                  "&sn=f40ffbaef275cb3a8fcd3152fd4ae4c7"
                  "&chksm=c1f4f3ff72f122bd2a6928d47bce6c40848e1114b944f3744c4f3894cc3be4eebf255c1065cf")
NETEASE_MEDIA = "https://www.163.com/dy/media/T1662022298053.html"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def norm(href: str) -> str:
    return (href.replace("&amp;", "&").replace("&#38;", "&")
            .replace("&quot;", "").strip())


def from_collection() -> list[dict]:
    """解析合集文章：标题 + 链接 + 日期。"""
    print("[1/3] 抓取合集文章 …")
    r = parse_source(COLLECTION_URL, timeout=30)
    if r.tier == "C":
        print("  !! 合集抓取失败:", r.reason)
        return []
    html = r.body_html
    # 每个条目：<span>序号</span> <a href="链接">标题</a> ... 账号 ... 时间
    pat = re.compile(
        r'(?P<num>\d{2,4})\s*</span>\s*<a[^>]*href="(?P<href>[^"]*mp\.weixin\.qq\.com[^"]*)"[^>]*>(?P<title>.*?)</a>',
        re.S)
    out = []
    for m in pat.finditer(html):
        title = re.sub(r"<[^>]+>", "", m.group("title"))
        title = re.sub(r"\s+", " ", title).strip()
        if not title:
            continue
        out.append({"no": int(m.group("num")), "title": title, "url": norm(m.group("href"))})
    print(f"  提取 {len(out)} 条链接")
    return out


def from_netease() -> list[dict]:
    """网易号作者主页：补充 2024-07 之后的文章标题（无 mp 链接，仅标题+日期）。"""
    print("[2/3] 抓取网易号主页 …")
    import requests
    try:
        r = requests.get(NETEASE_MEDIA, headers={"User-Agent": UA}, timeout=25)
        t = r.text
    except Exception as exc:  # noqa: BLE001
        print("  !! 网易抓取失败:", type(exc).__name__)
        return []
    # 页面内每条：标题 + 时间 + /dy/article/XXX.html
    items = []
    for m in re.finditer(
            r'<a href="(?P<url>https://www\.163\.com/dy/article/[A-Z0-9]+\.html)[^"]*"[^>]*class="title"[^>]*>'
            r'(?P<title>[^<]{2,160})</a>', t):
        title = m.group("title").strip()
        if len(title) < 4:
            continue
        items.append({"title": title, "netease": m.group("url")})
    # 去重保序
    seen, uniq = set(), []
    for it in items:
        if it["title"] in seen:
            continue
        seen.add(it["title"])
        uniq.append(it)
    print(f"  提取 {len(uniq)} 条标题")
    return uniq


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    items = from_collection()
    net = from_netease()

    # 用合集标题匹配网易标题，标记哪些是合集之外的新文章
    coll_titles = {it["title"].replace("刀姐doris", "").strip() for it in items}
    newer = []
    for it in net:
        t = it["title"].strip()
        if any(t in c or c in t for c in coll_titles):
            continue
        newer.append(it)
    print(f"  合集未覆盖的网易文章：{len(newer)} 条")

    payload = {"collection": items, "netease_all": net, "netease_newer": newer}
    (OUT / "index.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
    print(f"[3/3] 索引已保存 -> {OUT / 'index.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
