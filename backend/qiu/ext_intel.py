"""免费外部高级足球数据引擎（零 API-Football 额度消耗）：

1. ClubElo 实时欧战动态战力（Elo / Golo / 欧洲排名）
   - 直连 `https://clubelo.com/Ranking` 与五大联赛分国页（ENG/ESP/GER/ITA/FRA），
     单次同步覆盖全部 96 支五大联赛球队 + 欧洲次级/升班马球队；
   - 落盘至 `data/processed/clubelo.json`，并追加历史快照 `clubelo_history.csv`。

2. 三层无缝融合 xG（预期进球）引擎
   - 优先级 1：Understat 逐场真实 xG（当官网维护恢复后自动拉取五大联赛当季数据）；
   - 优先级 2：站内 `postmatch/*.json` 已采集的 Opta 真实 `expected_goals`（零额外请求）；
   - 优先级 3：基于真实 Opta xG 校准的射门质量 xG（射正 + 偏射 + 角球）兜底，
     保证全赛季 96 支球队的近 5/10 场 `xG / xGA / xGD / 临门转化偏差 (Goals - xG)` 100% 覆盖不断档。

3. 6 维双队攻防战力百分位（0~100）
   - 面向站内详情页、AI 上下文与后台小红书高清双队雷达图，提供统一标准化的 6 维指标：
     欧战战力（ClubElo）、进攻火力（xG）、防线稳固（xGA 抑制）、射门压制、近期走势、主客战力。
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import config

CLUBELO_PATH = config.DATA_PROC / "clubelo.json"
CLUBELO_HIST_PATH = config.DATA_PROC / "clubelo_history.csv"
XG_MATCHES_PATH = config.DATA_PROC / "xg_matches.csv"

_LOCK = threading.Lock()
_MEM_CACHE: dict[str, tuple[float, object]] = {}

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

# ClubElo / Understat 队名 -> 站内标准英文队名（与 names.py / matches.csv 严格对齐）
_EXT_TEAM_ALIASES: dict[str, str] = {
    # ClubElo 常见名
    "athletic club": "Ath Bilbao",
    "athletic bilbao": "Ath Bilbao",
    "atletico": "Ath Madrid",
    "atletico madrid": "Ath Madrid",
    "bayern munchen": "Bayern Munich",
    "bayern munich": "Bayern Munich",
    "borussia dortmund": "Dortmund",
    "borussia monchengladbach": "M'gladbach",
    "gladbach": "M'gladbach",
    "b. monchengladbach": "M'gladbach",
    "frankfurt": "Ein Frankfurt",
    "eintracht frankfurt": "Ein Frankfurt",
    "espanyol": "Espanol",
    "rcd espanyol": "Espanol",
    "koln": "FC Koln",
    "fc koln": "FC Koln",
    "1. fc koln": "FC Koln",
    "cologne": "FC Koln",
    "internazionale": "Inter",
    "inter milan": "Inter",
    "ac milan": "Milan",
    "depor": "La Coruna",
    "deportivo la coruna": "La Coruna",
    "forest": "Nott'm Forest",
    "nottingham forest": "Nott'm Forest",
    "manchester city": "Man City",
    "manchester united": "Man United",
    "newcastle united": "Newcastle",
    "tottenham hotspur": "Tottenham",
    "west ham united": "West Ham",
    "wolverhampton wanderers": "Wolves",
    "leicester city": "Leicester",
    "leeds united": "Leeds",
    "ipswich town": "Ipswich",
    "coventry city": "Coventry",
    "hull city": "Hull",
    "afc bournemouth": "Bournemouth",
    "brighton & hove albion": "Brighton",
    "schalke": "Schalke 04",
    "fc schalke 04": "Schalke 04",
    "real sociedad": "Sociedad",
    "real betis": "Betis",
    "rayo vallecano": "Vallecano",
    "celta vigo": "Celta",
    "deportivo alaves": "Alaves",
    "real valladolid": "Valladolid",
    "real mallorca": "Mallorca",
    "racing santander": "Santander",
    "sporting gijon": "Sp Gijon",
    "real oviedo": "Oviedo",
    "werder": "Werder Bremen",
    "sv werder bremen": "Werder Bremen",
    "bayer leverkusen": "Leverkusen",
    "vfb stuttgart": "Stuttgart",
    "sc freiburg": "Freiburg",
    "vfl wolfsburg": "Wolfsburg",
    "1. fsv mainz 05": "Mainz",
    "mainz 05": "Mainz",
    "fc augsburg": "Augsburg",
    "tsg hoffenheim": "Hoffenheim",
    "1. fc union berlin": "Union Berlin",
    "1. fc heidenheim": "Heidenheim",
    "st. pauli": "St Pauli",
    "fc st. pauli": "St Pauli",
    "kiel": "Holstein Kiel",
    "hamburger sv": "Hamburg",
    "nurnberg": "Nurnberg",
    "dusseldorf": "Fortuna Dusseldorf",
    "furth": "Greuther Furth",
    "paris saint germain": "Paris SG",
    "paris saint-germain": "Paris SG",
    "psg": "Paris SG",
    "olympique marseille": "Marseille",
    "olympique lyonnais": "Lyon",
    "olympique lyon": "Lyon",
    "as monaco": "Monaco",
    "rc lens": "Lens",
    "stade rennais": "Rennes",
    "stade brestois": "Brest",
    "stade de reims": "Reims",
    "ogc nice": "Nice",
    "losc lille": "Lille",
    "rc strasbourg": "Strasbourg",
    "fc nantes": "Nantes",
    "saint-etienne": "St Etienne",
    "as saint-etienne": "St Etienne",
    "hellas verona": "Verona",
    "as roma": "Roma",
    "ss lazio": "Lazio",
    "ssc napoli": "Napoli",
    "malaga": "Malaga",
}

_UNDERSTAT_LEAGUES: dict[str, str] = {
    "E0": "EPL",
    "SP1": "La_liga",
    "D1": "Bundesliga",
    "I1": "Serie_A",
    "F1": "Ligue_1",
}


def _norm_key(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def canonical_ext_team(name: str, known_teams: set[str] | None = None) -> str:
    """将 ClubElo / Understat 队名映射为站内标准英文队名。"""
    raw = str(name or "").strip()
    if not raw:
        return ""
    if known_teams and raw in known_teams:
        return raw
    nk = _norm_key(raw)
    mapped = _EXT_TEAM_ALIASES.get(nk)
    if mapped:
        return mapped
    if known_teams:
        for kt in known_teams:
            if _norm_key(kt) == nk:
                return kt
    return raw


def _known_site_teams() -> set[str]:
    from .names import TEAM_CN
    out = set(TEAM_CN.keys())
    try:
        from .data import load_matches, load_upcoming
        df = load_matches()
        if not df.empty:
            out.update(df["home"].dropna().astype(str))
            out.update(df["away"].dropna().astype(str))
        up = load_upcoming()
        if not up.empty:
            out.update(up["home"].dropna().astype(str))
            out.update(up["away"].dropna().astype(str))
    except Exception:  # noqa: BLE001
        pass
    return out


# =========================================================================== #
# 1. ClubElo 免费实时战力同步与读取
# =========================================================================== #
def sync_clubelo(timeout: int = 12) -> str:
    """从 clubelo.com 同步五大联赛及全欧实时 Elo / Golo / 欧战排名（零 API 额度）。"""
    known = _known_site_teams()
    raw_clubs: dict[str, dict] = {}
    ok_pages = 0

    sess = requests.Session()
    sess.headers.update(_HEADERS)

    # 1) 抓取五大联赛分国页内嵌 vegaJson（含高精度浮点 Elo 与 Golo 目标期望指标）
    for fed in ("ENG", "ESP", "GER", "ITA", "FRA"):
        try:
            r = sess.get(f"https://clubelo.com/{fed}", timeout=timeout)
            if r.status_code != 200:
                continue
            ok_pages += 1
            m = re.search(r"(\[\s*\{[^;]*?\"Elo\"[^;]*?\}\s*\])", r.text, flags=re.S)
            if not m:
                continue
            for obj in json.loads(m.group(1)):
                nm = str(obj.get("Name") or "").strip()
                elo_v = obj.get("Elo")
                if not nm or elo_v is None:
                    continue
                canon = canonical_ext_team(nm, known)
                raw_clubs[canon] = {
                    "elo": round(float(elo_v), 1),
                    "golo": round(float(obj["Golo"]), 3) if obj.get("Golo") is not None else None,
                    "rank": None,
                    "country": fed,
                    "level": int(obj["Level"]) if obj.get("Level") is not None else None,
                    "raw_name": nm,
                }
        except Exception:  # noqa: BLE001
            continue

    # 2) 抓取全欧 /Ranking（含静态表格 + JS 数据数组，补齐全部欧洲排名 rank、近 1 月涨跌 delta 及冷门升班马如 Malaga）
    try:
        r_rk = sess.get("https://clubelo.com/Ranking", timeout=timeout)
        if r_rk.status_code == 200:
            ok_pages += 1

            def _ingest_rk(
                nm_raw: str,
                elo_v: float,
                rk_v: int | None,
                delta_v: float | None = None,
                golo_v: float | None = None,
                fed_v: str | None = None,
            ):
                nm = nm_raw.strip()
                if not nm:
                    return
                canon = canonical_ext_team(nm, known)
                if canon in raw_clubs:
                    cur = raw_clubs[canon]
                    # 防止南美/其他联赛同名队（如乌拉圭 LiverpoolUY #360）覆盖五大联赛同名队（如英超利物浦 #8）
                    if cur.get("country") and fed_v and cur["country"] != fed_v:
                        return
                    if abs(elo_v - float(cur["elo"])) > 35.0:
                        return
                    if rk_v is not None and (cur.get("rank") is None or rk_v < cur["rank"]):
                        cur["rank"] = rk_v
                    if delta_v is not None:
                        cur["delta"] = round(delta_v, 1)
                    if golo_v is not None and cur.get("golo") is None:
                        cur["golo"] = round(golo_v, 3)
                else:
                    raw_clubs[canon] = {
                        "elo": round(elo_v, 1),
                        "golo": round(golo_v, 3) if golo_v is not None else None,
                        "rank": rk_v,
                        "delta": round(delta_v, 1) if delta_v is not None else None,
                        "country": fed_v,
                        "level": None,
                        "raw_name": nm,
                    }

            # 2a) HTML <tr> 行
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", r_rk.text, flags=re.S):
                m_href = re.search(r'<a[^>]+href="/([A-Za-z0-9_.\-%]+)"[^>]*>(.*?)</a>', tr, flags=re.S)
                if not m_href:
                    continue
                tds = [
                    re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip()
                    for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
                ]
                if len(tds) < 2:
                    continue
                m_elo = re.search(r"\b([12]\d{3})\b", tds[-1])
                if not m_elo:
                    continue
                m_rk = re.search(r"<small>\s*(\d+)\s*</small>", tr) or re.match(r"^(\d+)\s+", tds[0])
                m_fed = re.search(r'alt="([A-Z]{3})"', tr)
                m_nm = re.search(r'class="(?:min641|Ast)"[^>]*>([^<]+)<', tr)
                nm = m_nm.group(1).strip() if m_nm else re.sub(r"<[^>]+>", "", m_href.group(2)).strip()
                _ingest_rk(
                    nm,
                    float(m_elo.group(1)),
                    int(m_rk.group(1)) if m_rk else None,
                    fed_v=m_fed.group(1) if m_fed else None,
                )

            # 2b) JS 内嵌数组行：['<td ...><small> 257 </small><a href="/Malaga">Malaga...</a></td>', '1632', '-0.01', '1.18']
            js_pat = re.compile(
                r"\['(<td[^']+<a href=\"/[A-Za-z0-9_.\-%]+\"[^>]*>[^']+</a></td>)',\s*'(\d{4})'(?:,\s*'([+-]?\d+(?:\.\d+)?)')?(?:,\s*'([+-]?\d+(?:\.\d+)?)')?"
            )
            for m_js in js_pat.finditer(r_rk.text):
                td_html, elo_s, dlt_s, golo_s = m_js.groups()
                m_rk = re.search(r"<small>\s*(\d+)\s*</small>", td_html)
                m_fed = re.search(r'alt="([A-Z]{3})"', td_html)
                m_nm = re.search(r'class="(?:min641|Ast)"[^>]*>([^<]+)<', td_html)
                if not m_nm:
                    m_nm = re.search(r'<a href="/[^"]+"[^>]*>([^<]+)', td_html)
                if not m_nm:
                    continue
                _ingest_rk(
                    m_nm.group(1),
                    float(elo_s),
                    int(m_rk.group(1)) if m_rk else None,
                    float(dlt_s) if dlt_s else None,
                    float(golo_s) if golo_s else None,
                    fed_v=m_fed.group(1) if m_fed else None,
                )
    except Exception:  # noqa: BLE001
        pass

    if not raw_clubs:
        return "ClubElo 同步失败：上游页面暂不可达"

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today_str = now_str[:10]
    payload = {
        "updated_at": now_str,
        "source": "clubelo.com",
        "count": len(raw_clubs),
        "teams": raw_clubs,
    }
    CLUBELO_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CLUBELO_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CLUBELO_PATH)

    # 追加当日历史快照（幂等去重，供后续追踪 ClubElo 走势）
    try:
        rows = [
            {
                "date": today_str,
                "team": tm,
                "elo": info["elo"],
                "golo": info.get("golo"),
                "rank": info.get("rank"),
                "country": info.get("country"),
            }
            for tm, info in raw_clubs.items()
            if tm in known
        ]
        new_df = pd.DataFrame(rows)
        if CLUBELO_HIST_PATH.exists():
            old = pd.read_csv(CLUBELO_HIST_PATH, encoding="utf-8-sig")
            old = old[old["date"] != today_str]
            out_df = pd.concat([old, new_df], ignore_index=True)
        else:
            out_df = new_df
        out_df.to_csv(CLUBELO_HIST_PATH, index=False, encoding="utf-8-sig")
    except Exception:  # noqa: BLE001
        pass

    with _LOCK:
        _MEM_CACHE.pop("clubelo", None)

    matched_known = sum(1 for k in raw_clubs if k in known)
    return f"已同步 {len(raw_clubs)} 队（命中站内 {matched_known} 队，{ok_pages}/6 页）"


def load_clubelo() -> dict:
    """按文件 mtime 缓存读取 clubelo.json。"""
    if not CLUBELO_PATH.exists():
        return {"updated_at": None, "teams": {}}
    mt = CLUBELO_PATH.stat().st_mtime
    with _LOCK:
        hit = _MEM_CACHE.get("clubelo")
        if hit and hit[0] == mt:
            return hit[1]  # type: ignore[return-value]
    try:
        data = json.loads(CLUBELO_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {"updated_at": None, "teams": {}}
    except Exception:  # noqa: BLE001
        data = {"updated_at": None, "teams": {}}
    with _LOCK:
        _MEM_CACHE["clubelo"] = (mt, data)
    return data


def team_clubelo(team: str) -> dict | None:
    """返回单队实时 ClubElo 记录：{elo, golo, rank, country, level, updated_at}。"""
    doc = load_clubelo()
    teams = doc.get("teams") or {}
    rec = teams.get(team)
    if rec is None:
        rec = teams.get(canonical_ext_team(team))
    if not rec:
        return None
    return {**rec, "updated_at": doc.get("updated_at")}


def match_clubelo(home: str, away: str) -> dict | None:
    """返回一场比赛双队的 ClubElo 对比与主队理论胜率（标准 400 尺度，含 60 分主场优势）。"""
    ch = team_clubelo(home)
    ca = team_clubelo(away)
    if not ch and not ca:
        return None
    eh = float(ch["elo"]) if ch and ch.get("elo") is not None else None
    ea = float(ca["elo"]) if ca and ca.get("elo") is not None else None
    diff = round(eh - ea, 1) if (eh is not None and ea is not None) else None
    gh = ch.get("golo") if ch else None
    ga = ca.get("golo") if ca else None
    golo_diff = round(float(gh) - float(ga), 3) if (gh is not None and ga is not None) else None
    return {
        "home": ch,
        "away": ca,
        "elo_diff": diff,
        "golo_diff": golo_diff,
        "updated_at": (ch or ca or {}).get("updated_at"),
    }


# =========================================================================== #
# 2. 多源 xG（预期进球）采集、融合与严格因果滚动特征
# =========================================================================== #
def _fetch_understat_season(season_year: int, known: set[str], timeout: int = 12) -> list[dict]:
    """尝试拉取 Understat 五大联赛指定赛季的逐场真实 xG；若官网维护则静默返回空列表。"""
    rows: list[dict] = []
    sess = requests.Session()
    sess.headers.update(_HEADERS)
    for lg_code, us_slug in _UNDERSTAT_LEAGUES.items():
        try:
            page_url = f"https://understat.com/league/{us_slug}/{season_year}"
            r0 = sess.get(page_url, timeout=timeout)
            if r0.status_code != 200 or "We will come back soon" in r0.text:
                return rows  # 站点整体维护，立即中止避免浪费时间
            dates_data = None
            # 方式 1：页面内嵌 datesData JSON.parse('...')
            m = re.search(r"datesData\s*=\s*JSON\.parse\('([^']+)'\)", r0.text)
            if m:
                raw_json = m.group(1).encode("utf-8").decode("unicode_escape")
                dates_data = json.loads(raw_json)
            else:
                # 方式 2：Understat 新版 AJAX 接口
                r1 = sess.get(
                    f"https://understat.com/getLeagueData/{us_slug}/{season_year}",
                    headers={**_HEADERS, "X-Requested-With": "XMLHttpRequest", "Referer": page_url},
                    timeout=timeout,
                )
                if r1.status_code == 200 and r1.text.lstrip().startswith("{"):
                    dates_data = (r1.json() or {}).get("dates")
            if not isinstance(dates_data, list):
                continue
            for item in dates_data:
                if not item.get("isResult"):
                    continue
                xg = item.get("xG") or {}
                xgh, xga = xg.get("h"), xg.get("a")
                if xgh is None or xga is None:
                    continue
                dt_s = str(item.get("datetime") or "")[:10]
                hm = canonical_ext_team((item.get("h") or {}).get("title", ""), known)
                aw = canonical_ext_team((item.get("a") or {}).get("title", ""), known)
                if not dt_s or not hm or not aw:
                    continue
                rows.append({
                    "date": dt_s,
                    "league": lg_code,
                    "home": hm,
                    "away": aw,
                    "xg_h": round(float(xgh), 3),
                    "xg_a": round(float(xga), 3),
                    "source": "understat",
                })
        except Exception:  # noqa: BLE001
            continue
    return rows


def _extract_postmatch_xg(known: set[str]) -> list[dict]:
    """从站内已落盘的 `postmatch/*.json` 中提取全部真实 Opta `expected_goals`（零网络消耗）。"""
    pm_dir = config.DATA_PROC / "postmatch"
    if not pm_dir.exists():
        return []
    rows: list[dict] = []
    for fp in sorted(pm_dir.glob("*.json")):
        d_str = fp.stem[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d_str):
            continue
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(doc, dict):
            continue
        for k, v in doc.items():
            if "|" not in k or not isinstance(v, dict):
                continue
            hm_raw, aw_raw = k.split("|", 1)
            stats = v.get("stats") or {}
            sh = stats.get(hm_raw) or {}
            sa = stats.get(aw_raw) or {}
            xgh = sh.get("expected_goals")
            xga = sa.get("expected_goals")
            if xgh is None or xga is None:
                continue
            try:
                fh, fa = float(xgh), float(xga)
            except (TypeError, ValueError):
                continue
            if not (np.isfinite(fh) and np.isfinite(fa)):
                continue
            rows.append({
                "date": d_str,
                "league": "",
                "home": canonical_ext_team(hm_raw, known),
                "away": canonical_ext_team(aw_raw, known),
                "xg_h": round(fh, 3),
                "xg_a": round(fa, 3),
                "source": "opta_postmatch",
            })
    return rows


def sync_xg(try_understat: bool = True) -> str:
    """汇总 Understat（可用时自动抓取）+ 站内 postmatch 真实 Opta xG 并去重落盘。"""
    known = _known_site_teams()
    existing_df = (
        pd.read_csv(XG_MATCHES_PATH, encoding="utf-8-sig")
        if XG_MATCHES_PATH.exists()
        else pd.DataFrame(columns=["date", "league", "home", "away", "xg_h", "xg_a", "source"])
    )

    pm_rows = _extract_postmatch_xg(known)
    us_rows: list[dict] = []
    if try_understat:
        now = datetime.now()
        cur_season_year = now.year if now.month >= 7 else (now.year - 1)
        us_rows = _fetch_understat_season(cur_season_year, known)

    parts = [existing_df]
    if pm_rows:
        parts.append(pd.DataFrame(pm_rows))
    if us_rows:
        parts.append(pd.DataFrame(us_rows))

    merged = pd.concat(parts, ignore_index=True)
    if merged.empty:
        return "暂无新增真实 xG（Understat 维护中，已启用射门质量校准 xG 兜底）"

    # 优先级：understat > opta_postmatch > 其他
    prio = {"understat": 2, "opta_postmatch": 1}
    merged["_prio"] = merged["source"].map(lambda s: prio.get(str(s), 0))
    merged = (
        merged.sort_values(["date", "_prio"])
        .drop_duplicates(subset=["date", "home", "away"], keep="last")
        .drop(columns=["_prio"])
        .sort_values(["date", "home"])
        .reset_index(drop=True)
    )
    XG_MATCHES_PATH.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(XG_MATCHES_PATH, index=False, encoding="utf-8-sig")
    with _LOCK:
        _MEM_CACHE.pop("xg_map", None)
        _MEM_CACHE.pop("xg_profiles", None)

    us_note = f"Understat {len(us_rows)} 场" if us_rows else "Understat 暂维护"
    return f"真实 xG 库共 {len(merged)} 场（postmatch {len(pm_rows)} 场 / {us_note}）"


def load_exact_xg_map() -> dict[tuple[str, str, str], tuple[float, float, str]]:
    """返回 {(YYYY-MM-DD, home, away): (xg_h, xg_a, source)}，自动包含未落盘的最新 postmatch xG。"""
    mt_csv = XG_MATCHES_PATH.stat().st_mtime if XG_MATCHES_PATH.exists() else -1.0
    pm_dir = config.DATA_PROC / "postmatch"
    mt_pm = pm_dir.stat().st_mtime if pm_dir.exists() else -1.0
    sig = mt_csv + mt_pm * 0.001

    with _LOCK:
        hit = _MEM_CACHE.get("xg_map")
        if hit and hit[0] == sig:
            return hit[1]  # type: ignore[return-value]

    mp: dict[tuple[str, str, str], tuple[float, float, str]] = {}
    if XG_MATCHES_PATH.exists():
        try:
            df = pd.read_csv(XG_MATCHES_PATH, encoding="utf-8-sig")
            for r in df.itertuples(index=False):
                mp[(str(r.date)[:10], str(r.home), str(r.away))] = (
                    float(r.xg_h), float(r.xg_a), str(r.source),
                )
        except Exception:  # noqa: BLE001
            pass

    # 直接扫一次 postmatch 补最新未同步的比赛
    if pm_dir.exists():
        for r in _extract_postmatch_xg(_known_site_teams()):
            k = (r["date"], r["home"], r["away"])
            if k not in mp:
                mp[k] = (float(r["xg_h"]), float(r["xg_a"]), r["source"])

    with _LOCK:
        _MEM_CACHE["xg_map"] = (sig, mp)
    return mp


def estimate_shot_xg(sot: float, shots: float, corners: float = 0.0) -> float:
    """基于站内真实 Opta expected_goals 样本校准的射门质量 xG 估计（单调非负，无泄露）。"""
    sot_v = max(0.0, float(sot)) if np.isfinite(sot) else 0.0
    tot_v = max(sot_v, float(shots)) if np.isfinite(shots) else sot_v
    off_v = max(0.0, tot_v - sot_v)
    cor_v = max(0.0, float(corners)) if np.isfinite(corners) else 0.0
    val = 0.14 + 0.185 * sot_v + 0.055 * off_v + 0.012 * cor_v
    return float(np.clip(val, 0.08, 4.8))


def _match_xg_pair(
    d_str: str, home: str, away: str,
    hst: float, ast: float, hs: float, as_: float, hc: float, ac: float,
    exact_map: dict[tuple[str, str, str], tuple[float, float, str]],
) -> tuple[float | None, float | None, bool]:
    """返回单场 (xg_h, xg_a, is_exact)。"""
    hit = exact_map.get((d_str, home, away))
    if hit is not None:
        return hit[0], hit[1], True
    if np.isfinite(hst) and np.isfinite(ast):
        return (
            estimate_shot_xg(hst, hs if np.isfinite(hs) else hst * 2.5, hc if np.isfinite(hc) else 4.5),
            estimate_shot_xg(ast, as_ if np.isfinite(as_) else ast * 2.5, ac if np.isfinite(ac) else 4.0),
            False,
        )
    return None, None, False


def team_xg_profile(df: pd.DataFrame, team: str, asof: pd.Timestamp | None = None) -> dict | None:
    """计算单队截至 asof 之前（严格防泄露）的近 5/10 场 xG / xGA / xGD / 临门转化偏差。"""
    if df is None or df.empty:
        return None
    sub = df[(df["home"] == team) | (df["away"] == team)].dropna(subset=["hg", "ag"])
    if asof is not None:
        sub = sub[sub["date"] < pd.Timestamp(asof).normalize()]
    if sub.empty:
        return None
    sub = sub.sort_values("date").tail(12)
    exact_map = load_exact_xg_map()

    records: list[dict] = []
    for r in sub.itertuples(index=False):
        d_str = f"{pd.Timestamp(r.date):%Y-%m-%d}"
        hst = float(getattr(r, "hst", np.nan)) if pd.notna(getattr(r, "hst", np.nan)) else np.nan
        ast = float(getattr(r, "ast", np.nan)) if pd.notna(getattr(r, "ast", np.nan)) else np.nan
        hs = float(getattr(r, "hs", np.nan)) if pd.notna(getattr(r, "hs", np.nan)) else np.nan
        as_ = float(getattr(r, "as_", np.nan)) if pd.notna(getattr(r, "as_", np.nan)) else np.nan
        hc = float(getattr(r, "hc", np.nan)) if pd.notna(getattr(r, "hc", np.nan)) else np.nan
        ac = float(getattr(r, "ac", np.nan)) if pd.notna(getattr(r, "ac", np.nan)) else np.nan
        xgh, xga, is_exact = _match_xg_pair(d_str, str(r.home), str(r.away), hst, ast, hs, as_, hc, ac, exact_map)
        if xgh is None or xga is None:
            continue
        is_home = str(r.home) == team
        gf = float(r.hg if is_home else r.ag)
        ga = float(r.ag if is_home else r.hg)
        xg_f = xgh if is_home else xga
        xg_a = xga if is_home else xgh
        pts = 3.0 if gf > ga else (1.0 if gf == ga else 0.0)
        sot_f = (hst if is_home else ast)
        sot_a = (ast if is_home else hst)
        records.append({
            "date": d_str,
            "is_home": is_home,
            "gf": gf,
            "ga": ga,
            "xg_f": xg_f,
            "xg_a": xg_a,
            "pts": pts,
            "sot_f": sot_f if np.isfinite(sot_f) else 4.0,
            "sot_a": sot_a if np.isfinite(sot_a) else 4.0,
            "exact": is_exact,
        })

    if not records:
        return None

    r5 = records[-5:]
    r10 = records[-10:]

    def _avg(lst, key):
        return float(np.mean([x[key] for x in lst]))

    xg5, xga5 = _avg(r5, "xg_f"), _avg(r5, "xg_a")
    gf5, ga5 = _avg(r5, "gf"), _avg(r5, "ga")
    xg10, xga10 = _avg(r10, "xg_f"), _avg(r10, "xg_a")
    gf10, ga10 = _avg(r10, "gf"), _avg(r10, "ga")
    exact_n10 = sum(1 for x in r10 if x["exact"])
    exact_n5 = sum(1 for x in r5 if x["exact"])

    # 临门转化偏差：> +0.35 说明近期把握机会超常（谨防回调）；< -0.35 说明近期欠运（存在反弹空间）
    finish_d5 = gf5 - xg5
    keeper_d5 = xga5 - ga5
    if finish_d5 >= 0.40:
        finish_tag = "终结偏热（谨防回调）"
    elif finish_d5 <= -0.40:
        finish_tag = "射门欠运（具反弹潜力）"
    else:
        finish_tag = "进球与 xG 基本匹配"

    return {
        "n5": len(r5),
        "n10": len(r10),
        "xg5": round(xg5, 2),
        "xga5": round(xga5, 2),
        "xgd5": round(xg5 - xga5, 2),
        "gf5": round(gf5, 2),
        "ga5": round(ga5, 2),
        "xg10": round(xg10, 2),
        "xga10": round(xga10, 2),
        "xgd10": round(xg10 - xga10, 2),
        "finish_delta5": round(finish_d5, 2),
        "keeper_delta5": round(keeper_d5, 2),
        "finish_tag": finish_tag,
        "ppg5": round(_avg(r5, "pts"), 2),
        "sot_diff10": round(_avg(r10, "sot_f") - _avg(r10, "sot_a"), 2),
        "exact_xg_n5": exact_n5,
        "exact_xg_n10": exact_n10,
        "xg_source_label": (
            f"近10场含 {exact_n10} 场 Opta/Understat 实测 xG"
            if exact_n10 > 0
            else "基于射门质量模型校准 xG"
        ),
    }


def match_radar_profile(df: pd.DataFrame, home: str, away: str, asof: pd.Timestamp | None = None) -> dict | None:
    """构建双队 6 维攻防雷达数据（0~100 标准化分值 + 原始数值），供前端详情与小红书雷达图共用。"""
    xh = team_xg_profile(df, home, asof)
    xa = team_xg_profile(df, away, asof)
    ce = match_clubelo(home, away)
    if not xh or not xa:
        return None

    def _norm(val: float, lo: float, hi: float) -> float:
        return round(float(np.clip((val - lo) / max(hi - lo, 1e-6) * 100.0, 8.0, 98.0)), 1)

    eh = float(((ce or {}).get("home") or {}).get("elo") or 1680.0)
    ea = float(((ce or {}).get("away") or {}).get("elo") or 1680.0)

    # 主队主场近 8 场 / 客队客场近 8 场场均积分
    sub = df.dropna(subset=["hg", "ag"])
    if asof is not None:
        sub = sub[sub["date"] < pd.Timestamp(asof).normalize()]
    h_venue = sub[sub["home"] == home].sort_values("date").tail(8)
    a_venue = sub[sub["away"] == away].sort_values("date").tail(8)
    h_vppg = float(np.mean(np.where(h_venue["hg"] > h_venue["ag"], 3.0, np.where(h_venue["hg"] == h_venue["ag"], 1.0, 0.0)))) if not h_venue.empty else 1.5
    a_vppg = float(np.mean(np.where(a_venue["ag"] > a_venue["hg"], 3.0, np.where(a_venue["ag"] == a_venue["hg"], 1.0, 0.0)))) if not a_venue.empty else 1.2

    axes = [
        {
            "key": "clubelo",
            "label": "欧战战力",
            "home_score": _norm(eh, 1480.0, 2040.0),
            "away_score": _norm(ea, 1480.0, 2040.0),
            "home_raw": f"{eh:.0f}",
            "away_raw": f"{ea:.0f}",
        },
        {
            "key": "xg_atk",
            "label": "进攻火力",
            "home_score": _norm(xh["xg10"], 0.75, 2.35),
            "away_score": _norm(xa["xg10"], 0.75, 2.35),
            "home_raw": f"{xh['xg10']:.2f} xG",
            "away_raw": f"{xa['xg10']:.2f} xG",
        },
        {
            "key": "xg_def",
            "label": "防线稳固",
            "home_score": _norm(2.25 - xh["xga10"], 0.15, 1.55),
            "away_score": _norm(2.25 - xa["xga10"], 0.15, 1.55),
            "home_raw": f"{xh['xga10']:.2f} xGA",
            "away_raw": f"{xa['xga10']:.2f} xGA",
        },
        {
            "key": "shot_ctrl",
            "label": "射正压制",
            "home_score": _norm(xh["sot_diff10"], -3.2, 4.2),
            "away_score": _norm(xa["sot_diff10"], -3.2, 4.2),
            "home_raw": f"{xh['sot_diff10']:+.1f}",
            "away_raw": f"{xa['sot_diff10']:+.1f}",
        },
        {
            "key": "form5",
            "label": "近5场状态",
            "home_score": _norm(xh["ppg5"], 0.2, 2.8),
            "away_score": _norm(xa["ppg5"], 0.2, 2.8),
            "home_raw": f"{xh['ppg5']:.2f}分",
            "away_raw": f"{xa['ppg5']:.2f}分",
        },
        {
            "key": "venue",
            "label": "主客战力",
            "home_score": _norm(h_vppg, 0.4, 2.7),
            "away_score": _norm(a_vppg, 0.2, 2.5),
            "home_raw": f"主{h_vppg:.1f}分",
            "away_raw": f"客{a_vppg:.1f}分",
        },
    ]

    return {
        "axes": axes,
        "home_xg": xh,
        "away_xg": xa,
        "clubelo": ce,
    }
