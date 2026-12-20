"""滚动回测：逐月重训、只用历史数据、样本外预测，逐项对比基线。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .eval import (MulticlassCalibrator, accuracy, brier, evaluate,
                   flat_stake_roi, odds_to_probs, top_label_report)
from .models import DixonColes, EloLogit, compute_elo

RESULT_TO_INT = {"H": 0, "D": 1, "A": 2}


def _base_rate(train: pd.DataFrame) -> np.ndarray:
    cnt = train["result"].value_counts(normalize=True)
    p = np.array([cnt.get(k, 1 / 3) for k in ("H", "D", "A")], float)
    return p / p.sum()


def run_backtest(df: pd.DataFrame,
                 start: str = "2022-07-01",
                 end: str | None = None,
                 verbose: bool = True,
                 on_progress=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = df.dropna(subset=["hg", "ag"]).sort_values("date").reset_index(drop=True)
    df = df[df["date"] < (pd.Timestamp(end) if end else df["date"].max()
                          + pd.Timedelta(days=1))]
    df, _ = compute_elo(df, k=config.ELO["k"], hfa=config.ELO["hfa"])

    end_ts = pd.Timestamp(end) if end else df["date"].max()
    months = pd.date_range(pd.Timestamp(start), end_ts, freq="MS")
    window = pd.Timedelta(days=config.BACKTEST["train_window_days"])
    min_train = config.BACKTEST["min_train_matches"]
    min_calib = config.BACKTEST["min_calib_samples"]

    pool: list[tuple[np.ndarray, int]] = []  # 跨联赛池化的样本外预测，用于校准
    rows: list[dict] = []

    # 多机构赔率索引：用来算「市场共识」概率
    odds_idx: dict = {}
    try:
        from .odds import index as odds_index, load as odds_load
        odds_idx = odds_index(odds_load())
    except Exception:  # noqa: BLE001
        odds_idx = {}

    for m in months:
        m_next = m + pd.DateOffset(months=1)
        train = df[(df["date"] >= m - window) & (df["date"] < m)]
        test = df[(df["date"] >= m) & (df["date"] < m_next)]
        if test.empty:
            continue

        for league, g in test.groupby("league", sort=False):
            tr = train[train["league"] == league]
            if len(tr) < min_train:
                if verbose:
                    print(f"[skip] {m:%Y-%m} {league}: 训练样本 {len(tr)} < {min_train}")
                continue

            pois = DixonColes().fit(tr)
            P_raw = pois.predict_df(g)

            if len(pool) >= min_calib:
                bp = np.vstack([b[0] for b in pool])
                by = np.array([b[1] for b in pool])
                P_cal = MulticlassCalibrator(min_calib).fit(bp, by).transform(P_raw)
            else:
                P_cal = P_raw

            elo = EloLogit().fit(tr, hfa=config.ELO["hfa"])
            P_elo = elo.predict_df(g)

            p_base = _base_rate(tr)
            P_base = np.tile(p_base, (len(g), 1))

            y = g["result"].map(RESULT_TO_INT).to_numpy()
            for i in range(len(g)):
                pool.append((P_raw[i], int(y[i])))

            odds = g[["odds_h", "odds_d", "odds_a"]].to_numpy(float)
            Pm = np.full_like(P_raw, np.nan)
            ok = np.isfinite(odds).all(axis=1)
            if ok.any():
                Pm[ok] = odds_to_probs(odds[ok])

            for i, row in enumerate(g.itertuples(index=False)):
                cns = None
                if odds_idx:
                    key = (pd.Timestamp(row.date).normalize(), row.league,
                           row.home, row.away)
                    orows = odds_idx.get(key)
                    if orows:
                        from .odds import summarize as odds_summarize
                        summ = odds_summarize(orows)
                        if summ and summ["consensus"] is not None:
                            cns = summ["consensus"]
                mkt = cns if cns is not None else Pm[i]
                rows.append({
                    "date": row.date, "league": row.league,
                    "home": row.home, "away": row.away,
                    "hg": row.hg, "ag": row.ag, "result": row.result,
                    "y": int(y[i]),
                    "pois_h": P_raw[i, 0], "pois_d": P_raw[i, 1], "pois_a": P_raw[i, 2],
                    "cal_h": P_cal[i, 0], "cal_d": P_cal[i, 1], "cal_a": P_cal[i, 2],
                    "elo_h": P_elo[i, 0], "elo_d": P_elo[i, 1], "elo_a": P_elo[i, 2],
                    "base_h": P_base[i, 0], "base_d": P_base[i, 1], "base_a": P_base[i, 2],
                    "mkt_h": mkt[0], "mkt_d": mkt[1], "mkt_a": mkt[2],
                    "cns_h": np.nan if cns is None else cns[0],
                    "cns_d": np.nan if cns is None else cns[1],
                    "cns_a": np.nan if cns is None else cns[2],
                    "odds_h": row.odds_h, "odds_d": row.odds_d, "odds_a": row.odds_a,
                })

        if verbose:
            print(f"[bt] {m:%Y-%m} 完成，累计 {len(rows)} 场")
        if on_progress:
            on_progress(f"{m:%Y-%m}", len(rows))

    preds = pd.DataFrame(rows)
    if preds.empty:
        raise RuntimeError("回测没有产生任何样本，请检查日期区间")

    # 融合：泊松与 Elo 各半（离线验证在 0.4~0.7 区间都优于单模型）
    for k, suf in enumerate(("h", "d", "a")):
        preds[f"blend_{suf}"] = 0.5 * preds[f"pois_{suf}"] + 0.5 * preds[f"elo_{suf}"]
    norm = preds[["blend_h", "blend_d", "blend_a"]].sum(axis=1)
    for suf in ("h", "d", "a"):
        preds[f"blend_{suf}"] = preds[f"blend_{suf}"] / norm

    summary = summarize(preds)
    return preds, summary


def _P(df: pd.DataFrame, name: str) -> np.ndarray:
    return df[[f"{name}_h", f"{name}_d", f"{name}_a"]].to_numpy(float)


MODEL_LABELS = {
    "base": "基线（主/平/客频率）",
    "elo": "Elo + 多项 logistic",
    "pois": "Dixon-Coles 泊松",
    "cal": "泊松 + 等渗校准",
    "blend": "泊松 + Elo 各半融合",
    "mkt": "市场共识（多机构去水）",
}


def summarize(preds: pd.DataFrame) -> pd.DataFrame:
    y = preds["y"].to_numpy()
    records = []
    for name, label in MODEL_LABELS.items():
        P = _P(preds, name)
        mask = np.isfinite(P).all(axis=1)
        if name == "mkt":
            mask &= np.isfinite(preds[["odds_h", "odds_d", "odds_a"]].to_numpy()).all(axis=1)
        if mask.sum() < 30:
            continue
        m = evaluate(P[mask], y[mask])
        m["model"] = name
        m["label"] = label
        records.append(m)

    out = pd.DataFrame(records)
    # 平注 ROI（对照用）
    rois = []
    for name in ("pois", "cal", "elo", "blend"):
        P = _P(preds, name)
        odds = preds[["odds_h", "odds_d", "odds_a"]].to_numpy(float)
        r = flat_stake_roi(P, y, odds)
        rois.append(r.get("roi", np.nan))
    out["roi"] = np.nan
    for i, name in enumerate(("pois", "cal", "elo", "blend")):
        out.loc[out["model"] == name, "roi"] = rois[i]

    return out[["model", "label", "n", "brier", "logloss", "acc", "ece", "roi"]]


def summary_markdown(summary: pd.DataFrame, preds: pd.DataFrame) -> str:
    lines = ["# 回测结果", ""]
    lines.append(f"样本区间：{preds['date'].min():%Y-%m-%d} ~ {preds['date'].max():%Y-%m-%d}，"
                 f"共 {len(preds)} 场，{preds['league'].nunique()} 个联赛。")
    lines.append("")
    lines.append("| 模型 | 样本 | Brier ↓ | LogLoss ↓ | 命中率 ↑ | ECE ↓ | 平注 ROI* |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for r in summary.itertuples(index=False):
        roi = "—" if not np.isfinite(r.roi) else f"{r.roi:+.2%}"
        lines.append(f"| {r.label} | {r.n} | {r.brier:.4f} | {r.logloss:.4f} | "
                     f"{r.acc:.2%} | {r.ece:.4f} | {roi} |")
    lines.append("")
    lines.append("\\* 平注 ROI 仅为模型研究指标，方差极大，**不构成任何投注建议**。")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 界面/导出的辅助产物
# --------------------------------------------------------------------------- #
def reliability_of(preds: pd.DataFrame, model: str = "blend"):
    P = _P(preds, model)
    y = preds["y"].to_numpy()
    ece, curve = top_label_report(P, y)
    return curve, float(ece)


def monthly_metrics(preds: pd.DataFrame, model: str = "blend",
                    min_n: int = 30) -> list[dict]:
    """按月汇总命中率；样本过少的月份（赛季交接、休赛期）直接丢弃。"""
    df = preds.copy()
    df["month"] = df["date"].dt.to_period("M").astype(str)
    out = []
    for m, g in df.groupby("month"):
        if len(g) < min_n:
            continue
        P = _P(g, model)
        y = g["y"].to_numpy()
        out.append({"month": m, "n": int(len(g)),
                    "acc": accuracy(P, y), "brier": brier(P, y)})
    return out


def divergence_table(preds: pd.DataFrame, model: str = "blend") -> list[dict]:
    """按「模型与市场共识的分歧」分组，看谁更准。"""
    P = _P(preds, model)
    M = _P(preds, "mkt")
    y = preds["y"].to_numpy()
    mask = np.isfinite(P).all(axis=1) & np.isfinite(M).all(axis=1)
    if mask.sum() < 50:
        return []

    diff = np.abs(P - M).max(axis=1) * 100.0  # 百分点
    pick_m = P.argmax(axis=1)
    pick_k = M.argmax(axis=1)
    hit_m = pick_m == y
    hit_k = pick_k == y

    bands = [(0, 2), (2, 5), (5, 10), (10, 101)]
    out = []
    for lo, hi in bands:
        m = mask & (diff >= lo) & (diff < hi)
        n = int(m.sum())
        if n < 20:
            continue
        out.append({
            "band": f"{lo}–{hi}pt" if hi < 100 else f"≥{lo}pt",
            "n": n,
            "model_acc": float(hit_m[m].mean()),
            "market_acc": float(hit_k[m].mean()),
            "model_brier": float(np.mean(np.sum((P[m] - np.eye(3)[y[m]]) ** 2, axis=1))),
            "market_brier": float(np.mean(np.sum((M[m] - np.eye(3)[y[m]]) ** 2, axis=1))),
            "model_right_market_wrong": int((hit_m[m] & ~hit_k[m]).sum()),
            "market_right_model_wrong": int((hit_k[m] & ~hit_m[m]).sum()),
        })
    return out


def divergence_markdown(div: list[dict]) -> str:
    if not div:
        return ""
    lines = ["", "## 分歧度分组（模型 vs 市场共识）", "",
             "分歧 = 三项概率中模型与市场最大的差值（百分点）。", "",
             "| 分歧区间 | 场次 | 模型命中 | 市场命中 | 模型 Brier | 市场 Brier | 模型对/市场错 | 市场对/模型错 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for d in div:
        lines.append(
            f"| {d['band']} | {d['n']:,} | {d['model_acc']:.2%} | {d['market_acc']:.2%} | "
            f"{d['model_brier']:.4f} | {d['market_brier']:.4f} | "
            f"{d['model_right_market_wrong']} | {d['market_right_model_wrong']} |")
    return "\n".join(lines)


def export_artifacts(preds: pd.DataFrame, summary: pd.DataFrame,
                     out_dir: Path | None = None) -> dict[str, Path]:
    """把回测结果写成 csv / md / svg，返回文件路径。"""
    from .report import write_reliability_svg

    out_dir = Path(out_dir or config.REPORTS)
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / "backtest_predictions.csv"
    preds.to_csv(csv_path, index=False, encoding="utf-8-sig")

    md_path = out_dir / "backtest_summary.md"
    md_text = summary_markdown(summary, preds) + divergence_markdown(divergence_table(preds))
    md_path.write_text(md_text, encoding="utf-8")

    curve, _ = reliability_of(preds, "blend")
    svg_path = write_reliability_svg(curve, out_dir / "reliability.svg",
                                     title="可靠性曲线：泊松+Elo 融合模型")
    return {"csv": csv_path, "md": md_path, "svg": svg_path}