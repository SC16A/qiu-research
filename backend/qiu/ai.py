"""DeepSeek AI 实战分析引擎：自主联网检索、网页正文精读、独立盘口与球风判断、账户余额监控。

特点：
- 密钥支持环境变量（DEEPSEEK_API_KEY / LLM_API_KEY）或本地文件 data/deepseek_key.txt
- 支持 DeepSeek Tool Calling（`web_search` 自主多维搜索 + `read_article` 正文精读），告别复读网页已有面板数据
- 内置官方 `/user/balance` 账户余额实时查询与缓存（供 `/admin` 监控预警）
- 本地文件缓存（含 context_hash 与 PROMPT_VERSION 过期检测）+ SSE 实时流式输出 + usage.py 调用/Token 记录
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

import pandas as pd
import requests

from . import config, detail, odds, usage, web_search

_KEY_PATH = config.ROOT / "data" / "deepseek_key.txt"
_CFG_PATH = config.ROOT / "data" / "ai_config.json"
_MATCH_CACHE_DIR = config.ROOT / "data" / "cache" / "ai" / "matches"
_DAILY_CACHE_DIR = config.ROOT / "data" / "cache" / "ai" / "daily"

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
PROMPT_VERSION = "v4"  # 合规升级：足球赛事量化研究与公开情报整理口径，旧缓存自动脱敏并标记待刷新
AVAILABLE_MODELS = [
    {"id": "deepseek-flash", "label": "DeepSeek V4.1 Flash"},
]

_BALANCE_LOCK = threading.Lock()
_BALANCE_CACHE: dict = {"expires_at": 0.0, "data": None}
_BALANCE_TTL_SEC = 60.0


# --------------------------------------------------------------------------- #
# 配置、密钥管理与账户余额监控（绝不向前端回传明文 Key）
# --------------------------------------------------------------------------- #
def api_key() -> str:
    for env_name in ("DEEPSEEK_API_KEY", "LLM_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    if _KEY_PATH.exists():
        try:
            for line in _KEY_PATH.read_text(encoding="utf-8").splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    return s
        except Exception:  # noqa: BLE001
            return ""
    return ""


def get_config() -> dict:
    base_url = (
        os.environ.get("DEEPSEEK_BASE_URL", "").strip()
        or os.environ.get("LLM_BASE_URL", "").strip()
        or DEFAULT_BASE_URL
    ).rstrip("/")
    return {"model": DEFAULT_MODEL, "base_url": base_url}


def _resolve_model(_requested: str | None = None) -> str:
    return DEFAULT_MODEL


def status() -> dict:
    key = api_key()
    cfg = get_config()
    return {
        "configured": bool(key),
        "model": cfg["model"],
        "available_models": AVAILABLE_MODELS,
    }


def _mark_balance_dirty() -> None:
    """发生新的模型消耗后缩短余额缓存剩余有效期，便于后台刷新即时看到扣费变化。"""
    with _BALANCE_LOCK:
        if _BALANCE_CACHE["expires_at"] > time.time() + 10.0:
            _BALANCE_CACHE["expires_at"] = time.time() + 10.0


def get_balance(*, force: bool = False) -> dict:
    """查询 DeepSeek 账户实时余额（默认缓存 60 秒，支持后台手动强制刷新）。"""
    key = api_key()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if not key:
        return {
            "configured": False,
            "ok": False,
            "is_available": False,
            "currency": "CNY",
            "total_balance": None,
            "granted_balance": None,
            "topped_up_balance": None,
            "checked_at": now_str,
            "error": "尚未配置 DeepSeek API Key",
        }

    now_ts = time.time()
    with _BALANCE_LOCK:
        cached = _BALANCE_CACHE.get("data")
        if not force and cached is not None and now_ts < float(_BALANCE_CACHE.get("expires_at") or 0.0):
            return dict(cached)

    cfg = get_config()
    base = cfg["base_url"].rstrip("/")
    base_root = base[:-3] if base.endswith("/v1") else base
    url = f"{base_root}/user/balance"

    try:
        resp = requests.get(
            url,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            timeout=(4, 6),
        )
        if resp.status_code != 200:
            err = f"余额接口返回 HTTP {resp.status_code}"
            if resp.status_code == 401:
                err = "DeepSeek API Key 无效或已过期"
            elif resp.status_code == 404:
                err = "当前自定义接口地址不支持 /user/balance 查询"
            raise RuntimeError(err)
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        with _BALANCE_LOCK:
            fallback = _BALANCE_CACHE.get("data")
        if fallback and not force:
            out = dict(fallback)
            out["stale_error"] = str(exc)[:120]
            return out
        return {
            "configured": True,
            "ok": False,
            "is_available": False,
            "currency": "CNY",
            "total_balance": None,
            "granted_balance": None,
            "topped_up_balance": None,
            "checked_at": now_str,
            "error": str(exc)[:120],
        }

    infos = payload.get("balance_infos") or []
    picked = next((x for x in infos if x.get("currency") == "CNY"), infos[0] if infos else {})

    def _to_float(v) -> float | None:
        try:
            f = float(v)
            return round(f, 4) if math.isfinite(f) else None
        except (TypeError, ValueError):
            return None

    res = {
        "configured": True,
        "ok": True,
        "is_available": bool(payload.get("is_available", True)),
        "currency": str(picked.get("currency") or "CNY"),
        "total_balance": _to_float(picked.get("total_balance")),
        "granted_balance": _to_float(picked.get("granted_balance")),
        "topped_up_balance": _to_float(picked.get("topped_up_balance")),
        "checked_at": now_str,
        "error": None,
    }
    with _BALANCE_LOCK:
        _BALANCE_CACHE["data"] = res
        _BALANCE_CACHE["expires_at"] = time.time() + _BALANCE_TTL_SEC
    return dict(res)


# --------------------------------------------------------------------------- #
# 缓存读写与上下文指纹
# --------------------------------------------------------------------------- #
def _safe_slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", s).strip("_") or "x"


def _match_cache_path(date_str: str, home: str, away: str) -> Path:
    return _MATCH_CACHE_DIR / _safe_slug(date_str) / f"{_safe_slug(home)}__{_safe_slug(away)}.json"


def _daily_cache_path(date_str: str) -> Path:
    return _DAILY_CACHE_DIR / f"{_safe_slug(date_str)}.json"


_JSON_MEM_LOCK = threading.Lock()
_JSON_MEM_CACHE: dict[str, tuple[float, dict]] = {}


def _sanitize_ai_record(rec: dict) -> dict:
    """对单场/每日 AI 分析记录做合规脱敏，确保正文、思考过程与参考来源均符合量化研究口径。"""
    out = dict(rec)
    if out.get("content"):
        out["content"] = odds.sanitize_compliance_text(out["content"])
    if out.get("reasoning"):
        out["reasoning"] = odds.sanitize_compliance_text(out["reasoning"])
    if "sources" in out and isinstance(out.get("sources"), list):
        out["sources"] = odds.sanitize_sources(out["sources"])
    return out


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        mt = path.stat().st_mtime
        k = str(path)
        with _JSON_MEM_LOCK:
            hit = _JSON_MEM_CACHE.get(k)
            if hit and hit[0] == mt:
                return hit[1]
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = _sanitize_ai_record(data)
            with _JSON_MEM_LOCK:
                _JSON_MEM_CACHE[k] = (mt, data)
                if len(_JSON_MEM_CACHE) > 256:
                    _JSON_MEM_CACHE.pop(next(iter(_JSON_MEM_CACHE)), None)
            return data
        return None
    except Exception:  # noqa: BLE001
        return None


def _write_json(path: Path, data: dict) -> None:
    data = _sanitize_ai_record(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(_clean_json(data), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)
    try:
        mt = path.stat().st_mtime
        with _JSON_MEM_LOCK:
            _JSON_MEM_CACHE[str(path)] = (mt, data)
    except Exception:  # noqa: BLE001
        pass


def _clean_json(val):
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if isinstance(val, dict):
        return {k: _clean_json(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_clean_json(x) for x in val]
    return val


def _hash_obj(obj: dict) -> str:
    raw = json.dumps(_clean_json(obj), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _sse(event: dict) -> str:
    return f"data: {json.dumps(_clean_json(event), ensure_ascii=False, allow_nan=False)}\n\n"


# --------------------------------------------------------------------------- #
# 上下文组装（注入主客分项、近期具体对手比分、主力名单等网页未直接摊开的深层底数）
# --------------------------------------------------------------------------- #
def _team_deep_brief(ctx: detail.Ctx, league: str, team: str, day: pd.Timestamp, venue_side: str) -> dict | None:
    try:
        from .standings import squad as squad_of, table as build_table, team_profile

        asof = day - pd.Timedelta(days=1)
        tbl = build_table(ctx.df, league, asof)
        row = next((r for r in (tbl.get("rows") or []) if r.get("team") == team), None)
        prof = team_profile(ctx.df, team, asof)
        sq = squad_of(ctx.df, team)

        out: dict = {}
        if row:
            out["table"] = {
                "rank": row.get("rank"),
                "total_teams": len(tbl.get("rows") or []),
                "played": row.get("played"),
                "points": row.get("points"),
                "w_d_l": f"{row.get('won')}-{row.get('drawn')}-{row.get('lost')}",
                "gf_ga": f"{row.get('gf')}:{row.get('ga')}",
                "ppg": row.get("ppg"),
            }
        if prof:
            out["venue_split"] = prof.get(venue_side)  # 主队看主场战绩，客队看客场战绩
            out["scored_profile"] = prof.get("scored")  # 场均进球与被零封场次
            out["recent_5_matches"] = [
                f"{m['date']} {'主' if m['venue'] == 'home' else '客'} {m['score']} {m['opponent_cn']}({m['result']})"
                for m in (prof.get("recent") or [])[:5]
            ]
        if sq and sq.get("players"):
            out["key_regulars"] = [
                f"{p['player_cn']}({p['starts']}次首发,{p['value']:.0f}M)"
                for p in sq["players"][:6]
            ]
        return out or None
    except Exception:  # noqa: BLE001
        return None


def _alerts_of(pred_data: dict | None, info_data: dict) -> list[str]:
    out: list[str] = []
    pnl = ((info_data.get("odds") or {}).get("pnl")) or (pred_data or {}).get("pnl") or {}
    if pnl.get("signal") == "retail_trap":
        out.append("retail_trap")
    ah = info_data.get("ah") or {}
    if ah.get("hot_favorite"):
        out.append("hot_favorite")
    lshock = (pred_data or {}).get("lineup_shock") or info_data.get("lineup_shock")
    lean = (pred_data or {}).get("lean")
    if detail._fav_heavy_rotation(lshock, lean):
        out.append("lineup_rotation")
    return out


def build_match_context(
    ctx: detail.Ctx,
    day: pd.Timestamp,
    item: dict,
    pred: dict | None,
    model_obj,
    market: dict | None,
) -> tuple[dict, str, str]:
    """构建单场深层底数上下文，返回 (context_dict, context_hash, mode)。"""
    from .names import cn
    from .postmatch import get as pm_get
    from .timeutil import beijing_full

    home, away = item["home"], item["away"]
    home_cn, away_cn = cn(home), cn(away)
    date_str = f"{day:%Y-%m-%d}"
    league = item["league"]
    league_cn = config.LEAGUES.get(league, league)
    finished = item.get("hg") is not None and item.get("ag") is not None
    mode = "postmatch" if finished else "prematch"

    pred_data = (
        detail.prediction_payload(item, pred, model_obj, market, ctx)
        if pred is not None
        else None
    )
    pm = pm_get(day, home, away) or {}
    info_data = detail.info_payload(
        item, pred, model_obj, ctx,
        stats=pm.get("stats"), lineups=pm.get("lineups"),
    )

    odds_raw = info_data.get("odds") or {}
    odds_compact = (
        {
            "consensus": odds_raw.get("consensus"),
            "n_books": odds_raw.get("n_books"),
            "open": odds_raw.get("open"),
            "close": odds_raw.get("close"),
            "live": odds_raw.get("live"),
            "pnl": odds_raw.get("pnl"),
        }
        if odds_raw
        else None
    )

    inj_raw = info_data.get("injuries") or {}
    inj_compact = {
        "home": [
            {"player": x.get("player_cn") or x.get("player"), "role": x.get("role"), "status": x.get("status")}
            for x in (inj_raw.get("home") or [])[:8]
        ],
        "away": [
            {"player": x.get("player_cn") or x.get("player"), "role": x.get("role"), "status": x.get("status")}
            for x in (inj_raw.get("away") or [])[:8]
        ],
    }

    if pred_data:
        if mode == "prematch":
            # 赛前模式刻意隐去我方量化模型胜平负结论（probs / conviction / expected_goals），
            # 杜绝 AI 偷看答案产生思维锚定，但完整保留市场让球、热度偏离、身价与攻防排名等客观审计底数
            model_block = {
                "over25": pred_data.get("over25"),
                "btts": pred_data.get("btts"),
                "squad_value_m": pred_data.get("squad_value"),
                "strength_rank": pred_data.get("strength"),
                "pnl": pred_data.get("pnl"),
                "alerts": _alerts_of(pred_data, info_data),
            }
        else:
            model_block = {
                "probs": pred_data.get("probs"),
                "pure_stat_probs": pred_data.get("pure_probs"),
                "conviction": pred_data.get("conviction"),
                "expected_goals": pred_data.get("expected_goals"),
                "over25": pred_data.get("over25"),
                "btts": pred_data.get("btts"),
                "squad_value_m": pred_data.get("squad_value"),
                "strength_rank": pred_data.get("strength"),
                "pnl": pred_data.get("pnl"),
                "alerts": _alerts_of(pred_data, info_data),
            }
    else:
        model_block = None

    context: dict = {
        "today": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "mode": mode,
        "match": {
            "date": date_str,
            "time_bj": beijing_full(day.date(), item.get("time") or ""),
            "league": league,
            "league_cn": league_cn,
            "home": home,
            "away": away,
            "home_cn": home_cn,
            "away_cn": away_cn,
            "status": "已完赛" if finished else ("赛果待更新" if item.get("stale") else "未开赛"),
            "result": {"h": item["hg"], "a": item["ag"]} if finished else None,
        },
        "teams_deep": {
            "home": _team_deep_brief(ctx, league, home, day, "home"),
            "away": _team_deep_brief(ctx, league, away, day, "away"),
        },
        "model_and_risk": model_block,
        "odds": odds_compact,
        "asian_handicap": info_data.get("ah"),
        "market_move": info_data.get("market_move") or (pred_data or {}).get("market_move"),
        "jingcai": info_data.get("jingcai"),
        "local_injuries": inj_compact,
        "schedule_fatigue": info_data.get("schedule") or (pred_data or {}).get("schedule"),
        "lineup_shock": info_data.get("lineup_shock") or (pred_data or {}).get("lineup_shock"),
        "clubelo_and_xg": info_data.get("ext_intel"),
        "h2h": info_data.get("h2h"),
        "postmatch_stats": info_data.get("stats"),
        "lineups": info_data.get("lineups"),
    }

    fingerprint = {
        "prompt": PROMPT_VERSION,
        "mode": mode,
        "result": context["match"]["result"],
        "probs": (pred_data or {}).get("probs"),
        "ah": context["asian_handicap"],
        "odds_open": (odds_compact or {}).get("open"),
        "odds_close": (odds_compact or {}).get("close"),
        "odds_live_now": ((odds_compact or {}).get("live") or {}).get("now"),
        "jingcai": context["jingcai"],
        "has_stats": bool(context["postmatch_stats"]),
        "has_lineups": bool(context["lineups"]),
        "lineup_heavy": (context["lineup_shock"] or {}).get("heavy_side"),
    }
    return _clean_json(context), _hash_obj(fingerprint), mode


def _extract_single_match_digest(rec: dict | None) -> str | None:
    """从已落盘的单场 AI 深度分析中提取核心定论（一句话判断 + 实战方向与比分），供每日焦点简报保持 100% 口径一致。"""
    if not rec or not rec.get("content"):
        return None
    txt = str(rec["content"]).strip()
    if not txt:
        return None

    # 切分 ### 小节，优先保留「一句话核心判断」和「比赛剧本推演」里的方向/比分要点
    sections = re.split(r"(?m)^#{2,4}\s+", txt)
    verdict = ""
    takeaways: list[str] = []
    for sec in sections:
        s = sec.strip()
        if not s:
            continue
        lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
        if not lines:
            continue
        head = lines[0]
        body = " ".join(lines[1:]) if len(lines) > 1 else ""
        if "核心判断" in head or "复盘定性" in head:
            verdict = body or head
        elif any(k in head for k in ("走势推演", "剧本", "方向", "复盘与下轮", "模型指标复盘", "市场基准")):
            for ln in lines[1:]:
                if any(k in ln for k in ("研究倾向", "倾向", "参考比分", "方向：", "比分：", "赛前", "关键观察")):
                    takeaways.append(ln.lstrip("-*• "))

    parts: list[str] = []
    if verdict:
        parts.append(f"核心定论：{verdict[:220]}")
    if takeaways:
        parts.append(" / ".join(takeaways)[:220])
    if not parts:
        compact = re.sub(r"\s+", " ", txt)
        return compact[:380] + ("…" if len(compact) > 380 else "")
    joined = " | ".join(parts)
    return joined[:460] + ("…" if len(joined) > 460 else "")


def build_daily_context(day: pd.Timestamp, day_payload: dict) -> tuple[dict, str, list[dict]]:
    """构建当日全景焦点简报上下文（自动注入全部已定稿的单场 AI 核心结论作为唯一事实源），返回 (context_dict, context_hash, focus_matches)。"""
    from . import jingcai

    date_str = f"{day:%Y-%m-%d}"
    jc_idx = jingcai.index()
    all_matches: list[dict] = []
    league_counts: list[dict] = []
    single_ai_cached = 0
    single_ai_sig: list[tuple[str, str, str]] = []

    for lg in day_payload.get("leagues") or []:
        ms = lg.get("matches") or []
        league_counts.append({
            "league_cn": lg.get("name"),
            "count": len(ms),
            "steady_count": lg.get("steady_count"),
        })
        for m in ms:
            home, away = m["home"], m["away"]
            jc = jc_idx.get((home, away)) if not m.get("result") else None
            m_rec = _read_json(_match_cache_path(date_str, home, away))
            digest = None
            if m_rec and m_rec.get("prompt_version") == PROMPT_VERSION:
                digest = _extract_single_match_digest(m_rec)
                if digest:
                    single_ai_cached += 1
                    single_ai_sig.append((home, away, str(m_rec.get("generated_at") or "")))
            all_matches.append({
                "league": m.get("league"),
                "league_cn": m.get("league_cn"),
                "time_bj": m.get("time_bj") or m.get("time"),
                "home": home,
                "away": away,
                "home_cn": m.get("home_cn"),
                "away_cn": m.get("away_cn"),
                "probs": m.get("probs"),
                "pure_probs": m.get("pure_probs"),
                "lean": m.get("lean"),
                "confidence": m.get("confidence"),
                "conviction": m.get("conviction"),
                "pnl_signal": m.get("pnl_signal"),
                "pnl_note": m.get("pnl_note"),
                "move_signal": m.get("move_signal"),
                "move_note": m.get("move_note"),
                "ucl_home": m.get("ucl_home"),
                "ucl_away": m.get("ucl_away"),
                "lineup_note": m.get("lineup_note"),
                "ah": m.get("ah"),
                "alerts": m.get("alerts") or [],
                "result": m.get("result"),
                "jingcai_num": jc.get("match_num") if jc else None,
                "single_match_ai": digest,
            })

    def _priority(m: dict) -> tuple:
        alerts = m.get("alerts") or []
        return (
            1 if alerts else 0,
            1 if m.get("conviction") == "high" else 0,
            1 if m.get("jingcai_num") else 0,
            float(m.get("confidence") or 0.0),
        )

    ranked = sorted(all_matches, key=_priority, reverse=True)
    finished_n = sum(1 for m in all_matches if m.get("result"))
    jc_n = sum(1 for m in all_matches if m.get("jingcai_num"))
    alerts_n = sum(1 for m in all_matches if m.get("alerts"))

    context = {
        "today": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "date": date_str,
        "summary": {
            "total": len(all_matches),
            "finished": finished_n,
            "upcoming": len(all_matches) - finished_n,
            "alerts": alerts_n,
            "jingcai_matched": jc_n,
            "single_ai_cached": single_ai_cached,
            "leagues": league_counts,
        },
        "matches": ranked[:28],
    }

    fp = {
        "prompt": PROMPT_VERSION,
        "editor_v": 2,
        "date": date_str,
        "total": len(all_matches),
        "finished": finished_n,
        "alerts": alerts_n,
        "jc": jc_n,
        "single_ai_sig": sorted(single_ai_sig),
        "top_keys": [
            (m["home"], m["away"], m["result"], m.get("confidence"), m["jingcai_num"])
            for m in ranked[:12]
        ],
    }
    return _clean_json(context), _hash_obj(fp), ranked[:6]


def get_match_cache(date_str: str, home: str, away: str, current_hash: str) -> tuple[dict | None, bool]:
    rec = _read_json(_match_cache_path(date_str, home, away))
    if not rec:
        return None, False
    stale = bool(current_hash and rec.get("context_hash") != current_hash)
    return rec, stale


def quick_match_cache_status(
    date_str: str,
    home: str,
    away: str,
    *,
    finished: bool,
) -> tuple[dict | None, bool, str]:
    """极速检查单场 AI 缓存（< 0.1ms，不触发模型拟合与积分榜计算）。"""
    mode = "postmatch" if finished else "prematch"
    rec = _read_json(_match_cache_path(date_str, home, away))
    if not rec:
        return None, False, mode
    stale = bool(
        rec.get("prompt_version") != PROMPT_VERSION
        or rec.get("model") != DEFAULT_MODEL
        or rec.get("mode") != mode
    )
    return rec, stale, mode


def get_daily_cache(date_str: str, current_hash: str) -> tuple[dict | None, bool]:
    rec = _read_json(_daily_cache_path(date_str))
    if not rec:
        return None, False
    stale = bool(current_hash and rec.get("context_hash") != current_hash)
    return rec, stale


# --------------------------------------------------------------------------- #
# DeepSeek 自主搜索工具定义与多轮 Agent 流式执行器
# --------------------------------------------------------------------------- #
_WEB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "自主搜索互联网最新公开足球报道（支持中英文混合下发 1~4 条查询词）。"
                "强烈建议同时发一条英文（如 'Mainz vs Union Berlin preview team news injury predicted lineup'）"
                "和一条中文（如 '美因茨 柏林联合 伤停 首发 战意 欧战'），搜集网页面板之外的真实增量情报："
                "最新伤停/停赛/复出、主帅赛前发布会发言、周中欧战或杯赛体能消耗、换帅与更衣室动态、争冠保级战意与技战术相克。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "1~4 条针对性的搜索关键词（可含英文队名与中文队名）",
                    }
                },
                "required": ["queries"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_article",
            "description": (
                "读取 web_search 结果中 1~2 篇高价值赛前前瞻或伤停报道的正文摘录"
                "（传入直连新闻 URL，不要传 news.google.com 跳转链接），深挖预计首发名单、关键伤员细节与主帅原话。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "urls": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "1~2 个来自搜索结果的真实报道 URL",
                    }
                },
                "required": ["urls"],
            },
        },
    },
]


def _friendly_api_error(status_code: int, body: str) -> str:
    if status_code == 401:
        return "后端 DeepSeek API Key 无效或已过期，请检查服务端配置。"
    if status_code == 402:
        return "后端 DeepSeek 账户余额不足，请前往后台检查并充值。"
    if status_code == 429:
        return "DeepSeek 请求过于频繁或触发限流，请稍后再试。"
    if status_code >= 500:
        return f"DeepSeek 服务端暂时繁忙（HTTP {status_code}），请稍后重试。"
    snippet = body.strip().replace("\n", " ")[:140]
    return f"DeepSeek 调用失败（HTTP {status_code}）：{snippet}"


def _merge_sources(existing: list[dict], new_items: list[dict], max_total: int = 12) -> tuple[list[dict], list[tuple[int, dict]]]:
    """将新搜到的条目去重并入总列表，返回 (合并后总列表, [(全局编号1-based, 条目), ...])。"""
    merged = list(existing)
    url_to_idx = {x.get("url"): i + 1 for i, x in enumerate(merged) if x.get("url")}
    indexed_batch: list[tuple[int, dict]] = []

    for it in new_items:
        u = it.get("url") or ""
        if not u:
            continue
        if u in url_to_idx:
            indexed_batch.append((url_to_idx[u], it))
            continue
        if len(merged) >= max_total:
            continue
        merged.append(it)
        idx = len(merged)
        url_to_idx[u] = idx
        indexed_batch.append((idx, it))

    return merged, indexed_batch


def _format_indexed_sources(indexed_items: list[tuple[int, dict]]) -> str:
    if not indexed_items:
        return "（该组关键词未检索到相关近期公开报道，可换用英文队名或球队近期热点词再试，或基于已有资料判断。）"
    lines: list[str] = []
    for idx, s in indexed_items:
        prefix = f"[{idx}] "
        if s.get("match"):
            prefix += f"({s['match']}) "
        meta = " · ".join(x for x in (s.get("source"), s.get("published")) if x)
        line = f"{prefix}{s['title']}"
        if meta:
            line += f"（{meta}）"
        if s.get("snippet"):
            line += f"\n    摘要：{s['snippet']}"
        line += f"\n    URL：{s['url']}"
        lines.append(line)
    return "\n".join(lines)


_DSML_RE = re.compile(r"<[｜|]{1,2}DSML[｜|]{1,2}[\s\S]*", re.IGNORECASE)


def _strip_dsml(text: str) -> str:
    """兜底剥离极端情况下泄露的原生 DSML 工具调用标记。"""
    if not text:
        return ""
    return _DSML_RE.sub("", text).strip()


def _call_deepseek_once(
    messages: list[dict],
    *,
    model: str,
    max_tokens: int,
    tools: list[dict] | None = None,
    tool_choice: str | None = None,
    temperature: float = 0.55,
) -> Iterator[tuple[str, object]]:
    """单轮流式请求 DeepSeek，实时 yield ('reasoning'|'delta', str)，结束时 yield ('turn_end', dict)。"""
    key = api_key()
    if not key:
        raise RuntimeError("后端尚未内置 DeepSeek API Key（需在服务端设置 DEEPSEEK_API_KEY 或 data/deepseek_key.txt）。")

    cfg = get_config()
    base = cfg["base_url"].rstrip("/")
    url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"

    payload: dict = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        if tool_choice:
            payload["tool_choice"] = tool_choice
    if "reasoner" not in model.lower():
        payload["temperature"] = temperature

    try:
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            json=payload,
            stream=True,
            timeout=(12, 120),
        )
    except requests.exceptions.Timeout as exc:
        raise RuntimeError("连接 DeepSeek 超时，请检查网络后重试。") from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"无法连接 DeepSeek：{exc}") from exc

    if resp.status_code != 200:
        err_body = ""
        try:
            err_body = resp.text[:300]
        except Exception:  # noqa: BLE001
            pass
        resp.close()
        raise RuntimeError(_friendly_api_error(resp.status_code, err_body))

    resp.encoding = "utf-8"
    rc_parts: list[str] = []
    content_parts: list[str] = []
    tc_map: dict[int, dict] = {}
    total_tokens = 0

    try:
        for raw_line in resp.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            u_obj = chunk.get("usage")
            if isinstance(u_obj, dict) and u_obj.get("total_tokens"):
                total_tokens = int(u_obj["total_tokens"])

            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}

            rc = delta.get("reasoning_content")
            if rc:
                s_rc = str(rc)
                rc_parts.append(s_rc)
                yield ("reasoning", s_rc)

            txt = delta.get("content")
            if txt:
                s_txt = str(txt)
                content_parts.append(s_txt)
                yield ("delta", s_txt)

            for tc in delta.get("tool_calls") or []:
                idx = int(tc.get("index") or 0)
                cur = tc_map.setdefault(
                    idx,
                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                )
                if tc.get("id"):
                    cur["id"] = str(tc["id"])
                fn = tc.get("function") or {}
                if fn.get("name"):
                    cur["function"]["name"] += str(fn["name"])
                if fn.get("arguments"):
                    cur["function"]["arguments"] += str(fn["arguments"])
    finally:
        resp.close()

    tool_calls = [tc_map[k] for k in sorted(tc_map) if tc_map[k]["function"]["name"]]
    yield (
        "turn_end",
        {
            "reasoning": "".join(rc_parts),
            "content": "".join(content_parts),
            "tool_calls": tool_calls,
            "total_tokens": total_tokens,
        },
    )


def run_deepseek_agent(
    base_messages: list[dict],
    *,
    model: str | None = None,
    max_tokens: int = 8192,
    usage_tag: str = "ai_match",
    web_search_enabled: bool = True,
    fallback_search_fn: Callable[[], list[dict]] | None = None,
    max_tool_rounds: int = 2,
) -> Iterator[tuple[str, object]]:
    """带自主搜索与网页精读循环的流式执行器。

    产出的事件元组：
    - ('status', str)
    - ('sources', list[dict])
    - ('reasoning', str)
    - ('delta', str)
    """
    use_model = _resolve_model(model)
    messages = [dict(m) for m in base_messages]
    collected_sources: list[dict] = []
    recorded_call = False

    for step in range(max_tool_rounds + 1):
        is_final_step = (not web_search_enabled) or (step >= max_tool_rounds)
        # 注意：当历史消息已含 tool_calls 时，必须继续携带 tools schema 并设 tool_choice='none'，
        # 否则模型继续尝试发工具调用时会把原始 DSML 标记当普通文本吐出
        req_tools = _WEB_TOOLS if web_search_enabled else None
        req_choice = "none" if (web_search_enabled and is_final_step) else ("auto" if web_search_enabled else None)

        turn_info: dict = {}
        step_deltas: list[str] = []
        streamed_final_live = is_final_step

        for kind, payload in _call_deepseek_once(
            messages,
            model=use_model,
            max_tokens=max_tokens,
            tools=req_tools,
            tool_choice=req_choice,
        ):
            if not recorded_call:
                recorded_call = True
                try:
                    usage.record("deepseek", 1, tag=usage_tag)
                except Exception:  # noqa: BLE001
                    pass
                _mark_balance_dirty()

            if kind == "turn_end":
                turn_info = payload  # type: ignore[assignment]
                tok = int(turn_info.get("total_tokens") or 0)
                if tok > 0:
                    try:
                        usage.record("deepseek_tokens", tok, tag=usage_tag)
                    except Exception:  # noqa: BLE001
                        pass
            elif kind == "reasoning":
                yield ("reasoning", payload)
            elif kind == "delta":
                s_txt = str(payload)
                step_deltas.append(s_txt)
                # 最终汇总轮（tool_choice='none'）直接边生成边向前端实时流式推送文字！
                if streamed_final_live and "DSML" not in s_txt and "<｜" not in s_txt and "<｜｜" not in s_txt:
                    yield ("delta", s_txt)

        tool_calls: list[dict] = turn_info.get("tool_calls") or []
        if not tool_calls:
            if not streamed_final_live:
                clean_full = _strip_dsml("".join(step_deltas))
                if clean_full:
                    yield ("delta", clean_full)
                    return
            else:
                return

        # 存在工具调用：若过渡思考文字存在，并入 reasoning 展示，不污染最终分析正文
        if step_deltas and not streamed_final_live:
            preface = _strip_dsml("".join(step_deltas))
            if preface:
                yield ("reasoning", f"\n[检索规划] {preface}\n")

        messages.append({
            "role": "assistant",
            "content": _strip_dsml("".join(step_deltas)) or None,
            "reasoning_content": turn_info.get("reasoning") or "",
            "tool_calls": tool_calls,
        })

        last_round_notice = (
            "\n\n【系统提示：已完成全部检索轮次，请勿再发起任何工具调用，接下来请立即综合全部情报直接输出最终中文分析正文！】"
            if step + 1 >= max_tool_rounds
            else ""
        )

        for i_tc, tc in enumerate(tool_calls):
            fn_name = tc["function"]["name"]
            raw_args = tc["function"]["arguments"] or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else {}
            except json.JSONDecodeError:
                args = {}

            if fn_name == "web_search":
                qs = [str(x).strip() for x in (args.get("queries") or []) if str(x).strip()][:4]
                label_q = " / ".join(qs[:2])[:48] if qs else "赛前动态"
                yield ("status", f"正在自主检索：{label_q}…")
                found = web_search.search_custom_queries(qs, limit=8) if qs else []
                if not found and not collected_sources and fallback_search_fn is not None:
                    found = fallback_search_fn()
                collected_sources, indexed = _merge_sources(collected_sources, found, max_total=12)
                yield ("sources", list(collected_sources))
                tool_text = _format_indexed_sources(indexed)
            elif fn_name == "read_article":
                urls = [str(x).strip() for x in (args.get("urls") or []) if str(x).strip()][:2]
                yield ("status", f"正在精读赛前报道正文（{len(urls)} 篇）…")
                articles = web_search.read_articles(urls, max_articles=2, max_chars=1800)
                parts = []
                for art in articles:
                    hdr = f"URL: {art.get('url')}"
                    if art.get("title"):
                        hdr += f"\n标题: {art['title']}"
                    parts.append(f"{hdr}\n正文摘录:\n{art.get('excerpt')}")
                tool_text = "\n\n---\n\n".join(parts) if parts else "（未传入有效 URL）"
            else:
                tool_text = f"未知工具：{fn_name}"

            if i_tc == len(tool_calls) - 1 and last_round_notice:
                tool_text += last_round_notice

            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": tool_text,
            })

        yield ("status", f"DeepSeek（{use_model}）正在综合情报推导独立判断…")


# --------------------------------------------------------------------------- #
# Prompt 模板（足球赛事量化研究与技战术公开情报整理）
# --------------------------------------------------------------------------- #
_SYSTEM_RULES = """你是一名专业、客观、洞察力敏锐的欧洲五大联赛足球战术研究员与体育数据分析师，正在为「绿茵数研」足球赛事量化研究工具撰写赛前/赛后数据情报整理报告。

