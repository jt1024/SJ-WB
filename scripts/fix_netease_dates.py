"""回填网易文章的发布时间（data-publishtime 属性）。"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parents[1] / "data" / "doris"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
PAT = re.compile(r'data-publishtime="([^"]+)"')


def main() -> int:
    path = OUT / "netease.jsonl"
    recs = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    fixed = 0
    for i, r in enumerate(recs, 1):
        if r.get("published_at"):
            continue
        try:
            html = requests.get(r["url"], headers={"User-Agent": UA}, timeout=25).text
            m = PAT.search(html)
            if m:
                r["published_at"] = m.group(1).strip()
                fixed += 1
        except Exception as exc:  # noqa: BLE001
            print(f"  [{i}] EXC {type(exc).__name__}")
        if i % 20 == 0:
            print(f"  {i}/{len(recs)}")
        time.sleep(0.3)
    with path.open("w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"回填 {fixed}/{len(recs)} 篇日期")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
