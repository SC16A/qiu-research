"""欧洲冠军联赛（CL）赛程与周中体能 / 前瞻轮换风险模块（基于免费 football-data.org v4 接口）。

作用：
1. 零 API-Football 额度：复用现有免费 football-data.org token，拉取 2023–2026 欧冠赛程，落盘至 data/processed/ucl_matches.csv。
2. 补齐纯统计模型（models.py / report.py）里 rest_diff 的周中欧冠盲区，避免把刚踢完欧冠的球队误算成“休息 7 天”。
3. 为前端列表/详情与 DeepSeek AI 注入精确的「近期欧冠体能消耗（≤4 天）」与「前瞻欧冠轮换风险（未来 ≤4 天）」。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import config
from .names import cn as cn_team

UCL_PATH = config.DATA_PROC / "ucl_matches.csv"
UCL_COLS = ["date", "season", "team", "opponent", "venue", "status", "stage"]

# 补充欧冠历史赛季中出现但不在本赛季五大联赛 TEAM_MAP 里的个别俱乐部映射
_EXTRA_UCL_TEAMS: dict[str, str] = {
    "Girona FC": "Girona",
    "RC Lens": "Lens",
    "Real Sociedad de Fútbol": "Sociedad",
    "1. FC Union Berlin": "Union Berlin",
    "FC Bayern München": "Bayern Munich",
    "Bayer 04 Leverkusen": "Leverkusen",
    "Borussia Dortmund": "Dortmund",
    "RB Leipzig": "RB Leipzig",
    "VfB Stuttgart": "Stuttgart",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "Paris Saint-Germain FC": "Paris SG",
    "AS Monaco FC": "Monaco",
    "Lille OSC": "Lille",
    "Stade Brestois 29": "Brest",
    "Olympique de Marseille": "Marseille",
    "FC Internazionale Milano": "Inter",
    "AC Milan": "Milan",
    "Juventus FC": "Juventus",
    "Atalanta BC": "Atalanta",
    "Bologna FC 1909": "Bologna",
    "SSC Napoli": "Napoli",
    "SS Lazio": "Lazio",
    "AS Roma": "Roma",
    "Real Madrid CF": "Real Madrid",
    "FC Barcelona": "Barcelona",
    "Club Atlético de Madrid": "Ath Madrid",
    "Athletic Club": "Ath Bilbao",
    "Villarreal CF": "Villarreal",
    "Sevilla FC": "Sevilla",
    "Real Betis Balompié": "Betis",
    "Arsenal FC": "Arsenal",
    "Manchester City FC": "Man City",
    "Liverpool FC": "Liverpool",
    "Aston Villa FC": "Aston Villa",
    "Chelsea FC": "Chelsea",
    "Newcastle United FC": "Newcastle",
    "Manchester United FC": "Man United",
    "Tottenham Hotspur FC": "Tottenham",
}

_CACHE: dict = {"mtime": -1.0, "df": None, "by_team": {}}


def _current_ucl_season(now: datetime | None = None) -> int:
    dt = now or datetime.now()
    return dt.year if dt.month >= 7 else dt.year - 1


def sync_ucl(seasons: list[int] | None = None, *, timeout: int = 25) -> dict:
    """从 football-data.org 免费拉取欧冠赛程并合并落盘（默认仅刷新当前赛季 = 1 次请求）。"""
    from . import api_source

    key = api_source.api_key()
    if not key:
        return {"ok": False, "error": "缺少 football-data.org token", "rows": 0}

    cur_s = _current_ucl_season()
    target_seasons = list(seasons) if seasons else [cur_s]
    team_map = {**api_source.TEAM_MAP, **_EXTRA_UCL_TEAMS}

    new_rows: list[dict] = []
    errors: list[str] = []
    for idx, yr in enumerate(target_seasons):
        url = f"{api_source.API_BASE}/competitions/CL/matches?season={int(yr)}"
        req = urllib.request.Request(url, headers={"X-Auth-Token": key})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=api_source._ssl_ctx()) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            errors.append(f"{yr}: HTTP {exc.code}")
            continue
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{yr}: {exc}")
            continue

        for m in payload.get("matches") or []:
            utc_s = str(m.get("utcDate") or "")
            if len(utc_s) < 10:
                continue
            d_str = utc_s[:10]
            h_raw = str((m.get("homeTeam") or {}).get("name") or "").strip()
            a_raw = str((m.get("awayTeam") or {}).get("name") or "").strip()
            h_cn = team_map.get(h_raw)
            a_cn = team_map.get(a_raw)
            st = str(m.get("status") or "").upper()
            stage = str(m.get("stage") or "")
            if h_cn:
                new_rows.append({
                    "date": d_str,
                    "season": str(yr),
                    "team": h_cn,
                    "opponent": a_cn or a_raw,
                    "venue": "home",
                    "status": st,
                    "stage": stage,
                })
            if a_cn:
                new_rows.append({
                    "date": d_str,
                    "season": str(yr),
                    "team": a_cn,
                    "opponent": h_cn or h_raw,
                    "venue": "away",
                    "status": st,
                    "stage": stage,
                })
        if idx + 1 < len(target_seasons):
            time.sleep(0.4)

    if not new_rows:
        return {"ok": len(errors) == 0, "error": "; ".join(errors) if errors else None, "rows": 0}

    add_df = pd.DataFrame(new_rows, columns=UCL_COLS)
    if UCL_PATH.exists():
        try:
            old = pd.read_csv(UCL_PATH, encoding="utf-8-sig", dtype=str)
        except Exception:  # noqa: BLE001
            old = pd.DataFrame(columns=UCL_COLS)
    else:
        old = pd.DataFrame(columns=UCL_COLS)

    out = pd.concat([old, add_df], ignore_index=True)
    out = out.drop_duplicates(subset=["date", "team"], keep="last")
    out = out.sort_values(["date", "team"]).reset_index(drop=True)
    UCL_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(UCL_PATH, index=False, encoding="utf-8-sig")
    _CACHE["mtime"] = -1.0
    return {
        "ok": True,
        "seasons": target_seasons,
        "rows": int(len(out)),
        "fetched": int(len(add_df)),
        "errors": errors,
    }


def _load_index() -> dict[str, list[dict]]:
    if not UCL_PATH.exists():
        return {}
    mt = UCL_PATH.stat().st_mtime
    if _CACHE["mtime"] == mt:
        return _CACHE["by_team"]
    by_team: dict[str, list[dict]] = {}
    try:
        df = pd.read_csv(UCL_PATH, encoding="utf-8-sig")
        df["dt"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        df = df.dropna(subset=["dt", "team"]).sort_values("dt")
        for r in df.itertuples(index=False):
            by_team.setdefault(str(r.team), []).append({
                "dt": r.dt,
                "date": f"{r.dt:%Y-%m-%d}",
                "opponent": str(getattr(r, "opponent", "") or ""),
                "venue": str(getattr(r, "venue", "") or ""),
                "status": str(getattr(r, "status", "") or ""),
            })
    except Exception:  # noqa: BLE001
        by_team = {}
    _CACHE["mtime"] = mt
    _CACHE["by_team"] = by_team
    return by_team


def team_ucl_dates() -> dict[str, list[pd.Timestamp]]:
    """返回 {team: [sorted pd.Timestamp, ...]}，供 models.compute_elo 极速计算真实休息天数。"""
    idx = _load_index()
    return {t: [x["dt"] for x in items] for t, items in idx.items()}


def latest_ucl_before(team: str, day: pd.Timestamp) -> pd.Timestamp | None:
    """严格早于 day 的最近一次欧冠比赛日（零泄漏）。"""
    items = _load_index().get(team)
    if not items:
        return None
    day0 = pd.Timestamp(day).normalize()
    best = None
    for x in items:
        if x["dt"] < day0:
            best = x["dt"]
        else:
            break
    return best


def _team_fatigue_detail(team: str, day0: pd.Timestamp, df_matches: pd.DataFrame | None) -> dict:
    """分析单队在该比赛日的真实体能间隔（综合联赛与欧冠）及近 4 天内前后欧冠赛程。"""
    last_league_dt: pd.Timestamp | None = None
    if df_matches is not None and not df_matches.empty:
        sub = df_matches[
            (df_matches["date"] < day0)
            & ((df_matches["home"] == team) | (df_matches["away"] == team))
        ]
        if not sub.empty:
            last_league_dt = pd.Timestamp(sub["date"].max()).normalize()

    recent_ucl: dict | None = None
    next_ucl: dict | None = None
    last_ucl_dt: pd.Timestamp | None = None

    for x in _load_index().get(team) or []:
        dt_u = x["dt"]
        if dt_u < day0:
            last_ucl_dt = dt_u
            diff = int((day0 - dt_u).days)
            if 1 <= diff <= 4:
                recent_ucl = {
                    "days_ago": diff,
                    "date": x["date"],
                    "opponent": x["opponent"],
                    "opponent_cn": cn_team(x["opponent"]) if x["opponent"] else "",
                    "venue": x["venue"],
                }
        elif dt_u > day0:
            diff = int((dt_u - day0).days)
            if 1 <= diff <= 4 and next_ucl is None:
                next_ucl = {
                    "days_ahead": diff,
                    "date": x["date"],
                    "opponent": x["opponent"],
                    "opponent_cn": cn_team(x["opponent"]) if x["opponent"] else "",
                    "venue": x["venue"],
                }
            break

    last_any = last_league_dt
    if last_ucl_dt is not None and (last_any is None or last_ucl_dt > last_any):
        last_any = last_ucl_dt
    rest_days = int(min(14, max(1, (day0 - last_any).days))) if last_any is not None else None

    tag = None
    note = None
    if recent_ucl:
        v_cn = "客战" if recent_ucl["venue"] == "away" else "主战"
        opp = recent_ucl["opponent_cn"] or recent_ucl["opponent"]
        tag = f"{recent_ucl['days_ago']}天前踢欧冠"
        note = f"{recent_ucl['days_ago']} 天前踢完欧冠（{v_cn} {opp}），体能消耗较大"
    elif next_ucl:
        v_cn = "客战" if next_ucl["venue"] == "away" else "主战"
        opp = next_ucl["opponent_cn"] or next_ucl["opponent"]
        tag = f"{next_ucl['days_ahead']}天后踢欧冠"
        note = f"{next_ucl['days_ahead']} 天后有欧冠任务（{v_cn} {opp}），存在留力轮换可能"

    level = "none"
    if (recent_ucl and recent_ucl["days_ago"] <= 3) or (next_ucl and next_ucl["days_ahead"] <= 3):
        level = "high"
    elif recent_ucl or next_ucl:
        level = "medium"

    return {
        "rest_days": rest_days,
        "recent_ucl": recent_ucl,
        "next_ucl": next_ucl,
        "level": level,
        "tag": tag,
        "note": note,
    }


def match_schedule_context(day, home: str, away: str, df_matches: pd.DataFrame | None = None) -> dict:
    """汇总一场比赛主客双方的真实体能间隔与欧冠双线赛程提示。"""
    day0 = pd.Timestamp(day).normalize()
    h = _team_fatigue_detail(home, day0, df_matches)
    a = _team_fatigue_detail(away, day0, df_matches)
    has_ucl = bool(h["tag"] or a["tag"])
    return {
        "home": h,
        "away": a,
        "has_ucl": has_ucl,
    }
