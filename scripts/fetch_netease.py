"""抓取网易号「刀姐doris」作者主页的 93 篇转载全文（覆盖 2024-07 之后的更新）。"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "doris"
ARTICLES = OUT / "netease.jsonl"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
MEDIA = "https://www.163.com/dy/media/T1662022298053.html"


def get(url: str) -> str:
    r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
    r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def extract_body(html: str) -> tuple[str, str]:
    """返回 (标题, 正文)。网易正文在 <div class="post_body"> 内。"""
    t = re.search(r'<h1[^>]*class="post_title"[^>]*>(.*?)</h1>', html, re.S)
    if not t:
        t = re.search(r'<title>(.*?)</title>', html, re.S)
    title = re.sub(r"<[^>]+>", "", t.group(1)).strip() if t else ""
    m = re.search(r'<div class="post_body">(.*?)</div>\s*<div class="post_statement', html, re.S)
    if not m:
        m = re.search(r'<div class="post_body">(.*)', html, re.S)
    body = m.group(1) if m else ""
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", body, flags=re.S)
    body = re.sub(r"<br\s*/?>", "\n", body)
    body = re.sub(r"</p>", "\n\n", body)
    body = re.sub(r"<[^>]+>", "", body)
    body = (body.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
            .replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'"))
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return title, body


def main() -> int:
    index = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    items = index["netease_all"]
    done = set()
    if ARTICLES.exists():
        for line in ARTICLES.read_text(encoding="utf-8").splitlines():
            if line.strip():
                done.add(json.loads(line)["url"])
    todo = [it for it in items if it["netease"] not in done]
    print(f"网易文章 {len(items)} 篇，已完成 {len(done)}，待抓 {len(todo)}")
    ok = 0
    mode = "a" if ARTICLES.exists() else "w"
    with ARTICLES.open(mode, encoding="utf-8") as fh:
        for i, it in enumerate(todo, 1):
            try:
                html = get(it["netease"])
                title, body = extract_body(html)
            except Exception as exc:  # noqa: BLE001
                print(f"  [{i}/{len(todo)}] EXC {type(exc).__name__}: {exc}")
                continue
            m = re.search(r'<span class="time">([^<]+)</span>', html)
            rec = {"title": title or it["title"], "url": it["netease"], "source": "netease",
                   "published_at": m.group(1).strip() if m else "",
                   "chars": len(body), "body": body}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            ok += 1
            print(f"  [{i}/{len(todo)}] {len(body):>6}字 {rec['published_at'][:10]} | {rec['title'][:40]}")
            time.sleep(0.6)
    print(f"\n完成 {ok} 篇 -> {ARTICLES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
