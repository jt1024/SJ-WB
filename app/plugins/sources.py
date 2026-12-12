"""来源适配器注册表 + A/B/C 能力分级。

规则（对应需求文档 6.5）：
  A 专用适配器：高频来源，结构化字段完整
  B 通用解析器：任意未知网页默认走这里，日期标 generic_meta、作者不保证
  C 兜底：抓不到正文，只留链接，标「待补全」，绝不让 AI 编造

日期字段只允许来自页面显式结构化字段，任何情况下不由模型生成。
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from typing import Optional
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

import requests
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

TRACKING_KEYS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "spm", "from", "src", "source", "share_token", "share_source",
    "chksm", "sessionid", "key", "uin", "pass_ticket", "wx_header",
    "devicetype", "version", "nettype", "abtest_cookie", "lang", "exportkey",
    "ascene", "subscene", "clicktime", "enterid", "poc_token",
}
# P0 实测：头条 www/web 域返回 JS 反爬挑战页，仅 m. 域 + 移动端 UA 返回完整正文。
# canonical 统一到可用域，而不是反过来。
HOST_CANON = {
    "www.toutiao.com": "m.toutiao.com",
    "web.toutiao.com": "m.toutiao.com",
    "toutiao.com": "m.toutiao.com",
}
WEIXIN_KEEP_KEYS = {"__biz", "mid", "idx", "sn"}


@dataclass
class ParseResult:
    url: str
    final_url: str = ""
    platform: str = ""
    tier: str = "C"
    adapter_code: str = "none"
    status: str = "failed"          # ok / partial / failed
    title: str = ""
    author: str = ""
    published_at: str = ""          # ISO 字符串或 YYYY-MM-DD
    date_source: str = ""           # jsonld / meta / dom / script / generic_meta / ""
    date_precision: str = ""        # day / minute / second / ""
    body: str = ""
    body_html: str = ""
    cover: str = ""
    http_status: int = 0
    reason: str = ""
    content_hash: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def normalize_url(url: str) -> str:
    """链接归一：去追踪参数、规范 host、去 fragment。"""
    url = (url or "").strip()
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = urlparse(url)
    host = p.netloc.lower()
    host = HOST_CANON.get(host, host)
    # 微信分享链接的 __biz/mid/idx/sn/chksm 均为校验参数，一个都不能删（P0 实测结论）
    is_weixin = "mp.weixin.qq.com" in host
    kept = []
    for k, v in parse_qsl(p.query, keep_blank_values=True):
        kl = k.lower()
        if is_weixin or kl in WEIXIN_KEEP_KEYS:
            kept.append((k, v))
        elif kl in TRACKING_KEYS or kl.startswith("utm_"):
            continue
        else:
            kept.append((k, v))
    path = p.path.rstrip("/") or "/"
    return urlunparse((p.scheme or "https", host, path, "", urlencode(kept), ""))


def detect_platform(url: str) -> str:
    host = (urlparse(url).netloc or "").lower()
    if "mp.weixin.qq.com" in host:
        return "weixin"
    if "toutiao.com" in host:
        return "toutiao"
    if "zhihu.com" in host:
        return "zhihu"
    if "36kr.com" in host:
        return "36kr"
    if host.endswith("163.com"):
        return "netease"
    return host or "unknown"


# ---------------------------------------------------------------- 日期解析

_ISO_RE = re.compile(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})")
_FULL_RE = re.compile(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})[日\sT]+(\d{1,2}):(\d{2})(?::(\d{2}))?")


def parse_date(raw: object) -> tuple[str, str]:
    """只解析页面显式时间，返回 (ISO 字符串, 精度)。解析不出返回 ('','')。"""
    if raw is None:
        return "", ""
    s = str(raw).strip()
    if not s:
        return "", ""
    # Unix 时间戳（秒 / 毫秒）
    if re.fullmatch(r"\d{10}(?:\d{3})?", s):
        ts = int(s[:10])
        try:
            dt = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8)))
            return dt.strftime("%Y-%m-%d %H:%M:%S"), "second"
        except (ValueError, OSError, OverflowError):
            return "", ""
    m = _FULL_RE.search(s)
    if m:
        y, mo, d, h, mi, sec = m.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(sec or 0))
            return dt.strftime("%Y-%m-%d %H:%M:%S"), "second" if sec else "minute"
        except ValueError:
            pass
    m = _ISO_RE.search(s)
    if m:
        y, mo, d = m.groups()
        try:
            return datetime(int(y), int(mo), int(d)).strftime("%Y-%m-%d"), "day"
        except ValueError:
            return "", ""
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M:%S"), "second"
    except (ValueError, TypeError):
        return "", ""


def _jsonld_values(soup: BeautifulSoup) -> list[dict]:
    out = []
    for tag in soup.find_all("script", type=re.compile(r"ld\+json", re.I)):
        try:
            data = json.loads(tag.string or tag.get_text() or "{}")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = [data]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                out.append(cur)
                for v in cur.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(cur, list):
                stack.extend(cur)
    return out


def _meta(soup: BeautifulSoup, *keys: str) -> str:
    for key in keys:
        tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key}) \
              or soup.find("meta", attrs={"itemprop": key})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def structured_fields(soup: BeautifulSoup, html: str = "") -> dict:
    """四层规则中的第 2 层：通用结构化字段。"""
    title, author, published, date_source, precision = "", "", "", "", ""

    for obj in _jsonld_values(soup):
        typ = str(obj.get("@type", ""))
        if not title:
            title = str(obj.get("headline") or obj.get("name") or "").strip()
        if not published:
            raw = obj.get("datePublished") or obj.get("dateCreated") or obj.get("uploadDate")
            published, precision = parse_date(raw)
            if published:
                date_source = "jsonld"
        if not author:
            a = obj.get("author")
            if isinstance(a, dict):
                author = str(a.get("name", "")).strip()
            elif isinstance(a, list) and a and isinstance(a[0], dict):
                author = str(a[0].get("name", "")).strip()
            elif isinstance(a, str):
                author = a.strip()
        if title and published and author:
            break

    if not title:
        title = _meta(soup, "og:title", "twitter:title", "title")
    if not published:
        raw = _meta(soup, "article:published_time", "og:release_date", "date", "pubdate",
                    "publishdate", "weibo:article:create_at", "sailthru.date")
        published, precision = parse_date(raw)
        if published:
            date_source = "meta"
    if not author:
        author = _meta(soup, "author", "article:author", "og:article:author", "byl")
    if not published:
        t = soup.find("time")
        if t:
            published, precision = parse_date(t.get("datetime") or t.get_text(strip=True))
            if published:
                date_source = "dom"

    if not title and soup.title:
        title = soup.title.get_text(strip=True)
    title = re.sub(r"\s*[_\-|—]\s*(今日头条|微信公众平台|知乎|36氪|网易).*$", "", title).strip()
    return {
        "title": title[:300],
        "author": author[:120],
        "published_at": published,
        "date_source": date_source or ("generic_meta" if published else ""),
        "date_precision": precision,
        "cover": _meta(soup, "og:image", "twitter:image"),
    }


# ---------------------------------------------------------------- 正文提取

_SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg"}
_DROP_TAGS = _SKIP_TAGS | {"iframe", "video", "audio", "button", "input", "textarea", "select",
                           "canvas", "mpvoice", "mp-style-type"}

# 快照格式版本：v1 = 每个 DOM 节点都换行（碎片化，已废弃）；v2 = 语义化段落排版
SNAPSHOT_VERSION = 2
_NL, _PARA = "\u0001", "\u0002"  # 硬换行 / 段落分隔哨兵，避免 HTML 源码空白干扰
_PARA_TAGS = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre",
              "figcaption", "tr", "dt", "dd"}
_HEADING_PREFIX = {"h1": "##", "h2": "##", "h3": "###", "h4": "###", "h5": "####", "h6": "####"}
_BLOCK_DESCENDANTS = list(_PARA_TAGS | {"div", "section", "br", "img", "ul", "ol", "table", "article"})


def _clean(soup: BeautifulSoup) -> BeautifulSoup:
    for t in soup.find_all(list(_SKIP_TAGS)):
        t.decompose()
    return soup


def _is_paragraph(tag: Tag) -> bool:
    """只有真正产生视觉换行的容器才算段落。

    公众号编辑器用 <section>/<div> 做样式包装，用 <p> 或 section[data-role=paragraph]
    表示段落；把每个 span/section 当段落会把「10月27日」拆成四行。
    """
    name = (tag.name or "").lower()
    if name in _PARA_TAGS:
        return True
    if name in ("section", "div", "article", "main"):
        if str(tag.get("data-role") or "").lower() == "paragraph":
            return True
        has_direct_text = any(isinstance(c, NavigableString) and str(c).strip()
                              for c in tag.children)
        if has_direct_text and not tag.find(_BLOCK_DESCENDANTS):
            return True
    return False


def _render_node(node: Tag, in_paragraph: bool = False) -> str:
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, Comment):
            continue
        if isinstance(child, NavigableString):
            parts.append(re.sub(r"\s+", " ", str(child).replace("\xa0", " ")))
            continue
        if not isinstance(child, Tag):
            continue
        name = (child.name or "").lower()
        if name in _DROP_TAGS:
            continue
        if name == "br":
            parts.append(_NL)
            continue
        if name == "hr":
            parts.append(_PARA + "---" + _PARA)
            continue
        if name == "img":
            src = (child.get("data-src") or child.get("src") or "").strip()
            alt = re.sub(r"\s+", " ", str(child.get("alt") or "图片")).strip() or "图片"
            if src.startswith(("http://", "https://")):
                parts.append(f"{_PARA}![{alt.replace(']', '')}]({src.replace(')', '%29')}){_PARA}")
            continue

        para = _is_paragraph(child)
        inner = _render_node(child, in_paragraph or para)
        if not inner.strip(_NL + _PARA + " \t"):
            continue
        if para and not in_paragraph:
            text = inner.strip(_NL + _PARA + " \t")
            if name == "li":
                text = "- " + text.replace(_NL, " ")
            elif name == "blockquote":
                text = "> " + text.replace(_PARA, " ").replace(_NL, " ").strip()
            elif name in _HEADING_PREFIX:
                text = _HEADING_PREFIX[name] + " " + text.replace(_NL, " ")
            parts.append(_PARA + text + _PARA)
        else:
            # 行内标签（span/a/em/strong/font…）和嵌套段落容器：直接拼接，绝不插入换行
            parts.append(inner)
    return "".join(parts)


def html_to_text(node: Tag) -> str:
    """HTML 片段 → 语义化纯文本/markdown：段落完整、行内不断、图片与结构保留。"""
    raw = _render_node(node)
    for ch in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        raw = raw.replace(ch, "")
    raw = raw.replace("\xa0", " ")
    raw = re.sub(rf"[{_NL}{_PARA} ]*{_PARA}[ {_NL}{_PARA}]*", _PARA, raw)
    raw = re.sub(rf" *{_NL} *", _NL, raw)
    raw = re.sub(rf"{_NL}{{2,}}", _NL, raw)
    raw = raw.replace(_PARA, "\n\n").replace(_NL, "\n")
    out: list[str] = []
    for line in raw.splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out).strip())
    # 署名行常被编辑器用无空格 span 拼接（「来源：融中财经作者：王涛」），补一个视觉分隔
    text = re.sub(r"(?<=[^\s])(?=(?:来源|作者|编辑|责编|校对|排版|图片来源)[:：])", " ", text)
    return text[:200000]


def html_fragment_to_text(html: str) -> str:
    """用已存快照 HTML 重排正文（不联网，用于历史数据迁移）。"""
    if not html or "<" not in html:
        return ""
    soup = _clean(BeautifulSoup(html, "lxml"))
    return html_to_text(soup.body or soup)


def _score(node) -> float:
    text = node.get_text(" ", strip=True)
    n = len(text)
    if n < 120:
        return 0.0
    link_chars = sum(len(a.get_text(strip=True)) for a in node.find_all("a"))
    density = 1.0 - min(link_chars / max(n, 1), 1.0)
    if density < 0.35:
        return 0.0
    # 惩罚过大容器（通常是 body / 最外层 div）
    return (n ** 0.72) * density * (0.85 if n > 30000 else 1.0)


def generic_body(soup: BeautifulSoup) -> tuple[str, str]:
    article = soup.find("article")
    candidates = [c for c in soup.find_all(["article", "main", "div", "section"]) if _score(c) > 0]
    if not candidates:
        return "", ""
    best = max(candidates, key=_score)
    # 若某个后代得分接近父级，下移到更内层的容器
    for _ in range(3):
        children = [c for c in best.find_all(["div", "section", "article"], recursive=False)
                    if _score(c) >= _score(best) * 0.72]
        if not children:
            break
        best = max(children, key=_score)
    return html_to_text(best), str(best)[:200000]


# ---------------------------------------------------------------- 适配器

class BaseAdapter:
    code = "base"
    platform = ""

    def parse(self, soup: BeautifulSoup, html: str, url: str) -> dict:
        raise NotImplementedError


class WeixinAdapter(BaseAdapter):
    code = "weixin"
    platform = "weixin"

    def parse(self, soup, html, url):
        out = {}
        node = soup.select_one("#activity-name") or soup.select_one("h1.rich_media_title")
        if node:
            out["title"] = node.get_text(" ", strip=True)
        node = soup.select_one("#js_name") or soup.select_one(".rich_media_meta_nickname")
        if node:
            out["author"] = node.get_text(" ", strip=True)
        # 公众号时间通常在脚本变量里
        for pat in (r'var\s+ct\s*=\s*["\'](\d{10})', r'"publish_time"\s*:\s*["\']?(\d{10})',
                    r'var\s+publish_time\s*=\s*["\'](\d{4}-\d{2}-\d{2})',
                    r'id="publish_time"[^>]*>([^<]+)<'):
            m = re.search(pat, html)
            if m:
                d, p = parse_date(m.group(1))
                if d:
                    out["published_at"] = d
                    out["date_source"] = "script"
                    out["date_precision"] = p
                    break
        node = soup.select_one("#js_content") or soup.select_one(".rich_media_content")
        if node:
            for img in node.find_all("img"):
                if img.get("data-src") and not img.get("src"):
                    img["src"] = img["data-src"]
            out["body"] = html_to_text(node)
            out["body_html"] = str(node)
        return out


class ToutiaoAdapter(BaseAdapter):
    code = "toutiao"
    platform = "toutiao"

    def parse(self, soup, html, url):
        out = {}
        node = soup.select_one("h1") or soup.select_one(".article-title")
        if node:
            out["title"] = node.get_text(" ", strip=True)
        # m.toutiao.com 把 JSON-LD 嵌在普通 script 里（非 ld+json），需直接取显式字段
        for pat in (r'"datePublished"\s*:\s*"([^"]+)"',
                    r'"publish_time"\s*:\s*(\d{10})', r'"publishTime"\s*:\s*(\d{10})',
                    r'"time"\s*:\s*"(\d{4}-\d{2}-\d{2}[^"]*)"',
                    r'"create_time"\s*:\s*(\d{10})'):
            m = re.search(pat, html)
            if m:
                d, p = parse_date(m.group(1))
                if d:
                    out["published_at"] = d
                    out["date_source"] = "script"
                    out["date_precision"] = p
                    break
        m = re.search(r'"author"\s*:\s*\{[^}]*?"name"\s*:\s*"([^"]{1,40})"', html)
        if m:
            out["author"] = m.group(1)
        if not out.get("author"):
            for pat in (r'"source"\s*:\s*"([^"]{1,40})"', r'"media_name"\s*:\s*"([^"]{1,40})"'):
                m = re.search(pat, html)
                if m and m.group(1) not in ("今日头条", "toutiao"):
                    out["author"] = m.group(1)
                    break
        for sel in ("article", ".article-content", "[class*=article-content]", "#article-content"):
            node = soup.select_one(sel)
            if node and len(node.get_text(strip=True)) > 150:
                out["body"] = html_to_text(node)
                out["body_html"] = str(node)
                break
        return out


ADAPTERS: dict[str, BaseAdapter] = {
    "weixin": WeixinAdapter(),
    "toutiao": ToutiaoAdapter(),
}


def fetch(url: str, timeout: int = 15) -> tuple[str, str, int, str]:
    """返回 (html, final_url, status_code, error)。"""
    try:
        ua = UA_MOBILE if "weixin" in url or "toutiao" in url else UA_DESKTOP
        r = requests.get(url, headers={"User-Agent": ua, "Accept-Language": "zh-CN,zh;q=0.9"},
                         timeout=timeout, allow_redirects=True)
        if r.encoding is None or r.encoding.lower() in ("iso-8859-1", "latin-1"):
            r.encoding = r.apparent_encoding or "utf-8"
        return r.text, r.url, r.status_code, ""
    except Exception as exc:  # noqa: BLE001
        return "", url, 0, f"{type(exc).__name__}: {exc}"


def fetch_with_fallback(url: str, timeout: int = 15) -> tuple[str, str, int, str]:
    """遇到 JS 反爬挑战页时，按平台尝试备用域（P0 实测：头条 m. 域可用）。"""
    html, final, status, err = fetch(url, timeout)
    if html and "jsvmprt" in html[:20000].lower() and "toutiao.com" in url:
        p = urlparse(url)
        alt = urlunparse((p.scheme, "m.toutiao.com", p.path, "", p.query, ""))
        if alt != url:
            h2, f2, s2, e2 = fetch(alt, timeout)
            if h2 and "jsvmprt" not in h2[:20000].lower():
                return h2, f2, s2, e2
    return html, final, status, err


def parse_source(raw_url: str, timeout: int = 15) -> ParseResult:
    url = normalize_url(raw_url)
    res = ParseResult(url=url, platform=detect_platform(url))
    html, final_url, status, err = fetch_with_fallback(url, timeout)
    res.final_url, res.http_status = final_url, status
    if err or status >= 400 or not html:
        res.reason = err or f"HTTP {status}"
        res.tier, res.status, res.adapter_code = "C", "failed", "none"
        return res

    soup = _clean(BeautifulSoup(html, "lxml"))
    base = structured_fields(soup, html)
    adapter = ADAPTERS.get(res.platform)
    extra = {}
    if adapter:
        try:
            extra = adapter.parse(soup, html, url)
        except Exception as exc:  # noqa: BLE001
            res.reason = f"adapter error: {type(exc).__name__}"
        if extra.get("body") and len(extra["body"]) > 120:
            res.tier, res.adapter_code = "A", adapter.code

    body = extra.get("body") or ""
    body_html = extra.get("body_html") or ""
    if not body:
        body, body_html = generic_body(soup)
        if body:
            res.tier, res.adapter_code = "B", "generic"

    # 平台校验页 / JS 挑战 / SPA 壳 / 内容过短 —— 统一落 C 级兜底
    if len(body) < 120:
        low = html[:200000].lower()
        if "jsvmprt" in low or "_$jsvmprt" in low:
            res.reason = "JS 反爬挑战页，服务端 requests 无法渲染"
        elif any(k in low for k in ("环境异常", "去验证", "验证码", "访问过于频繁")):
            res.reason = "疑似反爬校验页"
        elif html.count("<script") > 3 and (not soup.body or len(soup.body.get_text(strip=True)) < 100):
            res.reason = "SPA 壳：正文由前端 JavaScript 渲染"
        else:
            res.reason = res.reason or f"正文过短（{len(body)} 字）或不可提取"
        res.tier, res.status = "C", "failed"
        res.body = body
        res.title = (extra.get("title") or base.get("title") or "").strip()
        return res

    res.title = (extra.get("title") or base.get("title") or "").strip()
    res.author = (extra.get("author") or base.get("author") or "").strip()
    res.published_at = extra.get("published_at") or base.get("published_at") or ""
    res.date_source = extra.get("date_source") or base.get("date_source") or ""
    res.date_precision = extra.get("date_precision") or base.get("date_precision") or ""
    res.body = body
    res.body_html = body_html
    res.cover = base.get("cover") or ""
    res.status = "ok" if (res.title and res.published_at and res.author) else "partial"
    res.content_hash = hashlib.sha256(re.sub(r"\s+", "", body).encode("utf-8")).hexdigest()
    return res
