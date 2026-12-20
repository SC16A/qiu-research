"""预测快照：每天算一次，落盘保存，之后接口直接读文件。

为什么这么做：
- 拟合五个联赛的模型约 2–4 秒，每个请求都算一遍是浪费
- 预测结果一天之内不会变，只有数据更新才需要重算
- 存成 JSON 后，Web 层变成纯文件读取，可以扛并发

失效规则：数据文件（matches/upcoming/odds/injuries）比快照新，就视为过期。
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from . import config

STORE = config.DATA_PROC / "predictions"
SCHEMA_VERSION = 13

# 历史静态依赖：影响全部日期快照
_STATIC_DEPS = ("matches.csv", "odds.csv", "odds_ou25.csv", "odds_ah.csv", "tm_values.csv")
# 临场动态依赖：仅影响近两日至今后未开赛场次，不使历史日期快照无故失效
_LIVE_DEPS = ("upcoming.csv", "injuries_auto.csv", "odds_api_history.csv", "odds_history.csv", "ah_history.csv", "ucl_matches.csv")
_DEPS = _STATIC_DEPS + _LIVE_DEPS

_SNAP_LOCK = threading.Lock()
_SNAP_CACHE: dict[str, tuple[float, dict]] = {}
_SHARED_CTX = None


def set_shared_ctx(ctx) -> None:
    """注入 API 进程内唯一的 Ctx，避免预测快照与 Web 层各自持有一份 600MB 副本。"""
    global _SHARED_CTX
    _SHARED_CTX = ctx


def get_ctx():
    """获取当前共享 Ctx（若未注入则懒加载构建）。"""
    if _SHARED_CTX is not None:
        return _SHARED_CTX
    return _estimator()["ctx"]


def _path(day) -> Path:
    return STORE / f"{pd.Timestamp(day):%Y-%m-%d}.json"


def _deps_mtime(*, include_live: bool = True) -> float:
    mt = 0.0
    names = _DEPS if include_live else _STATIC_DEPS
    for name in names:
        p = config.DATA_PROC / name
        if p.exists():
            mt = max(mt, p.stat().st_mtime)
    return mt


def is_fresh(day) -> bool:
    day_ts = pd.Timestamp(day).normalize()
    p = _path(day_ts)
    if not p.exists():
        return False
    snap = load(day_ts)
    if not snap or snap.get("schema_version") != SCHEMA_VERSION:
        return False
    active_cutoff = pd.Timestamp.now().normalize() - pd.Timedelta(days=2)
    include_live = bool(day_ts >= active_cutoff)
    return p.stat().st_mtime >= _deps_mtime(include_live=include_live)


def load(day) -> dict | None:
    """读快照（按文件 mtime 内存缓存，命中时耗时 < 0.05ms）。"""
    day_ts = pd.Timestamp(day).normalize()
    key = f"{day_ts:%Y-%m-%d}"
    p = _path(day_ts)
    if not p.exists():
        with _SNAP_LOCK:
            _SNAP_CACHE.pop(key, None)
        return None
    try:
        mt = p.stat().st_mtime
        with _SNAP_LOCK:
            hit = _SNAP_CACHE.get(key)
            if hit and hit[0] == mt:
                return hit[1]
        data = json.loads(p.read_text(encoding="utf-8"))
        with _SNAP_LOCK:
            _SNAP_CACHE[key] = (mt, data)
            if len(_SNAP_CACHE) > 28:
                _SNAP_CACHE.pop(next(iter(_SNAP_CACHE)), None)
        return data
    except Exception:  # noqa: BLE001
        return None


def save(day, payload: dict) -> Path:
    day_ts = pd.Timestamp(day).normalize()
    key = f"{day_ts:%Y-%m-%d}"
    STORE.mkdir(parents=True, exist_ok=True)
    p = _path(day_ts)
    payload["built_at"] = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    try:
        mt = p.stat().st_mtime
        with _SNAP_LOCK:
            _SNAP_CACHE[key] = (mt, payload)
    except Exception:  # noqa: BLE001
        pass
    return p


def build(day, *, ctx=None, models=None, ratings=None) -> dict:
    """算某一天的全部预测（列表 + 每场详情）；可复用外层传入的 Ctx 与模型。"""
    from . import detail
    from .report import fit_league_models, predict_fixture

    day = pd.Timestamp(day).normalize()
    if ctx is None:
        est = _estimator()
        df, up, ctx = est["df"], est["upcoming"], est["ctx"]
    else:
        df, up = ctx.df, ctx.upcoming

    if models is None or ratings is None:
        models, ratings = fit_league_models(df, day, list(config.LEAGUES))

    items = []
    for r in df[df["date"].dt.normalize() == day].itertuples(index=False):
        items.append({"date": day, "time": getattr(r, "time", "") or "",
                      "league": r.league, "home": r.home, "away": r.away,
                      "hg": int(r.hg), "ag": int(r.ag), "stale": False})
    if not up.empty:
        seen = {(x["league"], x["home"], x["away"]) for x in items}
        today0 = pd.Timestamp.now().normalize()
        for r in up[up["date"].dt.normalize() == day].itertuples(index=False):
            if (r.league, r.home, r.away) in seen:
                continue
            seen.add((r.league, r.home, r.away))
            items.append({"date": day, "time": getattr(r, "time", "") or "",
                          "league": r.league, "home": r.home, "away": r.away,
                          "hg": None, "ag": None, "stale": bool(day < today0)})

    rows, preds = [], {}
    for it in items:
        pred = predict_fixture(it["league"], it["home"], it["away"], models,
                               ratings, day=it["date"])
        mk, pnl = _market_info(ctx, it)
        model = models.get(it["league"], {}).get("poisson")
        rows.append(detail.match_summary(it, pred, mk, ctx, pnl=pnl, model=model))
        if pred is None:
            continue
        try:
            preds[f"{it['home']}|{it['away']}"] = detail.prediction_payload(
                it, pred, model, mk, ctx, pnl=pnl)
        except Exception:  # noqa: BLE001
            continue

    return {"schema_version": SCHEMA_VERSION,
            "date": f"{day:%Y-%m-%d}",
            "matches": detail.day_payload(day, rows),
            "predictions": preds,
            "count": len(rows)}


_EST: dict = {}


def _estimator() -> dict:
    """复用 API 里那套数据加载（优先复用 _SHARED_CTX，绝不重复占内存）。"""
    if _SHARED_CTX is not None:
        return {
            "df": _SHARED_CTX.df,
            "upcoming": _SHARED_CTX.upcoming,
            "ctx": _SHARED_CTX,
        }
    if "df" not in _EST:
        from .data import load_matches, load_upcoming
        from .odds import index as odds_index, load as odds_load

        df = load_matches()
        up = load_upcoming()
        ah_idx = {}
        p_ah = config.DATA_PROC / "odds_ah.csv"
        if p_ah.exists():
            ah = pd.read_csv(p_ah, parse_dates=["date"], encoding="utf-8-sig")
            for r in ah.dropna(subset=["Max_h", "Max_a"]).itertuples(index=False):
                ah_idx[(r.date.normalize(), r.home, r.away)] = (
                    float(r.line), float(r.Max_h), float(r.Max_a),
                    None if pd.isna(r.line_close) else float(r.line_close),
                    None if pd.isna(r.C_h) else float(r.C_h),
                    None if pd.isna(r.C_a) else float(r.C_a))
        if not up.empty and "ah_line" in up.columns:
            for r in up.dropna(subset=["ah_line", "ah_h", "ah_a"]).itertuples(
                    index=False):
                ah_idx.setdefault(
                    (pd.Timestamp(r.date).normalize(), r.home, r.away),
                    (float(r.ah_line), float(r.ah_h), float(r.ah_a),
                     None, None, None))
        tm_idx, xg_idx = {}, {}
        p_tv = config.DATA_PROC / "tm_values.csv"
        if p_tv.exists():
            tv = pd.read_csv(p_tv, parse_dates=["date"],
                             encoding="utf-8-sig").dropna(subset=["value_ratio"])
            for r in tv.itertuples(index=False):
                tm_idx[(r.date.normalize(), r.home, r.away)] = (
                    r.value_h, r.value_a, r.value_ratio)
        p_xg = config.DATA_PROC / "xg_features.csv"
        if p_xg.exists():
            xg = pd.read_csv(p_xg, parse_dates=["date"], encoding="utf-8-sig")
            for r in xg.dropna(subset=["xg5_h", "xg5_a"]).itertuples(index=False):
                xg_idx[(r.date.normalize(), r.home, r.away)] = (
                    r.xg5_h, r.xga5_h, r.xg5_a, r.xga5_a)

        from . import detail as _d
        _EST["df"] = df
        _EST["upcoming"] = up
        _EST["ctx"] = _d.Ctx(df, up, odds_index(odds_load()), ah_idx, tm_idx,
                             xg_idx, {})
    return _EST


def reset() -> None:
    from .odds import clear_cache as clear_odds_cache
    clear_odds_cache()
    _EST.clear()
    with _SNAP_LOCK:
        _SNAP_CACHE.clear()


def _market_info(ctx, it):
    from .odds import rows_for_match, summarize
    finished = it.get("hg") is not None and it.get("ag") is not None
    rows = rows_for_match(ctx.odds_idx, it["date"], it["league"],
                          it["home"], it["away"], finished=finished)
    s = summarize(rows) if rows else None
    if not s:
        return None, None
    return s["consensus"], s.get("pnl")


def _market(ctx, it):
    mk, _ = _market_info(ctx, it)
    return mk


def build_days(days, *, only_stale: bool = False) -> dict:
    """批量生成，返回简单统计（only_stale=True 时自动跳过仍是新鲜的日期）。"""
    ok, failed = [], []
    for d in days:
        try:
            if only_stale and is_fresh(d):
                ok.append(f"{pd.Timestamp(d):%Y-%m-%d}")
                continue
            save(d, build(d))
            ok.append(f"{pd.Timestamp(d):%Y-%m-%d}")
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{pd.Timestamp(d):%Y-%m-%d}: {exc}")
    return {"ok": ok, "failed": failed}


def build_window(days_back: int = 1, days_ahead: int = 7, *, only_stale: bool = False) -> dict:
    """生成 昨天 ～ 未来 N 天 的快照（有比赛的日期才算）。"""
    est = _estimator()
    df, up = est["df"], est["upcoming"]
    today = pd.Timestamp.now().normalize()
    want = set()
    for k in range(-days_back, days_ahead + 1):
        want.add(today + pd.Timedelta(days=k))
    have = set(df["date"].dt.normalize().unique())
    if not up.empty:
        have |= set(up["date"].dt.normalize().unique())
    days = sorted(d for d in want if d in have)
    res = build_days(days, only_stale=only_stale)
    res["days"] = [f"{d:%Y-%m-%d}" for d in days]
    return res


def coverage() -> dict:
    if not STORE.exists():
        return {"files": 0, "days": []}
    files = sorted(STORE.glob("*.json"))
    return {"files": len(files),
            "days": [f.stem for f in files],
            "latest": files[-1].stem if files else None,
            "fresh": sum(1 for f in files
                         if f.stat().st_mtime >= _deps_mtime())}


def build_ai_contexts(day) -> list[tuple[dict, dict, str, str]]:
    """构建指定日期全部比赛的 AI 分析上下文列表 [(item, context, ctx_hash, mode), ...]。"""
    from . import ai
    from .report import fit_league_models, predict_fixture

    day = pd.Timestamp(day).normalize()
    if not is_fresh(day):
        reset()
    est = _estimator()
    df, up, ctx = est["df"], est["upcoming"], est["ctx"]
    models, ratings = fit_league_models(df, day, list(config.LEAGUES))

    items = []
    for r in df[df["date"].dt.normalize() == day].itertuples(index=False):
        items.append({"date": day, "time": getattr(r, "time", "") or "",
                      "league": r.league, "home": r.home, "away": r.away,
                      "hg": int(r.hg), "ag": int(r.ag), "stale": False})
    if not up.empty:
        seen = {(x["league"], x["home"], x["away"]) for x in items}
        today0 = pd.Timestamp.now().normalize()
        for r in up[up["date"].dt.normalize() == day].itertuples(index=False):
            if (r.league, r.home, r.away) in seen:
                continue
            seen.add((r.league, r.home, r.away))
            items.append({"date": day, "time": getattr(r, "time", "") or "",
                          "league": r.league, "home": r.home, "away": r.away,
                          "hg": None, "ag": None, "stale": bool(day < today0)})
    items.sort(key=lambda x: (x["league"], x["time"] or ""))

    out: list[tuple[dict, dict, str, str]] = []
    for it in items:
        pred = predict_fixture(it["league"], it["home"], it["away"], models,
                               ratings, day=it["date"])
        mk = _market(ctx, it)
        model_obj = models.get(it["league"], {}).get("poisson")
        context, ctx_hash, mode = ai.build_match_context(
            ctx, day, it, pred, model_obj, mk,
        )
        out.append((it, context, ctx_hash, mode))
    return out
