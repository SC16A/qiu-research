"""全局配置：路径、联赛、赛季、模型超参。"""

from __future__ import annotations

import os
from pathlib import Path

# 打包成 exe 后，数据目录应位于 exe 旁边（由 app_main.py 设置 QIU_HOME）
ROOT = Path(os.environ.get("QIU_HOME") or Path(__file__).resolve().parent.parent)

# 自动加载项目根目录或 backend/ 下的 .env（不覆盖已有系统环境变量）
try:
    from dotenv import load_dotenv
    for _env_candidate in (ROOT.parent / ".env", ROOT / ".env"):
        if _env_candidate.is_file():
            load_dotenv(_env_candidate, override=False)
except Exception:  # noqa: BLE001
    pass
DATA_RAW = ROOT / "data" / "raw"
DATA_PROC = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"
STATE = ROOT / "state"

for _p in (DATA_RAW, DATA_PROC, REPORTS, STATE):
    _p.mkdir(parents=True, exist_ok=True)

# football-data.co.uk 的联赛代码 -> 中文名
LEAGUES: dict[str, str] = {
    "E0": "英超",
    "D1": "德甲",
    "SP1": "西甲",
    "I1": "意甲",
    "F1": "法甲",
}

# 赛季代码（mmz4281 目录名）
SEASONS: list[str] = [
    "1516", "1617", "1718", "1819", "1920",
    "2021", "2122", "2223", "2324", "2425",
    "2526", "2627",
]

# 输出用的结果顺序
ORDER = ("H", "D", "A")
ORDER_CN = ("主胜", "平局", "客胜")

# 模型超参
POISSON = {
    "half_life_days": 300.0,  # 半衰期：兼顾跨季底蕴与当季攻防演化（配合射正/红牌降噪）
    "l2": 0.6,                # 攻防强度 L2 正则
    "iters": 700,
    "lr": 0.05,
}

ELO = {"k": 20.0, "hfa": 60.0}

# Transfermarkt 身价先验：回测显示效果不显著（ΔBrier -0.0002），默认关闭。
# 打开方式：USE_VALUE_PRIOR = True（数据需在 data/external/transfermarkt/）
USE_VALUE_PRIOR = False
PRIOR_K = 100.0

# 赛季初把 Elo 向先验收缩的比例：回测显示有害（最好的也 +0.00025），保持 0
SEASON_SHRINK = 0.0

# 模型报警阈值：与市场共识概率的最大差值（8 个百分点）
ALERT_DIVERGENCE = 0.08

BACKTEST = {
    "train_window_days": 1095,  # 用过去 3 年数据训练
    "min_train_matches": 300,   # 单联赛训练样本下限
    "min_calib_samples": 400,   # 校准器最少样本（跨联赛池化）
}
