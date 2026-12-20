"""评估层：概率校准（PAVA 等渗回归）、Brier / LogLoss / ECE / 可靠性曲线。"""

from __future__ import annotations

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------- #
# 等渗回归（Isotonic Regression, PAVA）
# --------------------------------------------------------------------------- #
def _pava(y: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Pool Adjacent Violators，返回与 y 等长的非递减拟合值。"""
    sw: list[float] = []
    swy: list[float] = []
    cnt: list[int] = []
    for yi, wi in zip(y, w):
        sw.append(wi)
        swy.append(wi * yi)
        cnt.append(1)
        while len(sw) > 1 and (swy[-2] / sw[-2]) > (swy[-1] / sw[-1]):
            sw[-2] += sw[-1]; sw.pop()
            swy[-2] += swy[-1]; swy.pop()
            cnt[-2] += cnt[-1]; cnt.pop()
    fitted = np.empty(len(y))
    pos = 0
    for s, sy, c in zip(sw, swy, cnt):
        fitted[pos:pos + c] = sy / s
        pos += c
    return fitted


class IsotonicCalibrator:
    """把原始概率映射为校准概率（一维、单调、保序）。"""

    def __init__(self, min_samples: int = 60):
        self.min_samples = min_samples
        self.x_: np.ndarray | None = None
        self.y_: np.ndarray | None = None
        self.n_ = 0

    def fit(self, p: np.ndarray, y: np.ndarray) -> "IsotonicCalibrator":
        p = np.asarray(p, float)
        y = np.asarray(y, float)
        self.n_ = len(p)
        if len(p) < self.min_samples:
            self.x_ = None
            return self
        order = np.argsort(p, kind="mergesort")
        ps, ys = p[order], y[order]
        fitted = _pava(ys, np.ones_like(ys))

        # 相同预测值取均值，保证 x 严格递增
        ux, inv = np.unique(ps, return_inverse=True)
        sums = np.bincount(inv, weights=fitted)
        cnts = np.bincount(inv)
        self.x_ = ux
        self.y_ = np.clip(sums / cnts, 1e-4, 1 - 1e-4)
        return self

    def transform(self, p: np.ndarray) -> np.ndarray:
        p = np.asarray(p, float)
        if self.x_ is None:
            return np.clip(p, 1e-4, 1 - 1e-4)
        return np.clip(np.interp(p, self.x_, self.y_), 1e-4, 1 - 1e-4)


class MulticlassCalibrator:
    """对 1X2 三个类别各做一次一对多校准，再重新归一化。

    clip/min_samples 用于抑制小样本等渗回归的过拟合：
    极端概率先截断，再按 shrink 向原始概率收缩。
    """

    def __init__(self, min_samples: int = 400, clip: float = 0.02,
                 shrink: float = 0.8):
        self.cals = [IsotonicCalibrator(min_samples) for _ in range(3)]
        self.clip = clip
        self.shrink = shrink

    def fit(self, P: np.ndarray, y: np.ndarray) -> "MulticlassCalibrator":
        for k in range(3):
            self.cals[k].fit(P[:, k], (y == k).astype(float))
        return self

    def transform(self, P: np.ndarray) -> np.ndarray:
        out = np.column_stack([self.cals[k].transform(P[:, k]) for k in range(3)])
        out = np.clip(out, self.clip, 1.0 - self.clip)
        out = out / out.sum(axis=1, keepdims=True)
        if self.shrink < 1.0:
            out = self.shrink * out + (1.0 - self.shrink) * P
            out = out / out.sum(axis=1, keepdims=True)
        return out


# --------------------------------------------------------------------------- #
# 指标
# --------------------------------------------------------------------------- #
def brier(P: np.ndarray, y: np.ndarray) -> float:
    Y = np.eye(3)[y]
    return float(np.mean(np.sum((P - Y) ** 2, axis=1)))


def log_loss(P: np.ndarray, y: np.ndarray) -> float:
    p_true = np.clip(P[np.arange(len(y)), y], 1e-12, 1.0)
    return float(-np.mean(np.log(p_true)))


def accuracy(P: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean(np.argmax(P, axis=1) == y))


def top_label_report(P: np.ndarray, y: np.ndarray, n_bins: int = 10):
    """返回 (ECE, 可靠性曲线点)。按最大概率分箱，对比置信度与实际命中率。"""
    conf = P.max(axis=1)
    correct = (np.argmax(P, axis=1) == y).astype(float)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    idx = np.clip(np.digitize(conf, bins) - 1, 0, n_bins - 1)

    ece = 0.0
    curve = []
    for b in range(n_bins):
        m = idx == b
        n = int(m.sum())
        if n == 0:
            continue
        c = float(conf[m].mean())
        a = float(correct[m].mean())
        ece += n / len(conf) * abs(a - c)
        curve.append({"bin": b, "n": n, "conf": c, "acc": a})
    return float(ece), curve


def evaluate(P: np.ndarray, y: np.ndarray) -> dict:
    ece, _ = top_label_report(P, y)
    return {
        "n": int(len(y)),
        "brier": brier(P, y),
        "logloss": log_loss(P, y),
        "acc": accuracy(P, y),
        "ece": ece,
    }


def flat_stake_roi(P: np.ndarray, y: np.ndarray, odds: np.ndarray) -> dict:
    """按模型最高概率项平注 1 单位，仅用于研究对比（非投注建议）。"""
    pick = np.argmax(P, axis=1)
    rows = np.arange(len(y))
    o = odds[rows, pick]
    valid = np.isfinite(o) & (o > 1.0)
    if valid.sum() == 0:
        return {"n_bets": 0}
    win = (pick[valid] == y[valid])
    profit = np.where(win, o[valid] - 1.0, -1.0)
    n = int(valid.sum())
    return {
        "n_bets": n,
        "profit": float(profit.sum()),
        "roi": float(profit.mean()),
        "hit_rate": float(win.mean()),
        "avg_odds": float(o[valid].mean()),
    }


def odds_to_probs(odds: np.ndarray) -> np.ndarray:
    """赔率去水（Shin 申氏去水，修正长尾抽水与热门高估偏差）得到市场隐含概率，用于对照。"""
    from .odds import shin_devig_array
    return shin_devig_array(odds)