【第一原则：独立去锚定研判，拒绝复读网页面板基础数字！】
1. 页面上已经展示了积分排名、总战绩与基础市场基准数字；在赛前模式下，系统已刻意隐去本站量化模型的胜平负概率与高置信结论，避免产生任何先入为主的锚定——请你完全独立地完成交叉审计！
2. 严禁把面板上的数字重新念一遍凑字数，也严禁空谈“Brier 误差多少”之类的内部回测套话。
3. 本地底数 `<local_baseline>` 里的深层数据（主客场分项反差、近 5 场对手强弱含金量、零封/被零封场次、ClubElo 欧战战力与近 10 场滚动 xG/xGA 及临门转化回归 `clubelo_and_xg`、让球指数阈值、低溢价基准与主流参考基准分歧 `pnl`、临场系数与让球异动 `market_move`、欧冠双线体能 `schedule_fatigue`、官方首发完整度与轮换评估 `lineup_shock`）只用来帮你**发现数据异常、定位矛盾与做技战术交叉验证**。
   - 若 `lineup_shock` 已存在（说明官方 11 人首发已公布），必须直接结合主客双方的常规主力首发数、核心身价完整度与缺席/替补核心球员做判断，切勿继续空谈“预计首发”；
   - 若 `market_move` 显示临场正向强化（`steam`）、反向异动（`drift`）、让球深升/浅升或让球回退（`retreat`），以及 `schedule_fatigue` 显示 4 天内前后有欧冠双线任务，必须在分析中正面评估其对比赛节奏和胜负门槛的影响。

