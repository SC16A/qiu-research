"""API-Football（api-sports.io）接入：伤停与首发。

免费档的限制（实测）：
- 100 次/天、10 次/分钟
- `league + season` 查询被限制在 2022–2024 赛季
- 但 `fixtures?date=` 与 `injuries?fixture=`、`fixtures/lineups?fixture=` 可用

所以策略是：按日期取当天赛程（1 次请求），再按 fixture id 逐个取伤停/首发。
每次请求都做缓存，避免重复消耗额度。
"""

from __future__ import annotations

import json
import os
import ssl
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import config

BASE = "https://v3.football.api-sports.io"
LEAGUES = {39: "E0", 78: "D1", 140: "SP1", 135: "I1", 61: "F1"}

# API-Football 队名 -> 本地队名（只写不一致的，其余靠精确/归一化匹配）
TEAM_ALIASES = {
    "Racing Santander": "Santander",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "Hamburger SV": "Hamburg",
    "Athletic Club": "Ath Bilbao",
    "Real Sociedad": "Sociedad",
    "Manchester City": "Man City",
    "Manchester United": "Man United",
    "Nottingham Forest": "Nott'm Forest",
    "Paris Saint Germain": "Paris SG",
    "Bayern Munich": "Bayern Munich",
    "Bayern München": "Bayern Munich",
    "FC Bayern München": "Bayern Munich",
    "Bayern Munchen": "Bayern Munich",
    "FC Bayern Munich": "Bayern Munich",
    "1. FC Köln": "FC Koln",
    "FC Köln": "FC Koln",
    "1. FC Koln": "FC Koln",
    "Borussia Dortmund": "Dortmund",
    "Borussia Monchengladbach": "M'gladbach",
    "Borussia Mönchengladbach": "M'gladbach",
    "Inter": "Inter",
    "AC Milan": "Milan",
    "Atletico Madrid": "Ath Madrid",
    "Atlético Madrid": "Ath Madrid",
    "Real Betis": "Betis",
    "Rayo Vallecano": "Vallecano",
    "Celta Vigo": "Celta",
    "Deportivo Alaves": "Alaves",
    "Deportivo Alavés": "Alaves",
    "Espanyol": "Espanol",
    "RCD Espanyol": "Espanol",
    "Málaga CF": "Malaga",
    "Deportivo La Coruña": "La Coruna",
    "Deportivo La Coruna": "La Coruna",
    "Sheffield United": "Sheffield United",
    "West Bromwich Albion": "West Brom",
    "Wolverhampton Wanderers": "Wolves",
    "Newcastle United": "Newcastle",
    "Tottenham Hotspur": "Tottenham",
    "Leeds United": "Leeds",
    "Leicester City": "Leicester",
    "Brighton Hove Albion": "Brighton",
    "Brighton & Hove Albion": "Brighton",
    "West Ham United": "West Ham",
    "Aston Villa": "Aston Villa",
    "Crystal Palace": "Crystal Palace",
    "Hull City": "Hull",
    "Ipswich Town": "Ipswich",
    "Coventry City": "Coventry",
    "St Pauli": "St Pauli",
    "St. Pauli": "St Pauli",
    "Mainz 05": "Mainz",
    "FSV Mainz 05": "Mainz",
    "Bayer Leverkusen": "Leverkusen",
    "VfB Stuttgart": "Stuttgart",
    "VfL Wolfsburg": "Wolfsburg",
    "SC Freiburg": "Freiburg",
    "TSG Hoffenheim": "Hoffenheim",
    "Werder Bremen": "Werder Bremen",
    "Union Berlin": "Union Berlin",
    "FC Augsburg": "Augsburg",
    "1. FC Heidenheim": "Heidenheim",
    "Heidenheim": "Heidenheim",
    "Holstein Kiel": "Holstein Kiel",
    "VfL Bochum": "Bochum",
    "Schalke 04": "Schalke 04",
    "Hertha BSC": "Hertha",
    "SC Paderborn 07": "Paderborn",
    "SV Elversberg": "Elversberg",
    "Spezia": "Spezia",
    "Hellas Verona": "Verona",
    "Parma Calcio 1913": "Parma",
    "AC Monza": "Monza",
    "AS Roma": "Roma",
    "SS Lazio": "Lazio",
    "SSC Napoli": "Napoli",
    "Juventus": "Juventus",
    "FC Internazionale Milano": "Inter",
    "Fiorentina": "Fiorentina",
    "Bologna": "Bologna",
    "Torino": "Torino",
    "Udinese": "Udinese",
    "Cagliari": "Cagliari",
    "Genoa": "Genoa",
    "Lecce": "Lecce",
    "Venezia": "Venezia",
    "Como": "Como",
    "Frosinone": "Frosinone",
    "Sassuolo": "Sassuolo",
    "US Sassuolo": "Sassuolo",
    "Paris FC": "Paris FC",
    "Olympique Marseille": "Marseille",
    "Olympique Lyonnais": "Lyon",
    "Lille": "Lille",
    "LOSC Lille": "Lille",
    "Monaco": "Monaco",
    "AS Monaco": "Monaco",
    "Rennes": "Rennes",
    "Stade Rennais": "Rennes",
    "Nice": "Nice",
    "OGC Nice": "Nice",
    "Lens": "Lens",
    "RC Lens": "Lens",
    "Strasbourg": "Strasbourg",
    "RC Strasbourg Alsace": "Strasbourg",
    "Nantes": "Nantes",
    "Toulouse": "Toulouse",
    "Brest": "Brest",
    "Stade Brestois 29": "Brest",
    "Reims": "Reims",
    "Stade de Reims": "Reims",
    "Le Havre": "Le Havre",
    "Auxerre": "Auxerre",
    "Angers": "Angers",
    "Angers SCO": "Angers",
    "Lorient": "Lorient",
    "Metz": "Metz",
    "Saint-Etienne": "St Etienne",
    "Le Mans": "Le Mans",
    "Troyes": "Troyes",
    "Ajaccio": "Ajaccio",
    "Bordeaux": "Bordeaux",
}

