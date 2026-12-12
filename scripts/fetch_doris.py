"""批量抓取刀姐doris 公众号文章正文，落盘为 JSON。"""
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
ARTICLES = OUT / "articles.jsonl"


def clean(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\(([^)]*)\)", r"[图片]", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def main() -> int:
    index = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    items = index["collection"]
    only = set(int(x) for x in sys.argv[1:]) if len(sys.argv) > 1 else None

    done = set()
    if ARTICLES.exists():
        for line in ARTICLES.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done.add(rec.get("no"))

    todo = [it for it in items if it["no"] not in done and (only is None or it["no"] in only)]
    print(f"总 {len(items)} 篇，已完成 {len(done)} 篇，本次待抓 {len(todo)} 篇", flush=True)

    mode = "a" if ARTICLES.exists() else "w"
    ok = fail = 0
    with ARTICLES.open(mode, encoding="utf-8") as fh:
        for i, it in enumerate(todo, 1):
            no, url = it["no"], it["url"]
            if no in done:
                continue
            try:
                r = parse_source(url, timeout=25)
            except Exception as exc:  # noqa: BLE001
                print(f"  [{i}/{len(todo)}] #{no} EXC {type(exc).__name__}: {exc}")
                fail += 1
                continue
            rec = {"no": no, "url": url, "title": r.title or it["title"],
                   "author": r.author, "published_at": r.published_at,
                   "date_source": r.date_source, "tier": r.tier, "status": r.status,
                   "chars": len(r.body), "body": clean(r.body), "reason": r.reason}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            if r.tier == "C" or not r.body:
                fail += 1
                print(f"  [{i}/{len(todo)}] #{no} C级 {r.reason[:40]} | {it['title'][:30]}")
            else:
                ok += 1
                print(f"  [{i}/{len(todo)}] #{no} OK {len(r.body):>6}字 {r.published_at[:10]} | {it['title'][:34]}")
            time.sleep(0.8)
    print(f"\n完成：成功 {ok}，失败 {fail}，累计 {len(done) + ok}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
