"""汤臣杰逊品牌新策略：递归枚举 + 全量抓取。

策略：公众号文章内常带「点击图片跳转文章」链接（同一 biz 的其它文章）。
以种子文章为起点，广度优先展开链接图，覆盖全号文章。

已知 biz：
  MjM5MzI0MjU4Mg==  汤臣杰逊品牌新策略（主号）
  MzU5MzU4MzkwMw==  汤臣战略研究院（研究院号，内容多指向主号）
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.plugins.sources import parse_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "tcj"
OUT.mkdir(parents=True, exist_ok=True)

MAIN_BIZ = "MjM5MzI0MjU4Mg=="
# (biz, mid, sn, chksm) —— 种子来自：搜索结果、年度合集、案例文章
SEEDS = [
    # --- 主号：品牌案例 ---
    ("MjM5MzI0MjU4Mg==", "2650104944", "e78e24ad53863e47505baa334dad9b46",
     "bfb2229e527bf3443b6eb6af11872d873a4780b3b163181554de552994ade475c505055fb124"),
    ("MjM5MzI0MjU4Mg==", "2650105977", "464fcf7b4cf003f5c9687d2635d473c3",
     "bf9a21d8a665f316a2df9a9f6316e1b8125ca52770f17839186c9699eb5992422d559b462325"),
    ("MjM5MzI0MjU4Mg==", "2650105272", "b93baf1ec19c2f5881924352618a1acd",
     "bf7a67c84760df2f1a4fd78efaf14c0e953b89fbbc443ea6e3b9bd39c2de582d0830f79b1cf4"),
    ("MjM5MzI0MjU4Mg==", "2650067053", "4a61eaceda309c6f8bde390ab87c3cda",
     "bf94f783d387423ad4977ea7115636cef67905950c79c4d5843a214cb27d3e805f81bb4c4bc9"),
    ("MjM5MzI0MjU4Mg==", "2650107843", "00f65a58364b7c0ef1cd29815ce00331",
     "bf97c10fca3adb7c8b8c7ed56be81cfe54b51df4238920f23c592b375976afe4bb2a144583c3"),
    # --- 研究院号：年度合集 / 理论文章 ---
    ("MzU5MzU4MzkwMw==", "2247495417", "a03fae2454f0c9412c06424095948f91",
     "ff18500fa1c0137ba2a4ff88a32db625e45aef90fe1c2bd55668d7543c9c082e5a9089714e29"),
    ("MzU5MzU4MzkwMw==", "2247497984", "b40eaddd8dd921042a6a4cce309507a6",
     "ff058e446982d4321912422ac6d3e4adb8a6eb38b12c5759553a0cb6a316fc65258ca7fdfe27"),
    ("MzU5MzU4MzkwMw==", "2247634978", "9c08e1c49efbc71f6aa10c6f66594040",
     "cf3e938076932cfee082c2d2a6d444abfc6887f7f10d0f497c49f96045c63ce034e067bd4548"),
    ("MzU5MzU4MzkwMw==", "2247659116", "5311ceffda08d2e94477ed5268576128",
     "cfefab29f20f7abfab218e38c69b01120806f8ec8af209c1a08d2dcef4e8a9eb9ed2fea413c5"),
    # --- 搜索补充种子 ---
    ("MjM5MzI0MjU4Mg==", "2650106067", "b6ec6fb7f6aa3f3956871fa643225e01",
     "bf798296c8357bfc9d43c402d0a49022df7d7ac6fb145991e1706d97ad5a21fe1149d5e824c7"),
    ("MjM5MzI0MjU4Mg==", "2650106957", "6381396a217bdc267c893ec04064ccf3",
     "bf0af13b4a02bdc50ee044e9be150bf58fc4ccd0d7ea5798efed51b1c5c10351bd7348653762"),
    ("MjM5MzI0MjU4Mg==", "2650105627", "e0a1c38b8d2301fd27e0b06e2efad851",
     "bffc44e923773acf77c5207699dd3322150cfd5d74a51589575d8f903ad6568dbdf65e9a3108"),
    ("MjM5MzI0MjU4Mg==", "2650104865", "c1b55fc462a015ec3cc22c7334bf1922",
     "bfe85b4b2ba6d7a34eb0431ddbc38dc6a7f63f57b8366f2d6af26c76c30c102eee2f2b9e01cc"),
    ("MjM5MzI0MjU4Mg==", "2650091219", "8356d8b1fef58366cc5fcc2c11a61cfd",
     "be9b826a89ec0b7c6db818a7cb007da59145af445ff2168766cfd143a2d0347400e0f917479f"),
    ("MjM5MzI0MjU4Mg==", "2650094117", "a9fb8bd45b801a24587a70a6316f9ebf",
     "be9b969c89ec1f8a577135ab81a5705b99771816335034acd0c048e0bed36d1d520b212594ea"),
    ("MjM5MzI0MjU4Mg==", "2650067584", "9e10f18cef53d6a5378de7ce0cbfd93c",
     "bfe0dd2724eb112c3aaf5cac1dbca77478cba545eabdf505a3edc7b04ca2398420d7c9a2aac2"),
    ("MzU5MzU4MzkwMw==", "2247492553", "bd1a82dbb45182bc3dd092487363a0d4",
     "ff1314c28ae7d0c85d45c271bcd7d39a6667bcc4334d39710b61e464875efba7ed91bc60a187"),
]

LINK_RE = re.compile(r'href="([^"]*mp\.weixin\.qq\.com[^"]*)"')
UA_MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 外部种子（转载平台收割的链接），由 main() 填充
queue_seeds: list[tuple[str, str]] = []


def norm_url(href: str) -> str:
    """还原内嵌链接：去掉 #fragment 与 scene 参数，保留 mid/sn/chksm。"""
    u = href.replace("&amp;", "&").replace("&#38;", "&").strip()
    u = u.split("#")[0]
    u = re.sub(r"[?&]scene=\d+", "", u)
    u = re.sub(r"[?&]$", "", u)
    return u