_STOP = {"fc", "cf", "ac", "sc", "sv", "vfb", "vfl", "tsg", "fsv", "ssc", "as",
         "us", "ogc", "osc", "rc", "rcd", "sd", "ud", "ca", "club", "de",
         "futbol", "calcio", "sad", "1", "05", "07", "04", "1899", "1901"}

_CALLS: deque[float] = deque()
_CACHE_DIR = config.ROOT / "data" / "cache" / "af"
_MIN_INTERVAL = 6.5          # 秒/次，保持在 10 次/分钟以内


def api_key() -> str:
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if key:
        return key
    p = config.ROOT / "data" / "apifootball_key.txt"
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def _throttle() -> None:
    """保证任意两次调用至少间隔 _MIN_INTERVAL，且一分钟内不超过 9 次。"""
    now = time.time()
    while _CALLS and now - _CALLS[0] > 60:
        _CALLS.popleft()
    if _CALLS:
        gap = now - _CALLS[-1]
        if gap < _MIN_INTERVAL:
            time.sleep(_MIN_INTERVAL - gap)
    now = time.time()
    while _CALLS and now - _CALLS[0] > 60:
        _CALLS.popleft()
    if len(_CALLS) >= 9:
        wait = 61 - (now - _CALLS[0])
        if wait > 0:
            time.sleep(wait)
    _CALLS.append(time.time())


def sync_quota() -> int | None:
    """调用 API-Football 免费的 /status 接口（消耗 0 额度），用服务端真实已用次数校准本地计数。"""
    from .usage import set_count

    key = api_key()
    if not key:
        return None
    req = urllib.request.Request(BASE + "/status", headers={"x-apisports-key": key})
    try:
        with urllib.request.urlopen(req, timeout=12, context=_ctx()) as r:
            d = json.loads(r.read().decode())
        cur = ((d.get("response") or {}).get("requests") or {}).get("current")
        if cur is not None:
            return set_count("api_football", int(cur))
    except Exception:  # noqa: BLE001
        return None
    return None


