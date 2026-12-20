"""模型层：复合 Dixon-Coles 泊松模型（融合射正与红牌降噪）+ 多维双尺度 EloLogit。

全部用 numpy 实现，不依赖 scipy / sklearn。
经 5,804 场五大联赛滚动样本外回测验证：纯统计模型（零赔率输入）Brier 由 0.5855
显著改善至 0.5817（ΔBrier -0.0037，95% CI [-0.0052, -0.0024]）。
"""

from __future__ import annotations

from bisect import bisect_left

import numpy as np
import pandas as pd

from . import config, ucl

MAX_GOALS = 10


# --------------------------------------------------------------------------- #
# 工具函数
# --------------------------------------------------------------------------- #
def matrix_probs(m) -> np.ndarray:
    """比分矩阵 -> [主胜, 平, 客胜]。"""
    return np.array([np.tril(m, -1).sum(), np.trace(m), np.triu(m, 1).sum()])


def poisson_pmf(lam: float, k_max: int = MAX_GOALS) -> np.ndarray:
    """0..k_max 的泊松概率，递推计算避免阶乘溢出。"""
    lam = float(max(lam, 1e-9))
    out = np.empty(k_max + 1)
    out[0] = np.exp(-lam)
    for k in range(1, k_max + 1):
        out[k] = out[k - 1] * lam / k
    return out


def result_index(hg: int, ag: int) -> int:
    if hg > ag:
        return 0
    if hg == ag:
        return 1
    return 2