def fetch_article(url: str, tries: int = 3):
    """带移动端 UA 的抓取。微信风控对桌面 UA 更敏感，移动端更易通过。"""
    import requests
    from bs4 import BeautifulSoup
    from app.plugins.sources import _clean, structured_fields, ADAPTERS, detect_platform
    from app.plugins.sources import html_to_text, generic_body, ParseResult

    last = None
    for attempt in range(tries):
        try:
            r = requests.get(url, headers={"User-Agent": UA_MOBILE,
                                          "Accept-Language": "zh-CN,zh;q=0.9",
                                          "Referer": "https://mp.weixin.qq.com/"},
                             timeout=25)
            html = r.text
            if "环境异常" in html or "请在微信客户端打开" in html:
                last = ParseResult(url=url, reason="风控拦截")
                time.sleep(1.5 + attempt)
                continue
            soup = _clean(BeautifulSoup(html, "lxml"))
            body = body_html = ""
            node = soup.select_one("#js_content")
            if node:
                for img in node.find_all("img"):
                    if img.get("data-src") and not img.get("src"):
                        img["src"] = img["data-src"]
                body, body_html = html_to_text(node), str(node)
            if len(body) >= 120:
                base = structured_fields(soup, html)
                title = base.get("title", "")
                node2 = soup.select_one("#activity-name") or soup.select_one("h1.rich_media_title")
                if node2:
                    title = node2.get_text(" ", strip=True)
                published, source = "", ""
                for pat in (r'var\s+ct\s*=\s*["\'](\d{10})',
                            r'"publish_time"\s*:\s*["\']?(\d{10})',
                            r'id="publish_time"[^>]*>([^<]+)<'):
                    mm = re.search(pat, html)
                    if mm:
                        from app.plugins.sources import parse_date
                        d, p = parse_date(mm.group(1))
                        if d:
                            published, source = d, "script"
                            break
                author = ""
                n3 = soup.select_one("#js_name") or soup.select_one(".rich_media_meta_nickname")
                if n3:
                    author = n3.get_text(" ", strip=True)
                return {"url": url, "title": title, "author": author,
                        "published_at": published, "date_source": source,
                        "body": body, "body_html": body_html, "tier": "A", "status": "ok",
                        "reason": ""}
            last = ParseResult(url=url, reason=f"正文过短({len(body)}字)")
            time.sleep(1.0)
        except Exception as exc:  # noqa: BLE001
            last = ParseResult(url=url, reason=f"{type(exc).__name__}: {exc}")
            time.sleep(1.0)
    return {"url": url, "title": "", "author": "", "published_at": "", "date_source": "",
            "body": "", "body_html": "", "tier": "C", "status": "failed",
            "reason": last.reason if last else "unknown"}


