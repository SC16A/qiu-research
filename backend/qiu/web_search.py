"""轻量联网检索与正文精读：供 DeepSeek 自主搜索赛前伤停、预计首发、主帅表态、赛程体能与战意动态。

能力：
- 支持模型通过 Tool Calling 自主下发多组中英文检索词（`search_custom_queries`）
- 聚合 Bing News 中/英文 RSS（自动解包真实原链接）+ Google News 中/英文 RSS + 可选 Tavily
- 支持模型自主挑选高价值链接抓取正文摘要（`read_articles`，带严格公网 IP 防 SSRF 校验）
- 本地 30 分钟文件缓存，任何单源超时均静默降级，不阻塞分析主流程
"""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import os
import re
import socket
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

from . import config, odds

_CACHE_DIR = config.ROOT / "data" / "cache" / "ai" / "web"
_CACHE_TTL_SEC = 30 * 60
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 本地缩写队名 -> 更利于英文新闻检索的常用全称
_EN_SEARCH_NAMES: dict[str, str] = {
    "Man City": "Manchester City",
    "Man United": "Manchester United",
    "Nott'm Forest": "Nottingham Forest",
    "Paris SG": "PSG",
    "Ath Bilbao": "Athletic Bilbao",
    "Ath Madrid": "Atletico Madrid",
    "Ein Frankfurt": "Eintracht Frankfurt",
    "M'gladbach": "Borussia Monchengladbach",
    "Sociedad": "Real Sociedad",
    "Betis": "Real Betis",
    "Celta": "Celta Vigo",
    "Espanol": "Espanyol",
    "Vallecano": "Rayo Vallecano",
    "La Coruna": "Deportivo La Coruna",
    "Santander": "Racing Santander",
    "Wolves": "Wolverhampton",
    "Spurs": "Tottenham",
    "Inter": "Inter Milan",
    "Milan": "AC Milan",
    "Roma": "AS Roma",
    "FC Koln": "FC Koln",
    "Mainz": "Mainz 05",
    "St Pauli": "St. Pauli",
}

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DROP_BLOCKS_RE = re.compile(
    r"<(script|style|noscript|svg|nav|header|footer|aside|form|iframe)\b[^>]*>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)
_PARA_RE = re.compile(r"<(p|li|h2|h3)\b[^>]*>(.*?)</\1>", re.IGNORECASE | re.DOTALL)
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _clean_text(raw: str | None, max_len: int = 380) -> str:
    if not raw:
        return ""
    txt = html.unescape(_TAG_RE.sub(" ", raw))
    txt = _SPACE_RE.sub(" ", txt).strip()
    return txt[:max_len] + ("…" if len(txt) > max_len else "")


def _en_name(team: str) -> str:
    return _EN_SEARCH_NAMES.get(team, team)


def _unwrap_url(raw_url: str) -> str:
    """解包 Bing News apiclick 等跳转链接，还原真实目标新闻 URL。"""
    u = (raw_url or "").strip()
    if not u:
        return ""
    try:
        parsed = urllib.parse.urlparse(u)
        if "bing.com" in parsed.netloc.lower() and "apiclick" in parsed.path.lower():
            qs = urllib.parse.parse_qs(parsed.query)
            target = (qs.get("url") or [""])[0].strip()
            if target.startswith(("http://", "https://")):
                return target
    except Exception:  # noqa: BLE001
        pass
    return u


def _parse_pub_date(raw: str | None) -> tuple[str, float]:
    """解析 RSS pubDate，返回 (简洁北京时间字符串, unix 时间戳)。"""
    if not raw:
        return "", 0.0
    try:
        dt = parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        bj = dt.astimezone(timezone(timedelta(hours=8)))
        return bj.strftime("%m-%d %H:%M"), dt.timestamp()
    except Exception:  # noqa: BLE001
        return raw.strip()[:16], 0.0


def _fetch_rss(url: str, source_fallback: str, limit: int = 10) -> list[dict]:
    try:
        resp = requests.get(url, timeout=7, headers={"User-Agent": _UA})
        if resp.status_code != 200 or not resp.text:
            return []
        root = ET.fromstring(resp.content)
    except Exception:  # noqa: BLE001
        return []

    out: list[dict] = []
    for item in root.findall(".//item")[:limit]:
        title = _clean_text(item.findtext("title"), max_len=150)
        link = _unwrap_url(item.findtext("link") or "")
        if not title or not link.startswith(("http://", "https://")):
            continue

        source = ""
        src_el = item.find("source")
        if src_el is not None and src_el.text:
            source = _clean_text(src_el.text, max_len=40)
        if not source:
            for child in item:
                if child.tag.lower().endswith("source") and child.text:
                    source = _clean_text(child.text, max_len=40)
                    break
        if not source:
            host = urllib.parse.urlparse(link).netloc.replace("www.", "")
            source = host if host and "google.com" not in host and "bing.com" not in host else source_fallback

        if source and title.endswith(f" - {source}"):
            title = title[: -len(f" - {source}")].strip()

        desc = _clean_text(item.findtext("description"), max_len=380)
        if desc and desc == title:
            desc = ""
        elif desc and len(desc) < len(title) + 12 and desc.startswith(title[:24]):
            desc = ""

        pub_str, pub_ts = _parse_pub_date(item.findtext("pubDate"))
        out.append({
            "title": title,
            "snippet": desc,
            "source": source,
            "published": pub_str,
            "ts": pub_ts,
            "url": link,
        })
    return out


def _fetch_tavily(query: str, limit: int = 5) -> list[dict]:
    key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not key:
        return []
    try:
        resp = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": key,
                "query": query,
                "topic": "news",
                "days": 7,
                "max_results": limit,
            },
            timeout=8,
        )
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:  # noqa: BLE001
        return []

    out: list[dict] = []
    for r in data.get("results") or []:
        url = (r.get("url") or "").strip()
        title = _clean_text(r.get("title"), max_len=150)
        if not title or not url.startswith(("http://", "https://")):
            continue
        pub = str(r.get("published_date") or "")[:16]
        out.append({
            "title": title,
            "snippet": _clean_text(r.get("content"), max_len=380),
            "source": urllib.parse.urlparse(url).netloc.replace("www.", "") or "Web",
            "published": pub,
            "ts": time.time(),
            "url": url,
        })
    return out


