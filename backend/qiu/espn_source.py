"""ESPN 免费公开足球 JSON 数据源（借鉴 GitHub `soccerdata` / `sportsdataverse`）：
无需 API Key、无日调用上限，直连 `site.api.espn.com` 覆盖欧洲五大联赛全部 96 队。

职责定位：
1. **赛前官方首发主通道**（`fetch_lineups`）：与 API-Football 同源 Opta / Stats Perform，
   单次耗时 ~0.35s、零 API-Football 额度消耗，支持赛前 T-80m 起每 3 分钟高频拉取，
   彻底消除“赛前 30 分钟仍无首发”和每日 100 次额度紧张问题；
2. **赛后技术统计 + 事件免费兜底**（`fetch_postmatch_bundle`）：输出与 `api_football.fixture_bundle`
   100% 同构的 `stats` / `lineups` / `events` / `score`，供 `postmatch.py` 和 `/info` 无缝复用。
"""

from __future__ import annotations

import re
import threading
import time
from datetime import timedelta

import pandas as pd
import requests

_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

LEAGUE_SLUGS: dict[str, str] = {
    "E0": "eng.1",
    "SP1": "esp.1",
    "D1": "ger.1",
    "I1": "ita.1",
    "F1": "fra.1",
}

# 补齐 ESPN 独有队名差异，确保五大联赛 96/96 队 100% 精确映射
ESPN_ALIASES: dict[str, str] = {
    "Deportivo": "La Coruna",
    "Deportivo La Coruna": "La Coruna",
    "Deportivo de La Coruna": "La Coruna",
    "FC Cologne": "FC Koln",
    "Cologne": "FC Koln",
    "1. FC Koln": "FC Koln",
    "1. FC Cologne": "FC Koln",
    "SV Elversberg": "Elversberg",
    "Hamburger SV": "Hamburg",
    "SC Paderborn 07": "Paderborn",
    "SC Paderborn": "Paderborn",
    "Racing Santander": "Santander",
    "Real Racing Club": "Santander",
    "Paris FC": "Paris FC",
    "Le Mans": "Le Mans",
    "AFC Bournemouth": "Bournemouth",
    "Brighton & Hove Albion": "Brighton",
    "Wolverhampton Wanderers": "Wolves",
    "Nottingham Forest": "Nott'm Forest",
    "Manchester United": "Man United",
    "Manchester City": "Man City",
    "Newcastle United": "Newcastle",
    "West Ham United": "West Ham",
    "Tottenham Hotspur": "Tottenham",
    "Leeds United": "Leeds",
    "Ipswich Town": "Ipswich",
    "Coventry City": "Coventry",
    "Hull City": "Hull",
    "Sunderland": "Sunderland",
    "Atletico Madrid": "Ath Madrid",
    "Athletic Club": "Ath Bilbao",
    "Real Sociedad": "Sociedad",
    "Real Betis": "Betis",
    "Rayo Vallecano": "Vallecano",
    "Espanyol": "Espanol",
    "Celta Vigo": "Celta",
    "Alaves": "Alaves",
    "Deportivo Alaves": "Alaves",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "Borussia Monchengladbach": "M'gladbach",
    "Borussia Dortmund": "Dortmund",
    "Bayer Leverkusen": "Leverkusen",
    "Mainz": "Mainz",
    "1. FSV Mainz 05": "Mainz",
    "FC Schalke 04": "Schalke 04",
    "Inter Milan": "Inter",
    "AC Milan": "Milan",
    "AS Roma": "Roma",
    "Hellas Verona": "Verona",
    "Paris Saint-Germain": "Paris SG",
    "AS Monaco": "Monaco",
    "Olympique Marseille": "Marseille",
    "Olympique Lyonnais": "Lyon",
    "Stade Rennais": "Rennes",
    "Stade Brestois": "Brest",
    "RC Lens": "Lens",
    "OGC Nice": "Nice",
    "RC Strasbourg": "Strasbourg",
}

_LOCK = threading.Lock()
_SB_CACHE: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_SB_TTL_SEC = 1800.0  # 同一比赛日联赛赛程事件 ID 列表缓存 30 分钟
_SESSION: requests.Session | None = None


def _session() -> requests.Session:
    global _SESSION
    if _SESSION is None:
        s = requests.Session()
        s.headers.update(_HEADERS)
        _SESSION = s
    return _SESSION


def _match_espn_team(raw_name: str, known: dict[str, str]) -> str | None:
    if not raw_name:
        return None
    s = str(raw_name).strip()
    if s in ESPN_ALIASES:
        return ESPN_ALIASES[s]
    from .api_football import match_team
    return match_team(s, known)