def key_of(url: str) -> str:
    """从 URL 提取唯一标识（mid+idx+sn）。"""
    m = re.search(r"[?&]mid=(\d+)", url)
    mid = m.group(1) if m else ""
    m2 = re.search(r"[?&]sn=([0-9a-f]+)", url)
    sn = m2.group(1) if m2 else ""
    m3 = re.search(r"[?&]__biz=([^&]+)", url)
    biz = m3.group(1) if m3 else ""
    return f"{biz}|{mid}|{sn}"


def build_url(biz: str, mid: str, sn: str, chksm: str = "") -> str:
    url = f"http://mp.weixin.qq.com/s?__biz={biz}&mid={mid}&idx=1&sn={sn}"
    return f"{url}&chksm={chksm}" if chksm else url


def clean(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\(([^)]*)\)", r"[图片]", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def crawl(max_articles: int = 800, expand_per_article: int = 60) -> list[dict]:
    """BFS 展开链接图。"""
    seen: set[str] = set()
    results: list[dict] = []
    queue: deque[tuple[str, str]] = deque()
    for biz, mid, sn, chksm in SEEDS:
        url = build_url(biz, mid, sn, chksm)
        queue.append((url, biz))
        seen.add(key_of(url))
    for url, biz in queue_seeds:
        if key_of(url) not in seen:
            queue.append((url, biz))
            seen.add(key_of(url))

    out_path = OUT / "articles.jsonl"
    mode = "a" if out_path.exists() else "w"
    with out_path.open(mode, encoding="utf-8") as fh:
        while queue and len(results) < max_articles:
            url, biz = queue.popleft()
            r = fetch_article(url)
            links = []
            for href in LINK_RE.findall(r.get("body_html") or ""):
                u = norm_url(href)
                if "mp.weixin.qq.com/s" not in u:
                    continue
                links.append(u)
            rec = {"url": url, "biz": biz, "title": r["title"], "author": r["author"],
                   "published_at": r["published_at"], "date_source": r["date_source"],
                   "tier": r["tier"], "status": r["status"],
                   "chars": len(r["body"]), "body": clean(r["body"]),
                   "links": links[:expand_per_article], "reason": r["reason"]}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            results.append(rec)
            status = "OK " if r["tier"] != "C" and r["body"] else "C  "
            print(f"  [{len(results)}] {status} {r['published_at'][:10]} {len(r['body']):>6}字 "
                  f"links={len(links):>2} | {(r['title'] or '')[:40]}", flush=True)
            for u in links:
                k = key_of(u)
                if k in seen:
                    continue
                seen.add(k)
                m = re.search(r"[?&]__biz=([^&]+)", u)
                queue.append((u, m.group(1) if m else biz))
            time.sleep(0.7)
    return results


def main() -> int:
    # 合并外部种子（转载平台收割到的链接）
    extra = OUT / "links_tcj.json"
    if extra.exists():
        for u in json.loads(extra.read_text(encoding="utf-8")):
            m = re.search(r"[?&]__biz=([^&]+)", u)
            queue_seeds.append((u, m.group(1) if m else MAIN_BIZ))
        print(f"追加外部种子 {len(queue_seeds)} 条")
    results = crawl()
    print(f"\n共抓取 {len(results)} 篇")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
