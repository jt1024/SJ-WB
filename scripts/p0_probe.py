"""P0 抓取可行性实测：用生产解析器 app.plugins.sources 跑真实链接，校准 A/B/C 分级。

用法： python scripts/p0_probe.py
输出： 控制台表格 + data/p0_report.json
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.plugins.sources import parse_source  # noqa: E402

SAMPLES = [
    ("weixin", "http://mp.weixin.qq.com/s?__biz=MzAwNDE5NTkwNA==&mid=2247484257&idx=1&sn=042f762239b0290f81d66416c1a39155&chksm=9ac856fea71d682a3a86b815e70c1cdbb39bf3fc4cfecafc1e664427d183ee36f3f1c0226c0f"),
    ("weixin", "http://mp.weixin.qq.com/s?__biz=MzYzNzg4MTI5Ng==&mid=2247483905&idx=1&sn=3e86dac9b44f658e67e337b0c986d7a1&chksm=f12428f61ae9f6de82782b8e3fda5540f485519f8b837f35146ef3b6b0627e524e1b59d8c151"),
    ("toutiao", "https://www.toutiao.com/article/7703652871627178530/"),
    ("toutiao", "https://m.toutiao.com/article/7686748594451333673"),
    ("toutiao", "https://web.toutiao.com/article/7702380708778344987"),
    ("generic", "https://example.com/"),
    ("generic", "https://www.python.org/"),
    ("generic", "https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot"),
]

FIELDS = ("title", "author", "published_at", "body")


def main() -> int:
    rows = []
    for group, url in SAMPLES:
        t0 = time.time()
        try:
            r = parse_source(url, timeout=15)
        except Exception as exc:  # noqa: BLE001
            print(f"[ERR] {url} -> {type(exc).__name__}: {exc}")
            rows.append({"group": group, "url": url, "fatal": str(exc)})
            continue
        got = {f: bool(getattr(r, f, "")) for f in FIELDS}
        rows.append({
            "group": group, "url": url, "final_url": r.final_url,
            "platform": r.platform, "tier": r.tier, "adapter": r.adapter_code,
            "status": r.status, "http": r.http_status, "reason": r.reason,
            "title": r.title[:60], "author": r.author[:30],
            "published_at": r.published_at, "date_source": r.date_source,
            "date_precision": r.date_precision, "body_chars": len(r.body),
            "got": got, "elapsed": round(time.time() - t0, 2),
        })
        print(f"[{r.tier}/{r.status:7s}] {group:8s} http={r.http_status:<4} "
              f"body={len(r.body):>7}  title={'Y' if got['title'] else 'N'} "
              f"author={'Y' if got['author'] else 'N'} date={'Y' if got['published_at'] else 'N'} "
              f"({r.date_source or '-'})  adapter={r.adapter_code:<8} {r.reason}  {url[:70]}")

    ok = [x for x in rows if "fatal" not in x]
    usable = [x for x in ok if x["tier"] in ("A", "B")]
    print("\n===== P0 汇总 =====")
    print(f"样本 {len(rows)} 条；可提取正文（A/B 级）{len(usable)} 条，占 {len(usable)/max(len(rows),1):.0%}")
    for f in FIELDS:
        n = sum(1 for x in ok if x["got"][f])
        print(f"  {f:<14} 可获取 {n}/{len(ok)}  ({n/max(len(ok),1):.0%})")
    for g in ("weixin", "toutiao", "generic"):
        sub = [x for x in ok if x["group"] == g]
        if sub:
            good = sum(1 for x in sub if x["tier"] in ("A", "B"))
            dates = sum(1 for x in sub if x["got"]["published_at"])
            print(f"  {g:<8} 正文 {good}/{len(sub)}  日期 {dates}/{len(sub)}  "
                  f"分级={','.join(x['tier'] for x in sub)}")

    out = ROOT / "data" / "p0_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "total": len(rows),
            "body_ok": len(usable),
            "field_rates": {f: round(sum(1 for x in ok if x["got"][f]) / max(len(ok), 1), 3)
                            for f in FIELDS},
        },
        "rows": rows,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
