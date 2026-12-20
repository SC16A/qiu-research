"""赛季验证：对已结束赛季做逐月滚动回测，给出可直接对照的指标。

与「赛事分析」页的区别：
- 分析页：用选定日期之前的数据训练一次，预测当天
- 赛季验证：按月重训、逐月滚动，覆盖整个赛季，用来回答「这套模型在这个赛季到底怎么样」
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .backtest import _P, run_backtest
from .eval import evaluate


def season_bounds(day: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp]:
    """返回该日期所属赛季的起止（8 月 1 日 ~ 次年 7 月 31 日）。"""
    day = pd.Timestamp(day)
    start_year = day.year if day.month >= 8 else day.year - 1
    return (pd.Timestamp(f"{start_year}-08-01"),
            pd.Timestamp(f"{start_year + 1}-07-31"))


def season_label(day: pd.Timestamp) -> str:
    start, _ = season_bounds(day)
    return f"{start.year}-{str(start.year + 1)[2:]}"


def validate_season(df: pd.DataFrame, start: pd.Timestamp,
                    end: pd.Timestamp) -> dict:
    preds, _ = run_backtest(df, start=f"{start:%Y-%m-%d}",
                            end=f"{end:%Y-%m-%d}", verbose=False)
    P = _P(preds, "blend")
    y = preds["y"].to_numpy()
    m = evaluate(P, y)

    out = {
        "n": int(len(preds)),
        "acc": m["acc"],
        "brier": m["brier"],
        "logloss": m["logloss"],
        "ece": m["ece"],
        "base_acc": float((y == 0).mean()),   # 全押主胜
        "pois_acc": None,
        "mkt_acc": None,
        "mkt_brier": None,
        "start": start,
        "end": end,
    }

    p_pois = _P(preds, "pois")
    out["pois_acc"] = evaluate(p_pois, y)["acc"]

    mkt = preds[["mkt_h", "mkt_d", "mkt_a"]].to_numpy(float)
    mask = np.isfinite(mkt).all(axis=1)
    if mask.sum() > 50:
        mm = evaluate(mkt[mask], y[mask])
        out["mkt_acc"], out["mkt_brier"] = mm["acc"], mm["brier"]

    return out