def _cache_path(key: str) -> Path:
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
    return _CACHE_DIR / f"{h}.json"


def _read_cache(key: str):
    p = _cache_path(key)
    if not p.exists():
        return None
    try:
        if time.time() - p.stat().st_mtime > _CACHE_TTL_SEC:
            return None
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _write_cache(key: str, data) -> None:
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _cache_path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_cache_path(key))
    except Exception:  # noqa: BLE001
        pass


def _dedupe_and_rank(items: list[dict], max_age_days: int = 14, limit: int = 10) -> list[dict]:
    now = time.time()
    cutoff = now - max_age_days * 86400
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()
    fresh: list[dict] = []
    older: list[dict] = []

    for it in items:
        url = it.get("url", "")
        src = it.get("source", "")
        if odds.is_gambling_source(url, src):
            continue
        it = {
            **it,
            "title": odds.sanitize_brand_names(it.get("title")),
            "snippet": odds.sanitize_brand_names(it.get("snippet")),
            "source": odds.sanitize_brand_names(src),
        }
        norm_title = re.sub(r"[\W_]+", "", (it.get("title") or "").lower())[:36]
        if not norm_title or norm_title in seen_titles or url in seen_urls:
            continue
        seen_titles.add(norm_title)
        seen_urls.add(url)
        ts = float(it.get("ts") or 0.0)
        if ts == 0.0 or ts >= cutoff:
            fresh.append(it)
        else:
            older.append(it)

    # 优先排带摘要正文且时间最新的结果，方便模型直接获取信息或跟进精读
    fresh.sort(key=lambda x: (1 if x.get("snippet") else 0, float(x.get("ts") or 0.0)), reverse=True)
    older.sort(key=lambda x: float(x.get("ts") or 0.0), reverse=True)
    picked = (fresh + older)[:limit]
    return [
        {
            "title": x["title"],
            "snippet": x.get("snippet") or "",
            "source": x.get("source") or "",
            "published": x.get("published") or "",
            "url": x["url"],
            **({"match": x["match"]} if x.get("match") else {}),
        }
        for x in picked
    ]


