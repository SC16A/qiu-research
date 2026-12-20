"""亚盘（Asian Handicap）数据：解析原始 CSV，并按比分矩阵算模型隐含概率。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config

OUT = config.DATA_PROC / "odds_ah.csv"

BOOKS = ["B365", "Max", "Avg", "BFE"]


def _parse() -> pd.DataFrame:
    rows = []
    for season_dir in sorted(config.DATA_RAW.iterdir()):
        if not season_dir.is_dir():
            continue
        for p in sorted(season_dir.glob("*.csv")):
            lg = p.stem
            if lg not in ("E0", "D1", "SP1", "I1", "F1"):
                continue
            d = pd.read_csv(p, encoding="utf-8-sig", low_memory=False,
                            on_bad_lines="skip")
            if "AHh" not in d.columns:
                continue
            d["date"] = pd.to_datetime(d["Date"], format="%d/%m/%Y",
                                       errors="coerce")
            d = d.dropna(subset=["date", "HomeTeam", "AwayTeam", "AHh"])
            for r in d.itertuples(index=False):
                get = lambda c: getattr(r, c, np.nan)  # noqa: E731
                row = {"date": r.date, "league": lg, "home": get("HomeTeam"),
                       "away": get("AwayTeam"), "line": float(get("AHh"))}
                for b in BOOKS:
                    row[f"{b}_h"] = get(f"{b}AHH") if b != "Max" else get("MaxAHH")
                    row[f"{b}_a"] = get(f"{b}AHA") if b != "Max" else get("MaxAHA")
                # 收盘（终盘）
                row["line_close"] = pd.to_numeric(get("AHCh"), errors="coerce")
                row["C_h"] = pd.to_numeric(get("MaxCAHH"), errors="coerce")
                row["C_a"] = pd.to_numeric(get("MaxCAHA"), errors="coerce")
                rows.append(row)
    return pd.DataFrame(rows)


def build(force: bool = False):
    if OUT.exists() and not force:
        return pd.read_csv(OUT, parse_dates=["date"], encoding="utf-8-sig")
    df = _parse()
    df.to_csv(OUT, index=False, encoding="utf-8-sig")
    ok = df["Max_h"].notna() & df["Max_a"].notna()
    print(f"亚盘 {len(df):,} 场，其中有效 {ok.sum():,}（{ok.mean():.1%}）")
    print(f"让球线分布：{df['line'].round(2).value_counts().head(8).to_dict()}")
    return df


def load() -> pd.DataFrame:
    if not OUT.exists():
        build()
    return pd.read_csv(OUT, parse_dates=["date"], encoding="utf-8-sig")


def _settle_one(matrix: np.ndarray, line: float) -> tuple[float, float, float]:
    """单一盘口（整球或半球）的 (赢, 走水, 输) 概率。"""
    k = matrix.shape[0]
    i = np.arange(k)[:, None]
    j = np.arange(k)[None, :]
    margin = (i - j) + line
    win = float(matrix[margin > 1e-9].sum())
    push = float(matrix[np.abs(margin) < 1e-9].sum())
    lose = float(matrix[margin < -1e-9].sum())
    return win, push, lose


def halves(line: float) -> list[float]:
    """四分之一盘（-0.25/-0.75/…）拆成两个半盘，其余原样返回。"""
    q = round(line * 4)
    if q % 2 != 0:                     # .25 或 .75
        return [line - 0.25, line + 0.25]
    return [line]


def line_stats(matrix: np.ndarray, line: float) -> tuple[float, float, float]:
    """返回 (赢盘, 走水, 输盘) —— 四分之一盘按半注平均。

    注意：这里的「赢」只算真正全赢的部分；半赢半输在 expected_return 里体现。
    """
    hs = halves(line)
    w = p = l = 0.0
    for h in hs:
        a, b, c = _settle_one(matrix, h)
        w += a / len(hs)
        p += b / len(hs)
        l += c / len(hs)
    return w, p, l


def expected_return(matrix: np.ndarray, line: float, odds: float) -> float:
    """每 1 单位注码的期望收益（含半赢半输、走水）。"""
    hs = halves(line)
    ev = 0.0
    for h in hs:
        w, _p, l = _settle_one(matrix, h)
        ev += (w * (odds - 1.0) - l) / len(hs)
    return float(ev)


def fair_odds(matrix: np.ndarray, line: float) -> float:
    """使期望收益为 0 的赔率。"""
    hs = halves(line)
    w = l = 0.0
    for h in hs:
        a, _b, c = _settle_one(matrix, h)
        w += a / len(hs)
        l += c / len(hs)
    if w <= 1e-9:
        return float("inf")
    return float(1.0 + l / w)


if __name__ == "__main__":
    build(force=True)


def both_sides(matrix: np.ndarray, line: float, odds_h: float,
               odds_a: float) -> dict:
    """主客双方的期望收益与公平赔率。

    客队视角要把比分矩阵转置，让球线取反——直接拿主队矩阵套 -line 是错的。
    """
    return {
        "home_ev": expected_return(matrix, line, odds_h),
        "away_ev": expected_return(matrix.T, -line, odds_a),
        "home_fair": fair_odds(matrix, line),
        "away_fair": fair_odds(matrix.T, -line),
    }