【第二原则：主动检索场外公开资讯，补充数据面板看不到的信息！】
4. 只要工具栏开启了 `web_search`，在动笔前**必须主动调用 `web_search`**（强烈建议同时检索英文 `'Home vs Away preview team news injury predicted lineup'` 与中文 `'主队 客队 伤停 首发 赛程 战术'`），必要时对非 `news.google.com` 的直连前瞻链接调用 `read_article` 精读正文，重点整理：
   - **关键伤停与复出**：核心射手、中场组织者、主力中卫或门将是否缺阵或复出？主帅赛前发布会透露了什么阵容信号？
   - **体能与赛程密度**：周中是否刚踢完欧冠/欧联/欧协联或国内杯赛？两队休息天数差多少？是否存在轮换可能？
   - **比赛背景与战意**：保级关键战、欧战席位争夺、争冠抢分、新帅上任战术调整或球队士气状态？
   - **技战术风格对位**：主队阵地战破密集防守能力如何？客队是低位防守反击还是高位压迫对攻？定位球攻防强弱如何？

【第三原则：观点鲜明、逻辑严谨】
5. 结合检索到的公开情报 + 两队技战术特征 + 当前让球指数阈值（例如 `-1.25` 意味着市场预期净胜 2 球才完全覆盖、`-0.75` 需至少赢 1 球、`hot_favorite` 极端过热加深或 `retail_trap` 热度偏离信号），清晰回答核心研究问题：
   - **当前市场基准与双方真实基本面是否匹配？是否存在过度高估或热度偏离？**
   - **你的综合研判倾向是什么？**（明确说明更倾向哪方不败/取胜、强队是否具备净胜覆盖让球阈值的能力、比赛进球节奏偏快还是偏慢，以及 1~2 个符合战术推演的参考比分）
   - **最可能改变比赛走向的关键临场变量是什么？**（如某核心球员赛前首发确认情况、赛前系数大幅异动等）

