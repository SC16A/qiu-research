"""未开赛比赛的赔率追踪：定时抓取当前价，攒成时间序列。

为什么要单独做：
- 已完赛的初盘/终盘在赛季 CSV 里是固定值（B365H / B365CH）
- 未开赛的比赛只有「当前价」，会随资金不断变化
- 第一次观察到的价就是我们自己的"初盘"，最后一次开赛前观察就是"终盘"

所以每 30 分钟抓一次 fixtures.csv，把有变化的记录追加到历史表。
"""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import config

HIST = config.DATA_PROC / "odds_history.csv"
COLS = ["match_date", "league", "home", "away",
        "h", "d", "a", "book", "observed_at"]

AH_HIST = config.DATA_PROC / "ah_history.csv"
AH_COLS = ["match_date", "league", "home", "away",
           "line", "h", "a", "book", "observed_at"]

SOURCES = [
    ("BFE", "BFEH", "BFED", "BFEA"),
    ("PS", "PSH", "PSD", "PSA"),
    ("B365", "B365H", "B365D", "B365A"),
    ("Avg", "AvgH", "AvgD", "AvgA"),
    ("Max", "MaxH", "MaxD", "MaxA"),
]

AH_SOURCES = [
    ("BFE", "AHh", "BFEAHH", "BFEAHA"),
    ("Avg", "AHh", "AvgAHH", "AvgAHA"),
    ("B365", "AHh", "B365AHH", "B365AHA"),
    ("Max", "AHh", "MaxAHH", "MaxAHA"),
]

_AH_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}


def _download_raw() -> bytes:
    from .data import FIXTURES_URL, _fetch

    return _fetch(FIXTURES_URL, timeout=40)


def _download() -> pd.DataFrame:
    raw = _download_raw()
    return pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig",
                       on_bad_lines="skip", low_memory=False)


def _parse(raw: pd.DataFrame) -> pd.DataFrame:
    from .data import normalize_team

    if raw.empty or "Div" not in raw.columns:
        return pd.DataFrame(columns=COLS)

    book = cols = None
    for label, ch, cd, ca in SOURCES:
        if all(c in raw.columns for c in (ch, cd, ca)):
            book, cols = label, (ch, cd, ca)
            break
    if not cols:
        return pd.DataFrame(columns=COLS)

    out = pd.DataFrame({
        "match_date": pd.to_datetime(raw["Date"], dayfirst=True,
                                     errors="coerce", format="mixed"),
        "league": raw["Div"],
        "home": raw["HomeTeam"].map(normalize_team),
        "away": raw["AwayTeam"].map(normalize_team),
        "h": pd.to_numeric(raw[cols[0]], errors="coerce"),
        "d": pd.to_numeric(raw[cols[1]], errors="coerce"),
        "a": pd.to_numeric(raw[cols[2]], errors="coerce"),
        "book": book,
    })
    out = out[out["league"].isin(config.LEAGUES)]
    out = out.dropna(subset=["match_date", "h", "d", "a"])
    return out


def _parse_ah(raw: pd.DataFrame) -> pd.DataFrame:
    from .data import normalize_team

    if raw.empty or "Div" not in raw.columns:
        return pd.DataFrame(columns=AH_COLS)

    book = cols = None
    for label, cl, ch, ca in AH_SOURCES:
        if all(c in raw.columns for c in (cl, ch, ca)):
            book, cols = label, (cl, ch, ca)
            break
    if not cols:
        return pd.DataFrame(columns=AH_COLS)

    out = pd.DataFrame({
        "match_date": pd.to_datetime(raw["Date"], dayfirst=True,
                                     errors="coerce", format="mixed"),
        "league": raw["Div"],
        "home": raw["HomeTeam"].map(normalize_team),
        "away": raw["AwayTeam"].map(normalize_team),
        "line": pd.to_numeric(raw[cols[0]], errors="coerce"),
        "h": pd.to_numeric(raw[cols[1]], errors="coerce"),
        "a": pd.to_numeric(raw[cols[2]], errors="coerce"),
        "book": book,
    })
    out = out[out["league"].isin(config.LEAGUES)]
    out = out.dropna(subset=["match_date", "line", "h", "a"])
    out = out[(out["h"] > 1.02) & (out["a"] > 1.02)]
    return out