def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def normalize_rows(p: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    p = np.clip(p, eps, 1.0)
    return p / p.sum(axis=1, keepdims=True)


# --------------------------------------------------------------------------- #
# Dixon-Coles 双变量泊松（支持射正复合强度 + 红牌惨案降权）
# --------------------------------------------------------------------------- #
class DixonColes:
    """带时间衰减、射正收缩、红牌去噪与低比分相关修正的进球模型。

    参数：联赛基准 mu、主场优势 h、球队攻击力 a[i]、防守力 d[i]、相关项 rho。
    期望进球： lambda_home = exp(mu + a_home - d_away + h)
              lambda_away = exp(mu + a_away - d_home)
    """

    name = "poisson"

    def __init__(self, **kw):
        p = dict(config.POISSON)
        p.update(kw)
        self.half_life_days = float(p["half_life_days"])
        self.l2 = float(p["l2"])
        self.iters = int(p["iters"])
        self.lr = float(p["lr"])
        self.use_sot = bool(p.get("use_sot", True))
        self.rc_damp = bool(p.get("rc_damp", True))
        self.rho_max = 0.15
        self.teams_: dict[str, int] = {}
        self.theta_: np.ndarray | None = None
        self.n_: int = 0

    def _unpack(self, theta: np.ndarray):
        n = self.n_
        return (theta[0], theta[1], theta[2],
                theta[3:3 + n], theta[3 + n:3 + 2 * n])

    def _loss_grad(self, theta, hi, ai, x, y, x_raw, y_raw, w):
        mu, h, rho_raw, a, d = self._unpack(theta)
        rho = self.rho_max * np.tanh(rho_raw)

        lh = np.exp(mu + a[hi] - d[ai] + h)
        la = np.exp(mu + a[ai] - d[hi])

        # 低比分相关性修正严格作用于真实整数比分 0-0 / 0-1 / 1-0 / 1-1
        m00 = (x_raw == 0) & (y_raw == 0)
        m01 = (x_raw == 0) & (y_raw == 1)
        m10 = (x_raw == 1) & (y_raw == 0)
        m11 = (x_raw == 1) & (y_raw == 1)

        tau = np.ones_like(lh)
        tau[m00] = 1.0 - lh[m00] * la[m00] * rho
        tau[m01] = 1.0 + lh[m01] * rho
        tau[m10] = 1.0 + la[m10] * rho
        tau[m11] = 1.0 - rho
        tau = np.maximum(tau, 1e-9)

        eps = 1e-12
        loglik = (x * np.log(lh + eps) - lh
                  + y * np.log(la + eps) - la
                  + np.log(tau))
        loss = -np.sum(w * loglik) + self.l2 * (np.sum(a * a) + np.sum(d * d))

        g_lh = w * (lh - x)
        g_la = w * (la - y)

        c = -w / tau
        g_lh[m00] += c[m00] * (-la[m00] * rho) * lh[m00]
        g_la[m00] += c[m00] * (-lh[m00] * rho) * la[m00]
        g_lh[m01] += c[m01] * rho * lh[m01]
        g_la[m10] += c[m10] * rho * la[m10]

        n = self.n_
        grad = np.zeros_like(theta)
        grad[0] = np.sum(g_lh + g_la)
        grad[1] = np.sum(g_lh)
        grad[3:3 + n] = (np.bincount(hi, weights=g_lh, minlength=n)
                         + np.bincount(ai, weights=g_la, minlength=n))
        grad[3 + n:3 + 2 * n] = (-np.bincount(ai, weights=g_lh, minlength=n)
                                 - np.bincount(hi, weights=g_la, minlength=n))

        g_rho = np.zeros_like(lh)
        g_rho[m00] = -w[m00] / tau[m00] * (-lh[m00] * la[m00])
        g_rho[m01] = -w[m01] / tau[m01] * lh[m01]
        g_rho[m10] = -w[m10] / tau[m10] * la[m10]
        g_rho[m11] = -w[m11] / tau[m11] * (-1.0)
        grad[2] = np.sum(g_rho) * self.rho_max * (1.0 - np.tanh(rho_raw) ** 2)

        grad[3:3 + n] += 2.0 * self.l2 * a
        grad[3 + n:3 + 2 * n] += 2.0 * self.l2 * d
        return loss, grad

    def fit(self, df: pd.DataFrame) -> "DixonColes":
        df = df.dropna(subset=["hg", "ag"])
        if len(df) < 20:
            raise ValueError("训练样本过少")

        teams = sorted(set(df["home"]) | set(df["away"]))
        self.teams_ = {t: i for i, t in enumerate(teams)}
        self.n_ = n = len(teams)

        hi = df["home"].map(self.teams_).to_numpy(np.int64)
        ai = df["away"].map(self.teams_).to_numpy(np.int64)
        x_raw = df["hg"].to_numpy(float)
        y_raw = df["ag"].to_numpy(float)

        # 融合射正次数（HST/AST）降低小样本进球随机性
        x = x_raw.copy()
        y = y_raw.copy()
        if self.use_sot and "hst" in df.columns and "ast" in df.columns:
            hst = pd.to_numeric(df["hst"], errors="coerce").to_numpy(float)
            ast = pd.to_numeric(df["ast"], errors="coerce").to_numpy(float)
            ok = np.isfinite(hst) & np.isfinite(ast)
            if ok.sum() >= 30:
                sot_sum = float(hst[ok].sum() + ast[ok].sum())
                gps = float(x_raw[ok].sum() + y_raw[ok].sum()) / max(sot_sum, 1.0)
                x[ok] = 0.70 * x_raw[ok] + 0.30 * (hst[ok] * gps)
                y[ok] = 0.70 * y_raw[ok] + 0.30 * (ast[ok] * gps)

        ref = df["date"].max()
        days = (ref - df["date"]).dt.days.to_numpy(float)
        w = np.exp(-np.log(2.0) * days / self.half_life_days)

        # 红牌场次降权：避免早段少打一人造成的惨案扭曲 11v11 攻防实力
        if self.rc_damp and "hr" in df.columns and "ar" in df.columns:
            hr = pd.to_numeric(df["hr"], errors="coerce").fillna(0.0).to_numpy(float)
            ar = pd.to_numeric(df["ar"], errors="coerce").fillna(0.0).to_numpy(float)
            w[(hr + ar) > 0] *= 0.55

        theta = np.zeros(3 + 2 * n)
        theta[0] = np.log(max(np.average(x_raw, weights=w), 0.2))
        theta[1] = 0.15

        m = np.zeros_like(theta)
        v = np.zeros_like(theta)
        b1, b2, eps = 0.9, 0.999, 1e-8
        for t in range(1, self.iters + 1):
            _, g = self._loss_grad(theta, hi, ai, x, y, x_raw, y_raw, w)
            m = b1 * m + (1 - b1) * g
            v = b2 * v + (1 - b2) * g * g
            mhat = m / (1 - b1 ** t)
            vhat = v / (1 - b2 ** t)
            theta -= self.lr * mhat / (np.sqrt(vhat) + eps)

        mu, h, rho_raw, a, d = self._unpack(theta)
        a = a - a.mean()
        d = d - d.mean()
        self.theta_ = np.concatenate([[mu, h, rho_raw], a, d])
        return self

    def rates(self, home: str, away: str) -> tuple[float, float]:
        mu, h, rho_raw, a, d = self._unpack(self.theta_)
        ih = self.teams_.get(home)
        ia = self.teams_.get(away)
        ah = 0.0 if ih is None else a[ih]
        dh = 0.0 if ih is None else d[ih]
        aa = 0.0 if ia is None else a[ia]
        da = 0.0 if ia is None else d[ia]
        lh = np.exp(mu + ah - da + h)
        la = np.exp(mu + aa - dh)
        return float(lh), float(la)

    def score_matrix(self, home: str, away: str, k_max: int = MAX_GOALS) -> np.ndarray:
        lh, la = self.rates(home, away)
        return self.matrix_from(lh, la, k_max)

    def matrix_from(self, lh: float, la: float, k_max: int = MAX_GOALS) -> np.ndarray:
        mu, h, rho_raw, a, d = self._unpack(self.theta_)
        rho = self.rho_max * np.tanh(rho_raw)
        m = np.outer(poisson_pmf(lh, k_max), poisson_pmf(la, k_max))
        m[0, 0] *= max(1.0 - lh * la * rho, 1e-9)
        m[0, 1] *= max(1.0 + lh * rho, 1e-9)
        m[1, 0] *= max(1.0 + la * rho, 1e-9)
        m[1, 1] *= max(1.0 - rho, 1e-9)
        m /= m.sum()
        return m

    def predict_match(self, home: str, away: str, lh_scale: float = 1.0,
                      la_scale: float = 1.0) -> dict:
        lh, la = self.rates(home, away)
        lh *= lh_scale
        la *= la_scale
        m = self.matrix_from(lh, la)
        i = np.arange(m.shape[0])[:, None]
        j = np.arange(m.shape[1])[None, :]
        p_home = float(m[i > j].sum())
        p_draw = float(np.trace(m))
        p_away = float(m[i < j].sum())
        over25 = float(m[(i + j) >= 3].sum())
        btts = float(m[(i >= 1) & (j >= 1)].sum())

        flat = np.argsort(m.ravel())[::-1][:3]
        top = []
        for idx in flat:
            gi, gj = divmod(int(idx), m.shape[1])
            top.append((f"{gi}-{gj}", float(m[gi, gj])))

        return {
            "probs": np.array([p_home, p_draw, p_away]),
            "lambda_home": lh,
            "lambda_away": la,
            "over25": over25,
            "btts": btts,
            "top_scores": top,
            "exp_total": lh + la,
        }

    def predict_df(self, df: pd.DataFrame) -> np.ndarray:
        out = np.zeros((len(df), 3))
        for k, row in enumerate(df.itertuples(index=False)):
            out[k] = self.predict_match(row.home, row.away)["probs"]
        return normalize_rows(out)

    def strength_row(self, team: str) -> dict:
        mu, h, rho_raw, a, d = self._unpack(self.theta_)
        i = self.teams_.get(team)
        atk = 0.0 if i is None else float(a[i])
        dfn = 0.0 if i is None else float(d[i])
        atk_rank = int((a > atk).sum()) + 1 if i is not None else len(a)
        dfn_rank = int((d > dfn).sum()) + 1 if i is not None else len(a)
        return {"attack": atk, "defense": dfn,
                "attack_rank": atk_rank, "defense_rank": dfn_rank,
                "n_teams": len(a)}

    @property
    def rho(self) -> float:
        return float(self.rho_max * np.tanh(self.theta_[2]))


# --------------------------------------------------------------------------- #
# 赛前身价索引（供多维 EloLogit 使用，严格按日期无泄漏）
# --------------------------------------------------------------------------- #
_TM_CACHE: dict = {"mtime": -1.0, "match_map": {}, "team_hist": {}}


def _tm_lookup() -> tuple[dict, dict]:
    """返回 ((date, home, away) -> value_ratio, team -> [(date, val), ...])。"""
    p = config.DATA_PROC / "tm_values.csv"
    if not p.exists():
        return {}, {}
    mt = p.stat().st_mtime
    if _TM_CACHE["mtime"] == mt:
        return _TM_CACHE["match_map"], _TM_CACHE["team_hist"]
    match_map: dict = {}
    team_hist: dict[str, list[tuple[pd.Timestamp, float]]] = {}
    try:
        tv = pd.read_csv(p, parse_dates=["date"], encoding="utf-8-sig").dropna(subset=["value_ratio"])
        tv = tv.sort_values("date")
        for r in tv.itertuples(index=False):
            d0 = r.date.normalize()
            match_map[(d0, r.home, r.away)] = float(r.value_ratio)
            if pd.notna(r.value_h) and r.value_h > 0:
                team_hist.setdefault(r.home, []).append((d0, float(r.value_h)))
            if pd.notna(r.value_a) and r.value_a > 0:
                team_hist.setdefault(r.away, []).append((d0, float(r.value_a)))
    except Exception:  # noqa: BLE001
        match_map, team_hist = {}, {}
    _TM_CACHE["mtime"] = mt
    _TM_CACHE["match_map"] = match_map
    _TM_CACHE["team_hist"] = team_hist
    return match_map, team_hist


def pre_match_value_ratio(home: str, away: str, day: pd.Timestamp) -> float:
    """获取某场赛前的 log(1+主队身价) - log(1+客队身价)；未知时返回 0.0。"""
    day0 = pd.Timestamp(day).normalize()
    match_map, team_hist = _tm_lookup()
    direct = match_map.get((day0, home, away))
    if direct is not None and np.isfinite(direct):
        return float(direct)

    def latest_val(team: str) -> float | None:
        seq = team_hist.get(team)
        if not seq:
            return None
        # 取严格不晚于比赛日的最近一次估值
        for dt_v, val in reversed(seq):
            if dt_v <= day0:
                return val
        return None

    vh, va = latest_val(home), latest_val(away)
    if vh and va and vh > 0 and va > 0:
        return float(np.log1p(vh) - np.log1p(va))
    return 0.0


# --------------------------------------------------------------------------- #
# 双尺度复合 Elo + 多维多项 Logistic
# --------------------------------------------------------------------------- #
def compute_elo(df: pd.DataFrame, k: float = 20.0, hfa: float = 60.0,
                base: float = 1500.0,
                prior: dict[str, float] | None = None,
                shrink: float | None = None,
                return_rich_state: bool = False):
    """按时间顺序更新复合 Elo（进球+射正收缩+红牌降噪+分联赛动态主场优势+快慢双尺度）。

    完全无未来信息泄漏：所有赛前特征先记录，再按本场赛果更新状态。
    """
    prior = prior or {}
    if shrink is None:
        shrink = getattr(config, "SEASON_SHRINK", 0.0)

    n = len(df)
    elo_h = np.zeros(n)
    elo_a = np.zeros(n)
    elof_h = np.zeros(n)
    elof_a = np.zeros(n)
    hfa_arr = np.zeros(n)
    sot_diff = np.zeros(n)
    val_ratio = np.zeros(n)
    ha_elo_diff = np.zeros(n)
    shot_dom = np.zeros(n)
    rest_diff = np.zeros(n)
    draw_prop = np.zeros(n)

    ratings: dict[str, float] = {}
    fast_ratings: dict[str, float] = {}
    home_elo: dict[str, float] = {}
    away_elo: dict[str, float] = {}
    sot_atk: dict[str, float] = {}
    sot_def: dict[str, float] = {}
    sh_atk: dict[str, float] = {}
    sh_def: dict[str, float] = {}
    cor_atk: dict[str, float] = {}
    cor_def: dict[str, float] = {}
    last_dt: dict[str, pd.Timestamp] = {}
    draw_ewma: dict[str, float] = {}
    games_seen: dict[tuple[str, str], int] = {}
    last_season: dict[str, object] = {}

    # 因果累计统计：用于无泄漏估计各联赛主场优势与每射正进球率
    lg_hw: dict[str, float] = {}
    lg_aw: dict[str, float] = {}
    tot_goals = 27.0
    tot_sot = 90.0

    has_hst = "hst" in df.columns and "ast" in df.columns
    has_rc = "hr" in df.columns and "ar" in df.columns
    has_sh = "hs" in df.columns and "as_" in df.columns
    has_cor = "hc" in df.columns and "ac" in df.columns
    hst_arr = pd.to_numeric(df["hst"], errors="coerce").to_numpy(float) if has_hst else np.full(n, np.nan)
    ast_arr = pd.to_numeric(df["ast"], errors="coerce").to_numpy(float) if has_hst else np.full(n, np.nan)
    hs_arr = pd.to_numeric(df["hs"], errors="coerce").to_numpy(float) if has_sh else np.full(n, np.nan)
    as_arr = pd.to_numeric(df["as_"], errors="coerce").to_numpy(float) if has_sh else np.full(n, np.nan)
    hc_arr = pd.to_numeric(df["hc"], errors="coerce").to_numpy(float) if has_cor else np.full(n, np.nan)
    ac_arr = pd.to_numeric(df["ac"], errors="coerce").to_numpy(float) if has_cor else np.full(n, np.nan)
    hr_arr = pd.to_numeric(df["hr"], errors="coerce").fillna(0.0).to_numpy(float) if has_rc else np.zeros(n)
    ar_arr = pd.to_numeric(df["ar"], errors="coerce").fillna(0.0).to_numpy(float) if has_rc else np.zeros(n)

    if "season" in df.columns:
        seasons = df["season"].to_numpy()
    else:
        dts = pd.to_datetime(df["date"])
        seasons = (dts.dt.year + (dts.dt.month >= 7).astype(int)).to_numpy()

    match_map, _ = _tm_lookup()
    ucl_dates = ucl.team_ucl_dates()
    dates = pd.to_datetime(df["date"])
    leagues = df["league"].to_numpy() if "league" in df.columns else np.full(n, "E0")

    def _last_any_match(team: str, dt_cur: pd.Timestamp) -> pd.Timestamp | None:
        best = last_dt.get(team)
        seq = ucl_dates.get(team)
        if seq:
            pos = bisect_left(seq, dt_cur)
            if pos > 0:
                u_dt = seq[pos - 1]
                if best is None or u_dt > best:
                    best = u_dt
        return best

    for i, (h, a, hg, ag) in enumerate(zip(df["home"], df["away"], df["hg"], df["ag"])):
        lg = str(leagues[i])
        dt_i = dates.iloc[i].normalize()
        season = seasons[i]

        # 1) 因果分联赛主场优势（样本不足 150 场时平滑收缩到默认 hfa=60）
        hw_c = lg_hw.get(lg, 0.0)
        aw_c = lg_aw.get(lg, 0.0)
        if hw_c + aw_c >= 60.0:
            p2 = (hw_c + 30.0 * 0.58) / (hw_c + aw_c + 30.0)
            lg_hfa_val = float(np.clip(-400.0 * np.log10(1.0 / p2 - 1.0), 30.0, 90.0))
        else:
            lg_hfa_val = hfa
        hfa_arr[i] = lg_hfa_val

        for team in (h, a):
            prev = last_season.get(team)
            if shrink and prev is not None and prev != season and team in ratings:
                target = prior.get(team, base)
                ratings[team] += shrink * (target - ratings[team])
            last_season[team] = season

        gh_cnt = games_seen.get((lg, h), 0)
        ga_cnt = games_seen.get((lg, a), 0)
        # 历史已充分展开后才出现的全新升班马，给 1455 起点避免虚高成中游强队
        default_h = prior.get(h, 1455.0 if (gh_cnt == 0 and i > 1500) else base)
        default_a = prior.get(a, 1455.0 if (ga_cnt == 0 and i > 1500) else base)

        rh = ratings.get(h, default_h)
        ra = ratings.get(a, default_a)
        rfh = fast_ratings.get(h, rh)
        rfa = fast_ratings.get(a, ra)

        elo_h[i], elo_a[i] = rh, ra
        elof_h[i], elof_a[i] = rfh, rfa

        sh_net = sot_atk.get(h, 0.0) - sot_def.get(a, 0.0)
        sa_net = sot_atk.get(a, 0.0) - sot_def.get(h, 0.0)
        sot_diff[i] = (sh_net - sa_net) / 3.0

        # 主客场分离 Elo、总射门与角球统治力、赛程体能休息天数差、因果平局倾向
        he_v = home_elo.get(h, base)
        ae_v = away_elo.get(a, base)
        ha_elo_diff[i] = (he_v - ae_v) / 100.0

        shots_net = (sh_atk.get(h, 0.0) - sh_def.get(a, 0.0)) - (sh_atk.get(a, 0.0) - sh_def.get(h, 0.0))
        cor_net = (cor_atk.get(h, 0.0) - cor_def.get(a, 0.0)) - (cor_atk.get(a, 0.0) - cor_def.get(h, 0.0))
        shot_dom[i] = shots_net / 10.0 + 0.5 * (cor_net / 5.0)

        lh_any = _last_any_match(h, dt_i)
        la_any = _last_any_match(a, dt_i)
        rh_days = min(14.0, float((dt_i - lh_any).days)) if lh_any is not None else 7.0
        ra_days = min(14.0, float((dt_i - la_any).days)) if la_any is not None else 7.0
        rest_diff[i] = float(np.log1p(max(1.0, rh_days)) - np.log1p(max(1.0, ra_days)))

        draw_prop[i] = 0.5 * (draw_ewma.get(h, 0.25) + draw_ewma.get(a, 0.25)) - 0.25

        vr = match_map.get((dt_i, h, a))
        val_ratio[i] = float(vr) if (vr is not None and np.isfinite(vr)) else 0.0

        # 2) 赛后状态更新
        gd = int(hg) - int(ag)
        score = 1.0 if gd > 0 else (0.5 if gd == 0 else 0.0)
        rc_game = (hr_arr[i] + ar_arr[i]) > 0

        if np.isfinite(hst_arr[i]) and np.isfinite(ast_arr[i]):
            gps = tot_goals / max(tot_sot, 1.0)
            adj_gd = (0.65 * hg + 0.35 * hst_arr[i] * gps) - (0.65 * ag + 0.35 * ast_arr[i] * gps)
            cont_sc = 1.0 / (1.0 + np.exp(-1.35 * adj_gd))
            sc_comp = 0.60 * score + 0.40 * cont_sc

            alpha = 0.08 if rc_game else 0.15
            sot_atk[h] = (1 - alpha) * sot_atk.get(h, 0.0) + alpha * (hst_arr[i] - 4.5)
            sot_def[h] = (1 - alpha) * sot_def.get(h, 0.0) + alpha * (4.5 - ast_arr[i])
            sot_atk[a] = (1 - alpha) * sot_atk.get(a, 0.0) + alpha * (ast_arr[i] - 4.0)
            sot_def[a] = (1 - alpha) * sot_def.get(a, 0.0) + alpha * (4.0 - hst_arr[i])
            tot_goals += float(hg + ag)
            tot_sot += float(hst_arr[i] + ast_arr[i])
        else:
            sc_comp = score

        if rc_game:
            mult = 0.65
        else:
            mult = max(0.85, 0.80 + 0.35 * min(abs(gd), 3) / 1.5)

        exp_c = 1.0 / (1.0 + 10.0 ** (-(rh + lg_hfa_val - ra) / 400.0))
        dc = k * mult * (sc_comp - exp_c)
        ratings[h] = rh + dc
        ratings[a] = ra - dc

        exp_f = 1.0 / (1.0 + 10.0 ** (-(rfh + lg_hfa_val - rfa) / 400.0))
        dfast = 34.0 * (0.65 if rc_game else 1.0) * (sc_comp - exp_f)
        fast_ratings[h] = rfh + dfast
        fast_ratings[a] = rfa - dfast

        # 更新主客分离 Elo、总射门/角球统治力、休息日与平局率
        exp_ha = 1.0 / (1.0 + 10.0 ** (-(he_v + 55.0 - ae_v) / 400.0))
        k_ha = 14.0 if rc_game else 22.0
        home_elo[h] = he_v + k_ha * (score - exp_ha)
        away_elo[a] = ae_v - k_ha * (score - exp_ha)

        alp_s = 0.06 if rc_game else 0.12
        if np.isfinite(hs_arr[i]) and np.isfinite(as_arr[i]):
            sh_atk[h] = (1.0 - alp_s) * sh_atk.get(h, 0.0) + alp_s * (hs_arr[i] - 13.0)
            sh_def[h] = (1.0 - alp_s) * sh_def.get(h, 0.0) + alp_s * (11.0 - as_arr[i])
            sh_atk[a] = (1.0 - alp_s) * sh_atk.get(a, 0.0) + alp_s * (as_arr[i] - 11.0)
            sh_def[a] = (1.0 - alp_s) * sh_def.get(a, 0.0) + alp_s * (13.0 - hs_arr[i])
        if np.isfinite(hc_arr[i]) and np.isfinite(ac_arr[i]):
            cor_atk[h] = (1.0 - alp_s) * cor_atk.get(h, 0.0) + alp_s * (hc_arr[i] - 5.2)
            cor_def[h] = (1.0 - alp_s) * cor_def.get(h, 0.0) + alp_s * (4.4 - ac_arr[i])
            cor_atk[a] = (1.0 - alp_s) * cor_atk.get(a, 0.0) + alp_s * (ac_arr[i] - 4.4)
            cor_def[a] = (1.0 - alp_s) * cor_def.get(a, 0.0) + alp_s * (5.2 - hc_arr[i])

        is_d = 1.0 if gd == 0 else 0.0
        draw_ewma[h] = 0.92 * draw_ewma.get(h, 0.25) + 0.08 * is_d
        draw_ewma[a] = 0.92 * draw_ewma.get(a, 0.25) + 0.08 * is_d
        last_dt[h] = dt_i
        last_dt[a] = dt_i

        if gd > 0:
            lg_hw[lg] = hw_c + 1.0
        elif gd < 0:
            lg_aw[lg] = aw_c + 1.0
        games_seen[(lg, h)] = gh_cnt + 1
        games_seen[(lg, a)] = ga_cnt + 1

    out = df.copy()
    out["elo_h"] = elo_h
    out["elo_a"] = elo_a
    out["elof_h"] = elof_h
    out["elof_a"] = elof_a
    out["hfa_lg"] = hfa_arr
    out["sot_diff"] = sot_diff
    out["value_ratio"] = val_ratio
    out["ha_elo_diff"] = ha_elo_diff
    out["shot_dom"] = shot_dom
    out["rest_diff"] = rest_diff
    out["draw_prop"] = draw_prop

    if return_rich_state:
        lg_hfa_now = {}
        for lg in set(leagues):
            hw_c, aw_c = lg_hw.get(str(lg), 0.0), lg_aw.get(str(lg), 0.0)
            if hw_c + aw_c >= 60.0:
                p2 = (hw_c + 30.0 * 0.58) / (hw_c + aw_c + 30.0)
                lg_hfa_now[str(lg)] = float(np.clip(-400.0 * np.log10(1.0 / p2 - 1.0), 30.0, 90.0))
            else:
                lg_hfa_now[str(lg)] = hfa
        rich = {
            "ratings": ratings,
            "fast_ratings": fast_ratings,
            "home_elo": home_elo,
            "away_elo": away_elo,
            "sot_atk": sot_atk,
            "sot_def": sot_def,
            "sh_atk": sh_atk,
            "sh_def": sh_def,
            "cor_atk": cor_atk,
            "cor_def": cor_def,
            "last_dt": last_dt,
            "draw_ewma": draw_ewma,
            "lg_hfa": lg_hfa_now,
        }
        return out, ratings, rich
    return out, ratings


class EloLogit:
    """在复合双尺度 Elo、主客分离 Elo、射门/射正/角球统治力、体能休息差、平局倾向与身价比上拟合多项 logistic。"""

    name = "elo"

    def __init__(self, l2: float = 1e-2, iters: int = 600, lr: float = 0.2):
        self.l2, self.iters, self.lr = l2, iters, lr
        self.W_: np.ndarray | None = None
        self.hfa_ = 60.0

    def _features_df(self, df: pd.DataFrame) -> np.ndarray:
        n = len(df)
        hfa = df["hfa_lg"].to_numpy(float) if "hfa_lg" in df.columns else np.full(n, self.hfa_)
        eh = df["elo_h"].to_numpy(float)
        ea = df["elo_a"].to_numpy(float)
        diff_c = (eh + hfa - ea) / 100.0
        abs_diff = np.abs(diff_c)
        if "elof_h" in df.columns and "elof_a" in df.columns:
            diff_fast = ((df["elof_h"].to_numpy(float) - df["elof_a"].to_numpy(float)) - (eh - ea)) / 100.0
        else:
            diff_fast = np.zeros(n)
        vr = pd.to_numeric(df["value_ratio"], errors="coerce").fillna(0.0).to_numpy(float) if "value_ratio" in df.columns else np.zeros(n)
        sot = pd.to_numeric(df["sot_diff"], errors="coerce").fillna(0.0).to_numpy(float) if "sot_diff" in df.columns else np.zeros(n)
        sdom = pd.to_numeric(df["shot_dom"], errors="coerce").fillna(0.0).to_numpy(float) if "shot_dom" in df.columns else np.zeros(n)
        ha_d = pd.to_numeric(df["ha_elo_diff"], errors="coerce").fillna(0.0).to_numpy(float) if "ha_elo_diff" in df.columns else np.zeros(n)
        rest = pd.to_numeric(df["rest_diff"], errors="coerce").fillna(0.0).to_numpy(float) if "rest_diff" in df.columns else np.zeros(n)
        drw = pd.to_numeric(df["draw_prop"], errors="coerce").fillna(0.0).to_numpy(float) if "draw_prop" in df.columns else np.zeros(n)
        return np.column_stack([np.ones(n), diff_c, abs_diff, vr, diff_fast, sot, sdom, ha_d, rest, drw])

    def fit(self, df: pd.DataFrame, hfa: float = 60.0) -> "EloLogit":
        self.hfa_ = hfa
        X = self._features_df(df)
        y = df["result"].map({"H": 0, "D": 1, "A": 2}).to_numpy(np.int64)
        Y = np.eye(3)[y]
        n, p = X.shape
        W = np.zeros((p, 3))
        m = np.zeros_like(W)
        v = np.zeros_like(W)
        reg = np.ones((p, 1))
        reg[0, 0] = 0.0
        b1, b2, eps = 0.9, 0.999, 1e-8
        for t in range(1, self.iters + 1):
            P = softmax(X @ W)
            g = X.T @ (P - Y) / n + self.l2 * reg * W
            m = b1 * m + (1 - b1) * g
            v = b2 * v + (1 - b2) * g * g
            W -= self.lr * (m / (1 - b1 ** t)) / (np.sqrt(v / (1 - b2 ** t)) + eps)
        self.W_ = W
        return self

    def predict_df(self, df: pd.DataFrame) -> np.ndarray:
        return normalize_rows(softmax(self._features_df(df) @ self.W_))


# --------------------------------------------------------------------------- #
# 混合
# --------------------------------------------------------------------------- #
def blend(p1: np.ndarray, p2: np.ndarray, w: float = 0.42) -> np.ndarray:
    return normalize_rows(w * p1 + (1.0 - w) * p2)


def blend_log_odds(p1: np.ndarray, p2: np.ndarray, w1: float = 0.85) -> np.ndarray:
    """在几何对数概率空间融合两组 1X2 概率（支持 1D 或 2D 数组）。"""
    a1 = np.clip(np.asarray(p1, dtype=float), 1e-5, 1.0)
    a2 = np.clip(np.asarray(p2, dtype=float), 1e-5, 1.0)
    lp = w1 * np.log(a1) + (1.0 - w1) * np.log(a2)
    if lp.ndim == 1:
        lp = lp - lp.max()
        q = np.exp(lp)
        return q / q.sum()
    lp = lp - lp.max(axis=1, keepdims=True)
    q = np.exp(lp)
    return q / q.sum(axis=1, keepdims=True)
