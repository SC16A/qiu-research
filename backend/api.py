"""FastAPI service for the Open-Core Football Forecasting & Blind-AI Verification Platform.

Start locally:
    uvicorn api:app --host 0.0.0.0 --port 8000

Environment variables (see .env.example):
    DEEPSEEK_API_KEY      Optional: enables DeepSeek dual-track AI analysis, follow-up chat, and Quant Lab
    API_FOOTBALL_KEY      Optional: enables multi-source live market benchmarks & injuries
    FOOTBALL_DATA_TOKEN   Optional: enables fast fixture/result sync via football-data.org
    QIU_ADMIN_TOKEN       Optional: bearer token for /api/admin/* triggers (localhost-only if unset)
    CORS_ORIGINS          Optional: comma-separated CORS origins (default: *)
    QIU_NO_SCHEDULER      Optional: set to 1 to disable background scheduler
    QIU_HOME              Optional: override data root directory
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from qiu import config, detail
from qiu.data import load_matches, load_upcoming
from qiu.odds import index as odds_index, load as odds_load
from qiu.report import fit_league_models, predict_fixture

app = FastAPI(
    title="Qiu Research API (Open-Core)",
    description="Quantitative football probability calibration, free ESPN live lineups, multi-source market consensus tracking, and dual-track blind-AI verification.",
    version="1.0.0",
)

_cors_raw = os.environ.get("CORS_ORIGINS", "*").strip()
_cors_origins = ["*"] if _cors_raw == "*" else [o.strip() for o in _cors_raw.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

CACHE: dict = {"rev": str(int(time.time()))}
_LOCAL_IPS = {"127.0.0.1", "::1", "localhost"}
_CTX_LOCK = threading.Lock()
_MODELS_LOCK = threading.Lock()
_SNAP_BUILD_LOCKS_LOCK = threading.Lock()
_SNAP_BUILD_LOCKS: dict[str, threading.Lock] = {}
_ENDPOINT_CACHE_LOCK = threading.Lock()
_ENDPOINT_CACHE: dict = {"days": {}, "info": {}}
_CHAT_LOCK = threading.Lock()


def _is_local_request(request: Request) -> bool:
    host = (request.client.host if request.client else "") or ""
    if host not in _LOCAL_IPS:
        return False
    for hdr in ("x-forwarded-for", "x-real-ip"):
        val = (request.headers.get(hdr) or "").strip()
        if val:
            first = val.split(",")[0].strip()
            if first and first not in _LOCAL_IPS:
                return False
    return True


def require_admin(request: Request, x_admin_token: str = Header(default="")) -> None:
    """Operator guard for manual refresh / job triggers: validates QIU_ADMIN_TOKEN if set, else localhost-only."""
    token = os.environ.get("QIU_ADMIN_TOKEN", "").strip()
    if token:
        if not secrets.compare_digest(x_admin_token.strip(), token):
            raise HTTPException(403, "Invalid or missing X-Admin-Token")
        return
    if not _is_local_request(request):
        raise HTTPException(403, "Set QIU_ADMIN_TOKEN to invoke operator endpoints remotely")


# --------------------------------------------------------------------------- #
# In-process data & model cache
# --------------------------------------------------------------------------- #
def _day_lock(date_str: str) -> threading.Lock:
    with _SNAP_BUILD_LOCKS_LOCK:
        lk = _SNAP_BUILD_LOCKS.get(date_str)
        if lk is None:
            lk = threading.Lock()
            _SNAP_BUILD_LOCKS[date_str] = lk
        return lk


def _safe_load_matches() -> pd.DataFrame:
    try:
        return load_matches()
    except FileNotFoundError:
        return pd.DataFrame(columns=["date", "league", "season", "home", "away", "hg", "ag"])


def _ctx() -> detail.Ctx:
    with _CTX_LOCK:
        if "ctx" not in CACHE:
            from qiu import predictions

            df = _safe_load_matches()
            up = load_upcoming()
            ah_idx: dict = {}
            p_ah = config.DATA_PROC / "odds_ah.csv"
            if p_ah.exists():
                ah = pd.read_csv(p_ah, parse_dates=["date"], encoding="utf-8-sig")
                ah = ah.dropna(subset=["Max_h", "Max_a"])
                for r in ah.itertuples(index=False):
                    ah_idx[(r.date.normalize(), r.home, r.away)] = (
                        float(r.line), float(r.Max_h), float(r.Max_a),
                        None if pd.isna(r.line_close) else float(r.line_close),
                        None if pd.isna(r.C_h) else float(r.C_h),
                        None if pd.isna(r.C_a) else float(r.C_a),
                    )
            if not up.empty and "ah_line" in up.columns:
                for r in up.dropna(subset=["ah_line", "ah_h", "ah_a"]).itertuples(index=False):
                    ah_idx.setdefault(
                        (pd.Timestamp(r.date).normalize(), r.home, r.away),
                        (float(r.ah_line), float(r.ah_h), float(r.ah_a), None, None, None),
                    )

            tm_idx = {}
            p_tv = config.DATA_PROC / "tm_values.csv"
            if p_tv.exists():
                tv = pd.read_csv(p_tv, parse_dates=["date"], encoding="utf-8-sig").dropna(subset=["value_ratio"])
                for r in tv.itertuples(index=False):
                    tm_idx[(r.date.normalize(), r.home, r.away)] = (
                        r.value_h, r.value_a, r.value_ratio,
                    )

            xg_idx = {}
            p_xg = config.DATA_PROC / "xg_features.csv"
            if p_xg.exists():
                xg = pd.read_csv(p_xg, parse_dates=["date"], encoding="utf-8-sig")
                for r in xg.dropna(subset=["xg5_h", "xg5_a"]).itertuples(index=False):
                    xg_idx[(r.date.normalize(), r.home, r.away)] = (
                        r.xg5_h, r.xga5_h, r.xg5_a, r.xga5_a,
                    )

            ctx_obj = detail.Ctx(df, up, odds_index(odds_load()), ah_idx, tm_idx, xg_idx, {})
            CACHE["ctx"] = ctx_obj
            CACHE["models"] = {}
            predictions.set_shared_ctx(ctx_obj)
        return CACHE["ctx"]


def _models_for(day: pd.Timestamp):
    key = f"{day:%Y-%m-%d}"
    with _MODELS_LOCK:
        cache = CACHE.setdefault("models", {})
        if key in cache:
            return cache[key]
    ctx = _ctx()
    if ctx.df.empty:
        return {}, {}
    models, ratings = fit_league_models(ctx.df, day, list(config.LEAGUES))
    with _MODELS_LOCK:
        cache = CACHE.setdefault("models", {})
        cache[key] = (models, ratings)
        if len(cache) > 8:
            CACHE["models"] = dict(sorted(cache.items())[-8:])
        return CACHE["models"][key]


def _get_or_build_day_snapshot(day: pd.Timestamp) -> dict:
    from qiu import predictions

    day = pd.Timestamp(day).normalize()
    if predictions.is_fresh(day):
        snap = predictions.load(day)
        if snap:
            return snap

    date_str = f"{day:%Y-%m-%d}"
    with _day_lock(date_str):
        if predictions.is_fresh(day):
            snap = predictions.load(day)
            if snap:
                return snap
        ctx = _ctx()
        has_hist = (not ctx.df.empty) and (ctx.df["date"].dt.normalize() == day).any()
        has_up = (not ctx.upcoming.empty) and (ctx.upcoming["date"].dt.normalize() == day).any()
        if not (has_hist or has_up):
            return {
                "schema_version": predictions.SCHEMA_VERSION,
                "date": date_str,
                "matches": detail.day_payload(day, []),
                "predictions": {},
                "count": 0,
            }
        models, ratings = _models_for(day)
        snap = predictions.build(day, ctx=ctx, models=models, ratings=ratings)
        if snap.get("count", 0) > 0:
            predictions.save(day, snap)
        return snap


def _items(day: pd.Timestamp) -> list[dict]:
    ctx = _ctx()
    items = []
    if not ctx.df.empty:
        hist = ctx.df[ctx.df["date"].dt.normalize() == day]
        for r in hist.itertuples(index=False):
            items.append({
                "date": day,
                "time": getattr(r, "time", "") if "time" in hist.columns else "",
                "league": r.league, "home": r.home, "away": r.away,
                "hg": int(r.hg), "ag": int(r.ag), "stale": False,
            })
    if not ctx.upcoming.empty:
        seen = {(x["league"], x["home"], x["away"]) for x in items}
        today0 = pd.Timestamp.now().normalize()
        up = ctx.upcoming[ctx.upcoming["date"].dt.normalize() == day]
        for r in up.itertuples(index=False):
            key = (r.league, r.home, r.away)
            if key in seen:
                continue
            seen.add(key)
            items.append({
                "date": day, "time": getattr(r, "time", ""),
                "league": r.league, "home": r.home, "away": r.away,
                "hg": None, "ag": None, "stale": bool(day < today0),
            })
    items.sort(key=lambda x: (x["league"], x["time"] or ""))
    return items


def _predict_one(day: pd.Timestamp, home: str, away: str) -> dict | None:
    it = next((x for x in _items(day) if x["home"] == home and x["away"] == away), None)
    if it is None:
        return None
    models, ratings = _models_for(day)
    pred = predict_fixture(it["league"], home, away, models, ratings, day=it["date"])
    return {"item": it, "pred": pred, "model": models.get(it["league"], {}).get("poisson")}


def _market_info(ctx, it):
    from qiu.odds import rows_for_match, summarize

    finished = it.get("hg") is not None and it.get("ag") is not None
    rows = rows_for_match(
        ctx.odds_idx, it["date"], it["league"], it["home"], it["away"], finished=finished,
    )
    s = summarize(rows) if rows else None
    if not s:
        return None, None
    return s["consensus"], s.get("pnl")


def _market(ctx, it):
    mk, _ = _market_info(ctx, it)
    return mk


def _reload_cache() -> None:
    from qiu import predictions
    from qiu.odds import clear_cache as clear_odds_cache

    clear_odds_cache()
    with _CTX_LOCK:
        CACHE.pop("ctx", None)
        predictions.set_shared_ctx(None)
    predictions.reset()
    with _MODELS_LOCK:
        CACHE.pop("models", None)
    with _ENDPOINT_CACHE_LOCK:
        _ENDPOINT_CACHE["days"].clear()
        _ENDPOINT_CACHE["info"].clear()
    CACHE["rev"] = str(int(time.time() * 1000))


def _warm_startup() -> None:
    try:
        from qiu import backtest_view

        ctx = _ctx()
        if ctx.df.empty:
            return
        today = pd.Timestamp.now().normalize()
        for off in (0, -1, 1):
            d = today + pd.Timedelta(days=off)
            try:
                _get_or_build_day_snapshot(d)
            except Exception:  # noqa: BLE001
                pass
        try:
            backtest_view.payload("ALL", "ALL")
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_warm_startup, name="qiu-warmup", daemon=True).start()
    if os.environ.get("QIU_NO_SCHEDULER"):
        return
    from qiu import scheduler

    scheduler.start(on_update=_reload_cache)


# --------------------------------------------------------------------------- #
# Odds curve helper
# --------------------------------------------------------------------------- #
def _clean_point(pt: dict) -> dict | None:
    import math

    h, d, a = pt.get("h"), pt.get("d"), pt.get("a")
    try:
        fh, fd, fa = float(h), float(d), float(a)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(fh) and math.isfinite(fd) and math.isfinite(fa)):
        return None
    return {"t": str(pt.get("t") or ""), "h": round(fh, 2), "d": round(fd, 2), "a": round(fa, 2)}


def _curve_series(ctx, day, home, away, league):
    from qiu import config as qcfg
    from qiu.detail import _oc_idx
    from qiu.odds_api import series as api_series
    from qiu.odds_live import trace

    merged: dict[str, dict] = {}
    tr = trace(day, home, away)
    for pt in (tr or {}).get("series") or []:
        cp = _clean_point(pt)
        if cp:
            merged[cp["t"]] = cp
    for pt in api_series(day, home, away) or []:
        cp = _clean_point(pt)
        if cp:
            merged[cp["t"]] = cp

    live_pts = [merged[k] for k in sorted(merged)]
    if len(live_pts) >= 2:
        return live_pts, "live"

    oc = _oc_idx().get((day, home, away))
    if oc and oc.get("open") and oc.get("close"):
        p_open = _clean_point({"t": f"{day:%Y-%m-%d} 初始", **oc["open"]})
        p_close = _clean_point({"t": f"{day:%Y-%m-%d} 赛前终值", **oc["close"]})
        if p_open and p_close:
            return [p_open, p_close], "open_close"

    if len(live_pts) == 1:
        return live_pts, "live"

    rows = []
    if league:
        rows = ctx.odds_idx.get((day, league, home, away), [])
    else:
        for lg in qcfg.LEAGUES:
            rows = ctx.odds_idx.get((day, lg, home, away), [])
            if rows:
                break
    if rows:
        from qiu.odds import summarize

        s = summarize(rows)
        pref = next((d for d in (s or {}).get("detail", []) if d.get("book") in ("Avg", "B365", "PS")), None)
        if not pref and (s or {}).get("detail"):
            pref = s["detail"][0]
        if pref:
            cp = _clean_point({
                "t": f"{day:%Y-%m-%d} 当前盘",
                "h": pref.get("oh"), "d": pref.get("od"), "a": pref.get("oa"),
            })
            if cp:
                return [cp], "snapshot"

    return None, "none"


# --------------------------------------------------------------------------- #
# Local JSON chat persistence (self-hosted Open-Core, no SQLite users.db)
# --------------------------------------------------------------------------- #
def _chat_file(date_str: str, home: str, away: str) -> Path:
    h = hashlib.sha1(f"{date_str}|{home}|{away}".encode("utf-8")).hexdigest()[:16]
    d = config.ROOT / "data" / "cache" / "ai" / "chat"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{date_str}_{h}.json"


def _load_chat(date_str: str, home: str, away: str) -> list[dict]:
    p = _chat_file(date_str, home, away)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def _save_chat_turn(date_str: str, home: str, away: str, question: str, reply: dict) -> None:
    p = _chat_file(date_str, home, away)
    with _CHAT_LOCK:
        msgs = _load_chat(date_str, home, away)
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msgs.append({"role": "user", "content": question, "created_at": now_s})
        msgs.append({
            "role": "assistant",
            "content": str(reply.get("content") or ""),
            "reasoning": reply.get("reasoning"),
            "sources": reply.get("sources") or [],
            "model": reply.get("model"),
            "created_at": now_s,
        })
        msgs = msgs[-40:]
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(msgs, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)


def _clear_chat(date_str: str, home: str, away: str) -> int:
    p = _chat_file(date_str, home, away)
    with _CHAT_LOCK:
        msgs = _load_chat(date_str, home, away)
        if p.exists():
            p.unlink(missing_ok=True)
        return len(msgs)


# --------------------------------------------------------------------------- #
# Public Open-Core Research Endpoints
# --------------------------------------------------------------------------- #
@app.get("/")
def root():
    return {"service": "qiu-research-api", "edition": "open-core", "docs": "/docs"}


@app.get("/api/pulse")
def pulse():
    return {"rev": CACHE.get("rev") or "0"}


@app.get("/api/health")
def health():
    ctx = _ctx()
    from qiu import scheduler

    st = scheduler.status()
    latest = f"{ctx.df['date'].max():%Y-%m-%d}" if not ctx.df.empty else None
    return {
        "ok": True,
        "edition": "open-core",
        "initialized": not ctx.df.empty,
        "matches": len(ctx.df),
        "upcoming": len(ctx.upcoming),
        "latest_result": latest,
        "odds_rows_indexed": len(ctx.odds_idx),
        "ah_indexed": len(ctx.ah_idx),
        "scheduler": {"enabled": st["enabled"], "jobs": len(st["jobs"])},
    }


@app.get("/api/days")
def days(limit: int = 60):
    today_str = f"{pd.Timestamp.now().normalize():%Y-%m-%d}"
    rev = CACHE.get("rev") or "0"
    ck = (rev, today_str, limit)
    with _ENDPOINT_CACHE_LOCK:
        hit = _ENDPOINT_CACHE["days"].get(ck)
        if hit is not None:
            return hit
    ctx = _ctx()
    ds = set()
    if not ctx.df.empty:
        ds |= set(ctx.df["date"].dt.normalize().unique())
    if not ctx.upcoming.empty:
        ds |= set(ctx.upcoming["date"].dt.normalize().unique())
    out = sorted(ds)[-limit:]
    res = {"today": today_str, "days": [{"date": f"{d:%Y-%m-%d}"} for d in out]}
    with _ENDPOINT_CACHE_LOCK:
        _ENDPOINT_CACHE["days"][ck] = res
    return res


@app.get("/api/matches")
def matches(date: str = Query(..., description="YYYY-MM-DD")):
    from qiu import dual_verify

    day = pd.Timestamp(date).normalize()
    payload = _get_or_build_day_snapshot(day)["matches"]
    full = {
        **payload,
        "restricted": False,
        "daily_overview_locked": False,
        "free_match": None,
    }
    return dual_verify.attach_to_matches_payload(f"{day:%Y-%m-%d}", full)


@app.get("/api/matches/{date}/{home}/{away}/prediction")
def prediction(date: str, home: str, away: str):
    from qiu import dual_verify

    day = pd.Timestamp(date).normalize()
    date_str = f"{day:%Y-%m-%d}"
    snap = _get_or_build_day_snapshot(day)
    got = (snap.get("predictions") or {}).get(f"{home}|{away}")
    if got is None:
        target = _predict_one(day, home, away)
        if target is None:
            raise HTTPException(404, "match not found")
        if target["pred"] is None:
            raise HTTPException(422, "insufficient sample for this league")
        ctx = _ctx()
        mk, pnl = _market_info(ctx, target["item"])
        got = detail.prediction_payload(
            target["item"], target["pred"], target["model"], mk, ctx, pnl=pnl,
        )
    probs = got.get("probs") or {}
    m_lean = got.get("lean")
    m_conf = probs.get(m_lean.lower()) if (m_lean and probs) else None
    sc_list = got.get("score_top") or []
    sc_top = None
    if sc_list:
        first_sc = sc_list[0]
        if isinstance(first_sc, (list, tuple)) and first_sc:
            sc_top = str(first_sc[0])
        elif isinstance(first_sc, dict):
            sc_top = first_sc.get("score")
        elif isinstance(first_sc, str):
            sc_top = first_sc
    dv = dual_verify.for_match(
        date_str, home, away,
        model_lean=m_lean,
        model_conf=m_conf,
        conviction=got.get("conviction"),
        model_top_score=sc_top,
    )
    return {**got, "dual_verify": dv}


def _file_mt(name: str) -> float:
    p = config.DATA_PROC / name
    return p.stat().st_mtime if p.exists() else 0.0


@app.get("/api/matches/{date}/{home}/{away}/info")
def info(
    date: str,
    home: str,
    away: str,
    stats: bool = Query(False, description="Fetch post-match stats & events (ESPN free primary)"),
    lineups: bool = Query(False, description="Fetch official starting XI (ESPN free primary)"),
):
    day = pd.Timestamp(date).normalize()
    date_str = f"{day:%Y-%m-%d}"
    pm_path = config.DATA_PROC / "postmatch" / f"{date_str}.json"
    pm_mt = pm_path.stat().st_mtime if pm_path.exists() else 0.0
    ck = (
        CACHE.get("rev") or "0",
        pm_mt,
        _file_mt("odds_api_history.csv"),
        _file_mt("odds_history.csv"),
        _file_mt("ah_history.csv"),
        _file_mt("jingcai.csv"),
        _file_mt("injuries_auto.csv"),
        _file_mt("ucl_matches.csv"),
        _file_mt("clubelo.json"),
        _file_mt("xg_matches.csv"),
        date_str, home, away, bool(stats), bool(lineups),
    )
    with _ENDPOINT_CACHE_LOCK:
        hit = _ENDPOINT_CACHE["info"].get(ck)
        if hit is not None:
            return hit

    target = _predict_one(day, home, away)
    if target is None:
        raise HTTPException(404, "match not found")
    ctx = _ctx()
    from qiu.postmatch import get as pm_get, save_bundle as pm_save_bundle

    pm = pm_get(day, home, away) or {}
    st = pm.get("stats") if stats else None
    ev = pm.get("events") if stats else None
    sc = pm.get("score") if stats else None
    lu = pm.get("lineups") if lineups else None
    is_finished = target["item"].get("hg") is not None
    need_st = bool(stats and st is None)
    need_ev = bool(stats and is_finished and ev is None)
    allow_live_lu = bool(is_finished or target["item"].get("stale"))
    mins_to_ko: float | None = None
    if not allow_live_lu and lineups and lu is None:
        try:
            from qiu.timeutil import uk_to_beijing

            ko_bj = uk_to_beijing(target["item"]["date"].date(), str(target["item"].get("time") or ""))
            if ko_bj is not None:
                mins_to_ko = (ko_bj - datetime.now()).total_seconds() / 60.0
                if mins_to_ko <= 90.0:
                    allow_live_lu = True
        except Exception:  # noqa: BLE001
            pass
    need_lu = bool(lineups and lu is None and allow_live_lu)

    # 1) Free ESPN primary channel (0 API-Football quota)
    if (need_st or need_ev) and is_finished:
        try:
            from qiu import espn_source

            eb = espn_source.fetch_postmatch_bundle(target["item"]["league"], home, away, day)
            if eb:
                if stats and st is None and eb.get("stats"):
                    st = eb["stats"]
                if stats and ev is None and eb.get("events") is not None:
                    ev = eb["events"]
                if stats and sc is None and eb.get("score"):
                    sc = eb["score"]
                if lineups and not lu and eb.get("lineups") and eb["lineups"].get("teams"):
                    lu = eb["lineups"]
                    need_lu = False
                pm_save_bundle(day, home, away, eb)
        except Exception:  # noqa: BLE001
            pass
    if need_lu:
        try:
            from qiu import espn_source
            from qiu.postmatch import save_lineups as pm_save_lineups

            e_lu = espn_source.fetch_lineups(target["item"]["league"], home, away, day)
            if e_lu and e_lu.get("teams"):
                lu = e_lu
                pm_save_lineups(day, home, away, lu)
                need_lu = False
        except Exception:  # noqa: BLE001
            pass

    # 2) Optional API-Football emergency fallback when configured and ESPN missed
    still_need_st = bool(stats and st is None)
    still_need_ev = bool(stats and is_finished and ev is None)
    allow_af_lu = bool(
        need_lu and (is_finished or target["item"].get("stale") or (mins_to_ko is not None and mins_to_ko <= 40.0))
    )
    if still_need_st or still_need_ev or allow_af_lu:
        from qiu import usage as usage_mod
        from qiu.api_football import api_key as af_key, fixture_bundle, fixture_id_for, lineups as af_lineups

        if af_key():
            fid = pm.get("fixture_id")
            if not fid and usage_mod.count("api_football") < 94:
                try:
                    fid = fixture_id_for(target["item"]["league"], home, away, day)
                except Exception:  # noqa: BLE001
                    fid = None
            if fid:
                try:
                    if (still_need_st or still_need_ev) and usage_mod.count("api_football") < 92:
                        bundle = fixture_bundle(int(fid))
                        if bundle:
                            if stats and st is None and bundle.get("stats"):
                                st = bundle["stats"]
                            if stats and ev is None and bundle.get("events") is not None:
                                ev = bundle["events"]
                            if stats and sc is None and bundle.get("score"):
                                sc = bundle["score"]
                            if lineups and not lu and bundle.get("lineups") and bundle["lineups"].get("teams"):
                                lu = bundle["lineups"]
                            if is_finished:
                                pm_save_bundle(day, home, away, bundle)
                    elif allow_af_lu and not lu and usage_mod.count("api_football") < 96:
                        lu = af_lineups(int(fid))
                        if lu and lu.get("teams"):
                            from qiu.postmatch import save_lineups as pm_save_lineups

                            pm_save_lineups(day, home, away, lu)
                except Exception:  # noqa: BLE001
                    pass

    res = detail.info_payload(
        target["item"], target["pred"], target["model"],
        ctx, stats=st, lineups=lu, events=ev, score_meta=sc,
    )
    if not (allow_live_lu and not is_finished and lineups and lu is None):
        with _ENDPOINT_CACHE_LOCK:
            cache_info = _ENDPOINT_CACHE["info"]
            if len(cache_info) > 128:
                cache_info.clear()
            cache_info[ck] = res
    return res


@app.get("/api/matches/{date}/{home}/{away}/odds_curve.svg")
def odds_curve(date: str, home: str, away: str, dark: bool = False, fmt: str = "svg"):
    from qiu.viz import odds_curve_svg

    day = pd.Timestamp(date).normalize()
    ctx = _ctx()
    target = next((x for x in _items(day) if x["home"] == home and x["away"] == away), None)
    league = target["league"] if target else None
    series, source = _curve_series(ctx, day, home, away, league)
    if fmt == "json":
        return {"series": series or [], "source": source}
    svg = odds_curve_svg(series or [], title=f"{home} vs {away}", dark=dark)
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/api/standings")
def standings(
    league: str = Query(..., description="E0/D1/SP1/I1/F1"),
    date: str | None = None,
    season: str | None = None,
):
    from qiu.standings import table as build_table

    ctx = _ctx()
    asof = pd.Timestamp(date).normalize() if date else None
    if league not in config.LEAGUES:
        raise HTTPException(400, "unknown league")
    if ctx.df.empty:
        return {"league": league, "league_cn": config.LEAGUES[league], "season": season or "", "rows": []}
    return build_table(ctx.df, league, asof, season)


@app.get("/api/team/{name}")
def team(name: str, date: str | None = None):
    from qiu.standings import squad as squad_of, team_profile

    ctx = _ctx()
    if ctx.df.empty:
        raise HTTPException(404, "dataset not initialized; run `python -m qiu fetch`")
    asof = pd.Timestamp(date).normalize() if date else None
    prof = team_profile(ctx.df, name, asof)
    if prof is None:
        raise HTTPException(404, "team not found")
    prof["squad"] = squad_of(ctx.df, name)
    return prof


@app.get("/api/backtest")
def backtest_overview(
    league: str = Query("ALL", description="ALL or E0/D1/SP1/I1/F1"),
    season: str = Query("ALL", description="ALL or season code e.g. 2526"),
):
    from qiu.backtest_view import payload as build_bt_payload

    lg = league.strip().upper() if league else "ALL"
    if lg != "ALL" and lg not in config.LEAGUES:
        raise HTTPException(400, "unknown league")
    sn = season.strip() if season else "ALL"
    return build_bt_payload(league=lg, season=sn)


@app.get("/api/dual-verify/backtest")
def dual_verify_backtest():
    from qiu import dual_verify

    return dual_verify.historical_backtest()


@app.get("/api/jingcai")
def jingcai():
    from qiu.jingcai import load

    df = load()
    if df.empty:
        return {"date": None, "count": 0, "matches": []}
    out = []
    for r in df.itertuples(index=False):
        out.append({
            "match_num": r.match_num, "league_cn": r.league_cn,
            "home_cn": r.home_cn, "away_cn": r.away_cn,
            "h": None if pd.isna(r.h) else float(r.h),
            "d": None if pd.isna(r.d) else float(r.d),
            "a": None if pd.isna(r.a) else float(r.a),
            "goal_line": None if pd.isna(r.goal_line) else r.goal_line,
            "hh": None if pd.isna(r.hh) else float(r.hh),
            "hd": None if pd.isna(r.hd) else float(r.hd),
            "ha": None if pd.isna(r.ha) else float(r.ha),
            "matched": bool(isinstance(r.home, str) and isinstance(r.away, str)),
            "home": None if pd.isna(r.home) else r.home,
            "away": None if pd.isna(r.away) else r.away,
        })
    return {"date": f"{pd.Timestamp(df.date.iloc[0]):%Y-%m-%d}", "count": len(out), "matches": out}


@app.get("/api/predictions")
def pred_status():
    from qiu import predictions

    return predictions.coverage()


@app.get("/api/postmatch")
def postmatch():
    from qiu.postmatch import coverage

    return coverage()


@app.get("/api/arena")
def arena_overview():
    from qiu import arena

    ctx = _ctx()
    return arena.overview(ctx.df, lic_active=True)


# --------------------------------------------------------------------------- #
# DeepSeek AI Intelligence & Follow-up Chat (requires DEEPSEEK_API_KEY)
# --------------------------------------------------------------------------- #
_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class AiChatMessageIn(BaseModel):
    role: str
    content: str


class AiChatReq(BaseModel):
    question: str
    history: list[AiChatMessageIn] = Field(default_factory=list)
    web_search: bool = True
    model: str | None = None


def _day_payload_for_ai(day: pd.Timestamp) -> dict:
    return _get_or_build_day_snapshot(day)["matches"]


def _target_for_ai(day: pd.Timestamp, home: str, away: str) -> dict:
    target = _predict_one(day, home, away)
    if target is None:
        raise HTTPException(404, "match not found")
    return target


@app.get("/api/ai/status")
def ai_status():
    from qiu import ai

    return ai.status()


@app.get("/api/matches/{date}/{home}/{away}/ai")
def match_ai_get(date: str, home: str, away: str):
    from qiu import ai

    day = pd.Timestamp(date).normalize()
    snap = _get_or_build_day_snapshot(day)
    snap_match = next(
        (
            m for lg in (snap.get("matches") or {}).get("leagues") or []
            for m in (lg.get("matches") or [])
            if m.get("home") == home and m.get("away") == away
        ),
        None,
    )
    if snap_match is None:
        raise HTTPException(404, "match not found")
    rec, stale, mode = ai.quick_match_cache_status(
        f"{day:%Y-%m-%d}", home, away, finished=snap_match.get("result") is not None,
    )
    st = ai.status()
    return {
        "configured": st["configured"],
        "model": st["model"],
        "mode": mode,
        "exists": rec is not None,
        "stale": stale,
        "analysis": rec,
    }


@app.get("/api/matches/{date}/{home}/{away}/ai/chat")
def match_ai_chat_history(date: str, home: str, away: str):
    day = pd.Timestamp(date).normalize()
    return {"logged_in": True, "messages": _load_chat(f"{day:%Y-%m-%d}", home, away)}


@app.delete("/api/matches/{date}/{home}/{away}/ai/chat")
def match_ai_chat_clear(date: str, home: str, away: str):
    day = pd.Timestamp(date).normalize()
    deleted = _clear_chat(f"{day:%Y-%m-%d}", home, away)
    return {"ok": True, "deleted": deleted}


@app.post("/api/matches/{date}/{home}/{away}/ai/chat")
def match_ai_chat(date: str, home: str, away: str, req: AiChatReq):
    from qiu import ai

    if not ai.api_key():
        raise HTTPException(503, "DEEPSEEK_API_KEY is not configured on this server")
    clean_q = (req.question or "").strip()
    if not clean_q:
        raise HTTPException(400, "Question cannot be empty")

    day = pd.Timestamp(date).normalize()
    date_str = f"{day:%Y-%m-%d}"
    target = _target_for_ai(day, home, away)
    ctx = _ctx()
    mk = _market(ctx, target["item"])
    canon_home = str(target["item"]["home"])
    canon_away = str(target["item"]["away"])

    history_msgs = [m.model_dump() for m in req.history]
    if not history_msgs:
        history_msgs = _load_chat(date_str, canon_home, canon_away)

    def _persist_turn(reply_obj: dict) -> None:
        _save_chat_turn(date_str, canon_home, canon_away, clean_q, reply_obj)

    gen = ai.stream_match_chat(
        ctx, day, target["item"], target["pred"], target["model"], mk,
        question=clean_q,
        history=history_msgs,
        web_search_enabled=True,
        model=req.model,
        on_complete=_persist_turn,
    )
    return StreamingResponse(gen, media_type="text/event-stream", headers=_SSE_HEADERS)


@app.get("/api/daily/{date}/ai")
def daily_ai_get(date: str):
    from qiu import ai

    day = pd.Timestamp(date).normalize()
    st = ai.status()
    payload = _day_payload_for_ai(day)
    _, ctx_hash, _ = ai.build_daily_context(day, payload)
    rec, stale = ai.get_daily_cache(f"{day:%Y-%m-%d}", ctx_hash)
    return {
        "configured": st["configured"],
        "model": st["model"],
        "exists": rec is not None,
        "stale": stale,
        "locked": False,
        "brief": rec,
    }


@app.get("/api/daily/{date}/ai/batch")
def daily_ai_batch_status(date: str):
    from qiu import ai

    day = pd.Timestamp(date).normalize()
    snap = _get_or_build_day_snapshot(day)
    matches_payload = snap.get("matches") or {}
    items = [
        {
            "home": m["home"],
            "away": m["away"],
            "hg": (m.get("result") or {}).get("h"),
            "ag": (m.get("result") or {}).get("a"),
        }
        for lg in matches_payload.get("leagues") or []
        for m in (lg.get("matches") or [])
    ]
    return ai.daily_matches_ai_status(day, items)


# --------------------------------------------------------------------------- #
# Self-hosted operator triggers (localhost or X-Admin-Token)
# --------------------------------------------------------------------------- #
@app.get("/api/jobs")
def jobs(_: None = Depends(require_admin)):
    from qiu import scheduler

    return scheduler.status()


@app.get("/api/usage")
def usage(_: None = Depends(require_admin)):
    try:
        from qiu.usage import breakdown, summary

        return {"services": summary(), "breakdown": breakdown("api_football")}
    except Exception as exc:  # noqa: BLE001
        return {"services": [], "breakdown": [], "error": str(exc)[:120]}


@app.post("/api/admin/jobs/{name}/run")
def run_job(name: str, _: None = Depends(require_admin)):
    from qiu import scheduler

    try:
        result = scheduler.run_now(name)
    except KeyError:
        raise HTTPException(404, "unknown job")
    _reload_cache()
    return {"ok": True, "job": name, "result": result}


@app.post("/api/admin/refresh")
def refresh(_: None = Depends(require_admin)):
    from qiu.data import update_all

    res = update_all()
    _reload_cache()
    return {"ok": True, "result": str(res)[:200]}


@app.post("/api/admin/backtest/rebuild")
def admin_rebuild_backtest(
    full: bool = Query(False, description="True: full rebuild from 2023-07; False: incremental"),
    _: None = Depends(require_admin),
):
    from qiu import backtest_view

    backtest_view.build_audit_table(incremental=not full)
    cov = backtest_view.coverage()
    return {"ok": True, "mode": "full" if full else "incremental", "backtest": cov}


@app.post("/api/admin/ai/run-today")
def admin_run_today_ai(
    refresh: bool = Query(False),
    _: None = Depends(require_admin),
):
    from qiu import ai, predictions

    day = pd.Timestamp.now().normalize()
    snap = _get_or_build_day_snapshot(day)
    batch = ai.start_daily_match_batch(
        day, predictions.build_ai_contexts, web_search_enabled=True, refresh=refresh, workers=2,
    )
    day_payload = (snap or {}).get("matches") or {}

    def _bg_brief() -> None:
        try:
            ai.wait_daily_match_batch(day, timeout=900.0)
            ai.run_daily_brief_job(day, day_payload, refresh=True)
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=_bg_brief, name="admin-ai-brief", daemon=True).start()
    return {"ok": True, "batch": batch}


@app.post("/api/admin/arena/run")
def admin_run_arena(
    date: str | None = Query(None, description="YYYY-MM-DD"),
    refresh: bool = Query(False),
    _: None = Depends(require_admin),
):
    from qiu import arena, predictions
    from qiu.prematch import fetch_due

    active_day = arena.active_match_day()
    day = pd.Timestamp(date).normalize() if date else active_day
    if day == active_day:
        try:
            fetch_due(window=(0, 85), prioritize_jingcai=True)
            from qiu.odds_live import refresh as refresh_odds_live

            refresh_odds_live()
            predictions.reset()
            snap = predictions.build(day)
            predictions.save(day, snap)
        except Exception:  # noqa: BLE001
            snap = _get_or_build_day_snapshot(day)
    else:
        snap = _get_or_build_day_snapshot(day)
    ctx = _ctx()
    rec = arena.run_daily_plan(day, ctx, snap, refresh=refresh, skip_started=True)
    arena.settle_all(ctx.df)
    CACHE["rev"] = str(int(time.time() * 1000))
    return {"ok": True, "plan": rec}


@app.post("/api/admin/arena/settle")
def admin_settle_arena(_: None = Depends(require_admin)):
    from qiu import arena

    n = arena.settle_all(_ctx().df)
    if n > 0:
        CACHE["rev"] = str(int(time.time() * 1000))
    return {"ok": True, "settled_days": n}