def _refresh_ah(raw: pd.DataFrame, now: str) -> int:
    """将 fixtures.csv 最新亚盘变化追加到 ah_history.csv，返回新增条数。"""
    df = _parse_ah(raw)
    if df.empty:
        return 0
    df = df.copy()
    df["observed_at"] = now
    df["match_date"] = df["match_date"].dt.strftime("%Y-%m-%d")

    old = load_ah()
    if not old.empty:
        old_cmp = old.copy()
        old_cmp["match_date"] = old_cmp["match_date"].dt.strftime("%Y-%m-%d")
        same_book = old_cmp[old_cmp["book"] == df["book"].iloc[0]]
    else:
        same_book = pd.DataFrame(columns=AH_COLS)

    if not same_book.empty:
        last = (same_book.sort_values("observed_at")
                .groupby(["match_date", "home", "away"], as_index=False)
                .tail(1))
        merged = last.merge(
            df[["match_date", "home", "away", "line", "h", "a"]],
            on=["match_date", "home", "away"], how="right",
            suffixes=("_old", ""))
        same = (
            (merged["line"] == merged["line_old"])
            & (merged["h"] == merged["h_old"])
            & (merged["a"] == merged["a_old"])
        )
        new_rows = df.merge(
            merged.loc[~same.fillna(False), ["match_date", "home", "away"]],
            on=["match_date", "home", "away"], how="inner")
    else:
        new_rows = df

    if new_rows.empty:
        return 0

    old_raw = (pd.read_csv(AH_HIST, encoding="utf-8-sig")
               if AH_HIST.exists() else pd.DataFrame(columns=AH_COLS))
    out = pd.concat([old_raw, new_rows[AH_COLS]], ignore_index=True)
    out["match_date"] = out["match_date"].astype(str).str[:10]
    out = out.drop_duplicates(subset=["match_date", "home", "away", "observed_at"], keep="last")
    out = out.sort_values(["match_date", "home", "away", "observed_at"])
    AH_HIST.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(AH_HIST, index=False, encoding="utf-8-sig")
    _AH_CACHE.clear()
    return int(len(new_rows))


def refresh() -> str:
    """抓一次当前赔率，有变化才追加；若上游 fixtures.csv 发布新场次则同步更新赛程与多源盘口。"""
    try:
        raw_bytes = _download_raw()
        raw = pd.read_csv(io.BytesIO(raw_bytes), encoding="utf-8-sig",
                          on_bad_lines="skip", low_memory=False)
    except Exception as exc:  # noqa: BLE001
        return f"下载失败：{exc}"

    df = _parse(raw)
    if df.empty:
        return "无待赛赔率"

    synced_note = ""
    try:
        raw_path = config.DATA_RAW / "fixtures.csv"
        old_bytes = raw_path.read_bytes() if raw_path.exists() else b""
        if raw_bytes != old_bytes:
            from .data import sync_fixtures_bytes
            sync_fixtures_bytes(raw_bytes)
            synced_note = "（同步最新赛程与基准）"
    except Exception:  # noqa: BLE001
        pass

    now = f"{datetime.now():%Y-%m-%d %H:%M}"
    df["observed_at"] = now

    ah_added = 0
    try:
        ah_added = _refresh_ah(raw, now)
    except Exception:  # noqa: BLE001
        pass
    ah_note = f"，亚盘 +{ah_added}" if ah_added else ""

    old = load()
    same_book = old[old["book"] == df["book"].iloc[0]] if not old.empty else old
    if not same_book.empty:
        last = (same_book.sort_values("observed_at")
                .groupby(["match_date", "home", "away"], as_index=False)
                .tail(1))
        merged = last.merge(
            df[["match_date", "home", "away", "h", "d", "a"]],
            on=["match_date", "home", "away"], how="right",
            suffixes=("_old", ""))
        same = ((merged["h"] == merged["h_old"])
                & (merged["d"] == merged["d_old"])
                & (merged["a"] == merged["a_old"]))
        keep = df.merge(
            merged.loc[~same.fillna(False), ["match_date", "home", "away"]],
            on=["match_date", "home", "away"], how="inner")
        new_rows = keep
    else:
        new_rows = df

    if new_rows.empty:
        return f"{len(df)} 场，无变化{ah_note}{synced_note}"

    out = pd.concat([old, new_rows[COLS]], ignore_index=True)
    out = out.drop_duplicates(subset=["match_date", "home", "away",
                                      "observed_at"])
    out = out.sort_values(["match_date", "home", "away", "observed_at"])
    HIST.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(HIST, index=False, encoding="utf-8-sig")
    return f"{len(df)} 场，新增 {len(new_rows)} 条{ah_note}{synced_note}"


