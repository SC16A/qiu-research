"""积分榜与球队资料：全部从本地赛果计算，不需要外部数据。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .names import cn
from .players import cn_player


_SQUAD_CACHE: dict = {"mtime": -1.0, "df": None}
_TABLE_CACHE: dict[tuple, dict] = {}


def season_of(day: pd.Timestamp) -> str:
    """日期 -> 赛季标签（如 2526）。7 月起算新赛季。"""
    d = pd.Timestamp(day)
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def _season_bounds(season: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    s = int(season[:2]) + 2000
    return pd.Timestamp(f"{s}-07-01"), pd.Timestamp(f"{s + 1}-06-30")


def table(df: pd.DataFrame, league: str, asof: pd.Timestamp | None = None,
          season: str | None = None) -> dict:
    """截至某日的联赛积分榜（按数据源状态内存缓存）。"""
    asof = pd.Timestamp(asof) if asof is not None else df["date"].max()
    season = season or season_of(asof)
    ck = (id(df), len(df), league, f"{asof:%Y-%m-%d}", season)
    hit = _TABLE_CACHE.get(ck)
    if hit is not None:
        return hit

    lo, hi = _season_bounds(season)
    s = df[(df["league"] == league) & (df["date"] >= lo)
           & (df["date"] <= min(hi, asof))]
    if s.empty:
        return {"league": league, "season": season, "rows": [], "asof": None}

    stat: dict[str, dict] = {}

    def get(t):
        return stat.setdefault(t, {"team": t, "P": 0, "W": 0, "D": 0, "L": 0,
                                   "GF": 0, "GA": 0, "form": []})

    for r in s.sort_values("date").itertuples(index=False):
        h, a = get(r.home), get(r.away)
        hg, ag = int(r.hg), int(r.ag)
        h["P"] += 1
        a["P"] += 1
        h["GF"] += hg
        h["GA"] += ag
        a["GF"] += ag
        a["GA"] += hg
        if hg > ag:
            h["W"] += 1
            a["L"] += 1
            h["form"].append("W")
            a["form"].append("L")
        elif hg == ag:
            h["D"] += 1
            a["D"] += 1
            h["form"].append("D")
            a["form"].append("D")
        else:
            h["L"] += 1
            a["W"] += 1
            h["form"].append("L")
            a["form"].append("W")

    rows = []
    for t, v in stat.items():
        pts = v["W"] * 3 + v["D"]
        rows.append({
            "team": t, "team_cn": cn(t),
            "played": v["P"], "won": v["W"], "drawn": v["D"], "lost": v["L"],
            "gf": v["GF"], "ga": v["GA"], "gd": v["GF"] - v["GA"],
            "points": pts,
            "ppg": round(pts / v["P"], 2) if v["P"] else 0.0,
            "form": "".join(v["form"][-5:]),
        })
    rows.sort(key=lambda x: (-x["points"], -x["gd"], -x["gf"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    res = {"league": league,
           "league_cn": config.LEAGUES.get(league, league),
           "season": season, "asof": f"{asof:%Y-%m-%d}", "rows": rows}
    if len(_TABLE_CACHE) > 64:
        _TABLE_CACHE.clear()
    _TABLE_CACHE[ck] = res
    return res


def team_profile(df: pd.DataFrame, team: str,
                 asof: pd.Timestamp | None = None) -> dict | None:
    """球队资料：赛季战绩、主客分项、近期比赛、阵容身价。"""
    asof = pd.Timestamp(asof) if asof is not None else df["date"].max()
    mine = df[((df["home"] == team) | (df["away"] == team))
              & (df["date"] <= asof)].sort_values("date")
    if mine.empty:
        return None
    last = mine.iloc[-1]
    league = last["league"]
    season = season_of(last["date"])

    lo, hi = _season_bounds(season)
    s = mine[(mine["date"] >= lo) & (mine["date"] <= hi)]
    if s.empty:
        s = mine.tail(0)

    def split(sub: pd.DataFrame, side: str) -> dict:
        rows = []
        for r in sub.itertuples(index=False):
            home = side == "home"
            gf = int(r.hg) if home else int(r.ag)
            ga = int(r.ag) if home else int(r.hg)
            rows.append((gf, ga))
        p = len(rows)
        if not p:
            return {"played": 0, "won": 0, "drawn": 0, "lost": 0,
                    "gf": 0, "ga": 0, "ppg": 0.0}
        w = sum(1 for x, y in rows if x > y)
        d = sum(1 for x, y in rows if x == y)
        return {"played": p, "won": w, "drawn": d, "lost": p - w - d,
                "gf": sum(x for x, _ in rows), "ga": sum(y for _, y in rows),
                "ppg": round((w * 3 + d) / p, 2)}

    tbl = table(df, league, asof, season)
    rank = next((r["rank"] for r in tbl["rows"] if r["team"] == team), None)

    recent = []
    for r in mine.tail(10).iloc[::-1].itertuples(index=False):
        home = r.home == team
        gf = int(r.hg) if home else int(r.ag)
        ga = int(r.ag) if home else int(r.hg)
        recent.append({
            "date": f"{r.date:%Y-%m-%d}",
            "opponent": r.away if home else r.home,
            "opponent_cn": cn(r.away if home else r.home),
            "venue": "home" if home else "away",
            "score": f"{gf}-{ga}",
            "result": "W" if gf > ga else ("D" if gf == ga else "L"),
        })

    all_season = []
    for r in s.itertuples(index=False):
        home = r.home == team
        all_season.append(int(r.hg) if home else int(r.ag))

    return {
        "team": team, "team_cn": cn(team),
        "league": league, "league_cn": config.LEAGUES.get(league, league),
        "season": season, "rank": rank, "asof": f"{asof:%Y-%m-%d}",
        "home": split(s[s["home"] == team], "home"),
        "away": split(s[s["away"] == team], "away"),
        "season_form": "".join(x["result"] for x in recent)[::-1],
        "recent": recent,
        "scored": {"mean": round(float(np.mean(all_season)), 2)
                   if all_season else 0.0,
                   "max": int(max(all_season)) if all_season else 0,
                   "blank": sum(1 for x in all_season if x == 0)},
    }


_CLUB_VAL_CACHE: dict = {"mtime": -1.0, "data": {}}


def club_values_map() -> dict[str, dict]:
    """按文件 mtime 内存缓存实时全队身价主表 club_values.json。"""
    import json
    from pathlib import Path

    from . import config as cfg

    p = Path(cfg.DATA_PROC) / "club_values.json"
    if not p.exists():
        return {}
    mt = p.stat().st_mtime
    if _CLUB_VAL_CACHE["mtime"] != mt:
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            _CLUB_VAL_CACHE["data"] = raw if isinstance(raw, dict) else {}
        except Exception:  # noqa: BLE001
            _CLUB_VAL_CACHE["data"] = {}
        _CLUB_VAL_CACHE["mtime"] = mt
    return _CLUB_VAL_CACHE["data"]


def squad(df_proc, team: str) -> dict | None:
    """常规主力阵容与身价（来自 tm_regulars.csv + club_values.json，按文件 mtime 内存缓存）。"""
    from pathlib import Path

    from . import config as cfg

    p = Path(cfg.DATA_PROC) / "tm_regulars.csv"
    if not p.exists():
        return None
    mt = p.stat().st_mtime
    if _SQUAD_CACHE["mtime"] != mt or _SQUAD_CACHE["df"] is None:
        _SQUAD_CACHE["df"] = pd.read_csv(p, encoding="utf-8-sig")
        _SQUAD_CACHE["mtime"] = mt
    reg = _SQUAD_CACHE["df"]
    sub = reg[reg["team"] == team].copy()
    if sub.empty:
        return None
    has_pos = "position" in sub.columns
    has_st = "is_starter" in sub.columns
    if has_st:
        sub["st_flag"] = pd.to_numeric(sub["is_starter"], errors="coerce").fillna(1).astype(int)
        sub = sub.sort_values(["st_flag", "value"], ascending=[False, False])
    else:
        sub = sub.sort_values("value", ascending=False)

    players = []
    for r in sub.itertuples(index=False):
        pos_raw = getattr(r, "position", None) if has_pos else None
        pos_s = str(pos_raw).strip() if (pos_raw is not None and pd.notna(pos_raw)) else ""
        st_flag = bool(getattr(r, "st_flag", 1)) if has_st else True
        starts_v = int(r.starts) if pd.notna(r.starts) else 0
        players.append({
            "player": r.player,
            "player_cn": cn_player(r.player, team),
            "value": float(r.value),
            "starts": starts_v,
            "position": pos_s or None,
            "is_starter": st_flag,
        })

    cv = club_values_map().get(team) or {}
    starters_sum = float(sum(x["value"] for x in players if x["is_starter"]))
    full_total = float(cv.get("total_value") or sum(x["value"] for x in players))
    return {
        "total_value": full_total,
        "starters_value": starters_sum,
        "squad_size": int(cv.get("squad_size") or len(players)),
        "updated_at": cv.get("updated_at"),
        "players": players,
    }
