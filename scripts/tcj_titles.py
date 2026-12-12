"""从第三方平台（广告门/foodtalks 等）抓取汤臣杰逊作品标题清单，作为补全枚举的种子。"""
from __future__ import annotations

import json
import re
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parents[1] / "data" / "tcj"
OUT.mkdir(parents=True, exist_ok=True)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

SOURCES = [
    ("adquan_info", "https://www.adquan.com/company/info/6850"),
    ("adquan_case", "https://www.adquan.com/company/case/6850"),
    ("foodtalks", "https://www.foodtalks.cn/news/source/15004"),
    ("foodtalks_case", "https://www.foodtalks.cn/news/53515"),
]

# 标题特征：含「汤臣杰逊」或以「品牌名|」开头并带【…】后缀
TITLE_PAT = re.compile(
    r'(?:汤臣杰逊[^\n<>]{0,60}?)?'
    r'[一-龥A-Za-z0-9&·\.\s]{2,30}[|｜][^\n<>]{6,60}'
    r'(?:【[^】]{2,12}】)?')


def extract_titles(html: str) -> list[str]:
    """从页面中提取文章标题。优先取带【】后缀的规范标题。"""
    out: list[str] = []
    # 1) 带【…】的完整标题
    for m in re.finditer(r'>([^<>\n]{6,70}【[^】]{2,12}】)\s*<', html):
        t = m.group(1).strip()
        if t and t not in out:
            out.append(t)
    # 2) 「汤臣杰逊x品牌名丨标题」
    for m in re.finditer(r'(汤臣杰逊\s*[xX×]\s*[^<>\n|｜]{1,20}[|｜][^<>\n]{4,50})', html):
        t = m.group(1).strip()
        if t and t not in out:
            out.append(t)
    return out


def main() -> int:
    titles: list[str] = []
    for name, url in SOURCES:
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
            r.encoding = r.apparent_encoding or "utf-8"
            ts = extract_titles(r.text)
            print(f"[{name}] http={r.status_code} len={len(r.text)} 提取 {len(ts)} 条标题")
            for t in ts:
                if t not in titles:
                    titles.append(t)
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ERR {type(exc).__name__}: {exc}")
    (OUT / "titles.json").write_text(json.dumps(titles, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
    print(f"\n合计唯一标题 {len(titles)} 条 -> {OUT / 'titles.json'}")
    for t in titles[:25]:
        print("  -", t)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
