"""欧盘初盘与终盘（开盘价 vs 收盘价）。

football-data 的赛季 CSV 里有两套赔率：
    B365H / B365D / B365A     —— 开盘
    B365CH / B365CD / B365CA  —— 收盘

其他机构同理（PSH/PSCH、AvgH/AvgCH、MaxH/MaxCH…）。
按 B365 → PS → Avg → Max 的优先级取一套，保证开盘和收盘来自同一家。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .data import read_raw

OUT = config.DATA_PROC / "odds_open_close.csv"
COLS = ["date", "league", "home", "away", "book",
        "oo_h", "oo_d", "oo_a", "co_h", "co_d", "co_a"]
BOOKS = [("B365", "B365"), ("PS", "PS"), ("Avg", "Avg"), ("Max", "Max")]


def _pick(raw: pd.DataFrame, prefix: str, closing: bool):
    """取某家机构的开盘/收盘三列；不完整就返回 None。"""
    mid = "C" if closing else ""
    cols = [f"{prefix}{mid}{s}" for s in ("H", "D", "A")]
    if not all(c in raw.columns for c in cols):
        return None
    arr = raw[cols].apply(pd.to_numeric, errors="coerce")
    return arr


def build(out_path: Path | None = None) -> pd.DataFrame:
    from .data import normalize_team

    frames = []
    for season in config.SEASONS:
        for div in config.LEAGUES:
            raw = read_raw(config.DATA_RAW / season / f"{div}.csv")
            if raw is None or "Date" not in raw.columns:
                continue
            opened = closed = None
            book = None
            for label, prefix in BOOKS:
                o = _pick(raw, prefix, closing=False)
                c = _pick(raw, prefix, closing=True)
                if o is not None and c is not None:
                    opened, closed, book = o, c, label
                    break
            if opened is None:
                continue
            df = pd.DataFrame({
                "date": pd.to_datetime(raw["Date"], dayfirst=True,
                                       errors="coerce", format="mixed"),
                "league": div,
                "home": raw["HomeTeam"].map(normalize_team),
                "away": raw["AwayTeam"].map(normalize_team),
                "book": book,
                "oo_h": opened.iloc[:, 0], "oo_d": opened.iloc[:, 1],
                "oo_a": opened.iloc[:, 2],
                "co_h": closed.iloc[:, 0], "co_d": closed.iloc[:, 1],
                "co_a": closed.iloc[:, 2],
            })
            frames.append(df)

    if not frames:
        raise RuntimeError("没有可用的赔率数据")

    out = pd.concat(frames, ignore_index=True)
    out = out.dropna(subset=["date", "oo_h", "co_h"])
    out = out.drop_duplicates(subset=["date", "league", "home", "away"])
    out = out.sort_values(["date", "league"]).reset_index(drop=True)

    out_path = out_path or OUT
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"[build] {len(out)} 场开盘/收盘赔率 -> {out_path}")
    return out


def drift_stats(df: pd.DataFrame | None = None) -> dict:
    """开盘到收盘的整体漂移：热门方赔率平均怎么动。"""
    df = df if df is not None else pd.read_csv(OUT, parse_dates=["date"],
                                               encoding="utf-8-sig")
    if df.empty:
        return {}
    p_o = 1 / df[["oo_h", "oo_d", "oo_a"]].to_numpy()
    p_c = 1 / df[["co_h", "co_d", "co_a"]].to_numpy()
    p_o = p_o / p_o.sum(1, keepdims=True)
    p_c = p_c / p_c.sum(1, keepdims=True)
    fav_o = np.argmax(p_o, axis=1)
    delta = (p_c - p_o).mean(0)
    return {"n": int(len(df)),
            "avg_shift_home": round(float(delta[0]) * 100, 2),
            "avg_shift_draw": round(float(delta[1]) * 100, 2),
            "avg_shift_away": round(float(delta[2]) * 100, 2),
            "fav_share": [round(float((fav_o == i).mean()), 3) for i in range(3)]}
