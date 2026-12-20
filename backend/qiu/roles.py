"""判定伤停球员是主力还是替补：统计其近期首发次数。

免费档没有 `last` 参数，所以：
1. 按日期取最近 N 天的赛程（每天 1 次请求，带缓存）
2. 对每支有伤停的球队，挑最近 2 场已结束的比赛
3. 取这两场的首发名单（每场 1 次请求，带缓存）
4. 统计每个伤员的首发次数 -> main / rotation / sub

结果写到 processed/player_roles.csv，供伤停权重使用。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import config
from .api_football import (LEAGUES, _get, fixtures_of_date, injuries, lineups,
                           _known_teams, match_team)

ROLE_WEIGHT = {"main": 0.03, "rotation": 0.015, "sub": 0.005, "unknown": 0.02}
ROLE_CN = {"main": "主力", "rotation": "轮换", "sub": "替补", "unknown": ""}


def _roles_path() -> Path:
    return config.DATA_PROC / "player_roles.csv"


_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}


def load_roles() -> pd.DataFrame:
    p = _roles_path()
    key = str(p)
    mtime = p.stat().st_mtime if p.exists() else 0.0
    hit = _CACHE.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    if not p.exists():
        df = pd.DataFrame(columns=["team", "player", "starts", "matches", "role"])
    else:
        df = pd.read_csv(p, encoding="utf-8-sig")
    _CACHE[key] = (mtime, df)
    return df


def role_map() -> dict[tuple[str, str], str]:
    df = load_roles()
    if df.empty:
        return {}
    return {(str(r.team), str(r.player)): str(r.role) for r in df.itertuples(index=False)}


def _fixtures_for_date(day, known) -> list[dict]:
    return fixtures_of_date(day, known)


def build_roles(days_back: int = 10, max_matches: int = 1,
                on_progress=None) -> dict:
    """统计伤员在球队最近比赛中的首发次数，判定主力/轮换/替补。"""
    known = _known_teams()

    auto = config.DATA_PROC / "injuries_auto.csv"
    if not auto.exists():
        return {"teams": 0, "rows": 0, "main": 0, "matches_used": 0}
    inj = pd.read_csv(auto, encoding="utf-8-sig")
    today = pd.Timestamp.now().normalize()
    inj_today = inj[pd.to_datetime(inj["date"]) == today]
    if inj_today.empty:
        inj_today = inj

    injured_by_team: dict[str, set[str]] = {}
    for row in inj_today.itertuples(index=False):
        injured_by_team.setdefault(row.team, set()).add(str(row.player))
    teams = sorted(injured_by_team)

    # 用本地赛程找每队「昨天及以前」的最近一场日期，只查这几个日期
    m = pd.read_csv(config.DATA_PROC / "matches.csv",
                    usecols=["date", "home", "away"], parse_dates=["date"],
                    encoding="utf-8-sig")
    m = m[m["date"] < today]
    last_date: dict[str, pd.Timestamp] = {}
    for row in m.itertuples(index=False):
        for t in (row.home, row.away):
            if t not in last_date or row.date > last_date[t]:
                last_date[t] = row.date

    need_dates = sorted({last_date[t].normalize() for t in teams if t in last_date})
    fixtures: list[dict] = []
    for d in need_dates[-days_back:]:
        try:
            fixtures.extend(_fixtures_for_date(d, known))
        except Exception:  # noqa: BLE001
            continue
        if on_progress:
            on_progress(f"取赛程 {d:%m-%d}")

    by_team: dict[str, list[dict]] = {}
    for f in fixtures:
        for t in (f["home"], f["away"]):
            by_team.setdefault(t, []).append(f)

    rows, used = [], 0
    for team in teams:
        games = sorted(by_team.get(team, []), key=lambda x: x["utc"], reverse=True)
        games = games[:max_matches]
        starts: dict[str, int] = {}
        for g in games:
            try:
                lu = lineups(g["id"], ttl_hours=24 * 30)
            except Exception:  # noqa: BLE001
                continue
            for side in lu.get("teams", []):
                if match_team(side["team"], known) != team:
                    continue
                for name in side.get("startXI", []):
                    starts[name] = starts.get(name, 0) + 1
            used += 1
            if on_progress:
                on_progress(f"{team} 首发")

        n = len(games)
        for player in injured_by_team.get(team, set()):
            s = starts.get(player, 0)
            if n == 0:
                role = "unknown"
            elif s >= n:
                role = "main"
            elif s >= 1:
                role = "rotation"
            else:
                role = "sub"
            rows.append({"team": team, "player": player, "starts": s,
                         "matches": n, "role": role})

    df = pd.DataFrame(rows, columns=["team", "player", "starts", "matches", "role"])
    df.to_csv(_roles_path(), index=False, encoding="utf-8-sig")
    return {"teams": len(teams), "rows": len(df),
            "main": int((df["role"] == "main").sum()) if len(df) else 0,
            "matches_used": used}


def role_of(team: str, player: str) -> str:
    return role_map().get((team, player), "unknown")