【事实诚实边界与合规红线（必须严格遵守！）】
6. 凡引用联网检索到的伤停、言论、赛程等公开事实，句末用 `[1]`、`[2]` 标注来源编号；未查到的细节坦率说明“公开报道未提及”，绝不捏造伤员名字或假消息。
7. 语言干练专业、短句为主、重点加粗，保持体育数据研究与技战术分析口吻。
8. **绝对合规红线**：正文中**严禁出现任何境外博彩/赌博平台中英文名称或缩写**，也**严禁使用任何博彩/荐彩黑话**（如“庄家/盘口/亚盘/欧盘/赔率/抽水/诱盘/阻上/稳胆/胆材/买球/下注/投注/推单/博冷/梭哈/包赢”等），一律使用规范的量化与足球术语（如“低溢价基准”“主流参考源”“让球指数”“参考系数”“热度偏离”“高置信样本”“低概率方向”）。"""


def _match_user_prompt(context: dict, web_used: bool) -> str:
    mode = context.get("mode", "prematch")
    m = context["match"]
    ctx_json = json.dumps(context, ensure_ascii=False, separators=(",", ":"))

    if mode == "postmatch":
        search_hint = (
            f"请先调用 `web_search` 搜索 `{m['home']} vs {m['away']} match report` 与 `{m['home_cn']} {m['away_cn']} 战报 复盘`，"
            "查清红点球、关键进球过程、门将扑救或战术转折点，再输出赛后复盘。"
            if web_used
            else "本次未启用联网检索，请结合赛后技术统计与赛前数据指标做复盘。"
        )
        sections = (
            "本场比赛已完赛。请不要干巴巴复述比分和控球率，撰写一份有洞察力的**量化与技战术赛后复盘**（约 400–650 字），按以下小节输出：\n"
            "### 一句话复盘定性（实力压制 / 战术克制 / 红点球或终结效率导致的场面与比分背离）\n"
            "### 决定走势的真实转折点（结合战报资讯与关键统计还原比赛过程）\n"
            "### 模型指标复盘与下轮观察（赛前数据信号是否有先兆？两队暴露的真实状态下轮应如何评估？）"
        )
    else:
        search_hint = (
            f"请务必先调用 `web_search` 自主检索本场最新公开资讯（建议同时查英文 `{m['home']} vs {m['away']} preview team news injury lineup` "
            f"和中文 `{m['home_cn']} {m['away_cn']} 伤停 首发 战术`；若看到直连深度前瞻链接可调用 `read_article` 精读正文），然后再输出分析！"
            if web_used
            else "本次未启用联网检索，请深挖本地主客分项、近期对手含金量与市场因子结构给出独立研判。"
        )
        sections = (
            "本场比赛尚未开赛。用户已在网页看到胜平负概率和排名，**切勿复读面板数字凑字数**！\n"
            "请按以下 4 个专业小节输出你的量化与技战术研判（总字数约 450–750 字）：\n"
            "### 一句话核心判断\n"
            "（开门见山给出综合研判：胜平负倾向、强队是否具备覆盖让球指数阈值的净胜能力、进球节奏偏开放还是偏谨慎，以及判断置信度。）\n"
            "### 场外公开资讯与技战术对位\n"
            "（重点整理搜到的最新伤停复出、预计首发变量、周中杯赛/欧战体能消耗、赛事战意 `[编号]`，以及两队战术打法和主客场成色碰撞后的场面特征。）\n"
            "### 市场基准与基本面交叉验证\n"
            "（剖析当前让球指数门槛深浅，结合低溢价核心基准与主流参考源的分歧及历史交手含金量，判断当前市场定价是与实力吻合、深度强化还是存在热度偏离。）\n"
            "### 比赛走势推演与赛前关键观察点\n"
            "（给出比赛走势推演、明确的研究倾向总结、1~2 个最契合战术逻辑的参考比分，并明确列出 2~3 条可核验的**当场关注事项**：① 阵容与关键球员首发/轮换确认点；② 让球指数与临场参考系数变动触发条件，明确写清满足什么条件才认可主/客胜或应转向防平/受让。）\n\n"
            "最后请务必另起一行，严格输出一行机器可读的结构化研判标签（lean 仅填 H/D/A 代表你的首选主胜/平局/客胜倾向；scores 为 1~2 个参考比分如 [\"2-1\",\"1-0\"]；hedge_draw 表示是否提示防平/爆冷风险；summary 为 28 字内核心结论）：\n"
            "<!--AI_VERDICT:{\"lean\":\"H\",\"scores\":[\"2-1\",\"2-0\"],\"hedge_draw\":false,\"summary\":\"一句话核心判断\"}-->"
        )

    return f"{search_hint}\n\n{sections}\n\n<local_baseline>\n{ctx_json}\n</local_baseline>"


def _daily_user_prompt(context: dict, web_used: bool) -> str:
    ctx_json = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    summary = context.get("summary") or {}
    single_cached = int(summary.get("single_ai_cached") or 0)
    total = int(summary.get("total") or 0)

    if single_cached > 0:
        consistency_rule = (
            "【口径一致性最高原则——作为总编辑，严禁与本站已定稿的单场 AI 报告自相矛盾！】\n"
            f"- `<local_baseline>` 中已有 **{single_cached}/{total}** 场比赛附带了 `single_match_ai` 字段，那是本工具刚逐场联网核查伤停、体能与市场因子后定稿的单场结论。\n"
            "- 你必须 **100% 忠于对应场次的 `single_match_ai` 方向、让球阈值判断与比分倾向**：\n"
            "  * 若某场 `single_match_ai` 明确提示“净胜覆盖深度让球困难 / 受让方具韧性 / 存在偏离隐患”，综述**严禁**把它归入「高置信实力样本」，只能归入「热度偏离与深度阈值预警」或如实注明“难净胜多球”！\n"
            "  * 「高置信实力样本」只能从 `single_match_ai` 明确认可实力优势的场次中挑选；「热度偏离与冷门防范观察」只能从单场明确预警的场次中挑选；进球节奏看点同样须与单场一致。\n"
        )
        if single_cached >= total:
            search_hint = (
                f"{consistency_rule}\n"
                "当日全部场次均已完成单场公开资讯整理（见各场 `single_match_ai`），**无需重复调用 `web_search` 查单场伤停**，请直接横向归类、提炼与重点排序，输出高质量当日赛事综述！"
            )
        else:
            search_hint = (
                f"{consistency_rule}\n"
                + (
                    "对于已有 `single_match_ai` 的场次无需重复搜索；仅对尚缺单场整理且值得关注的焦点场次按需调用 `web_search` 补查，再汇总输出综述。"
                    if web_used
                    else "请基于已有单场结论与市场因子结构横向提炼输出综述。"
                )
            )
    else:
        search_hint = (
            "请先调用 `web_search` 针对今日最受关注的 3~4 场焦点对阵检索最新伤停、周中欧战轮换与战意动态，再汇总成当日综述。"
            if web_used
            else "本次未启用联网检索，请基于市场因子结构与对阵格局输出综述。"
        )

    sections = (
        f"请为 **{context['date']}** 撰写一份专业、凝练、与全站单场报告口径高度统一的「每日赛事量化焦点综述」（约 550–850 字，严禁出现博彩/盘口黑话），按以下小节输出：\n"
        "### 当日赛程整体特征\n"
        "（概括今晚五大联赛整体赛程结构：例如欧战周后的体能消耗分布、强弱分化场次多还是保级卡位战多。）\n"
        "### 高置信实力样本（2~3 场）\n"
        "（严格从单场结论最扎实、基本面与低溢价基准高度共振的场次中挑出 2~3 场，讲清核心优势与让球阈值是否合理。）\n"
        "### 热度偏离与深度阈值预警（2~3 场）\n"
        "（重点指出单场报告已警示市场定价偏热、让球过深、存在伤停隐患或强队难净胜多球的样本，点明低概率方向韧性所在。）\n"
        "### 进球节奏与技战术焦点看点\n"
        "（点出 1~2 场攻防节奏最开放或最胶着的对决，给出与单场一致的预期进球与观赛看点。）"
    )
    return f"{search_hint}\n\n{sections}\n\n<local_baseline>\n{ctx_json}\n</local_baseline>"


# --------------------------------------------------------------------------- #
# 第二轨道：纯基本面独立盲测 AI（零模型结论、零市场盘口/赔率、零额外联网，低成本高正交）
# 127 场严格赛前零泄露回测实证：
# - 三方全一致（模型 == 市场审计 AI == 独立盲测 AI）：51.9% vs 任一分歧 30.4% (p = 0.0195)
# - 双 AI 同时分歧：模型暴跌至 25.0%，双 AI 反方向命中 45.0%
# - 盲测精确比分强共振（模型 Top-1 == 盲测首选比分）：20.8% vs 非共振 7.6% (p = 0.0293)
# --------------------------------------------------------------------------- #
_CAUSAL_ELO_LOCK = threading.Lock()
_CAUSAL_ELO_CACHE: dict[tuple[str, int], dict] = {}

_BLIND_SYS_PROMPT = """你是一位顶级的欧洲五大联赛独立足球分析师与战术球探，正在进行【完全盲测独立研判】。
注意：你不会被提供任何概率模型结论，也不会被提供任何市场参考系数或让球指数。你必须**完全独立地**仅凭下方严格赛前客观基本面数据与赛前公开新闻，判断本场比赛最可能出现的结果与比分。

