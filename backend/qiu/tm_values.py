"""把 Transfermarkt 身价落到本地比赛上，并提供 Elo 先验。

产物：data/processed/tm_values.csv
    date, league, home, away, value_h, value_a, value_ratio

只读本地缓存，不联网。数据源需要在 data/external/transfermarkt/ 下。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .tm_map import TM_CLUB

TM_DIR = config.ROOT / "data" / "external" / "transfermarkt"
OUT = config.DATA_PROC / "tm_values.csv"

PRIOR_K = 100.0          # 身价 -> Elo 的缩放（回测得到的最优值）
PRIOR_BASE = 1500.0
PRIOR_CLIP = (1250.0, 1750.0)


def _monthly_values() -> pd.DataFrame:
    v = pd.read_csv(TM_DIR / "player_valuations.csv.gz", usecols=[
        "player_id", "date", "market_value_in_eur", "current_club_id"])
    v["date"] = pd.to_datetime(v["date"], errors="coerce")
    v = v.dropna(subset=["date", "market_value_in_eur", "current_club_id"])
    v = v.sort_values("date")

    months = pd.date_range(v["date"].min().normalize().replace(day=1),
                           v["date"].max(), freq="MS")
    totals: dict = {}
    current: dict = {}
    rows = []
    ptr, n = 0, len(v)
    dates = v["date"].values
    pids = v["player_id"].values
    clubs = v["current_club_id"].values
    vals = v["market_value_in_eur"].values.astype(float)

    for ms in months:
        while ptr < n and dates[ptr] < ms:
            pid, club, val = pids[ptr], clubs[ptr], vals[ptr]
            old = current.get(pid)
            if old is not None:
                totals[old[0]] = totals.get(old[0], 0.0) - old[1]
            totals[club] = totals.get(club, 0.0) + val
            current[pid] = (club, val)
            ptr += 1
        for cid, total in totals.items():
            if total > 0 and cid in TM_CLUB:
                rows.append({"date": ms, "team": TM_CLUB[cid], "value": total})
    return pd.DataFrame(rows)


def build(force: bool = False) -> Path:
    if OUT.exists() and not force:
        return OUT
    vals = _monthly_values()
    pivot = vals.pivot_table(index="date", columns="team", values="value")
    idx = pivot.index.values

    frames = []
    for name in ("matches.csv", "upcoming.csv"):   # 已完赛 + 待赛
        fp = config.DATA_PROC / name
        if fp.exists():
            frames.append(pd.read_csv(fp, encoding="utf-8-sig",
                                      usecols=["date", "league", "home", "away"],
                                      parse_dates=["date"]))
    m = pd.concat(frames, ignore_index=True).drop_duplicates(
        subset=["date", "home", "away"])

    def side(team_col):
        out = np.full(len(m), np.nan)
        pos = np.searchsorted(idx, m["date"].values, side="right") - 1
        for team in m[team_col].unique():
            if team not in pivot.columns:
                continue
            msk = (m[team_col].values == team) & (pos >= 0)
            if msk.any():
                out[msk] = pivot[team].values[pos[msk]]
        return out

    m["value_h"] = side("home")
    m["value_a"] = side("away")
    m["value_ratio"] = np.log1p(m["value_h"]) - np.log1p(m["value_a"])
    m.to_csv(OUT, index=False, encoding="utf-8-sig")
    return OUT


def load() -> pd.DataFrame:
    if not OUT.exists():
        build()
    return pd.read_csv(OUT, parse_dates=["date"], encoding="utf-8-sig")


def elo_priors(k: float = PRIOR_K) -> dict[str, float]:
    """每队「首次可观测身价」-> 先验 Elo。用于新队/升班马的起点。"""
    try:
        df = load().dropna(subset=["value_h"])
    except Exception:  # noqa: BLE001
        return {}
    if df.empty:
        return {}
    first = df.sort_values("date").groupby("home")["value_h"].first()
    first2 = df.sort_values("date").groupby("away")["value_a"].first()
    first = pd.concat([first, first2]).groupby(level=0).max()
    med = float(first.median())
    if not np.isfinite(med) or med <= 0:
        return {}
    lo, hi = PRIOR_CLIP
    return {t: float(np.clip(PRIOR_BASE + k * np.log(max(v, 1.0) / med), lo, hi))
            for t, v in first.items() if np.isfinite(v)}