def _run_queries(tasks: list[tuple[str, str, str]], max_age_days: int = 14, limit: int = 10) -> list[dict]:
    """并行执行多组检索任务。task = (kind, query, tag)。"""
    all_items: list[dict] = []
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(tasks)))) as pool:
        futs = {}
        for kind, q, tag in tasks:
            enc = urllib.parse.quote_plus(q)
            if kind == "bing_zh":
                url = f"https://www.bing.com/news/search?q={enc}&setlang=zh-CN&cc=CN&format=rss"
                futs[pool.submit(_fetch_rss, url, "必应资讯", 8)] = tag
            elif kind == "bing_en":
                url = f"https://www.bing.com/news/search?q={enc}&setlang=en-GB&format=rss"
                futs[pool.submit(_fetch_rss, url, "Bing News", 8)] = tag
            elif kind == "google_zh":
                url = f"https://news.google.com/rss/search?q={enc}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
                futs[pool.submit(_fetch_rss, url, "Google新闻", 8)] = tag
            elif kind == "google_en":
                url = f"https://news.google.com/rss/search?q={enc}&hl=en-GB&gl=GB&ceid=GB:en"
                futs[pool.submit(_fetch_rss, url, "Google News", 8)] = tag
            elif kind == "tavily":
                futs[pool.submit(_fetch_tavily, q, 5)] = tag

        for fut in as_completed(futs):
            tag = futs[fut]
            try:
                res = fut.result()
                for r in res:
                    if tag:
                        r["match"] = tag
                    all_items.append(r)
            except Exception:  # noqa: BLE001
                continue

    return _dedupe_and_rank(all_items, max_age_days=max_age_days, limit=limit)


def search_custom_queries(queries: list[str], max_age_days: int = 21, limit: int = 10) -> list[dict]:
    """供 DeepSeek Tool Calling 自主下发多组中英文关键词检索。"""
    cleaned: list[str] = []
    for raw in queries or []:
        q = _SPACE_RE.sub(" ", str(raw or "")).strip()[:100]
        if q and q not in cleaned:
            cleaned.append(q)
        if len(cleaned) >= 4:
            break
    if not cleaned:
        return []

    cache_key = "custom_v2|" + "||".join(cleaned)
    cached = _read_cache(cache_key)
    if isinstance(cached, list):
        return cached[:limit]

    has_tavily = bool(os.environ.get("TAVILY_API_KEY", "").strip())
    tasks: list[tuple[str, str, str]] = []
    for q in cleaned:
        if _CJK_RE.search(q):
            tasks.append(("bing_zh", q, ""))
            tasks.append(("google_zh", q, ""))
        else:
            tasks.append(("bing_en", q, ""))
            tasks.append(("google_en", q, ""))
        if has_tavily:
            tasks.append(("tavily", q, ""))

    items = _run_queries(tasks, max_age_days=max_age_days, limit=limit)
    _write_cache(cache_key, items)
    return items


def _is_safe_public_url(url: str) -> bool:
    """校验 URL 仅指向公网 HTTP(S) 站点，防止内网/环回地址 SSRF。"""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        host = (parsed.hostname or "").strip().lower()
        if not host or host in ("localhost", "0.0.0.0") or host.endswith(".local"):
            return False
        if "news.google.com" in host and "/rss/articles/" in parsed.path:
            # Google News RSS 加密跳转页无正文 HTML，直接跳过避免无谓等待
            return False
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        for info in infos:
            ip_str = info[4][0]
            ip_obj = ipaddress.ip_address(ip_str)
            if not ip_obj.is_global:
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


