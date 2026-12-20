"""伤停/缺阵：手工维护 + 对模型做可解释的修正。

免费数据源没有伤停接口（football-data.org 的 lineups 需付费档），所以这里
采用「手工登记 + 显式修正」的方式：你在 data/injuries.csv 里记录缺阵球员，
模型按权重下调该队的预期进球，并在界面上写明调整了多少。

这样做的好处是**可审计**：每一分调整都对应你写下的一个球员，而不是一个
看不见的模型参数。

CSV 列：date, team, player, status, impact
- date   比赛日期（该伤停生效的日期，前后 7 天内有效）
- team   英文或中文队名
- player 球员名（仅展示）
- status out / doubt（缺阵 / 存疑）
- impact 可选，0~1；不填则 out=0.03、doubt=0.015
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pandas as pd

from . import config
from .names import to_en
from .players import cn_player

COLUMNS = ["date", "team", "player", "status", "impact", "role"]
# 朴素做法假设「主力缺阵 = 损失他的全部贡献」，但替补能补上一部分：
# 替补通常能贡献主力的 60~70%，所以只扣「超出替补的那部分」。
# REPLACEMENT_RATE = 0.30 把原来的线性扣减压到三成，避免过度惩罚。
REPLACEMENT_RATE = 0.30

_RAW_IMPACT = {"out": 0.02, "doubt": 0.01}
DEFAULT_IMPACT = {k: v * REPLACEMENT_RATE for k, v in _RAW_IMPACT.items()}
ROLE_WEIGHT = {k: v * REPLACEMENT_RATE
               for k, v in {"main": 0.03, "rotation": 0.015, "sub": 0.005}.items()}
MAX_PENALTY = 0.12 * REPLACEMENT_RATE   # 单队最多下调 3.6%
WINDOW_DAYS = 7


_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}

_STATUS_ALIAS = {"out": "out", "miss": "out", "缺阵": "out", "伤停": "out",
                 "doubt": "doubt", "存疑": "doubt", "questionable": "doubt"}

_ROLE_ALIAS = {"主力": "main", "main": "main", "首发": "main",
               "替补": "sub", "sub": "sub", "轮换": "rotation",
               "rotation": "rotation", "": "unknown"}


def _read(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:  # noqa: BLE001
        return pd.DataFrame(columns=COLUMNS)
    df.columns = [str(c).strip().lower() for c in df.columns]
    if "team" not in df.columns:
        return pd.DataFrame(columns=COLUMNS)
    df["date"] = pd.to_datetime(df.get("date"), errors="coerce", format="mixed")
    df["team"] = df["team"].map(lambda x: to_en(x))
    df["status"] = (df.get("status", "out").astype(str).str.strip().str.lower()
                   .map(_STATUS_ALIAS).fillna("out"))
    if "impact" in df.columns:
        df["impact"] = pd.to_numeric(df["impact"], errors="coerce")
    else:
        df["impact"] = float("nan")
    df["player"] = df.get("player", "").astype(str)
    if "role" in df.columns:
        df["role"] = df["role"].astype(str).str.strip().str.lower().map(_ROLE_ALIAS)
    else:
        df["role"] = "unknown"
    return df.dropna(subset=["date", "team"])


def load(path=None) -> pd.DataFrame:
    """手工表 + API 自动同步表，合并去重（同队同球员以手工为准）。"""
    manual = Path(path) if path else (config.ROOT / "data" / "injuries.csv")
    auto = config.DATA_PROC / "injuries_auto.csv"
    key = f"{manual}|{auto}"
    mtime = 0.0
    for f in (manual, auto):
        try:
            mtime += f.stat().st_mtime
        except OSError:
            pass
    hit = _CACHE.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    df = pd.concat([_read(manual), _read(auto)], ignore_index=True)
    df = df.drop_duplicates(subset=["date", "team", "player"], keep="first")
    _CACHE[key] = (mtime, df)
    return df


_REG_MATCH_CACHE: dict = {"mtime": -1.0, "by_team": {}}


def _fold_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9\s\-]", " ", s.lower()).strip()


def _name_tokens(folded: str) -> list[str]:
    return [t for t in re.split(r"[\s\-]+", folded) if t]


def _regulars_by_team() -> dict[str, list[dict]]:
    """按文件 mtime 缓存 tm_regulars.csv 匹配索引，用于给伤停名单反推准确角色。"""
    p = Path(config.DATA_PROC) / "tm_regulars.csv"
    if not p.exists():
        return {}
    mt = p.stat().st_mtime
    if _REG_MATCH_CACHE["mtime"] != mt:
        by_team: dict[str, list[dict]] = {}
        try:
            reg = pd.read_csv(p, encoding="utf-8-sig")
            has_st = "is_starter" in reg.columns
            has_pos = "position" in reg.columns
            if has_st:
                reg["st_flag"] = pd.to_numeric(reg["is_starter"], errors="coerce").fillna(1).astype(int)
            for r in reg.itertuples(index=False):
                team = str(r.team)
                player = str(r.player)
                folded = _fold_name(player)
                is_st = bool(getattr(r, "st_flag", 1)) if has_st else True
                pos_raw = getattr(r, "position", None) if has_pos else None
                pos = str(pos_raw).strip() if (pos_raw is not None and pd.notna(pos_raw)) else ""
                by_team.setdefault(team, []).append({
                    "player": player,
                    "player_cn": cn_player(player, team),
                    "folded": folded,
                    "tokens": _name_tokens(folded),
                    "is_starter": is_st,
                    "position": pos or None,
                    "role": "main" if is_st else "rotation",
                })
        except Exception:  # noqa: BLE001
            by_team = {}
        _REG_MATCH_CACHE["by_team"] = by_team
        _REG_MATCH_CACHE["mtime"] = mt
    return _REG_MATCH_CACHE["by_team"]


def match_regular(team: str | None, player_name: str) -> dict | None:
    """将 API-Football 伤停球员名（如 'K. Davis'）精确匹配到 tm_regulars.csv 球员条目。"""
    if not team or not player_name:
        return None
    rows = _regulars_by_team().get(team)
    if not rows:
        return None

    f_inj = _fold_name(player_name)
    toks_i = _name_tokens(f_inj)
    if not toks_i:
        return None
    inj_cn = cn_player(player_name, team)

    # 1) 规范英文全名或中文译名精确命中
    for r in rows:
        if r["folded"] == f_inj or (inj_cn and r["player_cn"] and inj_cn == r["player_cn"]):
            return r

    # 2) 首字母缩写 + 姓氏（覆盖 'K. Davis' -> 'Keinan Davis', 'J. M. Gimenez', 'R. van den Berg'）
    if len(toks_i) >= 2 and len(toks_i[0]) == 1:
        idx = 0
        while idx < len(toks_i) - 1 and len(toks_i[idx]) == 1:
            idx += 1
        first_init = toks_i[0]
        rest = toks_i[idx:]
        cands = []
        for r in rows:
            toks_r = r["tokens"]
            if len(toks_r) >= 2 and toks_r[0].startswith(first_init):
                if (
                    toks_r[-len(rest):] == rest
                    or (rest and rest[-1] == toks_r[-1])
                    or (rest and rest[0] in toks_r[1:])
                ):
                    cands.append(r)
        if len(cands) == 1:
            return cands[0]

    # 3) 单词艺名/唯一姓氏（如 'Rodri', 'Silas', 'Rodrygo'）
    if len(toks_i) == 1 and len(toks_i[0]) >= 4:
        cands = [r for r in rows if toks_i[0] in r["tokens"]]
        if len(cands) == 1:
            return cands[0]

    return None


def infer_role(team: str | None, player_name: str, explicit_role: str | None = None) -> str:
    """结合手工角色与 tm_regulars.csv 判定伤员角色：main(主力) / rotation(轮换) / sub(替补) / unknown。"""
    exp = str(explicit_role or "").strip().lower()
    if exp in ("main", "rotation", "sub"):
        return exp
    m = match_regular(team, player_name)
    if m is not None:
        return m["role"]
    if team and team in _regulars_by_team():
        return "sub"
    return "unknown"


def penalty_for(df: pd.DataFrame, team: str, day, window: int = WINDOW_DAYS):
    """返回 (惩罚系数 0~MAX_PENALTY, 明细列表)。"""
    if df is None or df.empty:
        return 0.0, []
    day = pd.Timestamp(day).normalize()
    sub = df[(df["team"] == team)
             & (df["date"] >= day - pd.Timedelta(days=window))
             & (df["date"] <= day + pd.Timedelta(days=window))]
    if sub.empty:
        return 0.0, []

    total, detail = 0.0, []
    for r in sub.itertuples(index=False):
        role = infer_role(team, r.player, getattr(r, "role", None))
        raw = getattr(r, "impact", float("nan"))
        if pd.notna(raw):
            imp = float(raw)
        elif role in ROLE_WEIGHT:
            imp = ROLE_WEIGHT[role] * (0.5 if r.status == "doubt" else 1.0)
        else:
            imp = DEFAULT_IMPACT.get(r.status, DEFAULT_IMPACT["out"])
        imp = max(0.0, min(0.15, imp))
        total += imp
        detail.append({"player": r.player, "status": r.status,
                       "impact": imp, "role": role})
    return min(total, MAX_PENALTY), detail
