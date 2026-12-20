"""输出层：每日 Markdown 日报、可靠性曲线 SVG、赛后复盘。"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, ucl
from .models import DixonColes, EloLogit, blend_log_odds, compute_elo, pre_match_value_ratio
from .names import cn
from .players import cn_player
from .timeutil import beijing_full

DISCLAIMER = (
    "> **免责声明**：本报告由统计模型自动生成，仅供数据分析与娱乐参考，"
    "不构成任何投注建议，不承诺任何收益。足球比赛存在大量随机性，"
    "模型输出的是概率而非结论。请理性看待，未满 18 周岁请勿参与任何博彩活动。"
)


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def recent_form(df: pd.DataFrame, team: str, before: pd.Timestamp, n: int = 5) -> str:
    sub = df[(df["date"] < before) & ((df["home"] == team) | (df["away"] == team))]
    sub = sub.sort_values("date").tail(n)
    if sub.empty:
        return "—"
    out = []
    for r in sub.itertuples(index=False):
        if r.home == team:
            out.append("胜" if r.hg > r.ag else ("平" if r.hg == r.ag else "负"))
        else:
            out.append("胜" if r.ag > r.hg else ("平" if r.ag == r.hg else "负"))
    return " ".join(out)


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


# --------------------------------------------------------------------------- #
# 可靠性曲线（手写 SVG，不依赖 matplotlib）
# --------------------------------------------------------------------------- #
def write_reliability_svg(curve: list[dict], path: Path,
                          title: str = "可靠性曲线：预测概率 vs 实际命中率") -> Path:
    W, H = 640, 420
    L, R, T, B = 70, 30, 50, 60
    pw, ph = W - L - R, H - T - B
    nmax = max((c["n"] for c in curve), default=1)

    def sx(v: float) -> float:
        return L + v * pw

    def sy(v: float) -> float:
        return T + (1 - v) * ph

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
             f'viewBox="0 0 {W} {H}">',
             '<rect width="100%" height="100%" fill="#ffffff"/>',
             f'<text x="{W/2}" y="28" text-anchor="middle" font-size="16" '
             f'font-family="Microsoft YaHei,Segoe UI,sans-serif" fill="#111">{title}</text>']

    for i in range(5):
        v = i / 4
        parts.append(f'<line x1="{sx(v):.1f}" y1="{T}" x2="{sx(v):.1f}" y2="{T+ph}" '
                     f'stroke="#e5e7eb" stroke-width="1"/>')
        parts.append(f'<line x1="{L}" y1="{sy(v):.1f}" x2="{L+pw}" y2="{sy(v):.1f}" '
                     f'stroke="#e5e7eb" stroke-width="1"/>')
        parts.append(f'<text x="{sx(v):.1f}" y="{T+ph+20}" text-anchor="middle" font-size="11" '
                     f'font-family="Segoe UI,sans-serif" fill="#6b7280">{int(v*100)}%</text>')
        parts.append(f'<text x="{L-10}" y="{sy(v)+4:.1f}" text-anchor="end" font-size="11" '
                     f'font-family="Segoe UI,sans-serif" fill="#6b7280">{int(v*100)}%</text>')

    parts.append(f'<line x1="{sx(0)}" y1="{sy(0)}" x2="{sx(1)}" y2="{sy(1)}" '
                 f'stroke="#9ca3af" stroke-width="1.5" stroke-dasharray="5 4"/>')
    parts.append(f'<text x="{sx(1)-6}" y="{sy(1)+18}" text-anchor="end" font-size="11" '
                 f'font-family="Segoe UI,sans-serif" fill="#9ca3af">完美校准线</text>')

    pts = [(sx(c["conf"]), sy(c["acc"])) for c in curve]
    if len(pts) > 1:
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        parts.append(f'<polyline points="{d}" fill="none" stroke="#2563eb" stroke-width="2"/>')
    for (x, y), c in zip(pts, curve):
        r = 3 + 5 * np.sqrt(c["n"] / nmax)
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="#2563eb" '
                     f'fill-opacity="0.55" stroke="#1d4ed8" stroke-width="1"/>')

    parts.append(f'<text x="{W/2}" y="{H-14}" text-anchor="middle" font-size="12" '
                 f'font-family="Microsoft YaHei,sans-serif" fill="#374151">模型给出的概率</text>')
    parts.append(f'<text x="18" y="{T+ph/2:.1f}" text-anchor="middle" font-size="12" '
                 f'font-family="Microsoft YaHei,sans-serif" fill="#374151" '
                 f'transform="rotate(-90 18 {T+ph/2:.1f})">实际命中率</text>')
    parts.append("</svg>")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- #
# 模型装配
# --------------------------------------------------------------------------- #
def fit_league_models(df: pd.DataFrame, before: pd.Timestamp,
                      leagues: list[str]):
    """返回 {联赛: {"poisson":…, "elo":…, "rich":…}} 以及截至该日的 Elo 评分表。"""
    hist = df[df["date"] < before].copy()
    if hist.empty:
        return {}, {}
    hist, ratings, rich = compute_elo(
        hist, k=config.ELO["k"], hfa=config.ELO["hfa"], return_rich_state=True,
    )

    window = pd.Timedelta(days=config.BACKTEST["train_window_days"])
    pooled_tr = hist[hist["date"] >= before - window]
    pooled_elo = (EloLogit().fit(pooled_tr, hfa=config.ELO["hfa"])
                  if len(pooled_tr) >= config.BACKTEST["min_train_matches"]
                  else None)

    models: dict[str, dict] = {}
    for lg in leagues:
        tr = hist[(hist["league"] == lg) & (hist["date"] >= before - window)]
        if len(tr) < config.BACKTEST["min_train_matches"]:
            continue
        models[lg] = {
            "poisson": DixonColes().fit(tr),
            "elo": pooled_elo or EloLogit().fit(tr, hfa=config.ELO["hfa"]),
            "rich": rich,
        }
    return models, ratings


def _blend_probs(p_pois: np.ndarray, p_elo: np.ndarray,
                 w: float = 0.42) -> np.ndarray:
    p = w * p_pois + (1 - w) * p_elo
    return p / p.sum()


def predict_fixture(league: str, home: str, away: str,
                    models: dict, ratings: dict, day=None) -> dict | None:
    """预测单场：返回复合泊松分布 + 多维 Elo 融合后的纯统计模型 1X2 概率（可按伤停缩放）。"""
    bundle = models.get(league)
    if bundle is None:
        return None
    pois: DixonColes = bundle["poisson"]

    h_pen = a_pen = 0.0
    h_det: list = []
    a_det: list = []
    if day is not None:
        from .injuries import load as inj_load, penalty_for
        inj = inj_load()
        h_pen, h_det = penalty_for(inj, home, day)
        a_pen, a_det = penalty_for(inj, away, day)

    # 只按两队的「净差」调整相对强弱：双方同样缺人时不应该改变胜负概率
    net = h_pen - a_pen
    lh_scale = 1.0 - max(0.0, net)
    la_scale = 1.0 - max(0.0, -net)
    pred = pois.predict_match(home, away, lh_scale=lh_scale, la_scale=la_scale)
    pred["inj"] = {"home": h_det, "away": a_det,
                   "home_penalty": h_pen, "away_penalty": a_pen,
                   "net": net,
                   "applied_home": 1.0 - lh_scale,
                   "applied_away": 1.0 - la_scale}

    rich = bundle.get("rich") or {}
    eh = float(ratings.get(home, 1465.0))
    ea = float(ratings.get(away, 1465.0))
    fast_r = rich.get("fast_ratings") or {}
    home_elo_m = rich.get("home_elo") or {}
    away_elo_m = rich.get("away_elo") or {}
    sot_a = rich.get("sot_atk") or {}
    sot_d = rich.get("sot_def") or {}
    sh_a = rich.get("sh_atk") or {}
    sh_d = rich.get("sh_def") or {}
    cor_a = rich.get("cor_atk") or {}
    cor_d = rich.get("cor_def") or {}
    last_dt_m = rich.get("last_dt") or {}
    draw_m = rich.get("draw_ewma") or {}
    lg_hfa = (rich.get("lg_hfa") or {}).get(league, config.ELO["hfa"])
    sot_net = ((sot_a.get(home, 0.0) - sot_d.get(away, 0.0))
               - (sot_a.get(away, 0.0) - sot_d.get(home, 0.0))) / 3.0
    shots_net = ((sh_a.get(home, 0.0) - sh_d.get(away, 0.0))
                 - (sh_a.get(away, 0.0) - sh_d.get(home, 0.0)))
    cor_net = ((cor_a.get(home, 0.0) - cor_d.get(away, 0.0))
               - (cor_a.get(away, 0.0) - cor_d.get(home, 0.0)))
    shot_dom_v = shots_net / 10.0 + 0.5 * (cor_net / 5.0)
    ha_elo_v = (float(home_elo_m.get(home, 1500.0)) - float(away_elo_m.get(away, 1500.0))) / 100.0
    if day is not None:
        day0 = pd.Timestamp(day).normalize()
        lh_any = last_dt_m.get(home)
        u_h = ucl.latest_ucl_before(home, day0)
        if u_h is not None and (lh_any is None or u_h > lh_any):
            lh_any = u_h
        la_any = last_dt_m.get(away)
        u_a = ucl.latest_ucl_before(away, day0)
        if u_a is not None and (la_any is None or u_a > la_any):
            la_any = u_a
        rh_d = min(14.0, float((day0 - lh_any).days)) if lh_any is not None else 7.0
        ra_d = min(14.0, float((day0 - la_any).days)) if la_any is not None else 7.0
        rest_v = float(np.log1p(max(1.0, rh_d)) - np.log1p(max(1.0, ra_d)))
    else:
        rest_v = 0.0
    draw_v = 0.5 * (float(draw_m.get(home, 0.25)) + float(draw_m.get(away, 0.25))) - 0.25
    vr = pre_match_value_ratio(home, away, day) if day is not None else 0.0

    elo_df = pd.DataFrame([{
        "elo_h": eh,
        "elo_a": ea,
        "elof_h": float(fast_r.get(home, eh)),
        "elof_a": float(fast_r.get(away, ea)),
        "hfa_lg": float(lg_hfa),
        "sot_diff": float(sot_net),
        "value_ratio": float(vr),
        "shot_dom": float(shot_dom_v),
        "ha_elo_diff": float(ha_elo_v),
        "rest_diff": float(rest_v),
        "draw_prop": float(draw_v),
    }])
    p_elo = bundle["elo"].predict_df(elo_df)[0]
    # 临场净伤停差（net = h_pen - a_pen）同步温和修正 EloLogit 胜负对数比，避免伤停信息在 1X2 阶段断层
    if abs(net) > 0.005:
        shift = float(np.clip(-1.6 * net, -0.25, 0.25))
        lp_e = np.log(np.clip(p_elo, 1e-5, 1.0))
        lp_e[0] += shift
        lp_e[2] -= shift
        lp_e -= lp_e.max()
        q_e = np.exp(lp_e)
        p_elo = q_e / q_e.sum()

    pred["probs_pois"] = pred["probs"].copy()
    pred["probs_elo"] = p_elo
    # 实测 5,804 场样本外最优纯统计融合：85% 升级版多维 EloLogit + 15% 复合 Dixon-Coles（53.33% / Brier 0.58008）
    pred["probs"] = blend_log_odds(p_elo, pred["probs_pois"], w1=0.85)
    return pred


def _predict(fixture, models: dict, ratings: dict) -> dict | None:
    return predict_fixture(fixture.league, fixture.home, fixture.away,
                           models, ratings, day=pd.Timestamp(fixture.date))


# --------------------------------------------------------------------------- #
# 每日报告
# --------------------------------------------------------------------------- #
def build_report(df: pd.DataFrame, fixtures: pd.DataFrame,
                 report_date: pd.Timestamp, out_dir: Path | None = None,
                 save_predictions: bool = True) -> Path:
    out_dir = out_dir or config.REPORTS
    out_dir.mkdir(parents=True, exist_ok=True)

    has_result = "hg" in fixtures.columns
    leagues = sorted(fixtures["league"].unique())
    models, ratings = fit_league_models(df, report_date, leagues)

    rows = []
    for r in fixtures.itertuples(index=False):
        pred = _predict(r, models, ratings)
        if pred is None:
            rows.append({"fixture": r, "ok": False, "reason": "该联赛历史样本不足"})
        else:
            rows.append({"fixture": r, "ok": True, "pred": pred,
                         "model": models[r.league]["poisson"]})

    ok_rows = [r for r in rows if r["ok"]]
    head = f"# {report_date:%Y-%m-%d} 赛事分析日报"
    lines: list[str] = [head, ""]
    tag = "　（历史重放 · 含赛果）" if has_result else ""
    lines.append(f"生成时间：{dt.datetime.now():%Y-%m-%d %H:%M} (Asia/Shanghai)　|　"
                 f"模型：Dixon-Coles 泊松 + Elo 各半融合　|　赛程 {len(fixtures)} 场{tag}")
    lines.append("")
    lines.append(DISCLAIMER)
    lines.append("")

    if ok_rows:
        lines.append("## 一、概览")
        lines.append("")
        def kickoff(r) -> str:
            t = str(getattr(r["fixture"], "time", "") or "")
            if t.lower() in ("", "nan", "none"):
                return ""
            return beijing_full(pd.Timestamp(r["fixture"].date).date(), t)

        has_time = any(kickoff(r) for r in ok_rows)
        if has_time:
            lines.append("| 联赛 | 北京时间 | 对阵 | 主胜 | 平 | 客胜 | 模型倾向 | 最可能比分 |")
            lines.append("|---|---|---|---:|---:|---:|---|---|")
        else:
            lines.append("| 联赛 | 对阵 | 主胜 | 平 | 客胜 | 模型倾向 | 最可能比分 |")
            lines.append("|---|---|---:|---:|---:|---|---|")
        for r in ok_rows:
            f, p = r["fixture"], r["pred"]
            probs = p["probs"]
            pick = config.ORDER_CN[int(np.argmax(probs))]
            league = config.LEAGUES.get(f.league, f.league)
            match = f"{cn(f.home)} vs {cn(f.away)}"
            tail = (f"{_pct(probs[0])} | {_pct(probs[1])} | {_pct(probs[2])} | "
                    f"{pick} | {p['top_scores'][0][0]} |")
            if has_time:
                lines.append(f"| {league} | {kickoff(r) or '—'} | {match} | {tail}")
            else:
                lines.append(f"| {league} | {match} | {tail}")
        lines.append("")

        if has_result:
            hits = 0
            for r in ok_rows:
                f = r["fixture"]
                if pd.notna(getattr(f, "hg", np.nan)):
                    hg, ag = int(f.hg), int(f.ag)
                    truth = 0 if hg > ag else (1 if hg == ag else 2)
                    hits += int(np.argmax(r["pred"]["probs"]) == truth)
            lines.append(f"**当日复盘**：{len(ok_rows)} 场中，模型倾向命中 **{hits}** 场"
                         f"（{hits/len(ok_rows):.1%}）。单日样本量太小，命中率不具统计意义。")
            lines.append("")

    lines.append("## 二、逐场分析")
    lines.append("")
    for r in rows:
        f = r["fixture"]
        lg_name = config.LEAGUES.get(f.league, f.league)
        lines.append(f"### {cn(f.home)} vs {cn(f.away)} · {lg_name}")
        lines.append("")
        t = str(getattr(f, "time", "") or "")
        if t and t.lower() not in ("nan", "none"):
            bj = beijing_full(pd.Timestamp(f.date).date(), t)
            if bj:
                lines.append(f"开赛时间：{bj}（北京时间）")
                lines.append("")
        if not r["ok"]:
            lines.append(f"- 未覆盖：{r['reason']}")
            lines.append("")
            continue

        p, model = r["pred"], r["model"]
        probs = p["probs"]
        lines.append(f"- **1X2**：主胜 **{_pct(probs[0])}** ／ 平 {_pct(probs[1])} ／ "
                     f"客胜 {_pct(probs[2])}")
        lines.append(f"- **预期进球**：{p['lambda_home']:.2f} - {p['lambda_away']:.2f}"
                     f"（合计 {p['exp_total']:.2f}）")
        lines.append(f"- **大小球**：大 2.5 球 {_pct(p['over25'])} ／ 双方进球 {_pct(p['btts'])}")
        scores = "、".join(f"{s} ({_pct(pr)})" for s, pr in p["top_scores"])
        lines.append(f"- **最可能比分**：{scores}")

        hs = model.strength_row(f.home)
        as_ = model.strength_row(f.away)
        lines.append(
            f"- **实力**（近三季 {hs['n_teams']} 队中排名）：{cn(f.home)} 攻击力 {hs['attack']:+.2f}（第 "
            f"{hs['attack_rank']}）、防守 {hs['defense']:+.2f}（第 {hs['defense_rank']}）；"
            f"{cn(f.away)} 攻击力 {as_['attack']:+.2f}（第 {as_['attack_rank']}）、"
            f"防守 {as_['defense']:+.2f}（第 {as_['defense_rank']}）"
        )
        lines.append(f"- **近况**：{cn(f.home)} 近5场 {recent_form(df, f.home, report_date)}；"
                     f"{cn(f.away)} 近5场 {recent_form(df, f.away, report_date)}")

        if np.argmax(p["probs_pois"]) != np.argmax(p["probs_elo"]):
            lines.append(
                f"- **模型分歧**：泊松倾向{config.ORDER_CN[int(np.argmax(p['probs_pois']))]}，"
                f"Elo 倾向{config.ORDER_CN[int(np.argmax(p['probs_elo']))]}，分歧场次不确定性更高"
            )

        inj = p.get("inj") or {}
        if inj.get("home") or inj.get("away"):
            parts = []
            for label, team_en, det, pen in (
                (cn(f.home), f.home, inj.get("home") or [], inj.get("home_penalty") or 0.0),
                (cn(f.away), f.away, inj.get("away") or [], inj.get("away_penalty") or 0.0),
            ):
                if not det:
                    continue
                names = "、".join(
                    f"{cn_player(d['player'], team_en)}（{'缺阵' if d['status'] == 'out' else '存疑'}）"
                    for d in det)
                parts.append(f"{label}：{names}，预计 -{pen*100:.1f}%")
            if parts:
                lines.append("- **伤停**：" + "；".join(parts))

        if has_result and pd.notna(getattr(f, "hg", np.nan)):
            hg, ag = int(f.hg), int(f.ag)
            truth = 0 if hg > ag else (1 if hg == ag else 2)
            hit = int(np.argmax(probs)) == truth
            lines.append(f"- **实际结果**：{hg}-{ag} ／ 倾向{'命中 ✅' if hit else '未命中 ❌'}")
        lines.append("")

    lines.append("## 三、模型说明")
    lines.append("")
    lines.append("- 概率 = 泊松模型与 Elo 各半融合。泊松部分：进球服从双变量泊松，"
                 "含 Dixon-Coles 低比分相关修正，攻防强度用时间衰减（半衰期 365 天）MLE 估计并加 L2 正则。")
    lines.append("- 预期进球、大小球、比分分布均来自泊松部分；Elo 部分只修正 1X2 概率。")
    lines.append("- 回测口径为逐月重训、只用当日之前的数据，指标见 `reports/backtest_summary.md`。")
    lines.append("- 含平局的 1X2 预测天然困难；任何单日命中率都不具统计意义。")
    lines.append("")

    path = out_dir / f"{report_date:%Y-%m-%d}.md"
    path.write_text("\n".join(lines), encoding="utf-8")

    if save_predictions:
        _save_predictions(rows, report_date)
    return path


def _save_predictions(rows: list[dict], report_date: pd.Timestamp) -> None:
    d = config.STATE / "daily"
    d.mkdir(parents=True, exist_ok=True)
    payload = []
    for r in rows:
        f = r["fixture"]
        item = {"league": f.league, "home": f.home, "away": f.away,
                "date": str(pd.Timestamp(f.date).date()), "ok": bool(r["ok"])}
        if r["ok"]:
            item["probs"] = [float(x) for x in r["pred"]["probs"]]
            item["top_score"] = r["pred"]["top_scores"][0][0]
        payload.append(item)
    path = d / f"{report_date:%Y-%m-%d}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