def _fetch_one_article(url: str, max_chars: int = 1800) -> dict:
    u = _unwrap_url(url)
    if not _is_safe_public_url(u):
        return {"url": u, "ok": False, "excerpt": "（链接为聚合跳转页或不可直接访问，请参考搜索摘要或其他直连报道）"}

    cache_key = f"article_v1|{u}"
    cached = _read_cache(cache_key)
    if isinstance(cached, dict) and cached.get("excerpt"):
        return cached

    try:
        resp = requests.get(
            u,
            headers={"User-Agent": _UA, "Accept": "text/html,application/xhtml+xml"},
            timeout=(4, 6),
            allow_redirects=True,
            stream=True,
        )
        if not _is_safe_public_url(resp.url):
            resp.close()
            return {"url": u, "ok": False, "excerpt": "（重定向目标受限，已跳过）"}
        if resp.status_code != 200:
            resp.close()
            return {"url": u, "ok": False, "excerpt": f"（站点返回 HTTP {resp.status_code}，仅参考搜索摘要即可）"}

        chunks: list[bytes] = []
        size = 0
        for chunk in resp.iter_content(chunk_size=16384):
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size >= 360_000:
                break
        resp.close()
        raw_bytes = b"".join(chunks)
        enc = resp.encoding or resp.apparent_encoding or "utf-8"
        html_str = raw_bytes.decode(enc, errors="replace")
    except Exception:  # noqa: BLE001
        return {"url": u, "ok": False, "excerpt": "（页面抓取超时，仅参考已有摘要即可）"}

    title_m = _TITLE_RE.search(html_str)
    title = _clean_text(title_m.group(1), max_len=120) if title_m else ""
    cleaned_html = _DROP_BLOCKS_RE.sub(" ", html_str)

    paras: list[str] = []
    for _, inner in _PARA_RE.findall(cleaned_html):
        txt = _clean_text(inner, max_len=500)
        if len(txt) >= 28 and txt not in paras:
            paras.append(txt)
        if sum(len(x) for x in paras) >= max_chars + 400:
            break

    if not paras:
        body_txt = _clean_text(cleaned_html, max_len=max_chars)
    else:
        body_txt = "\n".join(paras)[:max_chars]

    res = {
        "url": u,
        "ok": bool(body_txt and len(body_txt) >= 40),
        "title": title,
        "excerpt": body_txt or "（未能提取有效正文段落）",
    }
    if res["ok"]:
        _write_cache(cache_key, res)
    return res


def read_articles(urls: list[str], max_articles: int = 2, max_chars: int = 1800) -> list[dict]:
    """并行读取 1~2 篇赛前前瞻或伤停报道正文，供模型深挖预计首发、主帅发言与战术细节。"""
    targets: list[str] = []
    for raw in urls or []:
        u = _unwrap_url(str(raw or ""))
        if u.startswith(("http://", "https://")) and u not in targets:
            targets.append(u)
        if len(targets) >= max_articles:
            break
    if not targets:
        return []

    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        futs = {pool.submit(_fetch_one_article, u, max_chars): u for u in targets}
        for fut in as_completed(futs):
            try:
                out.append(fut.result())
            except Exception:  # noqa: BLE001
                out.append({"url": futs[fut], "ok": False, "excerpt": "（读取异常）"})
    return out


