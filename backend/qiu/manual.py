"""支持手工补录赛果：解析 CSV 并合并进 matches.csv。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .data import COLUMNS
from .names import to_en


def _season_code(day: pd.Timestamp) -> str:
    y = day.year if day.month >= 8 else day.year - 1
    return f"{str(y)[2:]}{str(y + 1)[2:]}"


def parse_result_csv(path: Path) -> pd.DataFrame:
    """读取补录文件。列：date, home, away, hg, ag（league 可选，支持中英文）。"""
    raw = pd.read_csv(path, encoding="utf-8-sig", dtype=str)
    raw.columns = [str(c).strip().lower() for c in raw.columns]
    missing = {"date", "home", "away", "hg", "ag"} - set(raw.columns)
    if missing:
        raise ValueError(f"缺少列: {sorted(missing)}（需要 date, home, away, hg, ag）")

    league = raw["league"] if "league" in raw.columns else pd.Series(["E0"] * len(raw))
    name_to_code = {v: k for k, v in config.LEAGUES.items()}

    out = pd.DataFrame({
        "date": pd.to_datetime(raw["date"], errors="coerce", format="mixed"),
        "league": league.map(lambda x: name_to_code.get(str(x).strip(), str(x).strip())),
        "home": raw["home"].map(lambda x: to_en(x)),
        "away": raw["away"].map(lambda x: to_en(x)),
        "hg": pd.to_numeric(raw["hg"], errors="coerce"),
        "ag": pd.to_numeric(raw["ag"], errors="coerce"),
    })
    out = out.dropna(subset=["date", "hg", "ag"])
    out = out[out["league"].isin(config.LEAGUES)]
    out["hg"] = out["hg"].astype(int)
    out["ag"] = out["ag"].astype(int)
    return out.reset_index(drop=True)


def merge_results(rows: pd.DataFrame, path: Path | None = None) -> int:
    """把补录赛果并入 processed/matches.csv，返回新增场次（无实际变化时不重写文件）。"""
    path = path or (config.DATA_PROC / "matches.csv")
    cur = pd.read_csv(path, parse_dates=["date"], encoding="utf-8-sig")
    before = len(cur)

    rows = rows.copy()
    rows["result"] = np.where(rows["hg"] > rows["ag"], "H",
                              np.where(rows["hg"] == rows["ag"], "D", "A"))
    rows["season"] = rows["date"].map(_season_code)
    for c in COLUMNS:
        if c not in rows.columns:
            rows[c] = "" if c == "time" else np.nan

    keep = [c for c in cur.columns if c != "league_name"]
    for c in keep:
        if c not in rows.columns:
            rows[c] = "" if c == "time" else np.nan

    # 快速判断：若所有拟并入赛果的 (date, league, home, away, hg, ag) 均已在 cur 中完全一致，跳过无意义重写以保护快照时间戳
    cur_sig = {
        (pd.Timestamp(r.date).normalize(), r.league, r.home, r.away): (int(r.hg), int(r.ag))
        for r in cur.dropna(subset=["hg", "ag"]).itertuples(index=False)
    }
    has_change = False
    for r in rows.dropna(subset=["hg", "ag"]).itertuples(index=False):
        k = (pd.Timestamp(r.date).normalize(), r.league, r.home, r.away)
        val = (int(r.hg), int(r.ag))
        if cur_sig.get(k) != val:
            has_change = True
            break
    if not has_change:
        return 0

    combined = pd.concat([cur[keep], rows[keep]], ignore_index=True)
    combined = combined.drop_duplicates(subset=["date", "league", "home", "away"],
                                        keep="last")
    combined = combined.sort_values(["date", "league", "home"]).reset_index(drop=True)
    combined["league_name"] = combined["league"].map(config.LEAGUES)
    tmp = path.with_suffix(".tmp")
    combined.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(path)
    return len(combined) - before
