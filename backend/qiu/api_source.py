"""football-data.org v4 数据源：补齐最近几天的赛果。

上游 CSV（football-data.co.uk）通常延迟 1–3 天，这里用官方 API 把最近的
比赛结果拉下来合并进本地数据集，解决「前天/昨天的比分看不到」的问题。

需要 API Key（免费档即可）：
- 环境变量 FOOTBALL_DATA_TOKEN
- 或 data/api_key.txt
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import pandas as pd

from . import config

API_BASE = "https://api.football-data.org/v4"
# football-data.org 联赛代码 -> 本地联赛代码
COMPETITIONS = {"PL": "E0", "BL1": "D1", "PD": "SP1", "SA": "I1", "FL1": "F1"}

# API 队名 -> 本地队名（本地队名即模型内部键）
# 注意：必须显式维护，不要用模糊匹配——曾把 Espanyol 错配到 Barcelona。
TEAM_MAP: dict[str, str] = {
    # 英超
    "AFC Bournemouth": "Bournemouth",
    "Arsenal FC": "Arsenal",
    "Aston Villa FC": "Aston Villa",
    "Brentford FC": "Brentford",
    "Brighton & Hove Albion FC": "Brighton",
    "Chelsea FC": "Chelsea",
    "Coventry City FC": "Coventry",
    "Crystal Palace FC": "Crystal Palace",
    "Everton FC": "Everton",
    "Fulham FC": "Fulham",
    "Hull City AFC": "Hull",
    "Ipswich Town FC": "Ipswich",
    "Leeds United FC": "Leeds",
    "Liverpool FC": "Liverpool",
    "Manchester City FC": "Man City",
    "Manchester United FC": "Man United",
    "Newcastle United FC": "Newcastle",
    "Nottingham Forest FC": "Nott'm Forest",
    "Sunderland AFC": "Sunderland",
    "Tottenham Hotspur FC": "Tottenham",
    # 德甲
    "1. FC Köln": "FC Koln",
    "1. FC Union Berlin": "Union Berlin",
    "1. FSV Mainz 05": "Mainz",
    "Bayer 04 Leverkusen": "Leverkusen",
    "Borussia Dortmund": "Dortmund",
    "Borussia Mönchengladbach": "M'gladbach",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "FC Augsburg": "Augsburg",
    "FC Bayern München": "Bayern Munich",
    "FC Schalke 04": "Schalke 04",
    "Hamburger SV": "Hamburg",
    "RB Leipzig": "RB Leipzig",
    "SC Freiburg": "Freiburg",
    "SC Paderborn 07": "Paderborn",
    "SV 07 Elversberg": "Elversberg",
    "SV Werder Bremen": "Werder Bremen",
    "TSG 1899 Hoffenheim": "Hoffenheim",
    "VfB Stuttgart": "Stuttgart",
    # 西甲
    "Athletic Club": "Ath Bilbao",
    "CA Osasuna": "Osasuna",
    "Club Atlético de Madrid": "Ath Madrid",
    "Deportivo Alavés": "Alaves",
    "Elche CF": "Elche",
    "FC Barcelona": "Barcelona",
    "Getafe CF": "Getafe",
    "Levante UD": "Levante",
    "Málaga CF": "Malaga",
    "RC Celta de Vigo": "Celta",
    "RC Deportivo La Coruña": "La Coruna",
    "RCD Espanyol de Barcelona": "Espanol",
    "Rayo Vallecano de Madrid": "Vallecano",
    "Real Betis Balompié": "Betis",
    "Real Madrid CF": "Real Madrid",
    "Real Racing Club de Santander": "Santander",
    "Real Sociedad de Fútbol": "Sociedad",
    "Sevilla FC": "Sevilla",
    "Valencia CF": "Valencia",
    "Villarreal CF": "Villarreal",
    # 意甲
    "AC Milan": "Milan",
    "AC Monza": "Monza",
    "ACF Fiorentina": "Fiorentina",
    "AS Roma": "Roma",
    "Atalanta BC": "Atalanta",
    "Bologna FC 1909": "Bologna",
    "Cagliari Calcio": "Cagliari",
    "Como 1907": "Como",
    "FC Internazionale Milano": "Inter",
    "Frosinone Calcio": "Frosinone",
    "Genoa CFC": "Genoa",
    "Juventus FC": "Juventus",
    "Parma Calcio 1913": "Parma",
    "SS Lazio": "Lazio",
    "SSC Napoli": "Napoli",
    "Torino FC": "Torino",
    "US Lecce": "Lecce",
    "US Sassuolo Calcio": "Sassuolo",
    "Udinese Calcio": "Udinese",
    "Venezia FC": "Venezia",
    # 法甲
    "AJ Auxerre": "Auxerre",
    "AS Monaco FC": "Monaco",
    "Angers SCO": "Angers",
    "ES Troyes AC": "Troyes",
    "FC Lorient": "Lorient",
    "Le Havre AC": "Le Havre",
    "Le Mans FC": "Le Mans",
    "Lille OSC": "Lille",
    "OGC Nice": "Nice",
    "Olympique Lyonnais": "Lyon",
    "Olympique de Marseille": "Marseille",
    "Paris FC": "Paris FC",
    "Paris Saint-Germain FC": "Paris SG",
    "RC Strasbourg Alsace": "Strasbourg",
    "Racing Club de Lens": "Lens",
    "Stade Brestois 29": "Brest",
    "Stade Rennais FC 1901": "Rennes",
    "Toulouse FC": "Toulouse",
}

COLUMNS = ["date", "league", "home", "away", "hg", "ag", "time"]
UPCOMING_COLUMNS = [
    "date", "time", "league", "home", "away",
    "odds_h", "odds_d", "odds_a", "ah_line", "ah_h", "ah_a",
]
_UPCOMING_STATUSES = {"SCHEDULED", "TIMED", "IN_PLAY", "PAUSED"}


def api_key() -> str:
    key = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()
    if key:
        return key
    path = config.ROOT / "data" / "api_key.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return ""


def _ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def fetch_recent(days_back: int = 6, timeout: int = 30) -> tuple[pd.DataFrame, list[str]]:
    """拉取最近 N 天已结束的比赛，返回 (数据, 未能识别的队名列表)。"""
    key = api_key()
    if not key:
        return pd.DataFrame(columns=COLUMNS), []

    today = datetime.now(timezone.utc).date()
    date_from = (today - timedelta(days=days_back)).isoformat()
    date_to = today.isoformat()
    url = (f"{API_BASE}/matches?competitions={','.join(COMPETITIONS)}"
           f"&dateFrom={date_from}&dateTo={date_to}")

    from .usage import record
    record("football_data_org")
    req = urllib.request.Request(url, headers={"X-Auth-Token": key,
                                               "User-Agent": "qiu/0.1"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    from .timeutil import uk_offset_hours

    rows, unknown = [], []
    for m in payload.get("matches", []):
        if m.get("status") != "FINISHED":
            continue
        league = COMPETITIONS.get(m.get("competition", {}).get("code", ""))
        if league is None:
            continue
        home = TEAM_MAP.get(m["homeTeam"]["name"])
        away = TEAM_MAP.get(m["awayTeam"]["name"])
        if home is None or away is None:
            if home is None:
                unknown.append(m["homeTeam"]["name"])
            if away is None:
                unknown.append(m["awayTeam"]["name"])
            continue
        ft = m.get("score", {}).get("fullTime", {})
        hg, ag = ft.get("home"), ft.get("away")
        if hg is None or ag is None:
            continue
        utc = datetime.strptime(m["utcDate"], "%Y-%m-%dT%H:%M:%SZ")
        local = utc + timedelta(hours=uk_offset_hours(utc))
        rows.append({"date": local.date(), "league": league, "home": home,
                     "away": away, "hg": int(hg), "ag": int(ag),
                     "time": local.strftime("%H:%M")})

    df = pd.DataFrame(rows, columns=COLUMNS)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
    return df, sorted(set(unknown))


def sync_recent(days_back: int = 6) -> dict:
    """拉取并合并最近赛果，返回统计。"""
    from .manual import merge_results

    try:
        df, unknown = fetch_recent(days_back=days_back)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"HTTP {exc.code}", "added": 0, "rows": 0}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "added": 0, "rows": 0}

    if df.empty:
        return {"ok": True, "added": 0, "rows": 0, "unknown": unknown}

    added = merge_results(df[COLUMNS])
    return {"ok": True, "added": added, "rows": len(df), "unknown": unknown}


def fetch_upcoming(days_ahead: int = 8, timeout: int = 30) -> tuple[pd.DataFrame, list[str]]:
    """拉取今天..未来 N 天五大联赛未开赛/进行中赛程（football-data.org v4，单次免费请求）。

    注意：football-data.org v4 限制单次查询跨度不超过 10 天，这里强制裁剪到 <= 9 天。
    """
    key = api_key()
    if not key:
        return pd.DataFrame(columns=UPCOMING_COLUMNS), []

    span = max(1, min(int(days_ahead), 9))
    today = datetime.now(timezone.utc).date()
    date_from = today.isoformat()
    date_to = (today + timedelta(days=span)).isoformat()
    url = (f"{API_BASE}/matches?competitions={','.join(COMPETITIONS)}"
           f"&dateFrom={date_from}&dateTo={date_to}")

    from .usage import record
    record("football_data_org")
    req = urllib.request.Request(url, headers={"X-Auth-Token": key,
                                               "User-Agent": "qiu/0.1"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    from .timeutil import uk_offset_hours

    rows, unknown = [], []
    for m in payload.get("matches", []):
        if m.get("status") not in _UPCOMING_STATUSES:
            continue
        league = COMPETITIONS.get(m.get("competition", {}).get("code", ""))
        if league is None:
            continue
        home = TEAM_MAP.get(m["homeTeam"]["name"])
        away = TEAM_MAP.get(m["awayTeam"]["name"])
        if home is None or away is None:
            if home is None:
                unknown.append(m["homeTeam"]["name"])
            if away is None:
                unknown.append(m["awayTeam"]["name"])
            continue
        utc_raw = m.get("utcDate") or ""
        try:
            utc = datetime.strptime(utc_raw, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
        local = utc + timedelta(hours=uk_offset_hours(utc))
        rows.append({
            "date": local.date(),
            "time": local.strftime("%H:%M"),
            "league": league,
            "home": home,
            "away": away,
            "odds_h": float("nan"),
            "odds_d": float("nan"),
            "odds_a": float("nan"),
            "ah_line": float("nan"),
            "ah_h": float("nan"),
            "ah_a": float("nan"),
        })

    df = pd.DataFrame(rows, columns=UPCOMING_COLUMNS)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        df = df.drop_duplicates(subset=["date", "league", "home", "away"], keep="first")
        df = df.sort_values(["date", "time"]).reset_index(drop=True)
    return df, sorted(set(unknown))


def sync_upcoming(days_ahead: int = 8) -> dict:
    """用 football-data.org 补齐未来 1–9 天五大联赛赛程到 processed/upcoming.csv。

    原则：
    - 已有行（通常来自 fixtures.csv，带欧赔与亚盘）完整保留；
    - 仅补充缺失场次（以及回填空白开赛时间），无实质变动时不改写文件以免惊动缓存。
    """
    try:
        df, unknown = fetch_upcoming(days_ahead=days_ahead)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"HTTP {exc.code}", "added": 0, "rows": 0}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "added": 0, "rows": 0}

    path = config.DATA_PROC / "upcoming.csv"
    if path.exists():
        cur = pd.read_csv(path, parse_dates=["date"], encoding="utf-8-sig")
    else:
        cur = pd.DataFrame(columns=UPCOMING_COLUMNS)
    for c in UPCOMING_COLUMNS:
        if c not in cur.columns:
            cur[c] = "" if c == "time" else float("nan")
    cur = cur[UPCOMING_COLUMNS].copy()
    cur["date"] = pd.to_datetime(cur["date"], errors="coerce")
    cur["time"] = cur["time"].fillna("").astype(str).str.strip()
    cur = cur.dropna(subset=["date"])

    if df.empty:
        return {
            "ok": True,
            "added": 0,
            "rows": 0,
            "days": int(cur["date"].dt.normalize().nunique()) if len(cur) else 0,
            "unknown": unknown,
        }

    # 先回填已有行中缺失的开赛时间，再只追加新场次
    time_map = {
        (pd.Timestamp(r.date).normalize(), str(r.league), str(r.home), str(r.away)): str(r.time)
        for r in df.itertuples(index=False)
        if str(r.time or "").strip()
    }
    time_updated = 0
    if len(cur):
        for idx, r in cur.iterrows():
            if not str(r["time"] or "").strip():
                k = (pd.Timestamp(r["date"]).normalize(), str(r["league"]), str(r["home"]), str(r["away"]))
                t_val = time_map.get(k)
                if t_val:
                    cur.at[idx, "time"] = t_val
                    time_updated += 1

    existing_keys = {
        (pd.Timestamp(r.date).normalize(), str(r.league), str(r.home), str(r.away))
        for r in cur.itertuples(index=False)
    }
    add_mask = [
        (pd.Timestamp(r.date).normalize(), str(r.league), str(r.home), str(r.away)) not in existing_keys
        for r in df.itertuples(index=False)
    ]
    add_df = df.loc[add_mask, UPCOMING_COLUMNS].copy()
    added = int(len(add_df))

    if added > 0 or time_updated > 0 or not path.exists():
        out = pd.concat([cur, add_df], ignore_index=True) if added > 0 else cur
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
        out["time"] = out["time"].fillna("").astype(str)
        out = out.dropna(subset=["date"])
        out = out.drop_duplicates(subset=["date", "league", "home", "away"], keep="first")
        out = out.sort_values(["date", "time"]).reset_index(drop=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path, index=False, encoding="utf-8-sig")
    else:
        out = cur

    return {
        "ok": True,
        "added": added,
        "time_updated": time_updated,
        "rows": int(len(df)),
        "days": int(out["date"].dt.normalize().nunique()) if len(out) else 0,
        "unknown": unknown,
    }
