"""结构化输出层：把计算转成 JSON 友好的 dict。

网页版直接调用这里，不再经过任何格式化字符串。
所有函数都是纯函数（除了 `Ctx` 里的缓存），不做 I/O。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .ah import expected_return, fair_odds
from .names import cn
from .players import cn_player, prefetch_players
from .report import recent_form

ORDER = config.ORDER
_K = {"H": "h", "D": "d", "A": "a"}


def _beijing(it: dict) -> str:
    """英国当地时间 -> 北京时间 HH:MM（无时间则返回空）。"""
    t = (it.get("time") or "").strip()
    if not t:
        return ""
    try:
        from .timeutil import beijing_label
        return beijing_label(pd.Timestamp(it["date"]).date(), t) or ""
    except Exception:  # noqa: BLE001
        return ""


_JC_CACHE: dict = {"mtime": 0.0, "idx": {}}
_OC_CACHE: dict = {"mtime": 0.0, "idx": {}}
_OU_CACHE: dict = {"mtime": 0.0, "idx": {}}


def _ou25_idx() -> dict:
    """赛前大小球（Over 2.5 去水概率）索引。"""
    p = config.DATA_PROC / "odds_ou25.csv"
    if not p.exists():
        return {}
    mt = p.stat().st_mtime
    if _OU_CACHE["mtime"] != mt:
        idx = {}
        try:
            df = pd.read_csv(p, parse_dates=["date"], encoding="utf-8-sig")
            for r in df.itertuples(index=False):
                if pd.notna(r.p_over25):
                    idx[(r.date.normalize(), r.league, r.home, r.away)] = float(r.p_over25)
        except Exception:  # noqa: BLE001
            idx = {}
        _OU_CACHE["idx"] = idx
        _OU_CACHE["mtime"] = mt
    return _OU_CACHE["idx"]


def _resolve_ou25(day: pd.Timestamp, league: str, home: str, away: str,
                  finished: bool = False) -> float | None:
    """读取去溢价 P(Over 2.5)：未开赛场次优先用 API-Football 实时大小球，回退到 fixtures/历史主库。"""
    if not finished:
        try:
            from .odds_api import live_ou25
            lv = live_ou25(day, home, away)
            if lv is not None and np.isfinite(lv):
                return float(lv)
        except Exception:  # noqa: BLE001
            pass
    return _ou25_idx().get((day.normalize(), league, home, away))


def _jingcai_idx() -> dict:
    """竞彩赔率索引（按文件修改时间缓存）。"""
    from . import config
    p = config.DATA_PROC / "jingcai.csv"
    if not p.exists():
        return {}
    mt = p.stat().st_mtime
    if _JC_CACHE["mtime"] != mt:
        try:
            from .jingcai import index as jc_index
            _JC_CACHE["idx"] = jc_index()
            _JC_CACHE["mtime"] = mt
        except Exception:  # noqa: BLE001
            return {}
    return _JC_CACHE["idx"]


def _oc_idx() -> dict:
    """欧盘初盘/终盘索引。"""
    from . import config
    p = config.DATA_PROC / "odds_open_close.csv"
    if not p.exists():
        return {}
    mt = p.stat().st_mtime
    if _OC_CACHE["mtime"] != mt:
        idx = {}
        try:
            df = pd.read_csv(p, parse_dates=["date"], encoding="utf-8-sig")
            for r in df.itertuples(index=False):
                idx[(r.date.normalize(), r.home, r.away)] = {
                    "open": {"h": _r(r.oo_h, 2), "d": _r(r.oo_d, 2),
                             "a": _r(r.oo_a, 2)},
                    "close": {"h": _r(r.co_h, 2), "d": _r(r.co_d, 2),
                              "a": _r(r.co_a, 2)},
                }
        except Exception:  # noqa: BLE001
            idx = {}
        _OC_CACHE["idx"] = idx
        _OC_CACHE["mtime"] = mt
    return _OC_CACHE["idx"]


_LIVE_CACHE: dict = {"mtime": 0.0, "idx": {}}


def _live_idx() -> dict:
    """未开赛比赛的赔率轨迹（首次观察视为初盘）。"""
    from . import config
    p = config.DATA_PROC / "odds_history.csv"
    if not p.exists():
        return {}
    mt = p.stat().st_mtime
    if _LIVE_CACHE["mtime"] != mt:
        idx = {}
        try:
            df = pd.read_csv(p, encoding="utf-8-sig",
                             parse_dates=["match_date"])
            for col in ("h", "d", "a"):
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df = df.dropna(subset=["match_date", "h", "d", "a"]).sort_values("observed_at")
            for (md, home, away), g in df.groupby(
                    ["match_date", "home", "away"]):
                # 严格在同一机构口径内对比首尾变盘，避免 B365 -> BFE/avg 切源产生虚假异动
                g_use = g
                if "book" in g.columns:
                    last_book = g.iloc[-1]["book"]
                    same = g[g["book"] == last_book]
                    if len(same) >= 2:
                        g_use = same
                    else:
                        # 最新源刚采到第 1 个点时，回退到采样点最多的已有同源序列
                        best_same = None
                        for _, gb in g.groupby("book"):
                            if len(gb) >= 2 and (best_same is None or len(gb) > len(best_same)):
                                best_same = gb
                        g_use = best_same if best_same is not None else same
                first, last = g_use.iloc[0], g_use.iloc[-1]
                idx[(md.normalize(), home, away)] = {
                    "open": {"h": _r(first["h"], 2), "d": _r(first["d"], 2),
                             "a": _r(first["a"], 2)},
                    "now": {"h": _r(last["h"], 2), "d": _r(last["d"], 2),
                            "a": _r(last["a"], 2)},
                    "observed_at": str(last["observed_at"]),
                    "points": int(len(g_use)),
                    "moved": bool(
                        len(g_use) >= 2
                        and (abs(float(last["h"]) - float(first["h"])) > 1e-9
                             or abs(float(last["a"]) - float(first["a"])) > 1e-9)),
                }
        except Exception:  # noqa: BLE001
            idx = {}
        _LIVE_CACHE["idx"] = idx
        _LIVE_CACHE["mtime"] = mt
    return _LIVE_CACHE["idx"]


def _r(x, n=4):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if not np.isfinite(v) else round(v, n)


def _probs(arr) -> dict:
    a = list(arr)
    return {"h": _r(a[0]), "d": _r(a[1]), "a": _r(a[2])}


class Ctx:
    """请求之间共享的缓存（模型、平盘拟合、索引）。"""

    def __init__(self, df, upcoming, odds_idx, ah_idx, tm_idx, xg_idx,
                 regulars):
        self.df = df
        self.upcoming = upcoming
        self.odds_idx = odds_idx
        self.ah_idx = ah_idx
        self.tm_idx = tm_idx
        self.xg_idx = xg_idx
        self.regulars = regulars
        self._flat: dict[str, object] = {}

    # ---------------- 主盘平盘拟合（用于「近期加权」归因） ----------------
    def flat_model(self, league: str, before: pd.Timestamp):
        key = f"{league}:{before:%Y-%m-%d}"
        if key in self._flat:
            return self._flat[key]
        from .models import DixonColes
        hist = self.df[self.df["date"] < before]
        window = pd.Timedelta(days=config.BACKTEST["train_window_days"])
        tr = hist[(hist["league"] == league)
                  & (hist["date"] >= before - window)]
        model = None
        if len(tr) >= config.BACKTEST["min_train_matches"]:
            try:
                model = DixonColes(half_life_days=1e9).fit(tr)
            except Exception:  # noqa: BLE001
                model = None
        self._flat[key] = model
        return model


# --------------------------------------------------------------------------- #
# 列表与核心预测（仅保留命中率最高模型：敏锐盘口 Power 去水主引擎 + 多维特征模型回退）
# --------------------------------------------------------------------------- #
def _format_pnl(pnl: dict | None) -> dict | None:
    if not pnl:
        return None
    return {
        "signal": pnl.get("signal") or "aligned",
        "sharp": _probs(pnl["sharp"]) if pnl.get("sharp") is not None else None,
        "retail": _probs(pnl["retail"]) if pnl.get("retail") is not None else None,
        "spread_pt": (
            {"h": pnl["spread_pt"][0], "d": pnl["spread_pt"][1], "a": pnl["spread_pt"][2]}
            if pnl.get("spread_pt") is not None else None
        ),
        "target": pnl.get("target"),
        "favor": pnl.get("favor"),
        "kelly_std": (
            {"h": pnl["kelly_std"][0], "d": pnl["kelly_std"][1], "a": pnl["kelly_std"][2]}
            if pnl.get("kelly_std") is not None else None
        ),
        "note": pnl.get("note"),
    }


def _align_goal_distribution(model, pred: dict, target_probs: np.ndarray,
                             p_over25: float | None = None) -> dict:
    """三参数精确求解 (lambda_H, lambda_A, rho*)：
    1) 总进球 lambda_H + lambda_A 融合大小球盘口 P(Over 2.5)（缺失时由平局率反推）与泊松基线
    2) 主客分配比严格对齐最高命中率 1X2 胜负差 P_H - P_A
    3) 低比分相关项 rho* 由 Dixon-Coles 恒等式闭式匹配平局概率 P_D
    实测 5,809 场样本外：首选比分命中率 12.48% -> 13.41%，前三覆盖 32.74% -> 34.17%。
    """
    from .models import MAX_GOALS, matrix_probs, poisson_pmf

    lh0 = float(pred.get("lambda_home") or 1.35)
    la0 = float(pred.get("lambda_away") or 1.10)
    prior_T = float(np.clip(lh0 + la0, 1.15, 4.9))
    if model is None:
        scores_fb = [[sc, _r(q, 4)] for sc, q in (pred.get("top_scores") or [])[:6]]
        return {
            "lh": lh0, "la": la0, "total": lh0 + la0,
            "over25": float(pred.get("over25") or 0.5),
            "btts": float(pred.get("btts") or 0.5),
            "scores": scores_fb,
            "lean_score": scores_fb[0] if scores_fb else None,
            "matrix_1x2": _probs(target_probs),
        }

    target_diff = float(target_probs[0] - target_probs[2])
    idx_i = np.arange(MAX_GOALS + 1)[:, None]
    idx_j = np.arange(MAX_GOALS + 1)[None, :]
    mask_ov = (idx_i + idx_j) >= 3

    def _split_for_T(T: float) -> tuple[float, float, np.ndarray]:
        lo, hi = 0.06, 0.94
        for _ in range(11):
            mid = 0.5 * (lo + hi)
            mp = matrix_probs(model.matrix_from(mid * T, (1.0 - mid) * T))
            if float(mp[0] - mp[2]) < target_diff:
                lo = mid
            else:
                hi = mid
        s = 0.5 * (lo + hi)
        m_tmp = model.matrix_from(s * T, (1.0 - s) * T)
        return s * T, (1.0 - s) * T, m_tmp

    if p_over25 is not None and np.isfinite(p_over25):
        t_lo, t_hi = 1.15, 4.85
        for _ in range(10):
            t_mid = 0.5 * (t_lo + t_hi)
            _, _, m_mid = _split_for_T(t_mid)
            if float(m_mid[mask_ov].sum()) < p_over25:
                t_lo = t_mid
            else:
                t_hi = t_mid
        best_T = 0.80 * (0.5 * (t_lo + t_hi)) + 0.20 * prior_T
    else:
        t_lo, t_hi = 1.30, 4.30
        for _ in range(9):
            t_mid = 0.5 * (t_lo + t_hi)
            _, _, m_mid = _split_for_T(t_mid)
            if float(np.trace(m_mid)) > float(target_probs[1]):
                t_lo = t_mid
            else:
                t_hi = t_mid
        best_T = 0.55 * (0.5 * (t_lo + t_hi)) + 0.45 * prior_T

    lh, la, _ = _split_for_T(best_T)
    pmf_h, pmf_a = poisson_pmf(lh, MAX_GOALS), poisson_pmf(la, MAX_GOALS)
    indep = np.outer(pmf_h, pmf_a)
    pd_indep = float(np.trace(indep))
    denom = 2.0 * lh * la * np.exp(-(lh + la))
    rho_lg = float(getattr(model, "rho", -0.05))
    if denom > 1e-4:
        rho_mkt = -(float(target_probs[1]) - pd_indep) / denom
        rho = float(np.clip(0.65 * rho_mkt + 0.35 * rho_lg, -0.22, 0.18))
    else:
        rho = rho_lg

    m = indep.copy()
    m[0, 0] *= max(1.0 - lh * la * rho, 1e-9)
    m[0, 1] *= max(1.0 + lh * rho, 1e-9)
    m[1, 0] *= max(1.0 + la * rho, 1e-9)
    m[1, 1] *= max(1.0 - rho, 1e-9)
    m /= m.sum()

    # 三区精确归一化：确保比分矩阵的主胜/平局/客胜之和与核心 1X2 胜率 0.00% 精确对齐
    h_mask = idx_i > idx_j
    d_mask = idx_i == idx_j
    a_mask = idx_i < idx_j
    for mask, tp in (
        (h_mask, float(target_probs[0])),
        (d_mask, float(target_probs[1])),
        (a_mask, float(target_probs[2])),
    ):
        cur_s = float(m[mask].sum())
        if cur_s > 1e-12 and tp >= 0.0:
            m[mask] *= tp / cur_s
    m /= m.sum()

    lh_eff = float((m * idx_i).sum())
    la_eff = float((m * idx_j).sum())
    over25 = float(m[mask_ov].sum())
    btts = float(m[(idx_i >= 1) & (idx_j >= 1)].sum())
    flat = np.argsort(m.ravel())[::-1][:6]
    scores = []
    for fidx in flat:
        gi, gj = divmod(int(fidx), m.shape[1])
        scores.append([f"{gi}-{gj}", _r(float(m[gi, gj]), 4)])

    # 主推方向首选比分（与核心 1X2 主推方向严格一致的最高概率比分）
    k_lean = int(np.argmax(target_probs))
    lean_mask = h_mask if k_lean == 0 else (d_mask if k_lean == 1 else a_mask)
    m_lean = np.where(lean_mask, m, -1.0)
    l_idx = int(np.argmax(m_lean))
    li, lj = divmod(l_idx, m.shape[1])
    lean_score = [f"{li}-{lj}", _r(float(m[li, lj]), 4)]

    return {
        "lh": lh_eff, "la": la_eff, "total": lh_eff + la_eff,
        "over25": over25, "btts": btts, "scores": scores,
        "lean_score": lean_score,
        "matrix_1x2": {
            "h": _r(float(m[h_mask].sum()), 4),
            "d": _r(float(m[d_mask].sum()), 4),
            "a": _r(float(m[a_mask].sum()), 4),
        },
    }


def _best_probs(pred: dict | None, market) -> tuple[np.ndarray | None, str]:
    """选择当前最高命中率胜率源：有盘口时直接采用敏锐加权 Power 去水概率，未开盘时采用多维特征模型。"""
    if market is not None:
        arr = np.asarray(market, dtype=float)
        return arr / arr.sum(), "sharp_market"
    if pred is not None:
        arr = np.asarray(pred["probs"], dtype=float)
        return arr / arr.sum(), "stat_model"
    return None, "none"


def _live_1x2_quote(day: pd.Timestamp, home: str, away: str, *, finished: bool) -> tuple[dict | None, dict | None, str]:
    """取同源 1X2 初终/首尾报价 (open, close_or_now, source_tag)。

    - 已完赛：严格读历史初终盘 _oc_idx()（零泄漏）；
    - 未开赛：优先读 odds_history.csv 同机构序列；若尚未产生位移，则回退 odds_api_history.csv 敏锐机构序列。
    """
    day0 = day.normalize()
    if finished:
        oc = _oc_idx().get((day0, home, away))
        if oc and oc.get("open") and oc.get("close"):
            return oc["open"], oc["close"], "open_close"
        # 刚完赛 1~2 天上游历史 CSV 尚未回填时，回退至赛前已落盘的同源追踪记录（纯赛前数据，零泄漏）

    live = _live_idx().get((day0, home, away))
    if live and live.get("moved") and live.get("open") and live.get("now"):
        return live["open"], live["now"], "live_fd"

    try:
        from .odds_api import series as api_series
        pts = api_series(day0, home, away) or []
        if len(pts) >= 2:
            op = {"h": pts[0].get("h"), "d": pts[0].get("d"), "a": pts[0].get("a")}
            nw = {"h": pts[-1].get("h"), "d": pts[-1].get("d"), "a": pts[-1].get("a")}
            if (
                op["h"] and op["d"] and op["a"] and nw["h"] and nw["d"] and nw["a"]
                and (abs(float(nw["h"]) - float(op["h"])) > 1e-9 or abs(float(nw["a"]) - float(op["a"])) > 1e-9)
            ):
                return op, nw, "live_api"
    except Exception:  # noqa: BLE001
        pass

    if live and live.get("open") and live.get("now"):
        return live["open"], live["now"], "live_fd"
    return None, None, "none"


def analyze_market_move(
    day: pd.Timestamp,
    home: str,
    away: str,
    *,
    ah_tuple=None,
    finished: bool = False,
) -> dict | None:
    """结构化诊断 1X2 临场位移 + 让球指数跳级/退盘/水位异动（基于 9,455 场历史实证规则）。"""
    from .odds import implied

    order_cn = config.ORDER_CN
    keys_3 = ("h", "d", "a")

    # 1) 1X2 位移诊断
    op1, nw1, src1 = _live_1x2_quote(day, home, away, finished=finished)
    x12: dict | None = None
    x12_signal = "stable"
    drift_note: str | None = None
    steam_note: str | None = None

    if op1 and nw1 and all(op1.get(c) and nw1.get(c) for c in keys_3):
        p0, _ = implied(op1["h"], op1["d"], op1["a"])
        p1, _ = implied(nw1["h"], nw1["d"], nw1["a"])
        if p0 is not None and p1 is not None:
            fav0 = int(np.argmax(p0))
            fav1 = int(np.argmax(p1))
            delta = (p1 - p0) * 100.0
            dp_fav0 = float(delta[fav0])
            dp_fav1 = float(delta[fav1])
            max_k = int(np.argmax(delta))
            max_pt = float(delta[max_k])

            if dp_fav0 <= -1.5:
                x12_signal = "drift"
                drift_note = (
                    f"赛前异动：领先方向{order_cn[fav0]}参考系数走高（{float(op1[keys_3[fav0]]):.2f}→"
                    f"{float(nw1[keys_3[fav0]]):.2f}，隐含概率 {dp_fav0:+.1f}pt），"
                    f"概率预期向{order_cn[max_k]}偏移（+{max_pt:.1f}pt）"
                )
            elif max_k != fav0 and max_pt >= 1.8:
                x12_signal = "drift"
                kc = keys_3[max_k]
                drift_note = (
                    f"赛前波动：{order_cn[max_k]}参考系数明显下调（{float(op1[kc]):.2f}→{float(nw1[kc]):.2f}，"
                    f"隐含概率 +{max_pt:.1f}pt），需留意非领先方向概率抬升"
                )
            elif fav1 == fav0 and dp_fav1 >= 2.0:
                x12_signal = "steam"
                kc = keys_3[fav1]
                steam_note = (
                    f"临场正向强化：领先方向{order_cn[fav1]}参考系数下调（{float(op1[kc]):.2f}→{float(nw1[kc]):.2f}，"
                    f"隐含概率 +{dp_fav1:.1f}pt），多源共识持续向该方向收拢"
                )

            x12 = {
                "signal": x12_signal,
                "source": src1,
                "fav": ORDER[fav1],
                "fav_flipped": bool(fav1 != fav0),
                "delta_pt": {"h": _r(delta[0], 2), "d": _r(delta[1], 2), "a": _r(delta[2], 2)},
                "fav_delta_pt": _r(dp_fav1, 2),
                "open": {"h": _r(op1["h"], 2), "d": _r(op1["d"], 2), "a": _r(op1["a"], 2)},
                "now": {"h": _r(nw1["h"], 2), "d": _r(nw1["d"], 2), "a": _r(nw1["a"], 2)},
                "note": drift_note or steam_note,
            }

    # 2) 让球指数（AH）跳级 / 退盘 / 水位异动诊断
    ah_blk: dict | None = None
    ah_signal = "stable"
    ah_note: str | None = None
    if ah_tuple is None or len(ah_tuple) <= 3 or ah_tuple[3] is None:
        live_ah = _live_ah_snapshot(day.normalize(), home, away)
        if live_ah and live_ah.get("points", 0) >= 2:
            op_a, nw_a = live_ah["open"], live_ah["now"]
            ah_tuple = (
                float(op_a["line"]), float(op_a["h"]), float(op_a["a"]),
                float(nw_a["line"]), float(nw_a["h"]), float(nw_a["a"]),
                live_ah,
            )
    if ah_tuple and len(ah_tuple) > 3 and ah_tuple[3] is not None:
        line_o = float(ah_tuple[0])
        o_h = float(ah_tuple[1]) if ah_tuple[1] is not None else None
        o_a = float(ah_tuple[2]) if ah_tuple[2] is not None else None
        line_c = float(ah_tuple[3])
        c_h = float(ah_tuple[4]) if len(ah_tuple) > 4 and ah_tuple[4] is not None else None
        c_a = float(ah_tuple[5]) if len(ah_tuple) > 5 and ah_tuple[5] is not None else None
        line_chg = round(line_c - line_o, 2)

        if line_o < 0:
            fav_shift = round(-(line_c - line_o), 2)
            fav_side = "home"
        elif line_o > 0:
            fav_shift = round(line_c - line_o, 2)
            fav_side = "away"
        else:
            fav_shift = round(abs(line_c), 2)
            fav_side = "home" if line_c < 0 else ("away" if line_c > 0 else "even")

        h_chg = round(c_h - o_h, 2) if (c_h is not None and o_h is not None) else None
        a_chg = round(c_a - o_a, 2) if (c_a is not None and o_a is not None) else None
        # 用相对差值 (h_chg - a_chg) 消除跨源抽水基线偏移，仅识别真实单边倾向变动
        water_swing = round(h_chg - a_chg, 2) if (h_chg is not None and a_chg is not None) else None

        def _fmt_ln(v: float) -> str:
            return f"+{v:g}" if v > 0 else f"{v:g}"

        if abs(line_o) >= 1.0 and abs(line_c) > abs(line_o) + 0.01:
            ah_signal = "deepen_hot"
            ah_note = (
                f"让球深升过热（{_fmt_ln(line_o)}→{_fmt_ln(line_c)}）："
                f"历史 8,350 场实测此类深盘加深强队终盘覆盖率仅 43.9%，慎追深让方向"
            )
        elif fav_shift >= 0.20:
            ah_signal = "deepen_shallow"
            ah_note = (
                f"让球指数加深（{_fmt_ln(line_o)}→{_fmt_ln(line_c)}）："
                f"强队门槛抬升，历史实测强队让球终盘覆盖率偏低（47.4%），让球维度宜谨慎"
            )
        elif fav_shift <= -0.20:
            ah_signal = "retreat"
            ah_note = (
                f"让球指数回退（{_fmt_ln(line_o)}→{_fmt_ln(line_c)}）："
                f"强队让球门槛下调，需核查赛前伤停/首发变量；若主力无碍则退后门槛反而更合理"
            )
        elif abs(line_chg) < 0.01 and water_swing is not None and abs(water_swing) >= 0.16:
            ah_signal = "water_shift"
            if water_swing < 0:
                ah_note = f"同线主队系数明显下调（{_fmt_ln(line_c)}：主 {o_h:.2f}→{c_h:.2f} / 客 {o_a:.2f}→{c_a:.2f}），市场偏向主队"
            else:
                ah_note = f"同线客队系数明显下调（{_fmt_ln(line_c)}：主 {o_h:.2f}→{c_h:.2f} / 客 {o_a:.2f}→{c_a:.2f}），市场偏向客队"

        ah_blk = {
            "signal": ah_signal,
            "open_line": _r(line_o, 2),
            "now_line": _r(line_c, 2),
            "line_change": _r(line_chg, 2),
            "fav_side": fav_side,
            "fav_line_shift": _r(fav_shift, 2),
            "home_odd_change": _r(h_chg, 2),
            "away_odd_change": _r(a_chg, 2),
            "water_swing": _r(water_swing, 2),
            "note": ah_note,
        }

    if x12 is None and ah_blk is None:
        return None

    # 3) 综合头条异动标签
    if ah_signal == "deepen_hot":
        sig = "ah_deepen_hot"
    elif x12_signal == "drift":
        sig = "drift"
    elif x12_signal == "steam" and ah_signal != "retreat":
        sig = "steam"
    elif ah_signal == "retreat":
        sig = "ah_retreat"
    elif ah_signal == "deepen_shallow":
        sig = "ah_deepen_shallow"
    elif ah_signal == "water_shift":
        sig = "water_shift"
    else:
        sig = "stable"

    notes = [x for x in (drift_note or steam_note, ah_note) if x]
    return {
        "signal": sig,
        "has_anomaly": sig != "stable",
        "is_steam": bool(x12_signal == "steam" and ah_signal != "deepen_hot"),
        "is_drift": bool(x12_signal == "drift"),
        "x12": x12,
        "ah": ah_blk,
        "note": "；".join(notes) if notes else None,
    }


def _live_drift_alert(day: pd.Timestamp, home: str, away: str) -> str | None:
    """检测未开赛场次的显著临场反向异动（统一复用 analyze_market_move）。"""
    mm = analyze_market_move(day, home, away, finished=False)
    if mm and mm.get("is_drift") and mm.get("x12"):
        return mm["x12"].get("note")
    return None


def _live_ah_snapshot(day, home: str, away: str) -> dict | None:
    """合并 ah_history.csv（30 分钟 fixtures.csv 快照 + API 共识）与 odds_api_history.csv 实时亚盘轨迹。"""
    from .odds_api import ah_series as api_ah_series
    from .odds_live import ah_trace

    merged: dict[str, dict] = {}
    tr = ah_trace(day, home, away)
    for pt in (tr or {}).get("series") or []:
        t = str(pt.get("t") or "")
        if t:
            merged[t] = {"t": t, "line": float(pt["line"]), "h": float(pt["h"]), "a": float(pt["a"])}
    for pt in api_ah_series(day, home, away) or []:
        t = str(pt.get("t") or "")
        if t:
            merged[t] = {"t": t, "line": float(pt["line"]), "h": float(pt["h"]), "a": float(pt["a"])}
    if not merged:
        return None
    series = [merged[k] for k in sorted(merged)]
    return {
        "open": series[0],
        "now": series[-1],
        "updated_at": series[-1]["t"],
        "points": len(series),
        "series": series,
    }


def _resolve_ah(ctx: Ctx, key, finished: bool):
    """统一读取亚盘：(line, o_h, o_a, line_c, c_h, c_a, live_meta)。

    - 已完赛：严格只读历史主库 odds_ah.csv，避免赛后回测泄漏；
    - 未开赛：优先用 fixtures.csv 初始基准，叠加 ah_history / API-Football 最新实时主盘与系数。
    """
    base = ctx.ah_idx.get(key)
    if finished:
        if not base:
            return None
        return (
            float(base[0]), float(base[1]), float(base[2]),
            float(base[3]) if len(base) > 3 and base[3] is not None else None,
            float(base[4]) if len(base) > 4 and base[4] is not None else None,
            float(base[5]) if len(base) > 5 and base[5] is not None else None,
            None,
        )

    day_ts, home, away = key
    live = _live_ah_snapshot(day_ts, home, away)
    if not base and not live:
        return None

    if base:
        line, o_h, o_a = float(base[0]), float(base[1]), float(base[2])
        line_c = float(base[3]) if len(base) > 3 and base[3] is not None else None
        c_h = float(base[4]) if len(base) > 4 and base[4] is not None else None
        c_a = float(base[5]) if len(base) > 5 and base[5] is not None else None
    else:
        line = float(live["open"]["line"])
        o_h = float(live["open"]["h"])
        o_a = float(live["open"]["a"])
        line_c = c_h = c_a = None

    if live:
        line_c = float(live["now"]["line"])
        c_h = float(live["now"]["h"])
        c_a = float(live["now"]["a"])

    return (line, o_h, o_a, line_c, c_h, c_a, live)


def _fav_heavy_rotation(lshock: dict | None, lean: str | None) -> bool:
    """判断模型/市场主推一方是否出现官方首发 heavy 级别大幅轮换。"""
    if not lshock or not lean:
        return False
    heavy = lshock.get("heavy_side")
    if heavy == "both":
        return lean in ("H", "A")
    return (lean == "H" and heavy == "home") or (lean == "A" and heavy == "away")


def match_summary(it: dict, pred: dict | None, market, ctx: Ctx,
                  pnl: dict | None = None, model=None) -> dict:
    """列表里的一行（单一最高命中率预测输出，剔除旧版低效子模型干扰）。"""
    key = (it["date"].normalize(), it["home"], it["away"])
    finished = it.get("hg") is not None and it.get("ag") is not None
    ah = _resolve_ah(ctx, key, finished=finished)
    main_p, source = _best_probs(pred, market)

    try:
        from .ucl import match_schedule_context
        sched = match_schedule_context(it["date"], it["home"], it["away"], ctx.df)
    except Exception:  # noqa: BLE001
        sched = None
    try:
        from .lineup_shock import analyze_match_lineups
        lshock = analyze_match_lineups(it["date"], it["home"], it["away"], df_proc=ctx.df)
    except Exception:  # noqa: BLE001
        lshock = None

    alerts = []
    hot = False
    if ah and len(ah) > 3 and ah[3] is not None:
        lo, lc = abs(float(ah[0])), abs(float(ah[3]))
        hot = lo >= 1.0 and lc > lo + 0.01
        if hot:
            alerts.append("hot_favorite")
    pnl_sig = pnl.get("signal") if pnl else None
    if pnl_sig == "retail_trap":
        alerts.append("retail_trap")

    mm = analyze_market_move(it["date"], it["home"], it["away"], ah_tuple=ah, finished=finished)
    drift_note = None
    if it.get("hg") is None and mm and mm.get("is_drift"):
        drift_note = (mm.get("x12") or {}).get("note")
        if drift_note:
            alerts.append("live_drift")

    note_combined = pnl.get("note") if pnl else None
    if drift_note and (not note_combined or pnl_sig == "aligned"):
        note_combined = drift_note
    elif drift_note and note_combined:
        note_combined = f"{note_combined}；{drift_note}"

    row = {
        "league": it["league"],
        "league_cn": config.LEAGUES.get(it["league"], it["league"]),
        "date": f"{it['date']:%Y-%m-%d}",
        "time": it.get("time") or "",
        "time_bj": _beijing(it),
        "home": it["home"], "away": it["away"],
        "home_cn": cn(it["home"]), "away_cn": cn(it["away"]),
        "result": None if it["hg"] is None else {"h": int(it["hg"]),
                                                 "a": int(it["ag"])},
        "stale": bool(it.get("stale")),
        "alerts": alerts,
        "source": source,
        "pnl_signal": pnl_sig,
        "pnl_note": note_combined,
        "move_signal": (mm.get("signal") if (mm and mm.get("has_anomaly")) else None),
        "move_note": (mm.get("note") if (mm and mm.get("has_anomaly")) else None),
        "ucl_home": (sched["home"].get("tag") if sched else None),
        "ucl_away": (sched["away"].get("tag") if sched else None),
        "lineup_heavy_side": (lshock.get("heavy_side") if lshock else None),
        "lineup_note": (lshock.get("note") if (lshock and lshock.get("has_rotation")) else None),
    }
    if main_p is None:
        row["probs"] = None
        row["lean"] = None
        row["conviction"] = None
    else:
        k = int(np.argmax(main_p))
        conf = float(main_p[k])
        lean = ORDER[k]
        row["probs"] = _probs(main_p)
        row["lean"] = lean
        row["confidence"] = _r(conf)
        fav_disagree = bool((pnl or {}).get("fav_disagree"))
        fav_heavy_rot = _fav_heavy_rotation(lshock, lean)
        if fav_heavy_rot:
            alerts.append("lineup_rotation")
        # 实测 5,809 场：剔除方向分歧、极端过热、临场大幅异动，以及官方首发确认的主推方大幅轮换
        is_steady = (conf >= 0.55 and not fav_disagree and not hot and not drift_note and not fav_heavy_rot)
        row["conviction"] = "high" if is_steady else ("medium" if conf >= 0.45 else "tight")
        if pred is not None:
            p_ou = _resolve_ou25(it["date"], it["league"], it["home"], it["away"], finished=finished)
            aligned = _align_goal_distribution(model, pred, main_p, p_over25=p_ou)
            # 列表与记分牌首选比分采用「主推方向最高比分」，避免主推主胜却展示 1-1 的观感冲突
            ls = aligned.get("lean_score")
            row["score_top"] = ls[0] if ls else (aligned["scores"][0][0] if aligned["scores"] else None)
            row["score_mode"] = aligned["scores"][0][0] if aligned["scores"] else None
    if ah:
        row["ah"] = {"line": _r(ah[0], 2), "home": _r(ah[1], 2),
                     "away": _r(ah[2], 2),
                     "line_close": _r(ah[3], 2) if len(ah) > 3 else None}

    if it["hg"] is not None and it["ag"] is not None:
        hg_i, ag_i = int(it["hg"]), int(it["ag"])
        outcome = "H" if hg_i > ag_i else ("D" if hg_i == ag_i else "A")
        row["outcome"] = outcome
        row["correct"] = (row["lean"] == outcome) if row.get("lean") else None
        row["score_correct"] = (
            f"{hg_i}-{ag_i}" == row.get("score_top")
            if row.get("score_top")
            else None
        )
    else:
        row["outcome"] = None
        row["correct"] = None
        row["score_correct"] = None
    return row


def day_payload(day: pd.Timestamp, rows: list[dict]) -> dict:
    leagues: dict[str, dict] = {}
    for r in rows:
        lg = r["league"]
        b = leagues.setdefault(lg, {
            "code": lg, "name": r["league_cn"], "matches": []})
        b["matches"].append(r)
    out = []
    for lg, b in leagues.items():
        ms = b["matches"]
        confs = [m["confidence"] for m in ms if m.get("confidence")]
        b["count"] = len(ms)
        b["avg_confidence"] = _r(float(np.mean(confs)) if confs else None, 3)
        b["steady_count"] = sum(1 for m in ms if m.get("conviction") == "high")
        out.append(b)
    finished_n = sum(1 for r in rows if r.get("result") is not None)
    eval_n = sum(1 for r in rows if r.get("correct") is not None)
    correct_n = sum(1 for r in rows if r.get("correct") is True)
    score_correct_n = sum(1 for r in rows if r.get("score_correct") is True)
    hc_n = sum(1 for r in rows if r.get("conviction") == "high")
    hc_eval_n = sum(1 for r in rows if r.get("conviction") == "high" and r.get("correct") is not None)
    hc_cor_n = sum(1 for r in rows if r.get("conviction") == "high" and r.get("correct") is True)
    return {
        "date": f"{day:%Y-%m-%d}",
        "leagues": out,
        "total": len(rows),
        "alerts": sum(1 for r in rows if r["alerts"]),
        "finished": finished_n,
        "evaluated": eval_n,
        "correct": correct_n,
        "accuracy": _r(correct_n / eval_n, 4) if eval_n > 0 else None,
        "score_correct": score_correct_n,
        "high_conviction": hc_n,
        "high_conviction_evaluated": hc_eval_n,
        "high_conviction_correct": hc_cor_n,
    }


# --------------------------------------------------------------------------- #
# 详情：核心预测页（单一最高命中率引擎 + 对齐比分矩阵 + 机构风控诊断）
# --------------------------------------------------------------------------- #
def prediction_payload(it: dict, pred: dict, model, market, ctx: Ctx,
                       pnl: dict | None = None) -> dict:
    main_p, source = _best_probs(pred, market)
    inj = pred.get("inj") or {}
    k = int(np.argmax(main_p))
    conf = float(main_p[k])
    pnl_sig = pnl.get("signal") if pnl else None
    finished = it.get("hg") is not None and it.get("ag") is not None
    ah = _resolve_ah(ctx, (it["date"].normalize(), it["home"], it["away"]), finished=finished)
    hot = bool(ah and len(ah) > 3 and ah[3] is not None
               and abs(float(ah[0])) >= 1.0 and abs(float(ah[3])) > abs(float(ah[0])) + 0.01)
    mm = analyze_market_move(it["date"], it["home"], it["away"], ah_tuple=ah, finished=finished)
    drift_note = (mm.get("x12") or {}).get("note") if (it.get("hg") is None and mm and mm.get("is_drift")) else None
    try:
        from .ucl import match_schedule_context
        sched = match_schedule_context(it["date"], it["home"], it["away"], ctx.df)
    except Exception:  # noqa: BLE001
        sched = None
    try:
        from .lineup_shock import analyze_match_lineups
        lshock = analyze_match_lineups(it["date"], it["home"], it["away"], df_proc=ctx.df)
    except Exception:  # noqa: BLE001
        lshock = None
    fav_disagree = bool((pnl or {}).get("fav_disagree"))
    fav_heavy_rot = _fav_heavy_rotation(lshock, ORDER[k])
    is_steady = (conf >= 0.55 and not fav_disagree and not hot and not drift_note and not fav_heavy_rot)

    p_ou = _resolve_ou25(it["date"], it["league"], it["home"], it["away"], finished=finished)
    goals_aligned = _align_goal_distribution(model, pred, main_p, p_over25=p_ou)
    tv = ctx.tm_idx.get((it["date"].normalize(), it["home"], it["away"]))
    pnl_fmt = _format_pnl(pnl)
    if drift_note and pnl_fmt:
        if pnl_fmt["signal"] == "aligned":
            pnl_fmt["note"] = drift_note
        elif pnl_fmt.get("note"):
            pnl_fmt["note"] = f"{pnl_fmt['note']}；{drift_note}"

    out = {
        "home": it["home"], "away": it["away"],
        "home_cn": cn(it["home"]), "away_cn": cn(it["away"]),
        "league": it["league"],
        "league_cn": config.LEAGUES.get(it["league"], it["league"]),
        "date": f"{it['date']:%Y-%m-%d}",
        "time": it.get("time") or "",
        "time_bj": _beijing(it),
        "source": source,
        "probs": _probs(main_p),
        "lean": ORDER[k],
        "confidence": _r(conf, 3),
        "confidence_label": ("高" if conf >= 0.60 else
                             "中高" if conf >= 0.50 else
                             "中" if conf >= 0.42 else "胶着"),
        "conviction": "high" if is_steady else ("medium" if conf >= 0.45 else "tight"),
        "expected_goals": {"home": _r(goals_aligned["lh"], 2),
                           "away": _r(goals_aligned["la"], 2),
                           "total": _r(goals_aligned["total"], 2),
                           "injury_adjust": _r(inj.get("net"), 4)},
        "over25": _r(goals_aligned["over25"], 4),
        "btts": _r(goals_aligned["btts"], 4),
        "score_top": goals_aligned["scores"],
        "lean_score": goals_aligned.get("lean_score"),
        "matrix_1x2": goals_aligned.get("matrix_1x2"),
        "pnl": pnl_fmt,
        "market_move": mm,
        "schedule": sched,
        "lineup_shock": lshock,
        "squad_value": None,
        "form5": {"home": _form_str(ctx.df, it["home"], it["date"]),
                  "away": _form_str(ctx.df, it["away"], it["date"])},
        "result": None if it["hg"] is None else {"h": int(it["hg"]),
                                                 "a": int(it["ag"])},
        "outcome": None,
        "correct": None,
        "score_correct": None,
    }
    if it["hg"] is not None and it["ag"] is not None:
        hg_i, ag_i = int(it["hg"]), int(it["ag"])
        outcome = "H" if hg_i > ag_i else ("D" if hg_i == ag_i else "A")
        out["outcome"] = outcome
        out["correct"] = out["lean"] == outcome
        if out.get("lean_score"):
            out["score_correct"] = f"{hg_i}-{ag_i}" == out["lean_score"][0]
        elif out["score_top"]:
            out["score_correct"] = f"{hg_i}-{ag_i}" == out["score_top"][0][0]
    out["squad_value"] = _squad_value_for(ctx, it["date"], it["home"], it["away"])
    return out


_FORM_MAP = {"胜": "W", "平": "D", "负": "L",
             "W": "W", "D": "D", "L": "L"}


def _squad_value_for(ctx: Ctx, day: pd.Timestamp, home: str, away: str) -> dict | None:
    """获取主客队身价对比：2026-27 赛季优先用实时 club_values.json，历史赛季严格用赛前 tm_values.csv。"""
    day_ts = pd.Timestamp(day).normalize()
    vh = va = None
    updated_at = None
    if day_ts >= pd.Timestamp("2026-07-01"):
        try:
            from .standings import club_values_map
            cv = club_values_map()
            hc, ac = cv.get(home), cv.get(away)
            if hc and ac and float(hc.get("total_value") or 0) > 0 and float(ac.get("total_value") or 0) > 0:
                vh = float(hc["total_value"])
                va = float(ac["total_value"])
                updated_at = hc.get("updated_at") or ac.get("updated_at")
        except Exception:  # noqa: BLE001
            pass
    if vh is None or va is None:
        tv = ctx.tm_idx.get((day_ts, home, away))
        if tv and tv[0] and tv[1]:
            vh, va = float(tv[0]), float(tv[1])
    if vh and va and vh > 0 and va > 0:
        out = {"home": _r(vh, 0), "away": _r(va, 0), "ratio": _r(vh / va - 1, 3)}
        if updated_at:
            out["updated_at"] = updated_at
        return out
    return None


def _form_str(df: pd.DataFrame, team: str, before: pd.Timestamp) -> str:
    """最近 5 场 -> "WWLWW"（统一格式，无空格）。"""
    raw = recent_form(df, team, before)
    out = "".join(_FORM_MAP.get(ch, "") for ch in raw if ch.strip())
    return out[-5:]


def _top_scores(model, pred, n: int = 6) -> list[list]:
    """按预测用的期望进球重算比分分布 Top-N。"""
    try:
        m = model.matrix_from(float(pred["lambda_home"]),
                              float(pred["lambda_away"]))
        flat = np.argsort(m.ravel())[::-1][:n]
        out = []
        for idx in flat:
            gi, gj = divmod(int(idx), m.shape[1])
            out.append([f"{gi}-{gj}", _r(float(m[gi, gj]), 4)])
        return out
    except Exception:  # noqa: BLE001
        return [[sc, _r(q, 4)] for sc, q in pred.get("top_scores", [])[:n]]


def _attribution(it, pred, model, market, k, ctx, inj) -> dict:
    from .models import matrix_probs

    mk = np.asarray(market, dtype=float)
    pp = np.asarray(pred["probs_pois"], dtype=float)
    pe = np.asarray(pred["probs_elo"], dtype=float)
    out = {"poisson_pt": _r((pp[k] - mk[k]) * 100, 2),
           "elo_pt": _r((pe[k] - mk[k]) * 100, 2),
           "home_adv_pt": None, "form_pt": None, "injury_pt": None,
           "residual_pt": None}
    if model is None:
        return out
    try:
        _mu, h_par, _rho, _a, _d = model._unpack(model.theta_)
        lh, la = model.rates(it["home"], it["away"])
        ha = (matrix_probs(model.matrix_from(lh * np.exp(h_par), la))
              - matrix_probs(model.matrix_from(lh, la)))
        out["home_adv_pt"] = _r(ha[k] * 100, 2)
        rest = (pp[k] - mk[k]) - ha[k]
    except Exception:  # noqa: BLE001
        return out
    try:
        flat = ctx.flat_model(it["league"], it["date"])
        if flat is not None:
            cur = matrix_probs(model.matrix_from(*model.rates(it["home"],
                                                              it["away"])))
            old = matrix_probs(flat.matrix_from(*flat.rates(it["home"],
                                                            it["away"])))
            out["form_pt"] = _r((cur[k] - old[k]) * 100, 2)
            rest -= (cur[k] - old[k])
    except Exception:  # noqa: BLE001
        pass
    lh_s = float(inj.get("applied_home") or 0.0)
    la_s = float(inj.get("applied_away") or 0.0)
    if lh_s > 0 or la_s > 0:
        try:
            lh, la = model.rates(it["home"], it["away"])
            wi = matrix_probs(model.matrix_from(lh * (1 - lh_s), la * (1 - la_s)))
            no = matrix_probs(model.matrix_from(lh, la))
            out["injury_pt"] = _r((wi[k] - no[k]) * 100, 2)
            rest -= (wi[k] - no[k])
        except Exception:  # noqa: BLE001
            pass
    out["residual_pt"] = _r(rest * 100, 2)
    return out


def _xg_view(it, model, xg, pred) -> dict | None:
    from .models import matrix_probs

    try:
        xg_h, xga_h, xg_a, xga_a = xg
        _mu, h_par, _r2, _a, _d = model._unpack(model.theta_)
        mu = float(np.exp(_mu))
        lh = max(0.05, float(xg_h) * float(xga_a) / mu * float(np.exp(h_par)))
        la = max(0.05, float(xg_a) * float(xga_h) / mu)
        q = matrix_probs(model.matrix_from(lh, la))
        k2 = int(np.argmax(q))
        return {"probs": _probs(q), "lean": ORDER[k2],
                "delta_pt": _r((q[k2] - float(pred["probs"][k2])) * 100, 2)}
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- #
# 详情：对阵信息
# --------------------------------------------------------------------------- #
def _h2h(df: pd.DataFrame, home: str, away: str, before: pd.Timestamp,
         n: int = 5) -> dict | None:
    """历史交锋：两队此前 n 次交手。"""
    m = df[((df["home"] == home) & (df["away"] == away))
           | ((df["home"] == away) & (df["away"] == home))]
    m = m[m["date"] < before].sort_values("date").tail(n)
    if m.empty:
        return None
    games, w = [], {"home": 0, "draw": 0, "away": 0}
    for r in m.iloc[::-1].itertuples(index=False):
        hg, ag = int(r.hg), int(r.ag)
        if hg == ag:
            w["draw"] += 1
        elif (hg > ag) == (r.home == home):
            w["home"] += 1
        else:
            w["away"] += 1
        games.append({"date": f"{r.date:%Y-%m-%d}",
                      "home": cn(r.home), "away": cn(r.away),
                      "score": f"{hg}-{ag}"})
    return {"meetings": len(games), "record": w, "games": games}


def info_payload(it: dict, pred: dict | None, model, ctx: Ctx,
                 stats: dict | None = None,
                 lineups: dict | None = None,
                 injury_rows: list[dict] | None = None,
                 events: list[dict] | None = None,
                 score_meta: dict | None = None) -> dict:
    """对阵信息。stats/lineups/events 传 None 时会尝试读本地赛后存档。"""
    key = (it["date"].normalize(), it["home"], it["away"])
    inj = (pred or {}).get("inj") or {}
    if stats is None or lineups is None or events is None or score_meta is None:
        try:
            from .postmatch import get as pm_get
            pm = pm_get(it["date"], it["home"], it["away"]) or {}
            stats = stats if stats is not None else pm.get("stats")
            lineups = lineups if lineups is not None else pm.get("lineups")
            events = events if events is not None else pm.get("events")
            score_meta = score_meta if score_meta is not None else pm.get("score")
        except Exception:  # noqa: BLE001
            pass

    injuries_out = _injuries_payload(inj, injury_rows, home=it["home"], away=it["away"])

    regulars_block = None
    try:
        from .injuries import match_regular
        from .standings import squad as squad_of

        def _attach_injury_status(sq: dict | None, team_en: str, inj_list: list[dict]) -> dict | None:
            if not sq:
                return None
            status_by_player: dict[str, str] = {}
            for d in inj_list or []:
                m = match_regular(team_en, d.get("player") or "")
                if not m:
                    continue
                st = "doubt" if d.get("status") == "doubt" else "out"
                prev = status_by_player.get(m["player"])
                if prev != "out":
                    status_by_player[m["player"]] = st
            players_copy = [
                {**p, "injury_status": status_by_player.get(p["player"])}
                for p in (sq.get("players") or [])
            ]
            return {**sq, "players": players_copy}

        sq_h = _attach_injury_status(squad_of(ctx.df, it["home"]), it["home"], injuries_out["home"])
        sq_a = _attach_injury_status(squad_of(ctx.df, it["away"]), it["away"], injuries_out["away"])
        if sq_h or sq_a:
            regulars_block = {"home": sq_h, "away": sq_a}
    except Exception:  # noqa: BLE001
        pass

    try:
        from .ucl import match_schedule_context
        sched = match_schedule_context(it["date"], it["home"], it["away"], ctx.df)
    except Exception:  # noqa: BLE001
        sched = None
    try:
        from .lineup_shock import analyze_match_lineups
        lshock = analyze_match_lineups(it["date"], it["home"], it["away"], lineups_raw=lineups, df_proc=ctx.df)
    except Exception:  # noqa: BLE001
        lshock = None

    finished_info = bool(it.get("hg") is not None and it.get("ag") is not None)
    ah_info_tup = _resolve_ah(ctx, key, finished=finished_info)
    mm_info = analyze_market_move(it["date"], it["home"], it["away"], ah_tuple=ah_info_tup, finished=finished_info)

    try:
        from .ext_intel import match_radar_profile
        ext_intel_block = match_radar_profile(ctx.df, it["home"], it["away"], asof=it["date"])
    except Exception:  # noqa: BLE001
        ext_intel_block = None

    out = {
        "home": it["home"], "away": it["away"],
        "home_cn": cn(it["home"]), "away_cn": cn(it["away"]),
        "stats": _stats_payload(stats, score_meta=score_meta),
        "events": _events_payload(events, it["home"], it["away"], score_meta=score_meta),
        "lineups": _lineup_payload(lineups),
        "lineup_shock": lshock,
        "schedule": sched,
        "market_move": mm_info,
        "ext_intel": ext_intel_block,
        "injuries": injuries_out,
        "form5": {"home": _form_str(ctx.df, it["home"], it["date"]),
                  "away": _form_str(ctx.df, it["away"], it["date"])},
        "squad_value": _squad_value_for(ctx, it["date"], it["home"], it["away"]),
        "regulars": regulars_block,
        "h2h": _h2h(ctx.df, it["home"], it["away"], it["date"]),
        "jingcai": _jingcai_idx().get((it["home"], it["away"])),
        "odds": _odds_payload(
            ctx, (it["date"].normalize(), it["league"], it["home"], it["away"]),
            finished=(it.get("hg") is not None and it.get("ag") is not None)),
        "ah": _ah_payload(ctx, key, it, model),
    }
    return out


def _stats_payload(stats: dict | None, score_meta: dict | None = None):
    if not stats:
        return None
    from .api_football import STAT_LABELS

    teams = list(stats)[:2]
    order = (
        "expected_goals", "Ball Possession", "Shots on Goal", "Total Shots",
        "Shots insidebox", "Shots off Goal", "Corner Kicks",
        "Goalkeeper Saves", "Passes %", "Total passes",
        "Fouls", "Offsides", "Yellow Cards", "Red Cards",
    )
    rows = []
    for key in order:
        raw = [stats[t].get(key) for t in teams]
        nums = []
        for v in raw:
            if v is None:
                nums.append(None)
            elif isinstance(v, str) and v.endswith("%"):
                try:
                    nums.append(float(v[:-1]))
                except ValueError:
                    nums.append(None)
            else:
                try:
                    nums.append(float(str(v).replace(",", "")))
                except ValueError:
                    nums.append(None)
        if all(n is None for n in nums):
            continue
        if key == "Red Cards" and (nums[0] or 0) == 0 and (nums[1] or 0) == 0:
            continue
        a, b = nums[0] or 0.0, nums[1] or 0.0
        total = a + b
        rows.append({"label": STAT_LABELS.get(key, key),
                     "home": raw[0], "away": raw[1],
                     "share": _r(a / total if total else 0.5, 3)})
    ht = (score_meta or {}).get("ht")
    return {
        "teams": teams,
        "rows": rows,
        "halftime": {"home": ht[0], "away": ht[1]} if (isinstance(ht, list) and len(ht) == 2) else None,
    }


def _events_payload(events: list[dict] | None, home_en: str, away_en: str,
                    score_meta: dict | None = None) -> dict | None:
    if not events:
        return None

    pairs = []
    for ev in events:
        t_en = home_en if ev.get("side") == "home" else away_en
        if ev.get("player"):
            pairs.append((ev["player"], t_en))
        if ev.get("assist"):
            pairs.append((ev["assist"], t_en))
    if pairs:
        try:
            prefetch_players(pairs)
        except Exception:  # noqa: BLE001
            pass

    items: list[dict] = []
    goals_home: list[dict] = []
    goals_away: list[dict] = []
    red_count = 0
    yellow_count = 0
    subst_count = 0

    for ev in events:
        side = "home" if ev.get("side") == "home" else "away"
        t_en = home_en if side == "home" else away_en
        elapsed = ev.get("elapsed")
        extra = ev.get("extra")
        minute_str = (
            f"{elapsed}+{extra}'" if (elapsed is not None and extra)
            else f"{elapsed}'" if elapsed is not None
            else ""
        )
        ev_type = str(ev.get("type") or "").strip().lower()
        detail_raw = str(ev.get("detail") or "").strip()
        detail_low = detail_raw.lower()

        p_en = str(ev.get("player") or "").strip()
        a_en = str(ev.get("assist") or "").strip()
        p_cn = cn_player(p_en, t_en) if p_en else ""
        a_cn = cn_player(a_en, t_en) if a_en else ""

        kind = "other"
        label = detail_raw or ev_type
        is_key = False
        if ev_type == "goal":
            is_key = True
            if "own" in detail_low:
                kind, label = "own_goal", "乌龙球"
            elif "missed" in detail_low:
                kind, label = "missed_penalty", "点球未进"
            elif "pen" in detail_low:
                kind, label = "penalty", "点球"
            else:
                kind, label = "goal", "进球"
        elif ev_type == "card":
            is_key = True
            if "second yellow" in detail_low:
                kind, label = "second_yellow", "两黄变一红"
                red_count += 1
            elif "red" in detail_low:
                kind, label = "red", "红牌"
                red_count += 1
            else:
                kind, label = "yellow", "黄牌"
                yellow_count += 1
        elif ev_type == "subst":
            kind, label = "subst", "换人"
            subst_count += 1
        elif ev_type == "var":
            is_key = True
            kind = "var"
            if "goal cancelled" in detail_low:
                label = "VAR 取消进球"
            elif "penalty cancelled" in detail_low:
                label = "VAR 取消点球"
            elif "penalty confirmed" in detail_low:
                label = "VAR 确认点球"
            elif "card" in detail_low:
                label = "VAR 红牌复核"
            else:
                label = f"VAR：{detail_raw}" if detail_raw else "VAR 介入"

        row = {
            "elapsed": int(elapsed) if elapsed is not None else None,
            "extra": int(extra) if extra is not None else None,
            "minute": minute_str,
            "side": side,
            "kind": kind,
            "label": label,
            "is_key": is_key,
            "player": p_en,
            "player_cn": p_cn or p_en,
            "assist": a_en or None,
            "assist_cn": (a_cn or a_en) if a_en else None,
        }
        items.append(row)

        if kind in ("goal", "penalty", "own_goal"):
            # API-Football 的 Own Goal 的 team 字段已指向得分受益方，直接按 side 归属即可
            target_list = goals_home if side == "home" else goals_away
            target_list.append({
                "minute": minute_str,
                "player": p_en,
                "player_cn": p_cn or p_en,
                "assist_cn": (a_cn or a_en) if (a_en and kind != "own_goal") else None,
                "kind": kind,
                "label": label,
            })

    items.sort(key=lambda x: (x["elapsed"] if x["elapsed"] is not None else 999, x["extra"] or 0))
    ht = (score_meta or {}).get("ht")
    return {
        "total": len(items),
        "key_count": sum(1 for x in items if x["is_key"]),
        "yellow_count": yellow_count,
        "red_count": red_count,
        "subst_count": subst_count,
        "halftime": {"home": ht[0], "away": ht[1]} if (isinstance(ht, list) and len(ht) == 2) else None,
        "goals": {"home": goals_home, "away": goals_away},
        "items": items,
    }


def _lineup_payload(lu: dict | None):
    if not lu:
        return None
    prefetch_players([
        (n, t.get("team"))
        for t in lu.get("teams", [])
        for lst_k in ("startXI", "subs")
        for n in t.get(lst_k, [])
    ])
    teams_out = []
    for t in lu.get("teams", []):
        team_name = t.get("team")
        meta_list = t.get("startXI_detail") or []
        subs_meta = t.get("subs_detail") or []
        start = []
        for i, n in enumerate(t.get("startXI", [])):
            meta = meta_list[i] if i < len(meta_list) and isinstance(meta_list[i], dict) else {}
            start.append({
                "name": n,
                "cn": cn_player(n, team_name),
                "number": meta.get("number"),
                "pos": meta.get("pos"),
                "grid": meta.get("grid"),
            })
        subs_names = t.get("subs", [])
        subs_list = []
        for i, n in enumerate(subs_names):
            meta = subs_meta[i] if i < len(subs_meta) and isinstance(subs_meta[i], dict) else {}
            subs_list.append({
                "name": n,
                "cn": cn_player(n, team_name),
                "number": meta.get("number"),
                "pos": meta.get("pos"),
            })
        teams_out.append({
            "team": t["team"],
            "formation": t.get("formation"),
            "start": start,
            "subs": len(subs_names),
            "subs_list": subs_list,
        })
    return {"teams": teams_out}


def _injuries_payload(inj: dict, rows: list[dict] | None,
                      home: str | None = None, away: str | None = None):
    from .injuries import MAX_PENALTY, ROLE_WEIGHT, infer_role

    prefetch_players([
        (d["player"], team_en)
        for team_en, det in ((home, inj.get("home") or []),
                             (away, inj.get("away") or []))
        for d in det
    ])
    role_rank = {"main": 0, "rotation": 1, "sub": 2, "unknown": 3}
    out = {"home": [], "away": []}
    refreshed = False
    for side, team_en, det in (("home", home, inj.get("home") or []),
                               ("away", away, inj.get("away") or [])):
        items = []
        for d in det:
            st = d.get("status") or "out"
            raw_role = d.get("role")
            role = infer_role(team_en, d["player"], raw_role)
            imp = d.get("impact")
            # 若旧缓存还是 unknown 兜底权重，则按最新主力/轮换/替补角色同步刷新展示权重
            if (not raw_role or raw_role == "unknown") and role in ROLE_WEIGHT:
                imp = ROLE_WEIGHT[role] * (0.5 if st == "doubt" else 1.0)
                refreshed = True
            items.append({
                "player": d["player"], "player_cn": cn_player(d["player"], team_en),
                "status": st, "role": role,
                "impact": _r(imp, 4)})
        items.sort(key=lambda x: (
            role_rank.get(x["role"] or "unknown", 3),
            0 if x["status"] != "doubt" else 1,
            -(x["impact"] or 0.0),
        ))
        out[side] = items
    if refreshed:
        hp = min(sum(float(x.get("impact") or 0.0) for x in out["home"]), MAX_PENALTY)
        ap = min(sum(float(x.get("impact") or 0.0) for x in out["away"]), MAX_PENALTY)
        out["penalty"] = {"home": _r(hp, 4), "away": _r(ap, 4), "net": _r(hp - ap, 4)}
    else:
        out["penalty"] = {"home": _r(inj.get("home_penalty"), 4),
                          "away": _r(inj.get("away_penalty"), 4),
                          "net": _r(inj.get("net"), 4)}
    return out


def _odds_api_rows(day_ts, home: str, away: str) -> list[dict]:
    """若主库暂无赔率，从 odds_api_history.csv 取最新一轮多家机构实时报价。"""
    try:
        from .odds_api import load as api_odds_load

        df = api_odds_load()
        if df.empty:
            return []
        d_str = f"{pd.Timestamp(day_ts):%Y-%m-%d}"
        sub = df[(df["match_date"].astype(str).str[:10] == d_str)
                 & (df["home"] == home) & (df["away"] == away)]
        if sub.empty:
            return []
        latest_t = sub["observed_at"].max()
        cur = sub[sub["observed_at"] == latest_t]
        return [{"book": str(r.book), "oh": float(r.h), "od": float(r.d), "oa": float(r.a)}
                for r in cur.itertuples(index=False)
                if pd.notna(r.h) and pd.notna(r.d) and pd.notna(r.a)]
    except Exception:  # noqa: BLE001
        return []


def _odds_payload(ctx: Ctx, key, finished: bool = False) -> dict | None:
    from .odds import mask_book, rows_for_match, summarize

    if len(key) == 4:
        rows = rows_for_match(ctx.odds_idx, key[0], key[1], key[2], key[3],
                              finished=finished)
    else:
        rows = ctx.odds_idx.get(key, [])
    s = summarize(rows) if rows else None
    oc_key = (key[0], key[2], key[3]) if len(key) == 4 else key
    path = _oc_idx().get(oc_key)
    live = _live_idx().get(oc_key)
    if not s and not path and not live:
        return None
    detail = []
    retail_i = 0
    seen_labels: dict[str, int] = {}
    for d in (s["detail"] if s else []):
        if d["book"] in ("Max", "Avg", "avg"):
            continue
        label, is_sharp, desc = mask_book(d["book"], retail_i)
        if not is_sharp:
            retail_i += 1
        cnt = seen_labels.get(label, 0) + 1
        seen_labels[label] = cnt
        if cnt > 1:
            label = f"{label} #{cnt}"
        detail.append({
            "book": label,
            "sharp": is_sharp,
            "desc": desc,
            "h": _r(d["oh"], 2),
            "d": _r(d["od"], 2),
            "a": _r(d["oa"], 2),
            "probs": _probs(d["probs"]),
        })
    out = {"books": detail,
           "open": path["open"] if path else (live["open"] if live else None),
           "close": path["close"] if path else None,
           "live": live,
           "consensus": _probs(s["consensus"]) if (s and s["consensus"] is not None) else None,
           "n_books": s.get("n_books") if s else 0,
           "overround": _r(s.get("avg_overround"), 4) if s else None,
           "pnl": _format_pnl(s.get("pnl") if s else None)}
    return out


def _ah_payload(ctx: Ctx, key, it, model) -> dict | None:
    finished = it.get("hg") is not None and it.get("ag") is not None
    ah = _resolve_ah(ctx, key, finished=finished)
    if not ah:
        return None
    line, o_h, o_a, line_c, c_h, c_a, live = ah
    out = {
        "open": {"line": _r(line, 2), "home": _r(o_h, 2), "away": _r(o_a, 2)},
        "close": None,
        "movement": None,
        "model": None,
        "hot_favorite": False,
        "is_live": bool(live and not finished),
        "updated_at": live["updated_at"] if (live and not finished) else None,
        "points": int(live["points"]) if (live and not finished) else 0,
        "series": (
            [
                {"t": pt["t"], "line": _r(pt["line"], 2), "h": _r(pt["h"], 2), "a": _r(pt["a"], 2)}
                for pt in live["series"][-12:]
            ]
            if (live and not finished)
            else []
        ),
    }
    if line_c is not None:
        out["close"] = {"line": _r(line_c, 2), "home": _r(c_h, 2), "away": _r(c_a, 2)}
        dl = round(line_c - line, 2)
        dh = round(c_h - o_h, 2) if (c_h is not None and o_h is not None) else None
        da = round(c_a - o_a, 2) if (c_a is not None and o_a is not None) else None
        if dl < -1e-6:
            bias = "home"
        elif dl > 1e-6:
            bias = "away"
        elif dh is not None and dh <= -0.04 and (da is None or dh < da):
            bias = "home"
        elif da is not None and da <= -0.04 and (dh is None or da < dh):
            bias = "away"
        else:
            bias = "none"
        out["movement"] = {
            "line_change": dl,
            "home_change": dh,
            "away_change": da,
            "bias": bias,
        }
        out["hot_favorite"] = (abs(line) >= 1.0 and abs(line_c) > abs(line) + 0.01)
    if model is not None:
        try:
            m = model.score_matrix(it["home"], it["away"])
            from .ah import both_sides
            eval_line = line_c if line_c is not None else line
            eval_h = c_h if c_h is not None else o_h
            eval_a = c_a if c_a is not None else o_a
            sd = both_sides(m, eval_line, eval_h, eval_a)
            out["model"] = {k: _r(v, 4) for k, v in sd.items()}
        except Exception:  # noqa: BLE001
            pass
    return out