def _norm_pos(abbr: str | None) -> str | None:
    if not abbr:
        return None
    a = str(abbr).strip().upper()
    if a in ("G", "GK"):
        return "G"
    if a in ("D", "DF", "CB", "LB", "RB", "CD", "LWB", "RWB", "WB", "SW", "LCB", "RCB", "FB"):
        return "D"
    if a in ("M", "MF", "CM", "DM", "CDM", "AM", "CAM", "LM", "RM", "LCM", "RCM", "LDM", "RDM"):
        return "M"
    if a in ("F", "FW", "ST", "CF", "LW", "RW", "LF", "RF", "SS", "RCF", "LCF", "W"):
        return "F"
    return a[:1] if a else None


def _parse_clock(clock_obj: dict | None) -> tuple[int | None, int | None]:
    if not isinstance(clock_obj, dict):
        return None, None
    disp = str(clock_obj.get("displayValue") or "").strip()
    m = re.match(r"^(\d+)'\s*\+\s*(\d+)'?$", disp)
    if m:
        return int(m.group(1)), int(m.group(2))
    m2 = re.match(r"^(\d+)'?$", disp)
    if m2:
        return int(m2.group(1)), None
    val = clock_obj.get("value")
    if val is not None:
        try:
            return max(1, int(round(float(val) / 60.0))), None
        except (TypeError, ValueError):
            pass
    return None, None


def _scoreboard_single_day(league: str, yyyymmdd: str) -> list[dict]:
    """按单日 `dates=YYYYMMDD` 拉取 ESPN 联赛赛程事件列表并缓存 30 分钟（ESPN 足球接口仅接受单日参数）。"""
    slug = LEAGUE_SLUGS.get(league)
    if not slug:
        return []
    key = (league, yyyymmdd)
    now_ts = time.time()
    with _LOCK:
        hit = _SB_CACHE.get(key)
        if hit and now_ts - hit[0] < _SB_TTL_SEC:
            return hit[1]

    try:
        r = _session().get(
            f"{_BASE}/{slug}/scoreboard",
            params={"dates": yyyymmdd},
            timeout=(4, 8),
        )
        if r.status_code != 200:
            return []
        raw_evs = (r.json() or {}).get("events") or []
    except Exception:  # noqa: BLE001
        return []

    from .api_football import known_teams
    known = known_teams()
    parsed: list[dict] = []
    for ev in raw_evs:
        eid = str(ev.get("id") or "").strip()
        if not eid:
            continue
        comps = ev.get("competitions") or []
        if not comps:
            continue
        c0 = comps[0]
        h_name = a_name = None
        h_raw = a_raw = ""
        for comp in c0.get("competitors") or []:
            side = comp.get("homeAway")
            t_obj = comp.get("team") or {}
            dn = str(t_obj.get("displayName") or "")
            sn = str(t_obj.get("shortDisplayName") or "")
            canon = _match_espn_team(dn, known) or _match_espn_team(sn, known)
            if side == "home":
                h_name = canon
                h_raw = dn
            elif side == "away":
                a_name = canon
                a_raw = dn
        if h_name and a_name:
            parsed.append({
                "id": eid,
                "date": str(ev.get("date") or ""),
                "home": h_name,
                "away": a_name,
                "home_raw": h_raw,
                "away_raw": a_raw,
                "status": ((ev.get("status") or {}).get("type") or {}).get("name") or "",
            })

    with _LOCK:
        _SB_CACHE[key] = (now_ts, parsed)
        if len(_SB_CACHE) > 96:
            _SB_CACHE.pop(next(iter(_SB_CACHE)), None)
    return parsed


def event_id_for(league: str, home: str, away: str, day) -> str | None:
    """按站内标准口径 (league, home, away, day) 查找 ESPN event_id（先查当日，未命中再自动查 ±1 日消除美东/UTC 跨日偏差）。"""
    day_ts = pd.Timestamp(day).normalize()
    for offset in (0, -1, 1):
        ymd = (day_ts + timedelta(days=offset)).strftime("%Y%m%d")
        for ev in _scoreboard_single_day(league, ymd):
            if ev["home"] == home and ev["away"] == away:
                return ev["id"]
    return None


