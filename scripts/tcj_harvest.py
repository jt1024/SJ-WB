"""汤臣杰逊：从转载平台（10100/adquan/foodtalks）批量收割内嵌 mp 链接。

每个转载文章页都内嵌 10~20 条指向公众号原文的链接，是高密度种子源。
输出：data/tcj/links.json（去重后的 mp URL 列表）
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parents[1] / "data" / "tcj"
OUT.mkdir(parents=True, exist_ok=True)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# 已知该号在转载平台上的文章页
SEED_PAGES = [
    "https://www.10100.com/article/74987477",
    "https://www.10100.com/article/75393489",
    "https://www.10100.com/article/74987805",
    "https://www.10100.com/article/74987802",
    "https://www.10100.com/article/988395373",
    "https://www.10100.com/article/150095388",
    "https://www.10100.com/article/2674702",
    "https://www.10100.com/article/990008626",
    "https://www.10100.com/article/991326836",
    "https://www.10100.com/article/991326818",
    "https://www.10100.com/article/989420248",
    "https://www.10100.com/article/988711678",
    "https://www.10100.com/article/991326820",
    "https://www.10100.com/article/988454497",
    "https://www.10100.com/article/157527299",
    "https://m.adquan.com/detail/2-322804",
    "https://www.foodtalks.cn/news/53515",
    "https://www.foodtalks.cn/news/source/15004",
]

# 运行时追加：10100 搜索抓到的全部文章页
_extra = OUT / "10100_pages.json"
if _extra.exists():
    SEED_PAGES.extend(json.loads(_extra.read_text(encoding="utf-8")))

WX_RE = re.compile(r"https?://mp\.weixin\.qq\.com/s\?[^\"'<>\\ ]+")
ART_RE = re.compile(r"https?://(?:www|m)\.10100\.com/article/(\d+)")
MP_ART_RE = re.compile(r"/mp\.weixin\.qq\.com/s\?[^#\"']*#rd")
BIZ_RE = re.compile(r"__biz=([A-Za-z0-9%2B/=]{10,30})")


def clean(u: str) -> str:
    u = u.replace("&amp;", "&").replace("&#38;", "&").replace("\\/", "/")
    u = u.split("#")[0]
    return u.rstrip("?&\\")


def main() -> int:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})

    wx: set[str] = set()
    pages: set[str] = set()
    bizs: set[str] = set()
    queue = list(SEED_PAGES)
    seen_pages: set[str] = set()

    while queue:
        url = queue.pop(0)
        if url in seen_pages:
            continue
        seen_pages.add(url)
        try:
            r = s.get(url, timeout=25)
            r.encoding = r.apparent_encoding or "utf-8"
            t = r.text
        except Exception as exc:  # noqa: BLE001
            print(f"  ERR {type(exc).__name__}: {url[:60]}")
            continue
        found = {clean(u) for u in WX_RE.findall(t)}
        wx |= found
        bizs |= set(BIZ_RE.findall(t))
        newpages = {f"https://www.10100.com/article/{i}" for i in ART_RE.findall(t)}
        newpages |= {f"https://m.adquan.com/detail/{d}" for d in
                     re.findall(r"/detail/(\d+-\d+)", t)}
        pages |= newpages
        print(f"  [{len(seen_pages)}] {url[:58]} -> wx+{len(found)} pages+{len(newpages)}")
        for p in newpages:
            if p not in seen_pages:
                queue.append(p)
        time.sleep(0.5)
        if len(seen_pages) > 200:
            break

    (OUT / "links.json").write_text(json.dumps(sorted(wx), ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    print(f"\nmp 链接 {len(wx)} 条，biz: {sorted(bizs)}")
    print(f"转载页 {len(seen_pages)} 个 -> {OUT / 'links.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