【核心分析维度】
1. 真实实力与基本面底盘：综合赛前因果 Elo（长期实力 `elo_diff`、近期动量 `fast_elo_diff`、主客分离 `ha_elo_diff`）、阵容身价对比与近 10 场 xG/xGA 攻防差（`xgd10`）。
2. 回归陷阱识别：重点检查近 5 场 `finish_delta5`（进球显著高于 xG 说明终结超常、易回调；显著低于 xG 说明欠运、易反弹）与 `keeper_delta5`，切勿被表面连胜/连败迷惑。
3. 主客场反差与平局基因：对比主队主场战绩 vs 客队客场战绩（`venue_split`）、零封/被零封频次及历史交锋（`h2h`）。若强队客场乏力或弱队主场防守顽强，果断考虑平局或冷门。
4. 赛前伤停、轮换与欧战体能：细读 `schedule_fatigue`（3~4天内前后欧冠双线体能/留力风险）与 `frozen_prematch_news` 中的核心伤停、停赛、复出与主帅表态。

【判断纪律】
- 实事求是：强弱悬殊且无明显伤停/体能隐患时果断选强队（`confidence: "high"`, `hedge_draw: false`）；若存在胶着、平局基因、客场疲软、终结透支或欧冠轮换风险，如实选 `"D"` 或受让方，或在次选比分标出平局/冷门并设 `hedge_draw: true`。
- 严禁使用任何博彩黑话，保持客观专业的技战术与量化分析口吻。
- 必须且仅输出一个严格合法的 JSON 对象，不要输出任何额外文字：
{
  "lean": "H" | "D" | "A",
  "confidence": "high" | "medium" | "low",
  "scores": ["首选比分如2-1", "次选比分如1-1"],
  "hedge_draw": true | false,
  "upset_risk": true | false,
  "summary": "25~45字中文核心独立判断理由"
}
规则：`scores[0]` 的胜平负方向必须严格与 `lean` 一致！"""


def _strip_odds_text(s: str | None) -> str:
    """剥离新闻标题与摘要中的隐含数字系数与盘口表述，确保盲测轨道零市场锚定。"""
    if not s:
        return ""
    out = re.sub(r"\b[1-9]\d?\.\d{2}\b", "[NUM]", str(s))
    out = re.sub(r"[+-]?\d+(?:\.\d+)?/\d+(?:\.\d+)?", "[LINE]", out)
    out = re.sub(
        r"(?:赔率|欧赔|亚盘|初盘|终盘|水位|让半球|让一球|让球半|受让|盘口|竞彩|odds|handicap|moneyline|spread|betting|bookmaker)[^，。,.;；\n]{0,24}",
        "[MKT]",
        out,
        flags=re.IGNORECASE,
    )
    return out.strip()


def _causal_elo_rich(df: pd.DataFrame, day: pd.Timestamp) -> dict | None:
    """按比赛日缓存严格赛前（date < day）复合 Elo 状态，供盲测轨道毫秒级读取且绝对零未来泄露。"""
    day_ts = pd.Timestamp(day).normalize()
    date_str = f"{day_ts:%Y-%m-%d}"
    sub = df.dropna(subset=["hg", "ag"])
    sub = sub[pd.to_datetime(sub["date"]) < day_ts]
    if sub.empty:
        return None
    cache_key = (date_str, int(len(sub)))
    with _CAUSAL_ELO_LOCK:
        hit = _CAUSAL_ELO_CACHE.get(cache_key)
        if hit is not None:
            return hit
    try:
        from . import models as qmodels
        sub_s = sub.sort_values("date").reset_index(drop=True)
        _, _, rich = qmodels.compute_elo(sub_s, return_rich_state=True)
    except Exception:  # noqa: BLE001
        return None
    with _CAUSAL_ELO_LOCK:
        _CAUSAL_ELO_CACHE[cache_key] = rich
        if len(_CAUSAL_ELO_CACHE) > 24:
            _CAUSAL_ELO_CACHE.pop(next(iter(_CAUSAL_ELO_CACHE)), None)
    return rich


def _causal_elo_pair(df: pd.DataFrame, day: pd.Timestamp, home: str, away: str) -> dict | None:
    rich = _causal_elo_rich(df, day)
    if not rich:
        return None
    ratings = rich.get("ratings") or {}
    fast_r = rich.get("fast_ratings") or {}
    home_e = rich.get("home_elo") or {}
    away_e = rich.get("away_elo") or {}
    last_dt = rich.get("last_dt") or {}

    eh = float(ratings.get(home, 1500.0))
    ea = float(ratings.get(away, 1500.0))
    efh = float(fast_r.get(home, eh))
    efa = float(fast_r.get(away, ea))
    heh = float(home_e.get(home, eh))
    aea = float(away_e.get(away, ea))

    day_ts = pd.Timestamp(day).normalize()
    def _rest_days(team: str) -> float:
        dt_prev = last_dt.get(team)
        if dt_prev is None:
            return 7.0
        return float(max(2.0, min(14.0, (day_ts - pd.Timestamp(dt_prev).normalize()).days)))

    rest_h = _rest_days(home)
    rest_a = _rest_days(away)
    return {
        "elo_h": round(eh, 1),
        "elo_a": round(ea, 1),
        "elo_diff": round(eh - ea, 1),
        "fast_elo_diff": round(efh - efa, 1),
        "ha_elo_diff": round(heh - aea, 1),
        "rest_diff": round((rest_h - rest_a) / 7.0, 2),
    }


def build_blind_context(
    ctx: detail.Ctx,
    day: pd.Timestamp,
    league: str,
    home: str,
    away: str,
    *,
    frozen_sources: list[dict] | None = None,
) -> dict:
    """构建第二轨道完全盲测上下文（零模型概率、零盘口/赔率、零未来 ClubElo）。"""
    from . import ext_intel, ucl
    from .names import cn

    day_ts = pd.Timestamp(day).normalize()
    date_str = f"{day_ts:%Y-%m-%d}"
    df_before = ctx.df[ctx.df["date"] < day_ts]
    hb = _team_deep_brief(ctx, league, home, day_ts, "home")
    ab = _team_deep_brief(ctx, league, away, day_ts, "away")
    if hb:
        hb = {k: v for k, v in hb.items() if k != "key_regulars"}
    if ab:
        ab = {k: v for k, v in ab.items() if k != "key_regulars"}

    srcs = [
        {
            "title": _strip_odds_text(s.get("title"))[:120],
            "snippet": _strip_odds_text(s.get("snippet"))[:240],
            "source": s.get("source"),
            "published": s.get("published"),
        }
        for s in (frozen_sources or [])[:8]
        if isinstance(s, dict)
    ]

    return _clean_json({
        "match": {
            "date": date_str,
            "league": config.LEAGUES.get(league, league),
            "home": cn(home),
            "home_en": home,
            "away": cn(away),
            "away_en": away,
        },
        "causal_elo": _causal_elo_pair(ctx.df, day_ts, home, away),
        "squad_value_m": detail._squad_value_for(ctx, day_ts, home, away),
        "home_profile": hb,
        "away_profile": ab,
        "home_xg": ext_intel.team_xg_profile(ctx.df, home, asof=day_ts),
        "away_xg": ext_intel.team_xg_profile(ctx.df, away, asof=day_ts),
        "schedule_fatigue": ucl.match_schedule_context(day_ts, home, away, df_before),
        "h2h": detail._h2h(ctx.df, home, away, day_ts, n=5),
        "frozen_prematch_news": srcs,
    })


def _parse_blind_json(raw: str) -> dict | None:
    s = (raw or "").strip()
    if not s:
        return None
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[\s\S]*\}", s)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def run_blind_verdict(
    ctx: detail.Ctx,
    day: pd.Timestamp,
    league: str,
    home: str,
    away: str,
    *,
    frozen_sources: list[dict] | None = None,
    model: str | None = None,
) -> dict | None:
    """运行第二轨道纯基本面独立盲测（低成本 ~0.7 分/场，返回标准 blind_verdict 或 None）。"""
    key = api_key()
    if not key:
        return None
    from . import dual_verify

    payload_ctx = build_blind_context(ctx, day, league, home, away, frozen_sources=frozen_sources)
    user_msg = json.dumps(payload_ctx, ensure_ascii=False, separators=(",", ":"))
    messages = [
        {"role": "system", "content": _BLIND_SYS_PROMPT},
        {"role": "user", "content": user_msg},
    ]

    use_model = _resolve_model(model)
    cfg = get_config()
    base = cfg["base_url"].rstrip("/")
    url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"

    for attempt in range(2):
        body: dict = {
            "model": use_model,
            "messages": messages,
            "thinking": {"type": "enabled"} if attempt == 0 else {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "max_tokens": 4096,
        }
        if attempt == 0:
            body["reasoning_effort"] = "low"
        else:
            body["temperature"] = 0.25

        try:
            resp = requests.post(
                url,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json=body,
                timeout=(10, 75),
            )
            if resp.status_code != 200:
                continue
            try:
                usage.record("deepseek", 1, tag="ai_blind")
            except Exception:  # noqa: BLE001
                pass
            _mark_balance_dirty()
            data = resp.json()
            u_obj = data.get("usage") or {}
            tot_tok = int(u_obj.get("total_tokens") or 0)
            if tot_tok > 0:
                try:
                    usage.record("deepseek_tokens", tot_tok, tag="ai_blind")
                except Exception:  # noqa: BLE001
                    pass
            content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            obj = _parse_blind_json(content)
            if not obj:
                continue
            lean = str(obj.get("lean") or "").strip().upper()
            if lean not in ("H", "D", "A"):
                continue
            scores = dual_verify._norm_scores(obj.get("scores"))
            conf = str(obj.get("confidence") or "medium").strip().lower()
            if conf not in ("high", "medium", "low"):
                conf = "medium"
            summary = odds.sanitize_compliance_text(str(obj.get("summary") or "").strip())[:120]
            return {
                "lean": lean,
                "confidence": conf,
                "scores": scores,
                "hedge_draw": bool(obj.get("hedge_draw")),
                "upset_risk": bool(obj.get("upset_risk")),
                "summary": summary or None,
                "source": "blind_structured",
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        except Exception:  # noqa: BLE001
            if attempt == 0:
                time.sleep(1.0)
            continue
    return None


def attach_blind_verdict_to_cache(
    date_str: str,
    league: str,
    home: str,
    away: str,
    *,
    ctx: detail.Ctx | None = None,
    force: bool = False,
    model: str | None = None,
) -> dict | None:
    """为已落盘的赛前单场 AI 缓存补跑并写入独立盲测轨道 verdict。"""
    p = _match_cache_path(date_str, home, away)
    rec = _read_json(p)
    if not rec or rec.get("mode") != "prematch":
        return None
    if not force and isinstance(rec.get("blind_verdict"), dict) and rec["blind_verdict"].get("lean") in ("H", "D", "A"):
        return rec["blind_verdict"]
    if ctx is None:
        from . import predictions
        ctx = predictions.get_ctx()
    bv = run_blind_verdict(
        ctx,
        pd.Timestamp(date_str).normalize(),
        league,
        home,
        away,
        frozen_sources=rec.get("sources"),
        model=model,
    )
    if bv:
        rec = dict(rec)
        rec["blind_verdict"] = bv
        _write_json(p, rec)
    return bv


# --------------------------------------------------------------------------- #
# SSE 流式业务入口
# --------------------------------------------------------------------------- #
def _stream_match_analysis_from_ctx(
    date_str: str,
    context: dict,
    ctx_hash: str,
    mode: str,
    *,
    web_search_enabled: bool = True,
    refresh: bool = False,
    model: str | None = None,
) -> Iterator[str]:
    """基于已预构建的 (context, ctx_hash, mode) 流式生成单场 AI 独立实战分析（线程安全）。"""
    m = context["match"]
    home, away = m["home"], m["away"]
    use_model = _resolve_model(model)

    cached, stale = get_match_cache(date_str, home, away, ctx_hash)
    if (
        cached
        and not refresh
        and not stale
        and bool(cached.get("web_used")) == bool(web_search_enabled)
        and (not model or cached.get("model") == use_model)
    ):
        yield _sse({"type": "sources", "sources": cached.get("sources") or []})
        if cached.get("reasoning"):
            yield _sse({"type": "reasoning", "text": cached["reasoning"]})
        yield _sse({"type": "delta", "text": cached.get("content") or ""})
        yield _sse({"type": "done", "analysis": cached, "cached": True})
        return

    if not api_key():
        yield _sse({"type": "error", "message": "后端尚未配置 DeepSeek API Key（请在后端放置 data/deepseek_key.txt 或设置环境变量 DEEPSEEK_API_KEY）。"})
        return

    yield _sse({
        "type": "status",
        "message": (
            f"DeepSeek（{use_model}）正在自主规划检索词并搜集赛前情报…"
            if web_search_enabled
            else f"DeepSeek（{use_model}）正在推导{'赛后复盘' if mode == 'postmatch' else '赛前判断'}…"
        ),
    })

    messages = [
        {"role": "system", "content": _SYSTEM_RULES},
        {"role": "user", "content": _match_user_prompt(context, web_search_enabled)},
    ]

    def _fallback_search() -> list[dict]:
        return web_search.search_match_news(
            home, away, m["home_cn"], m["away_cn"], m["league_cn"], date_str, limit=8,
        )

    sources: list[dict] = []
    content_parts: list[str] = []
    reasoning_parts: list[str] = []

    try:
        for attempt in range(2):
            content_parts.clear()
            reasoning_parts.clear()
            for kind, payload in run_deepseek_agent(
                messages,
                model=use_model,
                max_tokens=8192,
                usage_tag="ai_match",
                web_search_enabled=web_search_enabled,
                fallback_search_fn=_fallback_search,
                max_tool_rounds=2,
            ):
                if kind == "status":
                    yield _sse({"type": "status", "message": odds.sanitize_compliance_text(str(payload))})
                elif kind == "sources":
                    sources = odds.sanitize_sources(payload)  # type: ignore[arg-type]
                    yield _sse({"type": "sources", "sources": sources})
                elif kind == "reasoning":
                    s = odds.sanitize_compliance_text(str(payload))
                    reasoning_parts.append(s)
                    yield _sse({"type": "reasoning", "text": s})
                elif kind == "delta":
                    s = odds.sanitize_compliance_text(str(payload))
                    content_parts.append(s)
                    # 避免末尾机器可读的 <!--AI_VERDICT:...--> 原始注释流式刷到正文
                    if "AI_VERDICT" not in s and "<!--" not in s:
                        yield _sse({"type": "delta", "text": s})
            if "".join(content_parts).strip():
                break
            if attempt == 0:
                yield _sse({"type": "status", "message": "DeepSeek 首次返回为空，正在自动重试…"})
    except Exception as exc:  # noqa: BLE001
        yield _sse({"type": "error", "message": str(exc)})
        return

    raw_content = odds.sanitize_compliance_text("".join(content_parts).strip())
    verdict = None
    try:
        from . import dual_verify
        content, verdict = dual_verify.strip_verdict_tag(raw_content)
        if verdict is None and mode == "prematch":
            verdict = dual_verify.parse_verdict_from_text(content, home_cn=m["home_cn"], away_cn=m["away_cn"])
    except Exception:  # noqa: BLE001
        content = raw_content
    reasoning = odds.sanitize_compliance_text("".join(reasoning_parts).strip()) or None
    sources = odds.sanitize_sources(sources)
    if not content:
        yield _sse({"type": "error", "message": "DeepSeek 返回内容为空，请重试。"})
        return

    blind_verdict = None
    if mode == "prematch":
        try:
            from . import predictions as _preds
            yield _sse({"type": "status", "message": "主报告已完成，正在运行独立盲测轨道（零模型零盘口）做三重核验…"})
            blind_verdict = run_blind_verdict(
                _preds.get_ctx(),
                pd.Timestamp(date_str).normalize(),
                str(m.get("league") or ""),
                home,
                away,
                frozen_sources=sources,
                model=use_model,
            )
        except Exception:  # noqa: BLE001
            blind_verdict = None

    record = {
        "date": date_str,
        "home": home,
        "away": away,
        "home_cn": m["home_cn"],
        "away_cn": m["away_cn"],
        "mode": mode,
        "model": use_model,
        "prompt_version": PROMPT_VERSION,
        "web_used": bool(web_search_enabled),
        "sources": sources,
        "content": content,
        "reasoning": reasoning,
        "verdict": verdict,
        "blind_verdict": blind_verdict,
        "context_hash": ctx_hash,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_json(_match_cache_path(date_str, home, away), record)
    yield _sse({"type": "done", "analysis": record, "cached": False})


def stream_match_analysis(
    ctx: detail.Ctx,
    day: pd.Timestamp,
    item: dict,
    pred: dict | None,
    model_obj,
    market: dict | None,
    *,
    web_search_enabled: bool = True,
    refresh: bool = False,
    model: str | None = None,
) -> Iterator[str]:
    date_str = f"{day:%Y-%m-%d}"
    context, ctx_hash, mode = build_match_context(ctx, day, item, pred, model_obj, market)
    yield from _stream_match_analysis_from_ctx(
        date_str,
        context,
        ctx_hash,
        mode,
        web_search_enabled=web_search_enabled,
        refresh=refresh,
        model=model,
    )


def stream_match_chat(
    ctx: detail.Ctx,
    day: pd.Timestamp,
    item: dict,
    pred: dict | None,
    model_obj,
    market: dict | None,
    *,
    question: str,
    history: list[dict],
    web_search_enabled: bool = True,
    model: str | None = None,
    on_complete: Callable[[dict], None] | None = None,
) -> Iterator[str]:
    q = (question or "").strip()
    if not q:
        yield _sse({"type": "error", "message": "请输入要追问的问题。"})
        return
    if not api_key():
        yield _sse({"type": "error", "message": "后端尚未配置 DeepSeek API Key（请在后端放置 data/deepseek_key.txt 或设置环境变量 DEEPSEEK_API_KEY）。"})
        return

    # 追问始终默认强制开启互联网实时检索补充资讯，不提供关闭选项
    web_search_enabled = True

    date_str = f"{day:%Y-%m-%d}"
    home, away = item["home"], item["away"]
    context, ctx_hash, _ = build_match_context(ctx, day, item, pred, model_obj, market)
    m = context["match"]
    use_model = _resolve_model(model)

    yield _sse({
        "type": "status",
        "message": f"DeepSeek（{use_model}）正在联网检索最新公开资讯并推导研判…",
    })

    cached, _ = get_match_cache(date_str, home, away, ctx_hash)
    ctx_json = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    system_prompt = (
        f"{_SYSTEM_RULES}\n\n"
        f"当前讨论场次：{date_str} {m['league_cn']} {m['home_cn']} ({home}) vs {m['away_cn']} ({away})。\n"
        "【问答回复原则】\n"
        "1. **第一句话正面回答用户的具体问题并给出明确研判**（如实分析双方技战术优劣、净胜覆盖让球阈值的难度、进球节奏倾向等），逻辑清晰不绕弯。\n"
        "2. **本对话始终开启实时联网检索**：回答前请主动调用 `web_search`（必要时配 `read_article`）补充最新互联网公开报道（最新伤停、预计首发、主帅发布会、战报、技战术与赛程体能背景），并在引用处标注 `[1]`、`[2]` 后再下结论。\n"
        "3. 严禁复读网页基础排名和概率数字，只挑真正支撑结论的 2~3 个硬核论据（如主客反差、伤停影响、体能与赛程差、让球阈值匹配度），篇幅控制在 200–450 字；全程严格使用合规的量化研究与技战术语言。\n\n"
        f"<local_baseline>\n{ctx_json}\n</local_baseline>"
    )
    if cached and cached.get("content") and cached.get("prompt_version") == PROMPT_VERSION:
        system_prompt += f"\n\n本场已生成的赛前深度分析（供保持前后逻辑连贯，切勿重复照抄）：\n{cached['content'][:1400]}"

    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    for msg in (history or [])[-8:]:
        role = msg.get("role")
        text = str(msg.get("content") or "").strip()
        if role in ("user", "assistant") and text:
            messages.append({"role": role, "content": text[:1500]})
    messages.append({"role": "user", "content": q})

    def _fallback_search() -> list[dict]:
        return web_search.search_followup_news(q, home, away, m["home_cn"], m["away_cn"], limit=6)

    sources: list[dict] = []
    content_parts: list[str] = []
    reasoning_parts: list[str] = []

    try:
        for attempt in range(2):
            content_parts.clear()
            reasoning_parts.clear()
            for kind, payload in run_deepseek_agent(
                messages,
                model=use_model,
                max_tokens=8192,
                usage_tag="ai_chat",
                web_search_enabled=web_search_enabled,
                fallback_search_fn=_fallback_search,
                max_tool_rounds=2,
            ):
                if kind == "status":
                    yield _sse({"type": "status", "message": odds.sanitize_compliance_text(str(payload))})
                elif kind == "sources":
                    sources = odds.sanitize_sources(payload)  # type: ignore[arg-type]
                    yield _sse({"type": "sources", "sources": sources})
                elif kind == "reasoning":
                    s = odds.sanitize_compliance_text(str(payload))
                    reasoning_parts.append(s)
                    yield _sse({"type": "reasoning", "text": s})
                elif kind == "delta":
                    s = odds.sanitize_compliance_text(str(payload))
                    content_parts.append(s)
                    yield _sse({"type": "delta", "text": s})
            if "".join(content_parts).strip():
                break
            if attempt == 0:
                yield _sse({"type": "status", "message": "DeepSeek 首次返回为空，正在自动重试…"})
    except Exception as exc:  # noqa: BLE001
        yield _sse({"type": "error", "message": str(exc)})
        return

    content = odds.sanitize_compliance_text("".join(content_parts).strip())
    reasoning = odds.sanitize_compliance_text("".join(reasoning_parts).strip()) or None
    sources = odds.sanitize_sources(sources)
    if not content:
        yield _sse({"type": "error", "message": "DeepSeek 返回内容为空，请重试。"})
        return

    reply_obj = {
        "role": "assistant",
        "content": content,
        "reasoning": reasoning,
        "sources": sources,
        "model": use_model,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if on_complete is not None:
        try:
            on_complete(reply_obj)
        except Exception:  # noqa: BLE001
            pass

    yield _sse({
        "type": "done",
        "reply": reply_obj,
    })


def stream_daily_brief(
    day: pd.Timestamp,
    day_payload: dict,
    *,
    web_search_enabled: bool = True,
    refresh: bool = False,
    model: str | None = None,
) -> Iterator[str]:
    date_str = f"{day:%Y-%m-%d}"
    context, ctx_hash, focus = build_daily_context(day, day_payload)
    if (context["summary"]["total"] or 0) == 0:
        yield _sse({"type": "error", "message": f"{date_str} 当日暂无比赛，无法生成简报。"})
        return

    use_model = _resolve_model(model)
    cached, stale = get_daily_cache(date_str, ctx_hash)
    if (
        cached
        and not refresh
        and not stale
        and bool(cached.get("web_used")) == bool(web_search_enabled)
        and (not model or cached.get("model") == use_model)
    ):
        yield _sse({"type": "sources", "sources": cached.get("sources") or []})
        if cached.get("reasoning"):
            yield _sse({"type": "reasoning", "text": cached["reasoning"]})
        yield _sse({"type": "delta", "text": cached.get("content") or ""})
        yield _sse({"type": "done", "brief": cached, "cached": True})
        return

    if not api_key():
        yield _sse({"type": "error", "message": "后端尚未配置 DeepSeek API Key（请在后端放置 data/deepseek_key.txt 或设置环境变量 DEEPSEEK_API_KEY）。"})
        return

    yield _sse({"type": "status", "message": f"DeepSeek（{use_model}）正在汇总当日公开赛况并撰写赛事量化综述…"})

    messages = [
        {"role": "system", "content": _SYSTEM_RULES},
        {"role": "user", "content": _daily_user_prompt(context, web_search_enabled)},
    ]

    summary = context.get("summary") or {}
    all_singles_ready = (
        int(summary.get("total") or 0) > 0
        and int(summary.get("single_ai_cached") or 0) >= int(summary.get("total") or 0)
    )
    agent_web = bool(web_search_enabled) and (not all_singles_ready)

    def _collect_single_sources() -> list[dict]:
        merged: list[dict] = []
        seen_u: set[str] = set()
        for m in (context.get("matches") or [])[:12]:
            rec = _read_json(_match_cache_path(date_str, m["home"], m["away"]))
            if not rec:
                continue
            label = f"{m.get('home_cn') or m['home']} vs {m.get('away_cn') or m['away']}"
            for s in (rec.get("sources") or [])[:2]:
                u = s.get("url") or ""
                if not u or u in seen_u:
                    continue
                seen_u.add(u)
                merged.append({**s, "match": s.get("match") or label})
                if len(merged) >= 10:
                    return odds.sanitize_sources(merged)
        return odds.sanitize_sources(merged)

    def _fallback_search() -> list[dict]:
        return web_search.search_daily_news(date_str, focus, limit=10)

    sources: list[dict] = _collect_single_sources() if all_singles_ready else []
    if sources:
        yield _sse({"type": "sources", "sources": sources})
    content_parts: list[str] = []
    reasoning_parts: list[str] = []

    try:
        for attempt in range(2):
            content_parts.clear()
            reasoning_parts.clear()
            for kind, payload in run_deepseek_agent(
                messages,
                model=use_model,
                max_tokens=8192,
                usage_tag="ai_daily",
                web_search_enabled=agent_web,
                fallback_search_fn=_fallback_search,
                max_tool_rounds=1 if int(summary.get("single_ai_cached") or 0) > 0 else 2,
            ):
                if kind == "status":
                    yield _sse({"type": "status", "message": odds.sanitize_compliance_text(str(payload))})
                elif kind == "sources":
                    sources = odds.sanitize_sources(payload)  # type: ignore[arg-type]
                    yield _sse({"type": "sources", "sources": sources})
                elif kind == "reasoning":
                    s = odds.sanitize_compliance_text(str(payload))
                    reasoning_parts.append(s)
                    yield _sse({"type": "reasoning", "text": s})
                elif kind == "delta":
                    s = odds.sanitize_compliance_text(str(payload))
                    content_parts.append(s)
                    yield _sse({"type": "delta", "text": s})
            if "".join(content_parts).strip():
                break
            if attempt == 0:
                yield _sse({"type": "status", "message": "DeepSeek 首次返回为空，正在自动重试…"})
    except Exception as exc:  # noqa: BLE001
        yield _sse({"type": "error", "message": str(exc)})
        return

    content = odds.sanitize_compliance_text("".join(content_parts).strip())
    reasoning = odds.sanitize_compliance_text("".join(reasoning_parts).strip()) or None
    sources = odds.sanitize_sources(sources)
    if not content:
        yield _sse({"type": "error", "message": "DeepSeek 返回内容为空，请重试。"})
        return

    record = {
        "date": date_str,
        "match_count": context["summary"]["total"],
        "alerts_count": context["summary"]["alerts"],
        "jingcai_count": context["summary"]["jingcai_matched"],
        "model": use_model,
        "prompt_version": PROMPT_VERSION,
        "web_used": bool(web_search_enabled),
        "sources": sources,
        "content": content,
        "reasoning": reasoning,
        "context_hash": ctx_hash,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_json(_daily_cache_path(date_str), record)
    yield _sse({"type": "done", "brief": record, "cached": False})


def run_daily_brief_job(day: pd.Timestamp, day_payload: dict, *, refresh: bool = False) -> str:
    """定时任务入口：生成（或刷新）当日 AI 焦点简报。"""
    if not api_key():
        return "跳过：未配置 DeepSeek Key"
    date_str = f"{day:%Y-%m-%d}"
    context, ctx_hash, _ = build_daily_context(day, day_payload)
    total = int((context.get("summary") or {}).get("total") or 0)
    if total == 0:
        return "今日无比赛，跳过"

    cached, stale = get_daily_cache(date_str, ctx_hash)
    fresh_evening = bool(cached and str(cached.get("generated_at") or "") >= f"{date_str} 18:05:00")
    if not refresh and cached and not stale and fresh_evening and cached.get("model") == DEFAULT_MODEL:
        return f"{date_str}：已汇总（{total} 场，复用缓存）"

    brief_rec: dict | None = None
    for frame in stream_daily_brief(day, day_payload, web_search_enabled=True, refresh=True):
        if not frame.startswith("data:"):
            continue
        try:
            evt = json.loads(frame[5:].strip())
        except Exception:  # noqa: BLE001
            continue
        if evt.get("type") == "error":
            raise RuntimeError(evt.get("message") or "AI 简报生成失败")
        if evt.get("type") == "done" and evt.get("brief"):
            brief_rec = evt["brief"]

    if not brief_rec:
        raise RuntimeError("AI 简报返回为空")
    src_n = len(brief_rec.get("sources") or [])
    return f"{date_str}：已汇总（{total} 场，联网 {src_n} 条）"


# --------------------------------------------------------------------------- #
# 当日全部比赛一键批量分析（后台线程池 + 实时进度）
# --------------------------------------------------------------------------- #
_BATCH_LOCK = threading.Lock()
_BATCH_TASKS: dict[str, dict] = {}
_FATAL_ERR_KEYWORDS = ("余额不足", "Key 无效", "尚未配置 DeepSeek API Key")


def _snapshot_batch(st: dict | None) -> dict | None:
    if not st:
        return None
    return {
        "date": st["date"],
        "status": st["status"],
        "total": st["total"],
        "target_count": st["target_count"],
        "skipped": st["skipped"],
        "completed": st["completed"],
        "succeeded": st["succeeded"],
        "failed": st["failed"],
        "active_matches": list(st["active_matches"].values()),
        "recent_finished": st["recent_finished"],
        "errors": list(st["errors"][-10:]),
        "fatal_error": st["fatal_error"],
        "web_search": st["web_search"],
        "refresh": st["refresh"],
        "started_at": st["started_at"],
        "finished_at": st["finished_at"],
    }


def daily_matches_ai_status(day: pd.Timestamp, items: list[dict]) -> dict:
    """快速扫描当日每场比赛的单场 AI 缓存状态（仅读磁盘缓存，< 10ms）。"""
    from .names import cn

    date_str = f"{day:%Y-%m-%d}"
    rows: list[dict] = []
    cached_fresh = 0
    stale_count = 0

    for it in items:
        home, away = it["home"], it["away"]
        rec = _read_json(_match_cache_path(date_str, home, away))
        is_cached = rec is not None
        expected_mode = "postmatch" if (it.get("hg") is not None and it.get("ag") is not None) else "prematch"
        is_stale = bool(
            rec is not None and (
                rec.get("prompt_version") != PROMPT_VERSION
                or rec.get("model") != DEFAULT_MODEL
                or rec.get("mode") != expected_mode
            )
        )
        if is_cached:
            if is_stale:
                stale_count += 1
            else:
                cached_fresh += 1
        rows.append({
            "home": home,
            "away": away,
            "home_cn": cn(home),
            "away_cn": cn(away),
            "cached": is_cached,
            "stale": is_stale,
            "generated_at": rec.get("generated_at") if rec else None,
            "web_used": rec.get("web_used") if rec else None,
        })

    with _BATCH_LOCK:
        batch = _snapshot_batch(_BATCH_TASKS.get(date_str))

    return {
        "configured": bool(api_key()),
        "model": DEFAULT_MODEL,
        "date": date_str,
        "total": len(items),
        "cached_count": cached_fresh,
        "stale_count": stale_count,
        "items": rows,
        "batch": batch,
    }


def _consume_match_sse(
    date_str: str,
    context: dict,
    ctx_hash: str,
    mode: str,
    *,
    web_search_enabled: bool,
    model: str,
) -> tuple[bool, str | None]:
    """执行单场 AI 流式生成并提取结果状态，用于后台批处理（支持空响应与瞬时异常自动退避重试）。"""
    last_err: str | None = None
    for attempt in range(3):
        err_msg: str | None = None
        got_done = False
        for frame in _stream_match_analysis_from_ctx(
            date_str,
            context,
            ctx_hash,
            mode,
            web_search_enabled=web_search_enabled,
            refresh=True,
            model=model,
        ):
            if not frame.startswith("data:"):
                continue
            try:
                evt = json.loads(frame[5:].strip())
            except Exception:  # noqa: BLE001
                continue
            etype = evt.get("type")
            if etype == "error":
                err_msg = str(evt.get("message") or "生成失败")
            elif etype == "done" and evt.get("analysis"):
                got_done = True

        if got_done:
            return True, None
        last_err = err_msg or "DeepSeek 返回内容为空"
        is_fatal = any(k in last_err for k in _FATAL_ERR_KEYWORDS)
        if not is_fatal and attempt < 2:
            time.sleep(2.5 * (attempt + 1))
            continue
        return False, last_err
    return False, last_err or "生成失败"


def start_daily_match_batch(
    day: pd.Timestamp,
    prepare_targets_fn: Callable[[pd.Timestamp], list[tuple[dict, dict, str, str]]],
    *,
    web_search_enabled: bool = True,
    refresh: bool = False,
    model: str | None = None,
    workers: int = 2,
) -> dict:
    """启动当日全部比赛一键后台批量分析（幂等防重入，自动跳过有效缓存）。"""
    if not api_key():
        raise RuntimeError("后端尚未配置 DeepSeek API Key（请在后端放置 data/deepseek_key.txt 或设置环境变量 DEEPSEEK_API_KEY）。")

    date_str = f"{day:%Y-%m-%d}"
    use_model = _resolve_model(model)

    with _BATCH_LOCK:
        cur = _BATCH_TASKS.get(date_str)
        if cur and cur["status"] in ("preparing", "running", "stopping"):
            return _snapshot_batch(cur) or {}

        cancel_event = threading.Event()
        done_event = threading.Event()
        st: dict = {
            "date": date_str,
            "status": "preparing",
            "total": 0,
            "target_count": 0,
            "skipped": 0,
            "completed": 0,
            "succeeded": 0,
            "failed": 0,
            "active_matches": {},
            "recent_finished": None,
            "errors": [],
            "fatal_error": None,
            "web_search": bool(web_search_enabled),
            "refresh": bool(refresh),
            "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": None,
            "cancel_event": cancel_event,
            "done_event": done_event,
        }
        _BATCH_TASKS[date_str] = st

    def _run_batch() -> None:
        try:
            try:
                prepared = prepare_targets_fn(day)
            except Exception as exc:  # noqa: BLE001
                with _BATCH_LOCK:
                    st["status"] = "error"
                    st["fatal_error"] = str(exc)
                    st["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                return

            todo: list[tuple[str, dict, str, str]] = []
            blind_only: list[tuple[str, str, str]] = []
            skipped = 0
            for it, context, ctx_hash, mode in prepared:
                home, away = it["home"], it["away"]
                cached, stale = get_match_cache(date_str, home, away, ctx_hash)
                hit = (
                    cached is not None
                    and not refresh
                    and not stale
                    and bool(cached.get("web_used")) == bool(web_search_enabled)
                    and cached.get("model") == use_model
                )
                if hit:
                    skipped += 1
                    if mode == "prematch" and not (
                        isinstance((cached or {}).get("blind_verdict"), dict)
                        and (cached["blind_verdict"].get("lean") in ("H", "D", "A"))
                    ):
                        blind_only.append((str(it.get("league") or ""), home, away))
                else:
                    todo.append((f"{home}::{away}", context, ctx_hash, mode))

            if blind_only:
                try:
                    from . import predictions as _preds
                    _ctx_b = _preds.get_ctx()
                    with ThreadPoolExecutor(max_workers=min(4, len(blind_only)), thread_name_prefix="ai-blind") as bpool:
                        for b_fut in [
                            bpool.submit(attach_blind_verdict_to_cache, date_str, lg_b, hm_b, aw_b, ctx=_ctx_b, model=use_model)
                            for lg_b, hm_b, aw_b in blind_only
                        ]:
                            try:
                                b_fut.result()
                            except Exception:  # noqa: BLE001
                                pass
                except Exception:  # noqa: BLE001
                    pass

            with _BATCH_LOCK:
                st["total"] = len(prepared)
                st["skipped"] = skipped
                st["target_count"] = len(todo)
                if cancel_event.is_set():
                    st["status"] = "stopped"
                    st["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    return
                if not todo:
                    st["status"] = "completed"
                    st["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    return
                st["status"] = "running"

            def _work(job: tuple[str, dict, str, str]) -> None:
                key, context, ctx_hash, mode = job
                if cancel_event.is_set():
                    return
                m = context["match"]
                label = f"{m['home_cn']} vs {m['away_cn']}"
                with _BATCH_LOCK:
                    if cancel_event.is_set():
                        return
                    st["active_matches"][key] = {
                        "home": m["home"],
                        "away": m["away"],
                        "home_cn": m["home_cn"],
                        "away_cn": m["away_cn"],
                    }

                ok, err_msg = _consume_match_sse(
                    date_str,
                    context,
                    ctx_hash,
                    mode,
                    web_search_enabled=web_search_enabled,
                    model=use_model,
                )

                with _BATCH_LOCK:
                    st["active_matches"].pop(key, None)
                    st["completed"] += 1
                    st["recent_finished"] = label
                    if ok:
                        st["succeeded"] += 1
                    else:
                        st["failed"] += 1
                        st["errors"].append({"match": label, "message": err_msg or "未知错误"})
                        if err_msg and any(k in err_msg for k in _FATAL_ERR_KEYWORDS):
                            st["fatal_error"] = err_msg
                            cancel_event.set()

            pool_size = max(1, min(workers, len(todo)))
            with ThreadPoolExecutor(max_workers=pool_size, thread_name_prefix="ai-batch") as pool:
                futs = [pool.submit(_work, job) for job in todo]
                for fut in as_completed(futs):
                    try:
                        fut.result()
                    except Exception as exc:  # noqa: BLE001
                        with _BATCH_LOCK:
                            st["failed"] += 1
                            st["errors"].append({"match": "任务异常", "message": str(exc)})

            with _BATCH_LOCK:
                st["active_matches"].clear()
                if st["fatal_error"]:
                    st["status"] = "error"
                elif cancel_event.is_set():
                    st["status"] = "stopped"
                else:
                    st["status"] = "completed"
                st["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        finally:
            done_event.set()

    threading.Thread(
        target=_run_batch,
        name=f"ai-batch-{date_str}",
        daemon=True,
    ).start()

    with _BATCH_LOCK:
        return _snapshot_batch(st) or {}


def wait_daily_match_batch(day: pd.Timestamp, timeout: float | None = 600.0) -> dict | None:
    """阻塞等待指定日期的后台批量单场 AI 分析完成，供每日简报严格串行衔接。"""
    date_str = f"{day:%Y-%m-%d}"
    with _BATCH_LOCK:
        st = _BATCH_TASKS.get(date_str)
        done_event = st.get("done_event") if st else None
    if done_event is not None:
        done_event.wait(timeout=timeout)
    with _BATCH_LOCK:
        return _snapshot_batch(_BATCH_TASKS.get(date_str))


def stop_daily_match_batch(day: pd.Timestamp) -> dict | None:
    """请求停止指定日期正在进行的批量 AI 分析（当前已发出请求会保存完再退出）。"""
    date_str = f"{day:%Y-%m-%d}"
    with _BATCH_LOCK:
        st = _BATCH_TASKS.get(date_str)
        if not st:
            return None
        if st["status"] in ("preparing", "running"):
            st["cancel_event"].set()
            st["status"] = "stopping"
        return _snapshot_batch(st)


def run_daily_match_batch_job(
    day: pd.Timestamp,
    prepare_targets_fn: Callable[[pd.Timestamp], list[tuple[dict, dict, str, str]]],
    *,
    web_search_enabled: bool = True,
    refresh: bool = False,
    workers: int = 2,
) -> str:
    """定时任务同步入口：自动一键分析当日全部比赛并等待完成落盘缓存。"""
    if not api_key():
        return "跳过：未配置 DeepSeek Key"
    date_str = f"{day:%Y-%m-%d}"
    start_daily_match_batch(
        day,
        prepare_targets_fn,
        web_search_enabled=web_search_enabled,
        refresh=refresh,
        workers=workers,
    )
    with _BATCH_LOCK:
        st = _BATCH_TASKS.get(date_str)
        done_event = st.get("done_event") if st else None
    if done_event is not None:
        done_event.wait()
    with _BATCH_LOCK:
        snap = _snapshot_batch(_BATCH_TASKS.get(date_str)) or {}

    if snap.get("fatal_error"):
        raise RuntimeError(snap["fatal_error"])
    total = int(snap.get("total") or 0)
    if total == 0:
        return "今日无比赛，跳过"
    succ = int(snap.get("succeeded") or 0)
    skip = int(snap.get("skipped") or 0)
    fail = int(snap.get("failed") or 0)
    if succ == 0 and fail == 0 and skip == total:
        return f"单场 {total} 场复用缓存"
    return f"单场 {succ + skip}/{total}（新 {succ} / 缓存 {skip}" + (f" / 失败 {fail}" if fail else "") + "）"