def _get(path: str, params: dict | None = None) -> dict:
    from .usage import daily_limit, ensure, record, set_count

    key = api_key()
    if not key:
        raise RuntimeError("未配置 API-Football key")
    ensure("api_football")          # 额度用尽就别发请求了
    tag = ("statistics" if "statistics" in path else
           "lineups" if "lineups" in path else
           "injuries" if "injuries" in path else
           "odds" if "odds" in path else
           "fixtures" if "fixtures" in path else "other")
    record("api_football", tag=tag)
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    payload = None
    for attempt in range(3):
        _throttle()
        req = urllib.request.Request(url, headers={"x-apisports-key": key})
        try:
            with urllib.request.urlopen(req, timeout=30, context=_ctx()) as r:
                rem_hdr = r.headers.get("x-ratelimit-requests-remaining")
                lim_hdr = r.headers.get("x-ratelimit-requests-limit")
                payload = json.loads(r.read().decode())
                if rem_hdr is not None:
                    try:
                        lim_v = int(lim_hdr) if lim_hdr else (daily_limit("api_football") or 100)
                        set_count("api_football", max(0, lim_v - int(rem_hdr)))
                    except (TypeError, ValueError):
                        pass
        except urllib.error.HTTPError as exc:
            payload = {"response": [], "errors": {"http": exc.code}}
        errors = payload.get("errors") or {}
        err_items = errors.items() if isinstance(errors, dict) else []
        daily_exhausted = any(
            "limit for the day" in str(v).lower() or "request limit" in str(v).lower()
            for _, v in err_items
        )
        if daily_exhausted:
            set_count("api_football", daily_limit("api_football") or 100)
            raise RuntimeError("API-Football 今日 UTC 额度已耗尽，自动熔断停止后续请求")
        limited = any("rate" in str(k).lower() or "rate" in str(v).lower()
                      for k, v in err_items)
        if not limited:
            return payload
        time.sleep(25)          # 被限流就等一会儿再试
    return payload or {"response": [], "errors": {"rate": "retry exhausted"}}


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    s = "".join(ch if (ch.isalnum() or ch == " ") else " " for ch in s.lower())
    return " ".join(t for t in s.split() if t and t not in _STOP)


def match_team(api_name: str, known: dict[str, str]) -> str | None:
    """把 API 队名映射到本地队名；known 是 {归一化名: 本地名}。"""
    if api_name in TEAM_ALIASES:
        return TEAM_ALIASES[api_name]
    n = normalize(api_name)
    if n in known:
        return known[n]
    # 允许“包含”式匹配，但必须唯一
    cands = {v for k, v in known.items() if n and (n in k or k in n)}
    return cands.pop() if len(cands) == 1 else None


def fixtures_of_date(day, known: dict[str, str], ttl_hours: float = 12.0) -> list[dict]:
    """当天五大联赛赛程（1 次请求，带缓存），队名已映射；过去日期永久复用缓存避免 postmatch 重复消耗。"""
    day_ts = pd.Timestamp(day).normalize()
    key = day_ts.strftime("%Y-%m-%d")
    today_ts = pd.Timestamp.now().normalize()
    eff_ttl = max(ttl_hours, 24.0 * 30) if day_ts < today_ts else ttl_hours
    cached = _cached("fixtures", 0, 1e9) or {}
    if key in cached:
        ts, payload = cached[key]
        cur_ttl = eff_ttl if payload else min(eff_ttl, 6.0)
        if (time.time() - ts) / 3600 <= cur_ttl:
            return payload
    d = _get("/fixtures", {"date": key})
    out = []
    for m in d.get("response", []):
        lg = LEAGUES.get(m["league"]["id"])
        if lg is None:
            continue
        home = match_team(m["teams"]["home"]["name"], known)
        away = match_team(m["teams"]["away"]["name"], known)
        if not home or not away:
            continue
        out.append({"id": m["fixture"]["id"], "league": lg, "home": home,
                    "away": away, "utc": m["fixture"]["date"]})
    # 只要接口无报错，空赛程日也缓存 6 小时，防止反复空查烧额度
    if not (d.get("errors") or {}):
        cached = _cached("fixtures", 0, 1e9) or {}
        cached[key] = [time.time(), out]
        _store("fixtures", 0, cached)
    return out