def search_match_news(
    home: str,
    away: str,
    home_cn: str,
    away_cn: str,
    league_cn: str = "",
    date_str: str = "",
    limit: int = 10,
) -> list[dict]:
    """检索单场比赛的最新中英文新闻（伤停、首发风声、前瞻、战意等）。"""
    cache_key = f"match_v2|{date_str}|{home}|{away}"
    cached = _read_cache(cache_key)
    if isinstance(cached, list):
        return cached[:limit]

    en_h, en_a = _en_name(home), _en_name(away)
    q_zh = f"{home_cn} {away_cn}"
    q_zh_2 = f"{home_cn} {away_cn} {league_cn} 伤停 首发 前瞻".strip()
    q_en = f"{en_h} vs {en_a} preview team news injury lineup"

    tasks: list[tuple[str, str, str]] = [
        ("bing_zh", q_zh, ""),
        ("google_zh", q_zh_2, ""),
        ("bing_en", q_en, ""),
        ("google_en", f"{en_h} {en_a} preview OR team news OR injury", ""),
    ]
    if os.environ.get("TAVILY_API_KEY", "").strip():
        tasks.append(("tavily", f"{en_h} vs {en_a} team news injury predicted lineup {date_str}", ""))

    max_age = 14
    if date_str:
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d")
            delta = abs((datetime.now() - d).days)
            if delta > 10:
                max_age = max(30, delta + 14)
        except Exception:  # noqa: BLE001
            pass

    items = _run_queries(tasks, max_age_days=max_age, limit=limit)
    _write_cache(cache_key, items)
    return items


_FILLER_RE = re.compile(
    r"(结合|最新|联网|资讯|新闻|消息|动态|看|怎么看|如何|什么|说明|影响大吗|"
    r"主要来自哪|为什么|请|帮我|分析|一下|这场|比赛|本场|的|和|与|吗|呢|[？?！!，,。\.])+"
)


def search_followup_news(
    question: str,
    home: str,
    away: str,
    home_cn: str,
    away_cn: str,
    limit: int = 6,
) -> list[dict]:
    """针对用户的单场追问补充定向联网检索；若口语长句命中不足，则合并本场新闻缓存。"""
    q_clean = _clean_text(question, max_len=80)
    kw = _SPACE_RE.sub(" ", _FILLER_RE.sub(" ", q_clean)).strip()[:32]
    cache_key = f"chat_v3|{home}|{away}|{kw or q_clean}"
    cached = _read_cache(cache_key)
    if isinstance(cached, list):
        return cached[:limit]

    en_h, en_a = _en_name(home), _en_name(away)
    tasks: list[tuple[str, str, str]] = [
        ("bing_zh", f"{home_cn} {away_cn} {kw}".strip(), ""),
        ("bing_en", f"{en_h} vs {en_a} preview team news", ""),
    ]
    if kw:
        tasks.append(("google_zh", f"{home_cn} {away_cn} {kw}", ""))
    if os.environ.get("TAVILY_API_KEY", "").strip():
        tasks.append(("tavily", f"{home_cn} {away_cn} {en_h} {en_a} {kw or q_clean}", ""))

    items = _run_queries(tasks, max_age_days=21, limit=limit)
    if len(items) < 3:
        fallback = search_match_news(home, away, home_cn, away_cn, limit=limit)
        items = _dedupe_and_rank(items + fallback, max_age_days=21, limit=limit)
    _write_cache(cache_key, items)
    return items


def search_daily_news(date_str: str, focus_matches: list[dict], limit: int = 12) -> list[dict]:
    """针对当日重点场次（最多前 5 场）并行拉取焦点资讯，供每日简报引用。"""
    top = focus_matches[:5]
    if not top:
        return []
    sig = ",".join(f"{m['home']}-{m['away']}" for m in top)
    cache_key = f"daily_v2|{date_str}|{sig}"
    cached = _read_cache(cache_key)
    if isinstance(cached, list):
        return cached[:limit]

    tasks: list[tuple[str, str, str]] = []
    for m in top:
        tag = f"{m['home_cn']} vs {m['away_cn']}"
        en_h, en_a = _en_name(m["home"]), _en_name(m["away"])
        tasks.append(("bing_zh", f"{m['home_cn']} {m['away_cn']}", tag))
        tasks.append(("bing_en", f"{en_h} vs {en_a} preview team news", tag))

    items = _run_queries(tasks, max_age_days=14, limit=limit)
    _write_cache(cache_key, items)
    return items
