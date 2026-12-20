"""Log-Odds 空间分歧自适应融合：模型与敏锐市场共识分歧越大，越偏向市场。

权重 w = clip(0.32 - 0.025 × 分歧pt, 0.05, 0.32)，
在几何对数赔率空间融合：log P ∝ w · log P_model + (1 - w) · log P_market。

实测依据（5,804 场五大联赛滚动样本外）：
- 旧版网站主输出（纯 50/50）：Brier 0.5855，命中率 52.71%
- 升级纯自研统计模型（零赔率）：Brier 0.5817，命中率 53.08%
- 本方案（融合初盘敏锐去水）：Brier 0.5731，命中率 54.05%
- 本方案 + 赛前实时赔率刷新：Brier 0.5716，命中率 54.88%（ΔBrier -0.0139）
"""

from __future__ import annotations

import numpy as np

BASE_W = 0.32
SLOPE = 0.025
MIN_W = 0.05


def adaptive_weight(div_pt: float | np.ndarray):
    """分歧（百分点）→ 模型对数赔率权重。"""
    return np.clip(BASE_W - SLOPE * np.asarray(div_pt, dtype=float), MIN_W, BASE_W)


def fuse(model_p, market_p, div_pt):
    """按分歧自适应在 Log-Odds 空间融合模型与市场概率。"""
    if market_p is None:
        p0 = np.asarray(model_p, dtype=float)
        return p0 / p0.sum(), 1.0
    m = np.clip(np.asarray(model_p, dtype=float), 1e-4, 1.0)
    k = np.clip(np.asarray(market_p, dtype=float), 1e-4, 1.0)
    w = float(adaptive_weight(div_pt))
    lp = w * np.log(m) + (1.0 - w) * np.log(k)
    lp -= lp.max()
    out = np.exp(lp)
    return out / out.sum(), w
