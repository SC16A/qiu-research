"""网页端「模型回测验证」数据层：
- 生成严格逐月滚动、零未来数据泄漏的样本外逐场审计表 `data/processed/backtest_audit.csv`
  （覆盖 2023-08 至今全部五大联赛已完赛场次，含胜平负概率、高置信标记、Top-3 精确比分与赛前终值参照）
- 为 `GET /api/backtest` 提供毫秒级按联赛、按赛季动态聚合（KPI、把握度分档、校准曲线、月度走势、联赛对比、最近实盘核验）。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config

AUDIT_PATH = config.DATA_PROC / "backtest_audit.csv"
_CACHE: dict = {"mtime": -1.0, "df": None}
_PAYLOAD_CACHE: dict[tuple[float, str, str], dict] = {}
RESULT_TO_INT = {"H": 0, "D": 1, "A": 2}


def _load_closing_sharp_map() -> dict[tuple, np.ndarray]:
    """从原始赛季 CSV 读取赛前收盘敏锐盘（PS -> BFE -> Avg -> B365）并做 Shin 去水。"""
    from .data import normalize_team, read_raw
    from .odds import shin_devig_array

    out: dict[tuple, np.ndarray] = {}
    for s in config.SEASONS:
        for div in config.LEAGUES:
            raw = read_raw(config.DATA_RAW / s / f"{div}.csv")
            if raw is None or "Date" not in raw.columns:
                continue
            dts = pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce", format="mixed")
            hs = raw["HomeTeam"].map(normalize_team)
            aws = raw["AwayTeam"].map(normalize_team)
            for pre in ("PS", "BFE", "Avg", "B365"):
                cs = [f"{pre}CH", f"{pre}CD", f"{pre}CA"]
                if not all(c in raw.columns for c in cs):
                    continue
                arr = raw[cs].apply(pd.to_numeric, errors="coerce").to_numpy(float)
                ok = dts.notna().to_numpy() & np.isfinite(arr).all(axis=1) & (arr > 1.005).all(axis=1)
                if not ok.any():
                    continue
                ps = shin_devig_array(arr[ok])
                for d0, h0, a0, p0 in zip(dts[ok], hs[ok], aws[ok], ps):
                    out.setdefault((d0.normalize(), div, h0, a0), p0)
    return out


def build_audit_table(start: str = "2023-07-01", incremental: bool = False) -> pd.DataFrame:
    """逐月滚动重训，严格只用开赛前数据生成全维样本外回测审计表（支持增量仅刷新最近月份）。"""
    from . import detail, odds
    from .data import load_matches
    from .models import DixonColes, EloLogit, blend_log_odds, compute_elo

    prev_df: pd.DataFrame | None = None
    eff_start = pd.Timestamp(start)
    if incremental and AUDIT_PATH.exists():
        try:
            cand = pd.read_csv(AUDIT_PATH, encoding="utf-8-sig", dtype={"season": str})
            if not cand.empty and "date" in cand.columns:
                max_dt = pd.Timestamp(cand["date"].max())
                resume_m = (max_dt.to_period("M") - 1).to_timestamp()
                if resume_m > eff_start:
                    eff_start = resume_m
                    prev_df = cand[cand["date"] < f"{eff_start:%Y-%m-%d}"].copy()
        except Exception:  # noqa: BLE001
            prev_df = None
            eff_start = pd.Timestamp(start)

    df = load_matches().dropna(subset=["hg", "ag"]).sort_values("date").reset_index(drop=True)
    df, _ = compute_elo(df, k=config.ELO["k"], hfa=config.ELO["hfa"])

    odds_idx = odds.index(odds.load())
    ou_idx = detail._ou25_idx()
    close_map = _load_closing_sharp_map()

    months = pd.date_range(eff_start, df["date"].max(), freq="MS")
    window = pd.Timedelta(days=config.BACKTEST["train_window_days"])
    min_train = config.BACKTEST["min_train_matches"]

    rows: list[dict] = []
    for m in months:
        m_next = m + pd.DateOffset(months=1)
        train = df[(df["date"] >= m - window) & (df["date"] < m)]
        test = df[(df["date"] >= m) & (df["date"] < m_next)]
        if test.empty or len(train) < min_train:
            continue

        # 基准频率 + 跨联赛池化多维特征模型
        cnt = train["result"].value_counts(normalize=True)
        p_base = np.array([cnt.get(k, 1 / 3) for k in ("H", "D", "A")], float)
        p_base /= p_base.sum()
        elo_pooled = EloLogit().fit(train, hfa=config.ELO["hfa"])

        for lg, g in test.groupby("league", sort=False):
            tr = train[train["league"] == lg]
            if len(tr) < min_train:
                continue
            dc = DixonColes().fit(tr)
            P_elo = elo_pooled.predict_df(g)
            P_dc = dc.predict_df(g)
            P_stat = blend_log_odds(P_elo, P_dc, w1=0.85)
            y_arr = g["result"].map(RESULT_TO_INT).to_numpy()

            for i, r in enumerate(g.itertuples(index=False)):
                d0 = pd.Timestamp(r.date).normalize()
                orows = odds_idx.get((d0, lg, r.home, r.away), [])
                summ = odds.summarize(orows) if orows else None
                cns = summ["consensus"] if (summ and summ["consensus"] is not None) else None
                pnl = summ.get("pnl") if summ else None
                fav_disagree = bool((pnl or {}).get("fav_disagree"))

                p_stat = P_stat[i]
                p_main = cns if cns is not None else p_stat
                p_close = close_map.get((d0, lg, r.home, r.away), p_main)

                conf = float(np.max(p_main))
                steady = bool(conf >= 0.55 and not fav_disagree)

                p_ou = ou_idx.get((d0, lg, r.home, r.away))
                lh0, la0 = dc.rates(r.home, r.away)
                aligned = detail._align_goal_distribution(
                    dc,
                    {"lambda_home": lh0, "lambda_away": la0, "over25": 0.5, "btts": 0.5, "top_scores": []},
                    p_main,
                    p_over25=p_ou,
                )
                scs = [x[0] for x in aligned["scores"][:3]]
                while len(scs) < 3:
                    scs.append("1-1")

                rows.append({
                    "date": f"{d0:%Y-%m-%d}",
                    "season": str(r.season),
                    "league": lg,
                    "home": r.home,
                    "away": r.away,
                    "hg": int(r.hg),
                    "ag": int(r.ag),
                    "y": int(y_arr[i]),
                    "base_h": round(float(p_base[0]), 5),
                    "base_d": round(float(p_base[1]), 5),
                    "base_a": round(float(p_base[2]), 5),
                    "stat_h": round(float(p_stat[0]), 5),
                    "stat_d": round(float(p_stat[1]), 5),
                    "stat_a": round(float(p_stat[2]), 5),
                    "main_h": round(float(p_main[0]), 5),
                    "main_d": round(float(p_main[1]), 5),
                    "main_a": round(float(p_main[2]), 5),
                    "close_h": round(float(p_close[0]), 5),
                    "close_d": round(float(p_close[1]), 5),
                    "close_a": round(float(p_close[2]), 5),
                    "source": "sharp_market" if cns is not None else "stat_model",
                    "steady": int(steady),
                    "sc1": scs[0],
                    "sc2": scs[1],
                    "sc3": scs[2],
                })

    new_df = pd.DataFrame(rows)
    if prev_df is not None and not prev_df.empty:
        out = pd.concat([prev_df, new_df], ignore_index=True)
    else:
        out = new_df
    if not out.empty:
        out = (
            out.drop_duplicates(subset=["date", "league", "home", "away"], keep="last")
            .sort_values(["date", "league", "home"])
            .reset_index(drop=True)
        )
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(AUDIT_PATH, index=False, encoding="utf-8-sig")
    _CACHE["mtime"] = -1.0
    _PAYLOAD_CACHE.clear()
    return out


def load_audit() -> pd.DataFrame:
    if not AUDIT_PATH.exists():
        return build_audit_table()
    mt = AUDIT_PATH.stat().st_mtime
    if _CACHE["mtime"] != mt or _CACHE["df"] is None:
        df = pd.read_csv(AUDIT_PATH, encoding="utf-8-sig", dtype={"season": str})
        _CACHE["df"] = df
        _CACHE["mtime"] = mt
    return _CACHE["df"]


def coverage() -> dict:
    """返回回测审计表的摘要信息，供后台运维看板展示与监控。"""
    from datetime import datetime

    if not AUDIT_PATH.exists():
        return {
            "exists": False,
            "rows": 0,
            "start": None,
            "end": None,
            "updated_at": None,
            "acc": None,
            "steady_acc": None,
            "score_top1": None,
        }
    df = load_audit()
    mt_str = datetime.fromtimestamp(AUDIT_PATH.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    if df.empty:
        return {
            "exists": True,
            "rows": 0,
            "start": None,
            "end": None,
            "updated_at": mt_str,
            "acc": None,
            "steady_acc": None,
            "score_top1": None,
        }
    pm = df[["main_h", "main_d", "main_a"]].to_numpy(float)
    y = df["y"].to_numpy(int)
    st = df["steady"].to_numpy(int) == 1
    actual_sc = (df["hg"].astype(str) + "-" + df["ag"].astype(str)).to_numpy()
    return {
        "exists": True,
        "rows": int(len(df)),
        "start": str(df["date"].min()),
        "end": str(df["date"].max()),
        "updated_at": mt_str,
        "acc": round(float(np.mean(pm.argmax(axis=1) == y)), 4),
        "steady_acc": round(float(np.mean(pm[st].argmax(axis=1) == y[st])), 4) if st.any() else None,
        "score_top1": round(float(np.mean(actual_sc == df["sc1"].to_numpy())), 4),
    }


def _r(v: float | None, ndigits: int = 4) -> float | None:
    if v is None or not np.isfinite(v):
        return None
    return round(float(v), ndigits)


def _eval_probs(P: np.ndarray, y: np.ndarray) -> dict:
    from .eval import accuracy, brier, log_loss, top_label_report
    if len(y) == 0:
        return {"n": 0, "acc": None, "brier": None, "logloss": None, "ece": None}
    ece, _ = top_label_report(P, y, n_bins=10)
    return {
        "n": int(len(y)),
        "acc": _r(accuracy(P, y), 4),
        "brier": _r(brier(P, y), 4),
        "logloss": _r(log_loss(P, y), 4),
        "ece": _r(ece, 4),
    }


def payload(league: str | None = None, season: str | None = None) -> dict:
    """生成前端 `/backtest` 页面所需的完整统计与可视化数据（按文件 mtime + 筛选条件内存缓存）。"""
    from .eval import top_label_report
    from .names import cn

    lg_key = league or "ALL"
    sn_key = season or "ALL"
    all_df = load_audit()
    cur_mt = float(_CACHE.get("mtime") or -1.0)
    ck = (cur_mt, lg_key, sn_key)
    hit = _PAYLOAD_CACHE.get(ck)
    if hit is not None:
        return hit

    seasons_avail = sorted(all_df["season"].dropna().unique().tolist(), reverse=True)

    # 先基于当前赛季筛选计算「五大联赛横向对比表」，方便同屏对比各联赛表现
    by_season_df = all_df[all_df["season"] == season] if (season and season != "ALL") else all_df
    league_rows = []
    for lg_code, lg_name in config.LEAGUES.items():
        g = by_season_df[by_season_df["league"] == lg_code]
        if g.empty:
            continue
        Pm = g[["main_h", "main_d", "main_a"]].to_numpy(float)
        Pc = g[["close_h", "close_d", "close_a"]].to_numpy(float)
        yg = g["y"].to_numpy(int)
        st_m = g["steady"].to_numpy(int) == 1
        actual_sc = (g["hg"].astype(str) + "-" + g["ag"].astype(str)).to_numpy()
        sc1_hit = float(np.mean(actual_sc == g["sc1"].to_numpy()))
        sc3_hit = float(np.mean(
            (actual_sc == g["sc1"].to_numpy())
            | (actual_sc == g["sc2"].to_numpy())
            | (actual_sc == g["sc3"].to_numpy())
        ))
        league_rows.append({
            "league": lg_code,
            "league_cn": lg_name,
            "n": int(len(g)),
            "acc": _r(float(np.mean(Pm.argmax(axis=1) == yg)), 4),
            "close_acc": _r(float(np.mean(Pc.argmax(axis=1) == yg)), 4),
            "steady_n": int(st_m.sum()),
            "steady_acc": _r(float(np.mean(Pm[st_m].argmax(axis=1) == yg[st_m])), 4) if st_m.sum() > 0 else None,
            "score_top1": _r(sc1_hit, 4),
            "score_top3": _r(sc3_hit, 4),
            "brier": _r(float(np.mean(np.sum((Pm - np.eye(3)[yg]) ** 2, axis=1))), 4),
        })

    # 再按 league + season 过滤主视图
    sub = by_season_df
    if league and league != "ALL" and league in config.LEAGUES:
        sub = sub[sub["league"] == league]

    if sub.empty:
        return {
            "filter": {"league": league or "ALL", "season": season or "ALL"},
            "available_seasons": seasons_avail,
            "range": {"start": None, "end": None},
            "kpis": None,
            "benchmarks": [],
            "tiers": [],
            "reliability": [],
            "monthly": [],
            "leagues": league_rows,
            "recent_matches": [],
        }

    y = sub["y"].to_numpy(int)
    P_base = sub[["base_h", "base_d", "base_a"]].to_numpy(float)
    P_stat = sub[["stat_h", "stat_d", "stat_a"]].to_numpy(float)
    P_main = sub[["main_h", "main_d", "main_a"]].to_numpy(float)
    P_close = sub[["close_h", "close_d", "close_a"]].to_numpy(float)

    main_metrics = _eval_probs(P_main, y)
    close_metrics = _eval_probs(P_close, y)
    stat_metrics = _eval_probs(P_stat, y)
    base_metrics = _eval_probs(P_base, y)

    st_mask = sub["steady"].to_numpy(int) == 1
    steady_acc = _r(float(np.mean(P_main[st_mask].argmax(axis=1) == y[st_mask])), 4) if st_mask.sum() > 0 else None

    actual_scores = (sub["hg"].astype(str) + "-" + sub["ag"].astype(str)).to_numpy()
    sc1 = sub["sc1"].to_numpy()
    sc2 = sub["sc2"].to_numpy()
    sc3 = sub["sc3"].to_numpy()
    hit1 = actual_scores == sc1
    hit2 = hit1 | (actual_scores == sc2)
    hit3 = hit2 | (actual_scores == sc3)

    # 1) 把握度阶梯表
    conf = P_main.max(axis=1)
    correct_vec = (P_main.argmax(axis=1) == y)
    tiers = []
    for thr, label, tag in [
        (0.00, "全部场次（无筛选全集）", "基准"),
        (0.45, "置信度 ≥ 45%（常规倾向）", "常规"),
        (0.50, "置信度 ≥ 50%（优势对阵）", "优势"),
        (0.55, "置信度 ≥ 55%（高置信档）", "高置信"),
        (0.60, "置信度 ≥ 60%（强弱分化档）", "高稳"),
        (0.65, "置信度 ≥ 65%（极高置信档）", "极高置信"),
    ]:
        m = conf >= thr
        cnt = int(m.sum())
        if cnt < 10:
            continue
        tiers.append({
            "threshold": thr,
            "label": label,
            "tag": tag,
            "n": cnt,
            "coverage": _r(cnt / len(y), 4),
            "avg_conf": _r(float(conf[m].mean()), 4),
            "acc": _r(float(correct_vec[m].mean()), 4),
        })

    # 2) 可靠性校准曲线
    _, raw_curve = top_label_report(P_main, y, n_bins=8)
    reliability = [
        {
            "conf": _r(pt["conf"], 4),
            "acc": _r(pt["acc"], 4),
            "n": int(pt["n"]),
        }
        for pt in raw_curve if pt["n"] >= 15
    ]

    # 3) 月度滚动命中率走势
    tmp = sub.assign(
        month=sub["date"].str[:7],
        hit=correct_vec.astype(int),
        close_hit=(P_close.argmax(axis=1) == y).astype(int),
    )
    monthly = []
    min_month_n = 8 if (league and league != "ALL") else 25
    for m_str, g in tmp.groupby("month"):
        if len(g) < min_month_n:
            continue
        gst = g[g["steady"] == 1]
        monthly.append({
            "month": str(m_str),
            "n": int(len(g)),
            "acc": _r(float(g["hit"].mean()), 4),
            "close_acc": _r(float(g["close_hit"].mean()), 4),
            "steady_acc": _r(float(gst["hit"].mean()), 4) if len(gst) >= 4 else None,
        })

    # 4) 算法演进与基线对照表
    benchmarks = [
        {
            "id": "base",
            "name": "历史主/平/客频率基线",
            "desc": "不看对阵强弱，仅按联赛历史先验频率预测",
            "is_active": False,
            **base_metrics,
        },
        {
            "id": "stat",
            "name": "多维双尺度特征模型（纯基本面回退）",
            "desc": "融合进球+射正统治力+红牌降噪+阵容身价，用于远期无市场基准赛程",
            "is_active": False,
            **stat_metrics,
        },
        {
            "id": "main",
            "name": "低溢价基准 Power 去溢价引擎（初始基准）",
            "desc": "当前线上主引擎：修正长尾溢价偏差 + 逆溢价率加权聚合",
            "is_active": True,
            **main_metrics,
        },
        {
            "id": "close",
            "name": "主引擎 + 赛前系数自动刷新（赛前终值）",
            "desc": "后台每 30 分钟追踪公开参考系数变动并刷新快照后的终态表现",
            "is_active": True,
            **close_metrics,
        },
    ]

    # 5) 最近 30 场真实已完赛逐场核验流水
    tail = sub.tail(30).iloc[::-1]
    order_codes = config.ORDER
    recent_matches = []
    for r in tail.itertuples(index=False):
        pm = np.array([r.main_h, r.main_d, r.main_a], float)
        pick_idx = int(np.argmax(pm))
        actual_sc = f"{r.hg}-{r.ag}"
        recent_matches.append({
            "date": r.date,
            "league": r.league,
            "league_cn": config.LEAGUES.get(r.league, r.league),
            "home": r.home,
            "away": r.away,
            "home_cn": cn(r.home),
            "away_cn": cn(r.away),
            "probs": {"h": _r(pm[0], 4), "d": _r(pm[1], 4), "a": _r(pm[2], 4)},
            "lean": order_codes[pick_idx],
            "confidence": _r(float(pm[pick_idx]), 4),
            "steady": bool(r.steady == 1),
            "scores": [r.sc1, r.sc2, r.sc3],
            "result": {"h": int(r.hg), "a": int(r.ag)},
            "outcome": order_codes[int(r.y)],
            "correct": bool(pick_idx == int(r.y)),
            "score_top1_hit": bool(actual_sc == r.sc1),
            "score_top3_hit": bool(actual_sc in (r.sc1, r.sc2, r.sc3)),
        })

    out = {
        "filter": {"league": league or "ALL", "season": season or "ALL"},
        "available_seasons": seasons_avail,
        "range": {"start": str(sub["date"].min()), "end": str(sub["date"].max())},
        "kpis": {
            "total": int(len(sub)),
            "acc": main_metrics["acc"],
            "close_acc": close_metrics["acc"],
            "brier": main_metrics["brier"],
            "ece": main_metrics["ece"],
            "steady_n": int(st_mask.sum()),
            "steady_coverage": _r(float(st_mask.mean()), 4),
            "steady_acc": steady_acc,
            "score_top1": _r(float(hit1.mean()), 4),
            "score_top2": _r(float(hit2.mean()), 4),
            "score_top3": _r(float(hit3.mean()), 4),
        },
        "benchmarks": benchmarks,
        "tiers": tiers,
        "reliability": reliability,
        "monthly": monthly,
        "leagues": league_rows,
        "recent_matches": recent_matches,
    }
    if len(_PAYLOAD_CACHE) > 48:
        _PAYLOAD_CACHE.clear()
    _PAYLOAD_CACHE[ck] = out
    return out