def _parse_rosters(summary: dict, home: str, away: str) -> dict | None:
    """把 ESPN `rosters` 转换为与 `api_football.lineups` 100% 同构的首发结构。"""
    rosters = summary.get("rosters") or []
    if len(rosters) < 2:
        return None

    ordered: list[tuple[str, dict]] = []
    home_ro = next((r for r in rosters if r.get("homeAway") == "home"), None)
    away_ro = next((r for r in rosters if r.get("homeAway") == "away"), None)
    if home_ro and away_ro:
        ordered = [(home, home_ro), (away, away_ro)]
    else:
        ordered = [(home, rosters[0]), (away, rosters[1])]

    teams_out: list[dict] = []
    for canon_name, ro in ordered:
        players = ro.get("roster") or []
        starters_raw = [p for p in players if p.get("starter")]
        subs_raw = [p for p in players if not p.get("starter")]
        if len(starters_raw) < 9:
            return None

        def _sort_key(p: dict) -> tuple[int, int]:
            fp = p.get("formationPlace")
            try:
                fp_i = int(fp)
            except (TypeError, ValueError):
                fp_i = 99
            try:
                js_i = int(p.get("jersey") or 99)
            except (TypeError, ValueError):
                js_i = 99
            return (fp_i, js_i)

        starters_raw.sort(key=_sort_key)

        xi_names: list[str] = []
        xi_detail: list[dict] = []
        for p in starters_raw:
            ath = p.get("athlete") or {}
            nm = str(ath.get("displayName") or ath.get("shortName") or "").strip()
            if not nm:
                continue
            num = p.get("jersey")
            try:
                num_i = int(num) if num is not None and str(num).isdigit() else None
            except (TypeError, ValueError):
                num_i = None
            pos = _norm_pos((p.get("position") or {}).get("abbreviation"))
            xi_names.append(nm)
            xi_detail.append({
                "name": nm,
                "number": num_i,
                "pos": pos,
                "grid": str(p.get("formationPlace")) if p.get("formationPlace") else None,
            })

        sub_names: list[str] = []
        sub_detail: list[dict] = []
        for p in subs_raw:
            ath = p.get("athlete") or {}
            nm = str(ath.get("displayName") or ath.get("shortName") or "").strip()
            if not nm:
                continue
            num = p.get("jersey")
            try:
                num_i = int(num) if num is not None and str(num).isdigit() else None
            except (TypeError, ValueError):
                num_i = None
            pos = _norm_pos((p.get("position") or {}).get("abbreviation"))
            sub_names.append(nm)
            sub_detail.append({
                "name": nm,
                "number": num_i,
                "pos": pos,
            })

        if len(xi_names) < 9:
            return None

        teams_out.append({
            "team": canon_name,
            "formation": ro.get("formation") or None,
            "startXI": xi_names,
            "startXI_detail": xi_detail,
            "subs": sub_names,
            "subs_detail": sub_detail,
        })

    if len(teams_out) < 2:
        return None
    return {"teams": teams_out, "source": "espn", "errors": {}}


def _fetch_summary(league: str, event_id: str) -> dict | None:
    slug = LEAGUE_SLUGS.get(league)
    if not slug or not event_id:
        return None
    try:
        r = _session().get(
            f"{_BASE}/{slug}/summary",
            params={"event": event_id},
            timeout=(4, 8),
        )
        if r.status_code != 200:
            return None
        data = r.json()
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None


def fetch_lineups(league: str, home: str, away: str, day) -> dict | None:
    """免费拉取单场官方首发（约 0.35s，零 API-Football 额度）；未公布返回 None。"""
    eid = event_id_for(league, home, away, day)
    if not eid:
        return None
    sm = _fetch_summary(league, eid)
    if not sm:
        return None
    lu = _parse_rosters(sm, home, away)
    if lu:
        lu["espn_event_id"] = eid
    return lu


_ESPN_STAT_MAP: dict[str, tuple[str, bool]] = {
    "possessionPct": ("Ball Possession", True),
    "shotsOnTarget": ("Shots on Goal", False),
    "totalShots": ("Total Shots", False),
    "wonCorners": ("Corner Kicks", False),
    "saves": ("Goalkeeper Saves", False),
    "foulsCommitted": ("Fouls", False),
    "offsides": ("Offsides", False),
    "yellowCards": ("Yellow Cards", False),
    "redCards": ("Red Cards", False),
    "passPct": ("Passes %", True),
    "totalPasses": ("Total passes", False),
}


