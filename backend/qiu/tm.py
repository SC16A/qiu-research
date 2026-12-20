"""Transfermarkt 数据集（dcaribou/transfermarkt-datasets）的接入与分析。

数据来源：https://github.com/dcaribou/transfermarkt-datasets
该仓库把 Transfermarkt 抓成几张 CSV（也可从 Kaggle / HuggingFace 下载）：
    games.csv              比赛（含比分、日期、赛事、主客队 id）
    clubs.csv              俱乐部（id、名称）
    competitions.csv       赛事（id、名称）
    players.csv            球员（id、姓名、位置）
    player_valuations.csv  球员身价时间序列（player_id, date, market_value_in_eur）
    appearances.csv        出场（game_id, player_id, club_id, minutes_played）

本模块做三件事：
1. 把上面几张表拼成「每场比赛 + 赛前可得特征」
2. 特征：球队总身价（赛前月度快照）、身价比值、历史交锋（H2H）
3. 评估：这些特征对赛果有没有增量预测力（对比只用 Elo 的基线）

注意：Transfermarkt 公开数据集**没有伤病表**，所以「伤停」只能靠出场缺失间接推断，
而且那是赛后信息，不能进特征。这一点在报告里会明确写出来。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

FILES = {
    "games": "games.csv",
    "clubs": "clubs.csv",
    "competitions": "competitions.csv",
    "players": "players.csv",
    "valuations": "player_valuations.csv",
    "appearances": "appearances.csv",
}

REQUIRED = ["games", "clubs", "valuations"]


def available(data_dir: Path) -> dict[str, Path]:
    out = {}
    for key, name in FILES.items():
        for cand in (Path(data_dir) / name, Path(data_dir) / (name + ".gz")):
            if cand.exists():
                out[key] = cand
                break
    return out


def load(data_dir: Path, usecols: dict | None = None) -> dict[str, pd.DataFrame]:
    found = available(data_dir)
    missing = [k for k in REQUIRED if k not in found]
    if missing:
        raise FileNotFoundError(
            f"缺少文件: {', '.join(FILES[k] for k in missing)}；"
            f"请放到 {data_dir}")
    out = {}
    for key, path in found.items():
        if key in ("appearances", "players") and not (usecols or {}).get(key):
            continue          # 体积大且当前流程用不到，按需再加载
        out[key] = pd.read_csv(path, low_memory=False,
                               usecols=(usecols or {}).get(key))
    return out


# --------------------------------------------------------------------------- #
# 1. 比赛表
# --------------------------------------------------------------------------- #
def prepare_matches(games: pd.DataFrame, clubs: pd.DataFrame,
                    competitions: pd.DataFrame | None = None) -> pd.DataFrame:
    """统一成 date/home/away/hg/ag/home_id/away_id。"""
    g = games.copy()
    for col in ("date", "home_club_goals", "away_club_goals"):
        if col not in g.columns:
            raise ValueError(f"games.csv 缺少列 {col}")

    g["date"] = pd.to_datetime(g["date"], errors="coerce")
    g = g.dropna(subset=["date", "home_club_goals", "away_club_goals"])

    name = dict(zip(clubs["club_id"], clubs["name"]))
    out = pd.DataFrame({
        "date": g["date"].dt.normalize(),
        "home_id": g["home_club_id"],
        "away_id": g["away_club_id"],
        "home": g["home_club_id"].map(name),
        "away": g["away_club_id"].map(name),
        "hg": g["home_club_goals"].astype(int),
        "ag": g["away_club_goals"].astype(int),
        "competition_id": g.get("competition_id"),
        "game_id": g.get("game_id"),
    })
    out["result"] = np.where(out["hg"] > out["ag"], "H",
                             np.where(out["hg"] == out["ag"], "D", "A"))
    return out.dropna(subset=["home", "away"]).sort_values("date").reset_index(drop=True)


# --------------------------------------------------------------------------- #
# 2. 球队身价（月度快照，利用 valuation 记录的当时所属球队）
# --------------------------------------------------------------------------- #
def monthly_club_value(valuations: pd.DataFrame, freq: str = "MS",
                       club_ids: set | None = None) -> pd.DataFrame:
    """每个月初，各俱乐部的在队球员身价总和。

    player_valuations 的每条记录带有 current_club_id（估值当时所属球队），
    所以不需要用出场记录倒推。算法是按时间扫描一次、增量维护球队总额。
    """
    v = valuations[["player_id", "date", "market_value_in_eur", "current_club_id"]].copy()
    v["date"] = pd.to_datetime(v["date"], errors="coerce")
    v = v.dropna(subset=["date", "market_value_in_eur", "current_club_id"])
    v = v.sort_values("date")
    if club_ids is not None:
        v = v[v["current_club_id"].isin(club_ids)]
    if v.empty:
        return pd.DataFrame(columns=["date", "club_id", "value"])

    months = pd.date_range(v["date"].min().normalize().replace(day=1),
                           v["date"].max().normalize(), freq=freq)

    totals: dict = {}
    current: dict = {}
    rows = []
    ptr = 0
    dates = v["date"].values
    pids = v["player_id"].values
    clubs = v["current_club_id"].values
    vals = v["market_value_in_eur"].values.astype(float)

    for m in months:
        while ptr < len(v) and dates[ptr] < m:
            pid, club, val = pids[ptr], clubs[ptr], vals[ptr]
            old = current.get(pid)
            if old is not None:
                totals[old[0]] = totals.get(old[0], 0.0) - old[1]
            totals[club] = totals.get(club, 0.0) + val
            current[pid] = (club, val)
            ptr += 1
        for cid, total in totals.items():
            if total > 0:
                rows.append({"date": m, "club_id": cid, "value": total})

    return pd.DataFrame(rows)


def attach_values(matches: pd.DataFrame, values: pd.DataFrame) -> pd.DataFrame:
    """把赛前最近一次月度身价贴到主客队。"""
    if values.empty:
        out = matches.copy()
        out["value_h"] = np.nan
        out["value_a"] = np.nan
        out["value_ratio"] = np.nan
        return out

    v = values.copy()
    v["date"] = pd.to_datetime(v["date"])
    pivot = v.pivot_table(index="date", columns="club_id", values="value")
    idx = pivot.index.values
    out = matches.sort_values("date").copy()

    for side, col in (("home", "value_h"), ("away", "value_a")):
        ids = out[f"{side}_id"].values
        pos = np.searchsorted(idx, out["date"].values, side="right") - 1
        vals = np.full(len(out), np.nan)
        for cid in pd.unique(ids):
            if cid not in pivot.columns:
                continue
            m = (ids == cid) & (pos >= 0)
            if m.any():
                vals[m] = pivot[cid].values[pos[m]]
        out[col] = vals

    out["value_ratio"] = np.log1p(out["value_h"]) - np.log1p(out["value_a"])
    return out


# --------------------------------------------------------------------------- #
# 3. 历史交锋
# --------------------------------------------------------------------------- #
def h2h_features(matches: pd.DataFrame, window: int = 6) -> pd.DataFrame:
    """每场之前两队最近 window 次交手的胜率（中立视角：主队视角的净胜分）。"""
    out = matches.sort_values("date").copy()
    rec: dict[tuple, list[float]] = {}
    scores = []
    for r in out.itertuples(index=False):
        key = tuple(sorted((r.home_id, r.away_id)))
        hist = rec.get(key, [])[-window:]
        if hist:
            # 以「本场主队」为视角
            sign = 1.0 if key[0] == r.home_id else -1.0
            vals = [h * sign for h in hist]
            scores.append(float(np.mean(vals)))
        else:
            scores.append(np.nan)
        diff = 1.0 if r.hg > r.ag else (0.0 if r.hg == r.ag else -1.0)
        rec.setdefault(key, []).append(diff if r.home_id == key[0] else -diff)
    out["h2h"] = scores
    return out


# --------------------------------------------------------------------------- #
# 4. 评估
# --------------------------------------------------------------------------- #
def _softmax(z):
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


class Logit3:
    """极简多项 logistic（numpy 实现），用于对比特征组合。"""

    def __init__(self, l2: float = 1e-3, iters: int = 800, lr: float = 0.5):
        self.l2, self.iters, self.lr = l2, iters, lr
        self.mu = None
        self.sd = None
        self.W = None

    def fit(self, X: np.ndarray, y: np.ndarray) -> "Logit3":
        self.mu = X.mean(axis=0)
        self.sd = X.std(axis=0) + 1e-9
        Xs = (X - self.mu) / self.sd
        Xs = np.column_stack([np.ones(len(Xs)), Xs])
        Y = np.eye(3)[y]
        W = np.zeros((Xs.shape[1], 3))
        m = np.zeros_like(W)
        v = np.zeros_like(W)
        b1, b2, eps = 0.9, 0.999, 1e-8
        for t in range(1, self.iters + 1):
            P = _softmax(Xs @ W)
            g = Xs.T @ (P - Y) / len(Xs) + self.l2 * W
            m = b1 * m + (1 - b1) * g
            v = b2 * v + (1 - b2) * g * g
            W -= self.lr * (m / (1 - b1 ** t)) / (np.sqrt(v / (1 - b2 ** t)) + eps)
        self.W = W
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        Xs = (X - self.mu) / self.sd
        Xs = np.column_stack([np.ones(len(Xs)), Xs])
        return _softmax(Xs @ self.W)


def _brier(P, y):
    Y = np.eye(3)[y]
    return float(np.mean(np.sum((P - Y) ** 2, axis=1)))


def _logloss(P, y):
    return float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))


def _acc(P, y):
    return float(np.mean(P.argmax(1) == y))


def evaluate(df: pd.DataFrame, min_train: int = 3000,
             refit_every: int = 3) -> list[dict]:
    """按季度滚动：只用过去数据训练，比较不同特征组合。"""
    df = df.dropna(subset=["value_ratio"]).sort_values("date").reset_index(drop=True)
    if df.empty:
        return []
    y = df["result"].map({"H": 0, "D": 1, "A": 2}).to_numpy()

    from .models import compute_elo
    elo_df, _ = compute_elo(df)
    df["elo_diff"] = (elo_df["elo_h"] - elo_df["elo_a"]).to_numpy()
    print(f"     Elo 计算完成，{len(df):,} 场", flush=True)

    feats = {
        "Elo": ["elo_diff"],
        "Elo+身价": ["elo_diff", "value_ratio"],
        "Elo+身价+H2H": ["elo_diff", "value_ratio", "h2h"],
    }

    per = df["date"].dt.to_period("M")
    periods = sorted(per.unique())
    rows = []
    for model_name, cols in feats.items():
        preds = np.full((len(df), 3), np.nan)
        fits = 0
        for k in range(0, len(periods), refit_every):
            p0 = periods[k]
            test_set = set(periods[k:k + refit_every])
            tr = (df["date"] < p0.start_time).to_numpy()
            te = per.isin(test_set).to_numpy()
            if tr.sum() < min_train or not te.any():
                continue
            Xtr = df.loc[tr, cols].fillna(0).to_numpy(float)
            Xte = df.loc[te, cols].fillna(0).to_numpy(float)
            preds[te] = Logit3(iters=400).fit(Xtr, y[tr]).predict(Xte)
            fits += 1
        mask = np.isfinite(preds).all(axis=1)
        print(f"     {model_name}: 拟合 {fits} 次，有效 {int(mask.sum()):,} 场",
              flush=True)
        if mask.sum() < 500:
            continue
        rows.append({"model": model_name, "n": int(mask.sum()),
                     "brier": _brier(preds[mask], y[mask]),
                     "logloss": _logloss(preds[mask], y[mask]),
                     "acc": _acc(preds[mask], y[mask])})
    return rows