def _cache_path(kind: str, fid: int) -> Path:
    return _CACHE_DIR / kind / f"{fid}.json"


def _cached(kind: str, fid: int, ttl_hours: float):
    p = _cache_path(kind, fid)
    if not p.exists():
        return None
    age = (time.time() - p.stat().st_mtime) / 3600
    if age > ttl_hours:
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _store(kind: str, fid: int, data) -> None:
    p = _cache_path(kind, fid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def injuries(fid: int, ttl_hours: float = 6.0) -> list[dict]:
    hit = _cached("injuries", fid, ttl_hours)
    if hit is not None:
        return hit
    d = _get("/injuries", {"fixture": fid})
    rows = []
    for it in d.get("response", []):
        rows.append({
            "team": it["team"]["name"],
            "player": it["player"]["name"],
            "type": it["player"].get("type", ""),
            "reason": it["player"].get("reason", ""),
        })
    _store("injuries", fid, rows)
    return rows


def lineups(fid: int, ttl_hours: float = 0.2) -> dict:
    hit = _cached("lineups", fid, ttl_hours)
    if hit is not None:
        return hit
    d = _get("/fixtures/lineups", {"fixture": fid})
    out = {"teams": [], "errors": d.get("errors") or {}}
    for lu in d.get("response", []):
        start_xi = lu.get("startXI", [])
        substitutes = lu.get("substitutes", [])
        out["teams"].append({
            "team": lu["team"]["name"],
            "formation": lu.get("formation"),
            "startXI": [p["player"]["name"] for p in start_xi],
            "startXI_detail": [
                {
                    "name": p["player"]["name"],
                    "number": p["player"].get("number"),
                    "pos": p["player"].get("pos"),
                    "grid": p["player"].get("grid"),
                }
                for p in start_xi
            ],
            "subs": [p["player"]["name"] for p in substitutes],
            "subs_detail": [
                {
                    "name": p["player"]["name"],
                    "number": p["player"].get("number"),
                    "pos": p["player"].get("pos"),
                }
                for p in substitutes
            ],
        })
    if out["teams"]:            # 没公布就不缓存，避免 12 分钟内一直拿到空结果
        _store("lineups", fid, out)
    return out


_KNOWN_CACHE: dict = {}


def known_teams() -> dict[str, str]:
    if "v" not in _KNOWN_CACHE:
        _KNOWN_CACHE["v"] = _known_teams()
    return _KNOWN_CACHE["v"]


def lineups_for_match(league: str, home: str, away: str, day) -> dict | None:
    """按本地口径（联赛+主客队+日期）找到 fixture 并取首发。"""
    known = known_teams()
    for f in fixtures_of_date(day, known):
        if f["league"] == league and f["home"] == home and f["away"] == away:
            return lineups(f["id"])
    return None


def _known_teams() -> dict[str, str]:
    df = pd.read_csv(config.DATA_PROC / "matches.csv",
                     usecols=["league", "home", "away"], encoding="utf-8-sig")
    known: dict[str, str] = {}
    for col in ("home", "away"):
        for t in df[col].dropna().unique():
            known.setdefault(normalize(t), str(t))
    return known


def sync_injuries(days: int = 1, on_progress=None) -> dict:
    """同步未来几天的伤停：每天 2 次请求（赛程 + 伤停批量）。"""
    known = _known_teams()
    today = pd.Timestamp.now().normalize()
    rows: list[dict] = []
    fixture_count = 0
    requests = 0

    for i in range(max(1, days)):
        day = today + pd.Timedelta(days=i)
        fixtures = fixtures_of_date(day, known)
        requests += 1
        ids = {f["id"] for f in fixtures}
        fixture_count += len(fixtures)
        if on_progress:
            on_progress(f"{day:%m-%d} 赛程 {len(fixtures)} 场")

        d = _get("/injuries", {"date": day.strftime("%Y-%m-%d")})
        requests += 1
        n_day = 0
        for it in d.get("response", []):
            fid = (it.get("fixture") or {}).get("id")
            if fid not in ids:
                continue
            team = match_team(it["team"]["name"], known) or it["team"]["name"]
            ptype = (it["player"].get("type") or "").lower()
            status = "doubt" if "question" in ptype else "out"
            rows.append({"date": day, "team": team,
                         "player": it["player"]["name"], "status": status,
                         "impact": float("nan")})
            n_day += 1
        if on_progress:
            on_progress(f"{day:%m-%d} 伤停 {n_day} 条")

    out = pd.DataFrame(rows, columns=["date", "team", "player", "status", "impact"])
    out = out.drop_duplicates(subset=["date", "team", "player"])
    path = config.DATA_PROC / "injuries_auto.csv"
    out.to_csv(path, index=False, encoding="utf-8-sig")
    return {"fixtures": fixture_count, "rows": len(out), "path": str(path),
            "requests": requests}

def _uk_date_time(utc_str: str) -> tuple[pd.Timestamp | None, str]:
    """UTC 时间 -> 英国当地时间 (日期, HH:MM)（本地赛程统一用英国时间）。"""
    try:
        dt = datetime.strptime(utc_str, "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc)
    except Exception:  # noqa: BLE001
        try:
            dt = datetime.strptime(utc_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            return None, ""
    from .timeutil import uk_offset_hours

    naive = dt.replace(tzinfo=None)
    local = naive + timedelta(hours=uk_offset_hours(naive))
    return pd.Timestamp(local.date()), local.strftime("%H:%M")


def _uk_time(utc_str: str) -> str:
    """UTC 时间 -> 英国当地时间 HH:MM（本地赛程用英国时间）。"""
    _, hhmm = _uk_date_time(utc_str)
    return hhmm


def sync_upcoming(days: int = 3, on_progress=None) -> dict:
    """把今天..今天+N 天缺失的赛程补进 processed/upcoming.csv。

    只对尚未覆盖到的日期发请求（通常 0–3 次），保留已有行的赔率与亚盘列不动。
    """
    path = config.DATA_PROC / "upcoming.csv"
    cols = ["date", "time", "league", "home", "away",
            "odds_h", "odds_d", "odds_a", "ah_line", "ah_h", "ah_a"]
    if path.exists():
        cur = pd.read_csv(path, parse_dates=["date"], encoding="utf-8-sig")
    else:
        cur = pd.DataFrame(columns=cols)
    for c in cols:
        if c not in cur.columns:
            cur[c] = "" if c == "time" else float("nan")

    have = set(pd.to_datetime(cur["date"]).dt.normalize()) if len(cur) else set()
    existing_keys = {
        (pd.Timestamp(r.date).normalize(), str(r.league), str(r.home), str(r.away))
        for r in cur.itertuples(index=False)
        if pd.notna(r.date)
    }
    today = pd.Timestamp.now().normalize()
    known = known_teams()

    new_rows, requests = [], 0
    for i in range(0, max(1, days) + 1):
        day = today + pd.Timedelta(days=i)
        if day in have:
            continue
        try:
            fixtures = fixtures_of_date(day, known, ttl_hours=6)
        except Exception as exc:  # noqa: BLE001
            if on_progress:
                on_progress(f"{day:%m-%d} 失败：{exc}")
            continue
        requests += 1
        for f in fixtures:
            uk_day, uk_hhmm = _uk_date_time(f["utc"])
            d_val = uk_day if uk_day is not None else day
            k = (d_val.normalize(), str(f["league"]), str(f["home"]), str(f["away"]))
            if k in existing_keys:
                continue
            existing_keys.add(k)
            new_rows.append({
                "date": d_val, "time": uk_hhmm,
                "league": f["league"], "home": f["home"], "away": f["away"],
                "odds_h": float("nan"), "odds_d": float("nan"), "odds_a": float("nan"),
                "ah_line": float("nan"), "ah_h": float("nan"), "ah_a": float("nan"),
            })
        if on_progress:
            on_progress(f"{day:%m-%d} 赛程 {len(fixtures)} 场")

    if new_rows:
        add_df = pd.DataFrame(new_rows, columns=cols)
        out = pd.concat([cur[cols] if len(cur) else cur, add_df], ignore_index=True)
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
        out["time"] = out["time"].fillna("").astype(str)
        out = out.dropna(subset=["date"])
        out = out.drop_duplicates(subset=["date", "league", "home", "away"],
                                  keep="first")
        out = out.sort_values(["date", "time"]).reset_index(drop=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path, index=False, encoding="utf-8-sig")
    else:
        out = cur

    return {"added": len(new_rows), "requests": requests,
            "days": int(pd.to_datetime(out["date"]).dt.normalize().nunique())
            if len(out) else 0}


STAT_LABELS = {
    "expected_goals": "预期进球 (xG)",
    "Ball Possession": "控球率",
    "Shots on Goal": "射正",
    "Total Shots": "射门",
    "Shots insidebox": "禁区内射门",
    "Shots off Goal": "射偏",
    "Blocked Shots": "封堵",
    "Corner Kicks": "角球",
    "Goalkeeper Saves": "门将扑救",
    "Fouls": "犯规",
    "Offsides": "越位",
    "Yellow Cards": "黄牌",
    "Red Cards": "红牌",
    "Total passes": "传球",
    "Passes accurate": "传球成功",
    "Passes %": "传球成功率",
}


def fixture_id_for(league: str, home: str, away: str, day) -> int | None:
    """按本地口径找 fixture id（用日期赛程，有缓存）。"""
    known = known_teams()
    for f in fixtures_of_date(day, known):
        if f["league"] == league and f["home"] == home and f["away"] == away:
            return f["id"]
    return None


def match_stats(fid: int, ttl_hours: float = 24 * 30) -> dict:
    """单场技术统计（控球率/射正/角球…）。已完赛结果不再变化，缓存很久。"""
    hit = _cached("stats", fid, ttl_hours)
    if hit is not None:
        return hit
    d = _get("/fixtures/statistics", {"fixture": fid})
    out = {}
    for t in d.get("response", []):
        out[t["team"]["name"]] = {s["type"]: s["value"] for s in t["statistics"]}
    if out:
        _store("stats", fid, out)
    return out


def fixture_bundle(fid: int, ttl_hours: float = 24 * 60) -> dict:
    """单次 /fixtures?id= 请求一次性拉取技术统计 + 首发阵容 + 全场事件（进球/助攻/红黄牌/换人/VAR）+ 半全场比分。

    相比分别调 statistics + lineups + events 节省 66% 额度，并永久落盘缓存。
    """
    hit = _cached("bundle", fid, ttl_hours)
    if hit is not None:
        return hit

    d = _get("/fixtures", {"id": fid})
    resp = d.get("response") or []
    if not resp:
        return {}

    blk = resp[0]
    teams_info = blk.get("teams") or {}
    home_id = (teams_info.get("home") or {}).get("id")
    home_api = (teams_info.get("home") or {}).get("name") or ""
    away_id = (teams_info.get("away") or {}).get("id")
    away_api = (teams_info.get("away") or {}).get("name") or ""

    # 1. 技术统计
    stats_out: dict[str, dict] = {}
    for t in blk.get("statistics") or []:
        tname = (t.get("team") or {}).get("name")
        if tname:
            stats_out[tname] = {
                s["type"]: s["value"]
                for s in (t.get("statistics") or [])
                if s.get("type")
            }

    # 2. 首发与替补阵容
    lu_teams = []
    start_names_by_side: dict[str, set[str]] = {"home": set(), "away": set()}
    for lu in blk.get("lineups") or []:
        t_obj = lu.get("team") or {}
        t_name = t_obj.get("name") or ""
        t_id = t_obj.get("id")
        side_k = "home" if (home_id is not None and t_id == home_id) else "away"
        start_xi = lu.get("startXI") or []
        substitutes = lu.get("substitutes") or []
        for p in start_xi:
            pname = (p.get("player") or {}).get("name")
            if pname:
                start_names_by_side[side_k].add(pname.strip().lower())
        lu_teams.append({
            "team": t_name,
            "formation": lu.get("formation"),
            "startXI": [(p.get("player") or {}).get("name") for p in start_xi if (p.get("player") or {}).get("name")],
            "startXI_detail": [
                {
                    "name": (p.get("player") or {}).get("name"),
                    "number": (p.get("player") or {}).get("number"),
                    "pos": (p.get("player") or {}).get("pos"),
                    "grid": (p.get("player") or {}).get("grid"),
                }
                for p in start_xi
                if (p.get("player") or {}).get("name")
            ],
            "subs": [(p.get("player") or {}).get("name") for p in substitutes if (p.get("player") or {}).get("name")],
            "subs_detail": [
                {
                    "name": (p.get("player") or {}).get("name"),
                    "number": (p.get("player") or {}).get("number"),
                    "pos": (p.get("player") or {}).get("pos"),
                }
                for p in substitutes
                if (p.get("player") or {}).get("name")
            ],
        })
    lineups_out = {"teams": lu_teams, "errors": {}} if lu_teams else None

    # 3. 比赛事件（进球/助攻/红黄牌/换人/VAR）
    events_out: list[dict] = []
    for ev in blk.get("events") or []:
        t_obj = ev.get("team") or {}
        t_id = t_obj.get("id")
        t_name = t_obj.get("name") or ""
        if home_id is not None and t_id == home_id:
            side = "home"
        elif away_id is not None and t_id == away_id:
            side = "away"
        elif home_api and t_name == home_api:
            side = "home"
        else:
            side = "away"

        tm = ev.get("time") or {}
        elapsed = tm.get("elapsed")
        extra = tm.get("extra")
        ev_type = str(ev.get("type") or "").strip()
        ev_detail = str(ev.get("detail") or "").strip()
        p_name = ((ev.get("player") or {}).get("name") or "").strip()
        a_name = ((ev.get("assist") or {}).get("name") or "").strip()
        comments = (ev.get("comments") or "").strip() or None

        # 换人事件用首发名单二次校正「换下/换上」方向，确保绝不写反
        if ev_type.lower() == "subst" and p_name and a_name:
            s_set = start_names_by_side.get(side) or set()
            p_in_xi = p_name.lower() in s_set
            a_in_xi = a_name.lower() in s_set
            # 约定：player = 换下离场，assist = 换上登场
            if a_in_xi and not p_in_xi:
                p_name, a_name = a_name, p_name

        events_out.append({
            "elapsed": int(elapsed) if elapsed is not None else None,
            "extra": int(extra) if extra is not None else None,
            "side": side,
            "team": t_name,
            "type": ev_type,
            "detail": ev_detail,
            "player": p_name,
            "assist": a_name or None,
            "comments": comments,
        })

    # 4. 半全场比分
    sc = blk.get("score") or {}
    ht = sc.get("halftime") or {}
    ft = sc.get("fulltime") or {}
    score_out = {
        "ht": [ht.get("home"), ht.get("away")] if (ht.get("home") is not None and ht.get("away") is not None) else None,
        "ft": [ft.get("home"), ft.get("away")] if (ft.get("home") is not None and ft.get("away") is not None) else None,
    }

    bundle = {
        "fixture_id": int(fid),
        "home_api": home_api,
        "away_api": away_api,
        "stats": stats_out or None,
        "lineups": lineups_out,
        "events": events_out,
        "score": score_out,
    }
    if stats_out or events_out or lineups_out:
        _store("bundle", fid, bundle)
        if stats_out:
            _store("stats", fid, stats_out)
        if lineups_out:
            _store("lineups", fid, lineups_out)
    return bundle