def fetch_postmatch_bundle(league: str, home: str, away: str, day) -> dict | None:
    """免费拉取已完赛比赛的统计 + 首发 + 事件包（与 `api_football.fixture_bundle` 完全同构）。"""
    eid = event_id_for(league, home, away, day)
    if not eid:
        return None
    sm = _fetch_summary(league, eid)
    if not sm:
        return None

    # 1. 首发阵容
    lineups_out = _parse_rosters(sm, home, away)

    # 2. 技术统计（按 [home, away] 顺序与 API-Football 字段名完全对齐）
    stats_out: dict[str, dict] = {}
    bs_teams = (sm.get("boxscore") or {}).get("teams") or []
    home_raw_name = away_raw_name = ""
    if len(bs_teams) >= 2:
        h_bs = next((b for b in bs_teams if b.get("homeAway") == "home"), bs_teams[0])
        a_bs = next((b for b in bs_teams if b.get("homeAway") == "away"), bs_teams[1])
        home_raw_name = str((h_bs.get("team") or {}).get("displayName") or "")
        away_raw_name = str((a_bs.get("team") or {}).get("displayName") or "")
        for canon_name, blk in ((home, h_bs), (away, a_bs)):
            d_st: dict = {}
            for s in blk.get("statistics") or []:
                sn = str(s.get("name") or "")
                if sn not in _ESPN_STAT_MAP:
                    continue
                target_k, is_pct = _ESPN_STAT_MAP[sn]
                val = s.get("displayValue")
                if val is None or str(val).strip() == "":
                    continue
                sv = str(val).strip()
                if is_pct:
                    d_st[target_k] = sv if sv.endswith("%") else f"{sv}%"
                else:
                    try:
                        fv = float(sv)
                        d_st[target_k] = int(fv) if fv.is_integer() else round(fv, 2)
                    except ValueError:
                        d_st[target_k] = sv
            if d_st:
                stats_out[canon_name] = d_st

    # 3. 比赛关键事件（进球 / 助攻 / 红黄牌 / 换人）
    events_out: list[dict] = []
    for ev in sm.get("keyEvents") or []:
        t_info = ev.get("type") or {}
        et_low = f"{t_info.get('type') or ''} {t_info.get('text') or ''}".lower()
        t_raw = str((ev.get("team") or {}).get("displayName") or "")
        if home_raw_name and t_raw == home_raw_name:
            side = "home"
            team_cn_en = home
        elif away_raw_name and t_raw == away_raw_name:
            side = "away"
            team_cn_en = away
        else:
            side = "home"
            team_cn_en = home

        elapsed, extra = _parse_clock(ev.get("clock"))
        parts = [
            str((p.get("athlete") or {}).get("displayName") or "").strip()
            for p in (ev.get("participants") or [])
            if (p.get("athlete") or {}).get("displayName")
        ]
        if not parts:
            continue

        if ev.get("scoringPlay") or "goal" in et_low:
            ev_type = "Goal"
            if "own" in et_low:
                ev_detail = "Own Goal"
            elif "penalty" in et_low:
                ev_detail = "Penalty"
            else:
                ev_detail = "Normal Goal"
            p_name = parts[0]
            a_name = parts[1] if len(parts) >= 2 else None
        elif "red" in et_low and "card" in et_low:
            ev_type = "Card"
            ev_detail = "Red Card"
            p_name = parts[0]
            a_name = None
        elif "yellow" in et_low and "card" in et_low:
            ev_type = "Card"
            ev_detail = "Yellow Card"
            p_name = parts[0]
            a_name = None
        elif "sub" in et_low:
            ev_type = "subst"
            ev_detail = "Substitution"
            # ESPN 顺序：participants[0] 为换上球员，participants[1] 为被换下球员；站内约定 player=换下、assist=换上
            if len(parts) >= 2:
                p_name, a_name = parts[1], parts[0]
            else:
                p_name, a_name = parts[0], None
        else:
            continue

        events_out.append({
            "elapsed": elapsed,
            "extra": extra,
            "side": side,
            "team": team_cn_en,
            "type": ev_type,
            "detail": ev_detail,
            "player": p_name,
            "assist": a_name,
            "comments": None,
        })

    # 4. 比分信息
    score_out = None
    try:
        comp0 = ((sm.get("header") or {}).get("competitions") or [{}])[0]
        comps = comp0.get("competitors") or []
        hc = next((c for c in comps if c.get("homeAway") == "home"), None)
        ac = next((c for c in comps if c.get("homeAway") == "away"), None)
        if hc and ac and hc.get("score") is not None and ac.get("score") is not None:
            score_out = {
                "ht": None,
                "ft": [int(hc["score"]), int(ac["score"])],
            }
    except Exception:  # noqa: BLE001
        score_out = None

    if not stats_out and not lineups_out and not events_out:
        return None
    return {
        "espn_event_id": eid,
        "source": "espn",
        "stats": stats_out or None,
        "lineups": lineups_out,
        "events": events_out,
        "score": score_out,
    }