def load() -> pd.DataFrame:
    if not HIST.exists():
        return pd.DataFrame(columns=COLS)
    return pd.read_csv(HIST, encoding="utf-8-sig",
                       parse_dates=["match_date"])


def load_ah() -> pd.DataFrame:
    if not AH_HIST.exists():
        return pd.DataFrame(columns=AH_COLS)
    mt = AH_HIST.stat().st_mtime
    hit = _AH_CACHE.get("df")
    if hit and hit[0] == mt:
        return hit[1]
    df = pd.read_csv(AH_HIST, encoding="utf-8-sig", parse_dates=["match_date"])
    _AH_CACHE["df"] = (mt, df)
    return df


def ah_trace(match_date, home: str, away: str) -> dict | None:
    """某场比赛的亚盘实时变动轨迹（合入 fixtures.csv 30 分钟快照与 API-Football 共识主盘）。"""
    df = load_ah()
    if df.empty:
        return None
    target_day = pd.Timestamp(match_date).normalize()
    sub = df[(df["match_date"].dt.normalize() == target_day)
             & (df["home"] == home) & (df["away"] == away)].copy()
    if sub.empty:
        return None
    for col in ("line", "h", "a"):
        sub[col] = pd.to_numeric(sub[col], errors="coerce")
    sub = sub.dropna(subset=["line", "h", "a"]).sort_values("observed_at")
    if sub.empty:
        return None
    series = []
    for r in sub.itertuples(index=False):
        vl, vh, va = _finite(r.line), _finite(r.h), _finite(r.a)
        if vl is not None and vh is not None and va is not None:
            series.append({"t": str(r.observed_at), "line": vl, "h": vh, "a": va})
    if not series:
        return None
    changes = 0
    for i in range(1, len(series)):
        if (abs(series[i]["line"] - series[i - 1]["line"]) > 1e-6
                or abs(series[i]["h"] - series[i - 1]["h"]) > 1e-6
                or abs(series[i]["a"] - series[i - 1]["a"]) > 1e-6):
            changes += 1
    return {
        "book": str(sub.iloc[-1].get("book") or "avg"),
        "open": {"line": series[0]["line"], "h": series[0]["h"], "a": series[0]["a"]},
        "now": {"line": series[-1]["line"], "h": series[-1]["h"], "a": series[-1]["a"]},
        "observed_at": series[-1]["t"],
        "points": int(len(series)),
        "changes": changes,
        "series": series,
    }


def _finite(v) -> float | None:
    try:
        f = float(v)
        return round(f, 2) if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def trace(match_date, home: str, away: str) -> dict | None:
    """某场比赛的赔率变化轨迹：初盘 / 当前 / 变化次数。"""
    df = load()
    if df.empty:
        return None
    target_day = pd.Timestamp(match_date).normalize()
    sub = df[(df["match_date"].dt.normalize() == target_day)
             & (df["home"] == home) & (df["away"] == away)].copy()
    if sub.empty:
        return None
    for col in ("h", "d", "a"):
        sub[col] = pd.to_numeric(sub[col], errors="coerce")
    sub = sub.dropna(subset=["h", "d", "a"]).sort_values("observed_at")
    if sub.empty:
        return None
    first, last = sub.iloc[0], sub.iloc[-1]
    changes = int(((sub["h"].diff().abs() > 1e-9)
                   | (sub["d"].diff().abs() > 1e-9)
                   | (sub["a"].diff().abs() > 1e-9)).sum())
    series = []
    for r in sub.itertuples(index=False):
        vh, vd, va = _finite(r.h), _finite(r.d), _finite(r.a)
        if vh is not None and vd is not None and va is not None:
            series.append({"t": str(r.observed_at), "h": vh, "d": vd, "a": va})
    if not series:
        return None
    return {
        "book": first["book"],
        "open": {"h": series[0]["h"], "d": series[0]["d"], "a": series[0]["a"]},
        "now": {"h": series[-1]["h"], "d": series[-1]["d"], "a": series[-1]["a"]},
        "observed_at": series[-1]["t"],
        "points": int(len(series)),
        "changes": changes,
        "series": series,
    }
