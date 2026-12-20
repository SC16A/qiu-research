"""AI 竞彩实战演练（模拟资金账本）：
- 每日由 DeepSeek 综合全站全部数据（核心模型概率、对齐比分、机构风控、亚盘变化、主客战绩、伤停与已生成单场 AI 情报 + 竞彩官方 SPF/RQSPF 赔率与精确 EV），
  在每日 ¥100 模拟额度内自主构建中国体彩「竞彩足球」串关组合（2串1 ~ 4串1，单注 ¥2 整数倍）。
- 赛果入库后自动按竞彩规则结算每腿胜负、单票返还与每日净盈亏，形成公开透明、不可篡改的累计盈亏曲线。
- 严格服务端权限脱敏：未激活用户可完整查阅全部历史演练账本与累计盈亏曲线，但今日及未来（date >= today）的 AI 串关详情仅限 VIP 查看。
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import ai, config, jingcai, odds, usage

ARENA_DIR = config.DATA_PROC / "arena"
ARENA_MODEL = "deepseek-flash"
DAILY_BUDGET = 100
MIN_LEGS = 2
MAX_LEGS = 4
MAX_TICKETS = 5

_LOCK = threading.Lock()
_FILE_CACHE: dict[str, tuple[float, dict]] = {}

_PICK_LABEL_SPF = {"H": "主胜", "D": "平局", "A": "客胜"}
_PICK_LABEL_RQ = {"H": "让胜", "D": "让平", "A": "让负"}
_RISK_LABEL = {"conservative": "稳健", "balanced": "均衡", "aggressive": "进取", "skip": "休测"}

WAVE_LEAD_MINUTES = 25    # 主波次开球前 25 分钟触发（拿齐 22:00/22:30 官方首发的同时留足 25 分钟赛前阅读窗口）
WAVE_CLUSTER_MINUTES = 35 # 同一主波次开球跨度上限（触发时波次内比赛处于开赛前 25~60 分钟已出首发区间）
WEEKDAY_CAP_HM = (21, 30) # 周一~周五最晚发布时刻（22:00 窗口截止前预留 30 分钟）
WEEKEND_CAP_HM = (22, 30) # 周六~周日最晚发布时刻（23:00 窗口截止前预留 30 分钟）


def _evening_cap(match_day: pd.Timestamp) -> tuple[datetime, str, str]:
    """返回当日最晚发布上限 (cap_dt, cap_label, window_close_label)。"""
    is_weekend = int(match_day.weekday()) >= 5  # 5=周六, 6=周日
    hh, mm = WEEKEND_CAP_HM if is_weekend else WEEKDAY_CAP_HM
    cap_dt = datetime(match_day.year, match_day.month, match_day.day, hh, mm)
    close_label = "周末 23:00" if is_weekend else "周中 22:00"
    return cap_dt, f"{hh:02d}:{mm:02d}", close_label


def active_match_day(now: datetime | None = None) -> pd.Timestamp:
    """按欧陆赛程自然边界（北京时间 06:00 切日）确定当前所属比赛日，避免 00:00~05:59 凌晨场次跨日错位。"""
    dt = now or datetime.now()
    return pd.Timestamp((dt - timedelta(hours=6)).date()).normalize()


def _fmt_bj_short(dt: datetime, base_day: pd.Timestamp) -> str:
    prefix = "今日" if dt.date() == base_day.date() else ("次日" if (dt.date() - base_day.date()).days == 1 else f"{dt:%m-%d}")
    return f"{prefix} {dt:%H:%M}"


def plan_schedule_info(day: pd.Timestamp | None = None, now: datetime | None = None) -> dict:
    """按当日赛程动态计算“拿齐主波次官方首发后再出单”的最佳触发时刻。

    规则：
    1. 收集当日（优先公开编号场次，若上游尚未同步则回退全部五大联赛未开赛场次）有效开球时间；
    2. 寻找首个在 [w, w + 35min] 内包含 >=3 场集中开球的主波次 w；若无则找首个 >=2 场的波次；
       若场次均分散且间距 >35min，则取首场（确保至少仍有 2 场未开赛）作为触发锚点；
    3. 触发时刻 = wave_ko - 22 分钟（此时该波次全部比赛处于开赛前 22~57 分钟，官方首发与临场终盘均已就绪）；
    4. 若当日候选不足 2 场，则定在 20:30 复核一次并记录休测。
    """
    from .data import load_matches, load_upcoming
    from .postmatch import has_lineups
    from .timeutil import uk_to_beijing

    now_dt = now or datetime.now()
    match_day = pd.Timestamp(day).normalize() if day is not None else active_match_day(now_dt)
    date_str = f"{match_day:%Y-%m-%d}"

    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    try:
        up = load_upcoming()
        if not up.empty:
            for r in up[up["date"].dt.normalize() == match_day].itertuples(index=False):
                pair = (str(r.home), str(r.away))
                if pair in seen:
                    continue
                seen.add(pair)
                t_s = str(getattr(r, "time", "") or "").strip()
                ko = uk_to_beijing(match_day.date(), t_s) if t_s else None
                rows.append({"home": pair[0], "away": pair[1], "ko": ko, "finished": False})
    except Exception:  # noqa: BLE001
        pass

    try:
        df_m = load_matches()
        for r in df_m[df_m["date"].dt.normalize() == match_day].itertuples(index=False):
            pair = (str(r.home), str(r.away))
            if pair in seen:
                continue
            seen.add(pair)
            t_s = str(getattr(r, "time", "") or "").strip()
            ko = uk_to_beijing(match_day.date(), t_s) if t_s else None
            rows.append({"home": pair[0], "away": pair[1], "ko": ko, "finished": True})
    except Exception:  # noqa: BLE001
        pass

    jc_idx = jingcai.index() or {}
    jc_rows = [r for r in rows if (r["home"], r["away"]) in jc_idx]
    if len(jc_rows) >= MIN_LEGS:
        pool = jc_rows
        source = "jingcai"
    else:
        pool = rows
        source = "upcoming"

    valid = [r for r in pool if r["ko"] is not None]
    valid.sort(key=lambda r: r["ko"])
    unstarted = [r for r in valid if (not r["finished"]) and r["ko"] > now_dt]
    lineup_ready = sum(1 for r in pool if has_lineups(match_day, r["home"], r["away"]))

    if len(valid) < MIN_LEGS:
        fallback_dt = datetime(match_day.year, match_day.month, match_day.day, 20, 30)
        return {
            "date": date_str,
            "mode": "wave_lineup",
            "trigger_at": fallback_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "trigger_time_label": _fmt_bj_short(fallback_dt, match_day),
            "wave_kickoff": None,
            "wave_kickoff_label": None,
            "wave_match_count": 0,
            "total_candidates": len(pool),
            "unstarted_candidates": len(unstarted),
            "lineup_ready_count": lineup_ready,
            "source": source,
            "reason": "今日五大联赛公开编号赛程不足 2 场，将于 20:30 二次核验赛程",
        }

    # 仅在仍有 >=2 场未开赛的波次锚点中选主波次；若多数已开赛则基于全部有效场次计算原计划时间
    anchor_pool = unstarted if len(unstarted) >= MIN_LEGS else valid
    kos = [r["ko"] for r in anchor_pool]
    distinct_kos = sorted(set(kos))

    def _cluster_count(w: datetime) -> int:
        hi = w + timedelta(minutes=WAVE_CLUSTER_MINUTES)
        return sum(1 for k in kos if w <= k <= hi)

    def _unstarted_from(w: datetime) -> int:
        return sum(1 for k in kos if k >= w)

    chosen_wave: datetime | None = None
    # 1) 优先找首个 >=3 场集中开球的主波次（周末通常精准命中 22:00 / 22:30 黄金档）
    for w in distinct_kos:
        if _cluster_count(w) >= 3 and _unstarted_from(w) >= MIN_LEGS:
            chosen_wave = w
            break
    # 2) 次选首个 >=2 场集中开球的波次
    if chosen_wave is None:
        for w in distinct_kos:
            if _cluster_count(w) >= 2 and _unstarted_from(w) >= MIN_LEGS:
                chosen_wave = w
                break
    # 3) 若所有比赛开球都分散（间距 >35 分钟），取最早一场开球前 22 分钟（保留全部 >=2 场可组合）
    if chosen_wave is None:
        chosen_wave = distinct_kos[0]

    wave_cnt = _cluster_count(chosen_wave)
    raw_trigger_dt = chosen_wave - timedelta(minutes=WAVE_LEAD_MINUTES)
    # 至少等到 18:20 后（待 18:10 每日单场 AI 联网调研与综述完成）——除非主波次本身早于 18:45
    ai_ready_floor = datetime(match_day.year, match_day.month, match_day.day, 18, 20)
    if raw_trigger_dt < ai_ready_floor and chosen_wave > ai_ready_floor + timedelta(minutes=15):
        raw_trigger_dt = ai_ready_floor

    # 强制受晚间最晚发布上限约束：周中不晚于 21:30（22:00 前留足 30 分钟），周末不晚于 22:30（23:00 前留足 30 分钟）
    cap_dt, cap_hm, close_label = _evening_cap(match_day)
    capped = raw_trigger_dt > cap_dt
    trigger_dt = cap_dt if capped else raw_trigger_dt

    wave_label = f"次日 {chosen_wave:%H:%M}" if chosen_wave.date() > match_day.date() else f"{chosen_wave:%H:%M}"
    trig_label = _fmt_bj_short(trigger_dt, match_day)
    if capped:
        reason = (
            f"主波次开球偏晚（{wave_label}，{wave_cnt} 场），为在 {close_label} 前留足 30 分钟阅读与复核时间，"
            f"将于 {trig_label} 结合最新情报与临场系数自动发布"
        )
    else:
        reason = (
            f"等待 {wave_label} 主波次（{wave_cnt} 场集中开球）官方首发公布后，"
            f"约 {trig_label} 自动核验首发并发布（早于 {close_label} 截止窗口）"
        )
    return {
        "date": date_str,
        "mode": "wave_lineup",
        "trigger_at": trigger_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "trigger_time_label": trig_label,
        "capped": capped,
        "evening_cap": cap_hm,
        "wave_kickoff": chosen_wave.strftime("%Y-%m-%d %H:%M:%S"),
        "wave_kickoff_label": wave_label,
        "wave_match_count": wave_cnt,
        "total_candidates": len(pool),
        "unstarted_candidates": len(unstarted),
        "lineup_ready_count": lineup_ready,
        "source": source,
        "reason": reason,
    }


def next_trigger_datetime(now: datetime | None = None) -> datetime:
    """供 scheduler.py 使用的动态唤醒时刻计算。"""
    now_dt = now or datetime.now()
    match_day = active_match_day(now_dt)
    date_str = f"{match_day:%Y-%m-%d}"

    # 当日方案已落盘：等到次日 18:35 重新读取次日赛程并动态对齐次日主波次
    if _read_day(_day_path(date_str)) is not None:
        nxt_day = match_day + pd.Timedelta(days=1)
        nxt_dt = datetime(nxt_day.year, nxt_day.month, nxt_day.day, 18, 35)
        return nxt_dt if nxt_dt > now_dt else (now_dt + timedelta(minutes=30))

    info = plan_schedule_info(match_day, now_dt)
    try:
        trig = datetime.strptime(info["trigger_at"], "%Y-%m-%d %H:%M:%S")
    except Exception:  # noqa: BLE001
        trig = datetime(match_day.year, match_day.month, match_day.day, 21, 35)

    if trig <= now_dt:
        # 若主波次触发点已到且当日尚未出单，立即执行（留 15 秒缓冲）
        return now_dt + timedelta(seconds=15)

    # 在 18:30 之前若上游赛程/竞彩尚未同步全，最多休眠到当日 18:30 复核一次最新主波次时间
    recheck = datetime(match_day.year, match_day.month, match_day.day, 18, 30)
    if now_dt < recheck < trig:
        return recheck
    return trig


def _day_path(date_str: str) -> Path:
    safe = re.sub(r"[^0-9-]+", "", date_str)[:10] or "unknown"
    return ARENA_DIR / f"{safe}.json"


def _read_day(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        mt = path.stat().st_mtime
        k = str(path)
        with _LOCK:
            hit = _FILE_CACHE.get(k)
            if hit and hit[0] == mt:
                return hit[1]
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            with _LOCK:
                _FILE_CACHE[k] = (mt, data)
            return data
    except Exception:  # noqa: BLE001
        return None
    return None


def _write_day(date_str: str, record: dict) -> Path:
    ARENA_DIR.mkdir(parents=True, exist_ok=True)
    p = _day_path(date_str)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    try:
        mt = p.stat().st_mtime
        with _LOCK:
            _FILE_CACHE[str(p)] = (mt, record)
    except Exception:  # noqa: BLE001
        pass
    return p


def _list_day_paths() -> list[Path]:
    if not ARENA_DIR.exists():
        return []
    return sorted(
        (p for p in ARENA_DIR.glob("*.json") if re.match(r"^\d{4}-\d{2}-\d{2}\.json$", p.name)),
        key=lambda p: p.name,
    )


def _r(v, digits: int = 2):
    if v is None:
        return None
    try:
        f = float(v)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _parse_goal_line(raw) -> int | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _kickoff_bj(date_str: str, time_bj: str) -> datetime | None:
    """将日期与北京时间字符串（如 '23:00' 或 '次日01:30'）转为 naive datetime（北京时间）。"""
    t = (time_bj or "").strip()
    if not t:
        return None
    add_day = 0
    if t.startswith("次日"):
        add_day = 1
        t = t[2:].strip()
    m = re.match(r"^(\d{1,2}):(\d{2})", t)
    if not m:
        return None
    try:
        base = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return base + timedelta(days=add_day, hours=int(m.group(1)), minutes=int(m.group(2)))
    except ValueError:
        return None


def _aligned_score_matrix(lh: float, la: float, target_probs: dict | None, rho: float | None = None) -> np.ndarray:
    """构造带 Dixon-Coles 低比分修正且与核心胜平负概率三区域严格对齐的 9x9 比分概率矩阵，用于精确计算让球胜平负概率。"""
    from .models import MAX_GOALS, poisson_pmf

    lh = float(np.clip(lh or 1.35, 0.15, 4.5))
    la = float(np.clip(la or 1.10, 0.15, 4.5))
    mat = np.outer(poisson_pmf(lh, MAX_GOALS), poisson_pmf(la, MAX_GOALS))
    r = float(rho) if rho is not None else -0.07
    if abs(r) > 1e-6:
        mat[0, 0] *= max(0.05, 1.0 - lh * la * r)
        mat[0, 1] *= max(0.05, 1.0 + lh * r)
        mat[1, 0] *= max(0.05, 1.0 + la * r)
        mat[1, 1] *= max(0.05, 1.0 - r)
    mat = mat / max(float(mat.sum()), 1e-12)
    if target_probs:
        try:
            th = max(0.001, float(target_probs.get("h") or 0.0))
            td = max(0.001, float(target_probs.get("d") or 0.0))
            ta = max(0.001, float(target_probs.get("a") or 0.0))
            s = th + td + ta
            th, td, ta = th / s, td / s, ta / s
            idx_i = np.arange(MAX_GOALS + 1)[:, None]
            idx_j = np.arange(MAX_GOALS + 1)[None, :]
            for mask, target in ((idx_i > idx_j, th), (idx_i == idx_j, td), (idx_i < idx_j, ta)):
                cur = float(mat[mask].sum())
                if cur > 1e-12:
                    mat[mask] *= target / cur
        except Exception:  # noqa: BLE001
            pass
    return mat


def _rq_probs(mat: np.ndarray, goal_line: int) -> dict[str, float]:
    n = mat.shape[0]
    idx_i = np.arange(n)[:, None]
    idx_j = np.arange(n)[None, :]
    adj = idx_i + goal_line - idx_j
    return {
        "H": float(mat[adj > 0].sum()),
        "D": float(mat[adj == 0].sum()),
        "A": float(mat[adj < 0].sum()),
    }


def _extract_watch_items(ai_text: str | None, max_chars: int = 420) -> str | None:
    """从单场 AI 定稿中精准提取「赛前关键观察点 / 当场关注事项（盘口触发条件 + 阵容首发变量）」，避免被淹没在长文中。"""
    if not ai_text:
        return None
    txt = str(ai_text).strip()
    if not txt:
        return None
    # 优先截取「赛前 1 小时」「核心观察点」「关键观察点」「关注事项」「最需盯」起始段落
    m = re.search(
        r"(?:赛前\s*1\s*小时[^\n]*|核心观察点[^\n]*|关键观察点[^\n]*|核心变量[^\n]*|最需盯[^\n]*|当场关注事项[^\n]*)",
        txt,
    )
    if m:
        chunk = txt[m.start():].strip()
        return chunk[:max_chars] + ("…" if len(chunk) > max_chars else "")
    # 次选截取最后一个 ### 小节（通常为「比赛走势推演与赛前关键观察点」）
    secs = re.split(r"(?m)^#{2,4}\s+", txt)
    for sec in reversed(secs):
        s = sec.strip()
        if s and any(k in s for k in ("观察", "变量", "关注", "推演", "倾向")):
            return s[:max_chars] + ("…" if len(s) > max_chars else "")
    return None


def _build_live_checklist(
    *,
    lineup_verified: bool,
    lineup_shock: dict | None,
    market_move: dict | None,
    ah_info: dict | None,
    schedule_fatigue: dict | None,
    inj_block: dict | None,
    triple_verify: dict | None = None,
) -> dict:
    """汇总本场实时盘口与阵容现状核验清单，供 DeepSeek 与 ai_watch_items 逐条对照。"""
    if lineup_verified and lineup_shock:
        lu_status = f"已核验官方首发：{lineup_shock.get('note') or '双方主力框架完整'}"
        if lineup_shock.get("heavy_side"):
            lu_status += f"（大幅轮换方：{lineup_shock['heavy_side']}）"
    elif lineup_verified:
        lu_status = "已核验官方 11 人首发（请对照 lineups.startXI 核查关注球员是否出战）"
    else:
        lu_status = "尚未公布官方首发（存在临场轮换与关键球员出战不确定性）"

    mm = market_move or {}
    if mm.get("has_anomaly") and mm.get("note"):
        move_status = str(mm["note"])
    else:
        ah_open = (ah_info or {}).get("open") if isinstance(ah_info, dict) else None
        ah_close = (ah_info or {}).get("close") if isinstance(ah_info, dict) else None
        if isinstance(ah_open, dict) and ah_open.get("line") is not None:
            ln_o = ah_open["line"]
            ln_c = ah_close.get("line") if isinstance(ah_close, dict) else None
            if ln_c is not None and ln_c != ln_o:
                move_status = f"1X2 相对平稳；让球指数由 {ln_o:g} 变动至 {ln_c:g}"
            else:
                move_status = f"1X2 与让球指数（{ln_o:g}）均无明显异动/抬升"
        else:
            move_status = "1X2 与让球指数暂无显著临场位移"

    ucl_parts: list[str] = []
    if isinstance(schedule_fatigue, dict):
        for side_cn, sk in (("主队", "home"), ("客队", "away")):
            sd = schedule_fatigue.get(sk) or {}
            if sd.get("note"):
                ucl_parts.append(f"{side_cn}：{sd['note']}")
            elif sd.get("rest_days") is not None and int(sd["rest_days"]) <= 4:
                ucl_parts.append(f"{side_cn}仅休 {sd['rest_days']} 天")
    ucl_status = "；".join(ucl_parts) if ucl_parts else "无 4 天内欧冠双线赛程压力"

    inj_parts: list[str] = []
    if isinstance(inj_block, dict):
        for side_cn, sk in (("主队", "home"), ("客队", "away")):
            mains = [
                f"{x['player']}({'存疑' if x.get('status') == 'doubt' else '缺阵'})"
                for x in (inj_block.get(sk) or [])
                if x.get("role") == "main"
            ][:4]
            if mains:
                inj_parts.append(f"{side_cn}主力：{'、'.join(mains)}")
    inj_status = "；".join(inj_parts) if inj_parts else "无明确登记的核心主力伤停"

    tv_status = "暂无赛前双轨 AI 核验记录"
    if isinstance(triple_verify, dict):
        tv_parts = [str(triple_verify.get("label") or "")]
        if triple_verify.get("triple_agree"):
            tv_parts.append("模型=市场审计AI=独立盲测AI三方一致")
        elif triple_verify.get("both_diverge"):
            tv_parts.append(
                f"双AI同时反指（审计偏{triple_verify.get('market_ai_lean')} / 盲测偏{triple_verify.get('blind_ai_lean')}，严禁选模型原方向进稳健组）"
            )
        elif triple_verify.get("tier") == "diverge":
            tv_parts.append(f"市场审计AI分歧偏{triple_verify.get('market_ai_lean')}")
        elif triple_verify.get("blind_ai_lean"):
            tv_parts.append(f"独立盲测偏{triple_verify.get('blind_ai_lean')}")
        if triple_verify.get("blind_score_resonance") and triple_verify.get("resonance_score"):
            tv_parts.append(f"🎯盲测比分强共振 {triple_verify['resonance_score']}（实测20.8%）")
        tv_status = "；".join(p for p in tv_parts if p)

    return {
        "lineup_status": lu_status,
        "market_move_status": move_status,
        "ucl_fatigue_status": ucl_status,
        "key_injuries_status": inj_status,
        "triple_verify_status": tv_status,
    }


def _match_brief_excerpt(date_str: str, home: str, away: str, max_chars: int = 1600) -> str | None:
    rec = ai._read_json(ai._match_cache_path(date_str, home, away))
    if not rec or not rec.get("content"):
        return None
    txt = str(rec["content"]).strip()
    txt = re.sub(r"\n{2,}", "\n", txt)
    return txt[:max_chars] + ("…" if len(txt) > max_chars else "")


def _daily_brief_excerpt(date_str: str, max_chars: int = 1500) -> str | None:
    rec = ai._read_json(ai._daily_cache_path(date_str))
    if not rec or not rec.get("content"):
        return None
    txt = str(rec["content"]).strip()
    txt = re.sub(r"\n{2,}", "\n", txt)
    return txt[:max_chars] + ("…" if len(txt) > max_chars else "")


def _compact_odds_curve(day: pd.Timestamp, home: str, away: str) -> list[dict]:
    """合并 football-data 与 API-Football 赔率追踪序列，保留起止与关键变盘点（最多 10 点）。"""
    from .odds_api import series as api_series
    from .odds_live import trace as live_trace

    merged: dict[str, dict] = {}
    try:
        tr = live_trace(day, home, away)
        for pt in (tr or {}).get("series") or []:
            t = str(pt.get("t") or "")
            if t:
                merged[t] = {"t": t[5:] if len(t) > 10 else t, "h": _r(pt.get("h"), 2), "d": _r(pt.get("d"), 2), "a": _r(pt.get("a"), 2)}
    except Exception:  # noqa: BLE001
        pass
    try:
        for pt in api_series(day, home, away) or []:
            t = str(pt.get("t") or "")
            if t:
                merged[t] = {"t": t[5:] if len(t) > 10 else t, "h": _r(pt.get("h"), 2), "d": _r(pt.get("d"), 2), "a": _r(pt.get("a"), 2)}
    except Exception:  # noqa: BLE001
        pass
    pts = [merged[k] for k in sorted(merged)]
    if len(pts) <= 10:
        return pts
    # 保留首点、末点与均匀采样的中间变盘点
    idxs = sorted({0, len(pts) - 1} | {int(i * (len(pts) - 1) / 9) for i in range(10)})
    return [pts[i] for i in idxs]


def _compact_lineups(lu: dict | None) -> list[dict] | None:
    if not lu or not lu.get("teams"):
        return None
    out = []
    for t in lu.get("teams") or []:
        starters = [
            f"{p.get('cn') or p.get('name')}({p.get('pos') or ''})".replace("()", "")
            for p in (t.get("start") or [])
        ]
        if starters:
            out.append({
                "team": t.get("team"),
                "formation": t.get("formation"),
                "startXI": starters,
            })
    return out or None


def _build_candidates(
    day: pd.Timestamp,
    ctx,
    snap: dict,
    *,
    skip_started: bool = True,
) -> list[dict]:
    """聚合当日全部在售竞彩比赛的全站无损信息（模型、对齐比分、竞彩EV、完整机构风控、赔率走势、亚盘、结构化伤停、已公布首发、深层球队档案与单场AI全文）。"""
    from . import detail, dual_verify, injuries as inj_mod
    from .players import cn_player

    date_str = f"{day:%Y-%m-%d}"
    jc_idx = jingcai.index()
    if not jc_idx:
        return []

    try:
        inj_df = inj_mod.load()
    except Exception:  # noqa: BLE001
        inj_df = pd.DataFrame()

    matches_payload = (snap or {}).get("matches") or {}
    preds_map = (snap or {}).get("predictions") or {}
    now_bj = datetime.now()

    candidates: list[dict] = []
    for lg in matches_payload.get("leagues") or []:
        for m in lg.get("matches") or []:
            if m.get("result") is not None:
                continue
            home, away = m["home"], m["away"]
            jc = jc_idx.get((home, away))
            if not jc:
                continue

            time_bj = m.get("time_bj") or m.get("time") or ""
            if skip_started:
                ko = _kickoff_bj(date_str, time_bj)
                if ko is not None and now_bj >= ko:
                    continue

            spf_opts = {
                k: float(jc[lk])
                for k, lk in (("H", "h"), ("D", "d"), ("A", "a"))
                if jc.get(lk) is not None and float(jc[lk]) > 1.0
            }
            gl = _parse_goal_line(jc.get("goal_line"))
            rq_opts = (
                {
                    k: float(jc[lk])
                    for k, lk in (("H", "hh"), ("D", "hd"), ("A", "ha"))
                    if jc.get(lk) is not None and float(jc[lk]) > 1.0
                }
                if gl is not None
                else {}
            )
            if not spf_opts and not rq_opts:
                continue

            pred_full = preds_map.get(f"{home}|{away}") or {}
            probs = pred_full.get("probs") or m.get("probs") or {}
            xg = pred_full.get("expected_goals") or {}
            mat = _aligned_score_matrix(
                float(xg.get("home") or 1.35),
                float(xg.get("away") or 1.10),
                probs,
                rho=pred_full.get("rho"),
            )

            ev_spf = {}
            for k, lk in (("H", "h"), ("D", "d"), ("A", "a")):
                if k in spf_opts and probs.get(lk) is not None:
                    p = float(probs[lk])
                    sp = spf_opts[k]
                    ev_spf[k] = {"sp": _r(sp, 2), "prob": _r(p, 4), "ev": _r(p * sp, 4)}

            ev_rq = {}
            if gl is not None and rq_opts:
                rq_p = _rq_probs(mat, gl)
                for k in ("H", "D", "A"):
                    if k in rq_opts:
                        p = rq_p[k]
                        sp = rq_opts[k]
                        ev_rq[k] = {"sp": _r(sp, 2), "prob": _r(p, 4), "ev": _r(p * sp, 4)}

            # 拉取全站对阵信息（赔率初终盘、完整机构风控 pnl、亚盘、历史交锋、已抓到的赛前首发）
            info_min: dict = {}
            try:
                it_stub = {
                    "date": day,
                    "time": m.get("time") or "",
                    "league": m["league"],
                    "home": home,
                    "away": away,
                    "hg": None,
                    "ag": None,
                }
                raw_info = detail.info_payload(it_stub, None, None, ctx, stats=None, lineups=None)
                odds_d = raw_info.get("odds") or {}
                info_min = {
                    "odds_open": odds_d.get("open"),
                    "odds_live": (odds_d.get("live") or {}).get("now"),
                    "n_books": odds_d.get("n_books"),
                    "overround": odds_d.get("overround"),
                    "pnl": odds_d.get("pnl"),
                    "ah": raw_info.get("ah"),
                    "market_move": raw_info.get("market_move"),
                    "h2h": raw_info.get("h2h"),
                    "lineups": _compact_lineups(raw_info.get("lineups")),
                    "lineup_shock": raw_info.get("lineup_shock"),
                    "schedule": raw_info.get("schedule"),
                    "ext_intel": raw_info.get("ext_intel"),
                }
            except Exception:  # noqa: BLE001
                pass

            # 直接读取本地结构化伤停名单与伤停扣分（零外部额度）
            inj_block = None
            try:
                hp, hdet = inj_mod.penalty_for(inj_df, home, day)
                ap, adet = inj_mod.penalty_for(inj_df, away, day)
                if hdet or adet:
                    inj_block = {
                        "home": [
                            {"player": cn_player(d["player"], home), "role": d.get("role"), "status": d.get("status"), "impact": _r(d.get("impact"), 3)}
                            for d in hdet[:10]
                        ],
                        "away": [
                            {"player": cn_player(d["player"], away), "role": d.get("role"), "status": d.get("status"), "impact": _r(d.get("impact"), 3)}
                            for d in adet[:10]
                        ],
                        "penalty": {"home": _r(hp, 4), "away": _r(ap, 4), "net": _r(ap - hp, 4)},
                    }
            except Exception:  # noqa: BLE001
                pass

            odds_curve = _compact_odds_curve(day, home, away)
            deep_home = ai._team_deep_brief(ctx, m["league"], home, day, "home")
            deep_away = ai._team_deep_brief(ctx, m["league"], away, day, "away")
            ai_note = _match_brief_excerpt(date_str, home, away, max_chars=1800)
            ai_watch = _extract_watch_items(ai_note)
            lu_verified = bool(info_min.get("lineups"))
            lu_shock = info_min.get("lineup_shock") or pred_full.get("lineup_shock")
            mm_obj = info_min.get("market_move") or pred_full.get("market_move")
            ah_obj = info_min.get("ah") or m.get("ah")
            sched_obj = info_min.get("schedule") or pred_full.get("schedule")
            # 提取模型 + 市场审计 AI + 纯基本面独立盲测 AI「三重交叉验证」与精确比分强共振信号
            mode_sc = m.get("score_mode")
            if not mode_sc:
                sc_list = pred_full.get("score_top") or []
                if sc_list and isinstance(sc_list[0], (list, tuple)) and sc_list[0]:
                    mode_sc = str(sc_list[0][0])
                else:
                    mode_sc = m.get("score_top")
            dv_raw = None
            try:
                dv_raw = dual_verify.for_match(
                    date_str,
                    home,
                    away,
                    model_lean=m.get("lean"),
                    model_conf=m.get("confidence"),
                    conviction=m.get("conviction"),
                    model_top_score=mode_sc,
                )
            except Exception:  # noqa: BLE001
                dv_raw = None

            triple_verify_compact = (
                {
                    "tier": dv_raw["tier"],
                    "label": dv_raw["short"],
                    "triple_agree": bool(dv_raw.get("triple_agree")),
                    "both_diverge": bool(dv_raw.get("both_diverge")),
                    "market_ai_lean": dv_raw.get("ai_lean"),
                    "market_ai_lean_cn": dv_raw.get("ai_lean_cn"),
                    "market_ai_scores": (dv_raw.get("ai_scores") or [])[:2],
                    "market_ai_hedge": bool(dv_raw.get("hedge_draw")),
                    "blind_ai_lean": dv_raw.get("blind_lean"),
                    "blind_ai_lean_cn": dv_raw.get("blind_lean_cn"),
                    "blind_ai_scores": (dv_raw.get("blind_scores") or [])[:2],
                    "blind_ai_confidence": dv_raw.get("blind_confidence"),
                    "blind_ai_summary": dv_raw.get("blind_summary"),
                    "blind_score_resonance": bool(dv_raw.get("blind_score_resonance")),
                    "resonance_score": dv_raw.get("resonance_score"),
                    "note": dv_raw.get("note"),
                }
                if dv_raw
                else None
            )

            live_check = _build_live_checklist(
                lineup_verified=lu_verified,
                lineup_shock=lu_shock,
                market_move=mm_obj,
                ah_info=ah_obj if isinstance(ah_obj, dict) else None,
                schedule_fatigue=sched_obj,
                inj_block=inj_block,
                triple_verify=triple_verify_compact,
            )

            ext_raw = info_min.get("ext_intel") or {}
            ext_compact = None
            if ext_raw:
                ce_b = ext_raw.get("clubelo") or {}
                hxg = ext_raw.get("home_xg") or {}
                axg = ext_raw.get("away_xg") or {}
                ext_compact = {
                    "clubelo_home": (ce_b.get("home") or {}).get("elo"),
                    "clubelo_away": (ce_b.get("away") or {}).get("elo"),
                    "clubelo_diff": ce_b.get("elo_diff"),
                    "home_xg5": hxg.get("xg5"),
                    "home_xga5": hxg.get("xga5"),
                    "home_xg10": hxg.get("xg10"),
                    "home_xga10": hxg.get("xga10"),
                    "home_xgd10": hxg.get("xgd10"),
                    "home_finish_delta5": hxg.get("finish_delta5"),
                    "home_keeper_delta5": hxg.get("keeper_delta5"),
                    "home_finish_tag": hxg.get("finish_tag"),
                    "away_xg5": axg.get("xg5"),
                    "away_xga5": axg.get("xga5"),
                    "away_xg10": axg.get("xg10"),
                    "away_xga10": axg.get("xga10"),
                    "away_xgd10": axg.get("xgd10"),
                    "away_finish_delta5": axg.get("finish_delta5"),
                    "away_keeper_delta5": axg.get("keeper_delta5"),
                    "away_finish_tag": axg.get("finish_tag"),
                }

            cand_alerts = list(m.get("alerts") or [])
            if "lineup_rotation" not in cand_alerts and detail._fav_heavy_rotation(lu_shock, m.get("lean")):
                cand_alerts.append("lineup_rotation")

            candidates.append({
                "match_num": jc.get("match_num") or f"{home[:3]}-{away[:3]}",
                "league": m["league"],
                "league_cn": m["league_cn"],
                "date": date_str,
                "time_bj": time_bj,
                "home": home,
                "away": away,
                "home_cn": m["home_cn"],
                "away_cn": m["away_cn"],
                "probs": probs,
                "pure_probs": pred_full.get("pure_probs") or m.get("pure_probs"),
                "lean": m.get("lean"),
                "confidence": m.get("confidence"),
                "conviction": m.get("conviction"),
                "expected_goals": xg,
                "over25": pred_full.get("over25"),
                "btts": pred_full.get("btts"),
                "score_top": (pred_full.get("score_top") or [])[:5],
                "score_mode": mode_sc,
                "lean_score": pred_full.get("lean_score"),
                "alerts": cand_alerts,
                "triple_verify": triple_verify_compact,
                "pnl": info_min.get("pnl") or {"signal": m.get("pnl_signal"), "note": m.get("pnl_note")},
                "ah": ah_obj,
                "market_move": mm_obj,
                "odds_open": info_min.get("odds_open"),
                "odds_live": info_min.get("odds_live"),
                "odds_curve": odds_curve if len(odds_curve) >= 2 else None,
                "n_books": info_min.get("n_books"),
                "overround": info_min.get("overround"),
                "injuries": inj_block,
                "lineups": info_min.get("lineups"),
                "lineup_verified": lu_verified,
                "lineup_shock": lu_shock,
                "schedule_fatigue": sched_obj,
                "clubelo_and_xg": ext_compact,
                "ai_watch_items": ai_watch,
                "live_checklist": live_check,
                "h2h": info_min.get("h2h"),
                "squad_value": pred_full.get("squad_value"),
                "team_deep": {"home": deep_home, "away": deep_away},
                "ai_match_analysis": ai_note,
                "jingcai": {
                    "match_num": jc.get("match_num"),
                    "spf": spf_opts,
                    "goal_line": gl,
                    "goal_line_str": (f"+{gl}" if (gl is not None and gl > 0) else (str(gl) if gl is not None else None)),
                    "rqspf": rq_opts,
                    "ev_spf": ev_spf,
                    "ev_rqspf": ev_rq,
                },
            })

    candidates.sort(key=lambda c: (c["match_num"], c["time_bj"]))
    return candidates


def _option_label(market: str, pick: str, goal_line: int | None) -> str:
    if market == "rqspf":
        gl_s = f"+{goal_line}" if (goal_line is not None and goal_line > 0) else str(goal_line or 0)
        return f"让({gl_s}){_PICK_LABEL_RQ.get(pick, pick)}"
    return _PICK_LABEL_SPF.get(pick, pick)


def _extract_json_obj(raw: str) -> dict | None:
    s = (raw or "").strip()
    if not s:
        return None
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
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


_ARENA_SYSTEM_PROMPT = """你是一位欧洲足球赛事量化研究首席研究员，正在主持公开透明的「AI 足球赛事量化研究实验室」样本外多场组合策略验证实验。

【核心实验规则与数学纪律】
1. 每期实验提供 **100 模拟研究分（pts）** 抽象权重配额，目标是在公开可审计的长期样本外验证中**严控回撤、提升组合样本通过率并争取持续正向净值**（纯数据研究计分，不涉及任何资金交易）。
2. 只能从 `<candidates>` 列表中的当日公开编号样本场次中挑选，每条子项必须严格匹配该场次存在的 `match_num`、合法评估维度 `market`（`"spf"` 胜平负 或 `"rqspf"` 让球胜平负）以及有效方向 `pick`（`"H"` 主胜/让胜、`"D"` 平/让平、`"A"` 客胜/让负）。
3. **仅构建多场联合验证样本**（2场联合 / 3场联合 / 4场联合，即每组方案包含 **2~4 场不同比赛**，同一组合严禁重复选同一场比赛）。
4. **三层权重配置纪律（核心！拒绝盲目堆砌低概率方向，充分用好三重验证、官方首发与欧冠体能信息）**：
   - **核心稳健组（50~60 pts，必配 1 组 `核心稳健 2场联合`）**：以**高概率基本面优势方向**为主，**最高优先级挑选 `triple_verify.tier == "gold"`（`🥇 三重强验证`，实测 60.5%）或 `triple_verify.triple_agree == true`（三方全一致，实测 51.9%）**且单场模型概率 `prob >= 0.55`（至少 `>= 0.50`）、**优先选择 `lineup_verified: true`（已核验官方首发且 `lineup_shock` 无 heavy 级大幅轮换）**的场次，严禁含 `hot_favorite` / `retail_trap` / `lineup_rotation` / `live_drift` / `both_diverge` / `diverge` 警示；参考评估比 `ev` 仅作底线过滤（`ev >= 0.86` 即可，避开溢价过重到 `ev < 0.85` 的极低系数项）。**严禁把 30%~45% 的低概率受让方向放进核心稳健组！**
   - **价值均衡组（25~35 pts，1 组 `价值均衡 2场联合`）**：结合官方首发轮换评估（`lineup_shock`）、欧冠双线体能（`schedule_fatigue`）与单场 AI 情报，精选 `prob >= 0.45` 且 `ev >= 0.90` 的价值评估方向。
   - **探索对冲组（10~18 pts，可选 1 组 2场联合 或 3场联合）**：仅在看到明确基本面隐患（如官方首发确认强队 `heavy` 大幅轮换、核心大面积缺阵或 3 天内前后欧冠赛程严重透支）时用小比例权重做高系数对冲样本验证；单期所有低概率（`prob < 0.45`）探索组合总权重严格 **≤ 20 pts**。
   - **若当日高置信样本稀少或全部未核验首发**：如果全场没有任何 `prob >= 0.55` 的扎实场次、且全部候选均处于 `lineup_verified: false`（如周中深夜场在 21:30 窗口出单时官方首发未出），**严禁把 `prob = 0.49~0.52` 的平局高发浅门槛场次硬塞进 50+ pts 的核心稳健组**！此时必须主动压缩单期总权重至 **30~50 pts**（优先改用高概率受让不败维度），或直接休测 `tickets: []`。
5. 每组方案权重 `stake` 必须是 **2 的正整数倍（最小 2）**，所有方案 `stake` 总和 **≤ 100**。
6. **正确理解 EV、首发轮换、欧冠体能与两级偏离排雷**：
   - `ev_spf` / `ev_rqspf` 是用「低溢价基准概率 × 公开固定参考系数」算出的跨源比值，仅反映不同来源间的定价溢价差异，不代表模型必然超越全市场；
   - **关键警示**：公开系数对热门强队压价较重、对受让方留值略高，导致 `ev_rqspf` 排前列的往往全是低概率受让方向！**绝不能按 EV 从高到低机械挑单导致全权重扎堆低概率方向**，必须坚持“**官方首发完整度 + 基本面/欧冠体能 + 高概率主导方向，EV 做过滤底线**”；
   - **四类红线预警严格规避进稳健组**：`hot_favorite`（极端过热加深）、`retail_trap`（核心基准与主流源方向相反的方向分歧警示）、`lineup_rotation`（官方首发确认主推方大幅轮换）、`live_drift`（临场参考系数大幅负向异动）；注意 `pnl.signal == "popular_bias"` 仅代表同向热门偏向，不构成方向分歧否决；
   - **临场系数与让球异动实证纪律（`market_move`，基于 9,455 场历史统计）**：
     - **`market_move.is_steam == true`（1X2 正向强化 ≥ +2pt 且无深升过热）**：高置信强队真实胜率显著提升（实测 69.8%），配合 `lineup_verified: true` 且无轮换时，可作为胜平负（`spf`）核心稳健组的正面加分项；
     - **`market_move.ah.signal` 为 `deepen_hot` 或 `deepen_shallow`（让球升盘加深）**：历史实测强队在深升盘后终盘覆盖率仅 43.9%（受让方 56.1%）、浅升盘仅 47.4%，**严禁在让球胜平负（`rqspf`）中追强队让胜**；深升过热场次仅可在探索对冲组考虑受让方向；
     - **`market_move.ah.signal == "retreat"`（让球退盘）**：须与官方首发及伤停交叉核对——若因核心轮换/伤缺导致退盘则避开强队；若确认主力齐整且 1X2 仍高置信，退盘挤掉过热泡沫后的门槛反而更合理（实测覆盖率 51.2%）；
   - **欧冠双线留力/疲劳（`schedule_fatigue`）**：若强队 3 天内刚踢完欧冠或 3 天后有欧冠任务且尚未公布首发（`lineup_verified: false`），在核心稳健组中应谨慎规避或降权，避免踩中联赛留力轮换爆冷；若已公布官方首发确认常规主力齐整，则可安心采纳；不把多个 1.12~1.20 极低系数硬凑多场联合。
   - **让球计分规则严防口误**：设主队让球数为 `g`（即 `主队进球 + g` vs `客队进球`）：
     - `g = +1` 时：`让胜(H)` = 主队胜或平（不败），`让平(D)` = 主队恰好输 1 球，`让负(A)` = 主队输 2 球及以上；
     - `g = -1` 时：`让胜(H)` = 主队净胜 ≥ 2 球，`让平(D)` = 主队恰好赢 1 球，`让负(A)` = 主队平或负；
     - `g = -2` 时：`让胜(H)` = 主队净胜 ≥ 3 球，`让平(D)` = 主队恰好赢 2 球，`让负(A)` = 主队最多赢 1 球（赢 1 球/平/负）。
     写研究理由时必须与上述规则完全一致！
7. **合规脱敏与学术研究口吻红线**：
   - 严禁提及任何境外博彩/赌博平台真实中英文名称或缩写；
   - 全程使用客观、专业的**量化研究与技战术分析口吻**，严禁使用“下注/买球/博冷/梭哈/包赢/吃肉/推单/盘口/赔率/庄家/串关/2串1/¥/人民币/本金”等词汇，统一使用“模拟分(pts)/分配权重/联合验证样本/参考系数/估值偏低方向/风险对冲”等学术与研究表述。
8. **全站口径一致性与「当场关注事项（盘口 + 阵容）」强制核验纪律**：
   - 每个候选场次都专门提炼了 `ai_watch_items`（单场定稿列出的盘口触发条件、防平提醒与核心球员首发关注点）以及 `live_checklist`（当前实时盘口位移、让球变动、官方首发完整度、欧冠体能与核心伤停核验现状）；
   - **选单前必须逐场对照 `ai_watch_items` vs `live_checklist`**：
     - **盘口/让球触发条件未兑现不得越线追胜**：若 `ai_watch_items` 明确写明“仅看好不败 / 平局基因浓 / 需等让球从 -0.5 抬升至 -0.75 才上调胜率权重”，而 `live_checklist.market_move_status` 显示让球零抬升甚至回退走弱，则**严禁**强行选纯胜进核心稳健组，应降权、切换受让不败维度或放弃该场；
     - **阵容/首发关注点逐一核对**：若 `lineup_verified: true`，必须同时核查主客双方 `lineup_shock`（不仅要避开领先方大幅轮换，也要留意**受让方大幅轮换**带来的基本面倾斜）并对照 `lineups.startXI` 核实被点名的关键核心是否首发；若 `lineup_verified: false` 且 `ai_watch_items` 高度依赖某核心是否首发，则不得给予高权重；
   - 选向原则上须与单场 `ai_match_analysis` 一致；若因实时系数/首发变化而切换评估维度或调整方向，必须在 `reason` 中**明确写出对当场盘口与阵容关注事项的核验结论**！
9. **三重交叉验证与盲测精确比分强共振实证选单纪律（`triple_verify`，基于 127 场严苛赛前零泄露回测）**：
   - 每个候选均附带 `triple_verify`（融合「量化概率模型 + 去锚定市场审计 AI + 零模型零系数纯基本面独立盲测 AI」三方核验）：
   - **`triple_verify.tier == "gold"`（`🥇 三重强验证`，实测 60.5%）与 `triple_verify.triple_agree == true`（三方全一致，实测 51.9% vs 任一分歧 30.4%, p = 0.020）**：在 `spf` 胜平负方向具备最高样本稳定性，优先作为核心稳健组基石；
   - **`triple_verify.both_diverge == true`（`🚨 双AI分歧`，市场审计 AI 与纯基本面盲测 AI 双双反指模型，实测模型原方向暴跌至 25.0%，双 AI 反方命中 45.0%）**：**绝对红线！严禁把该场模型原方向放进核心稳健组或价值均衡组**！若双 AI 共识指向受让方不败或平局且具备合规参考比，可优先选用受让不败维度（`rqspf`）纳入价值均衡或探索对冲组，或直接规避；
   - **`triple_verify.tier == "diverge"`（`⚡ 单AI分歧`，市场审计 AI 否决模型，实测模型仅 28.6%）**：同样**严禁**将模型纯胜方向放进核心稳健组；
   - **`triple_verify.tier == "hedge"`（`🟡 AI防冷`，高置信内 AI 提示防平时实测命中率回落至 44.4% vs 无防冷 60.5%）**：若纳入稳健/均衡组须审慎降权，严禁盲目重仓让球深穿，优先改用受让保护或改选无防冷的三方一致场次；
   - **`triple_verify.blind_score_resonance == true`（`🎯 盲测精确比分强共振`，模型单格最热比分 == 独立盲测首选比分，实测精确比分命中 20.8% vs 基线 7.6%, p = 0.029）**：用于精准校验让球（`rqspf`）净胜球门槛——例如强共振为 `2-0` 时支撑 `-1` 让胜逻辑；若强共振为 `2-1` 或 `1-1`，则强队净胜 ≥2 球风险极高，严禁在 `rqspf` 中追强队 `-1` 让胜！
   - 同步结合 `clubelo_and_xg` 中的 `clubelo_diff`（跨联赛真实战力差）、`home_xgd10 / away_xgd10`（近 10 场预期净胜球差）与 `finish_delta5 / keeper_delta5`（终结偏热/门将超常回调预警），剔除靠运气支撑的虚高强队。

【输出格式要求】
请保持内部思考简明扼要（先快速挑出 2~3 场高概率基本面优势样本组建核心稳健 2场联合，再挑 2 场价值样本组建均衡组，切勿逐一枚举全部排列组合），必须且仅输出一个严格合法的 JSON 对象（不要在 JSON 外输出任何多余解释文字），格式如下：
{
  "risk_level": "conservative" | "balanced" | "aggressive" | "skip",
  "strategy_note": "本期量化研究整体思路、模拟分权重分配逻辑与重点偏离排雷说明（80~180字中文，客观专业）",
  "tickets": [
    {
      "title": "组合名称（如：核心稳健 2场联合 / 价值均衡 2场联合 / 探索对冲 2场联合）",
      "tag": "核心稳健组" | "价值均衡组" | "探索对冲组",
      "stake": 56,
      "rationale": "该研究组合的构建逻辑与核心风控依据（40~100字中文）",
      "legs": [
        {
          "match_num": "周日009",
          "market": "spf",
          "pick": "A",
          "reason": "一句话研究依据（25~55字，必须明确交代对本场盘口/让球状态与首发/阵容关注事项的核验结论）"
        }
      ]
    }
  ]
}"""


def _fallback_plan(candidates: list[dict]) -> dict:
    """极端情况下若模型未返回合规 JSON，按高胜率稳胆优先 + EV 避坑底线确定性兜底生成 1~2 组 2串1。"""
    scored_legs: list[tuple[float, dict, str, str, float, float, float]] = []
    for c in candidates:
        alerts = set(c.get("alerts") or [])
        jc = c["jingcai"]
        best_for_match = None
        for mkt, ev_map in (("spf", jc.get("ev_spf") or {}), ("rqspf", jc.get("ev_rqspf") or {})):
            for pick, info in ev_map.items():
                sp = float(info.get("sp") or 0)
                prob = float(info.get("prob") or 0)
                ev = float(info.get("ev") or 0)
                if sp < 1.25 or prob < 0.45 or ev < 0.85:
                    continue
                mm = c.get("market_move") or {}
                ah_sig = (mm.get("ah") or {}).get("signal")
                x12_fav = (mm.get("x12") or {}).get("fav")
                gl = jc.get("goal_line")
                penalty = 0.0
                if "hot_favorite" in alerts or "retail_trap" in alerts or "live_drift" in alerts:
                    penalty += 0.08
                if "lineup_rotation" in alerts:
                    penalty += 0.18
                tv = c.get("triple_verify") or {}
                m_lean = c.get("lean")
                is_model_side = mkt == "spf" and pick == m_lean
                if is_model_side and tv.get("both_diverge"):
                    penalty += 0.25
                elif is_model_side and tv.get("tier") == "diverge":
                    penalty += 0.14
                elif is_model_side and tv.get("tier") == "hedge":
                    penalty += 0.04
                # 实证纪律：让球升盘加深时强队穿盘率显著偏低，重罚追强队让胜
                is_fav_rq = mkt == "rqspf" and gl is not None and ((gl < 0 and pick == "H") or (gl > 0 and pick == "A"))
                if is_fav_rq and ah_sig == "deepen_hot":
                    penalty += 0.25
                elif is_fav_rq and ah_sig == "deepen_shallow":
                    penalty += 0.10
                bonus = 0.04 if (c.get("lineup_verified") and "lineup_rotation" not in alerts) else 0.0
                if is_model_side and tv.get("tier") == "gold":
                    bonus += 0.06
                elif is_model_side and tv.get("triple_agree"):
                    bonus += 0.03
                if mkt == "spf" and mm.get("is_steam") and pick == x12_fav and "hot_favorite" not in alerts:
                    bonus += 0.03
                # 胜率权重高于 EV，优先已核验官方首发无轮换且获正向强化的场次
                score = 0.65 * prob + 0.35 * ev - penalty + bonus
                if best_for_match is None or score > best_for_match[0]:
                    best_for_match = (score, c, mkt, pick, sp, prob, ev)
        if best_for_match:
            scored_legs.append(best_for_match)

    scored_legs.sort(key=lambda x: x[0], reverse=True)
    if len(scored_legs) < 2:
        return {
            "risk_level": "skip",
            "strategy_note": "今日符合风控与评估门槛的公开编号赛程不足 2 场，量化实验室自动休测（0 pts）。",
            "tickets": [],
        }

    tickets = []
    # 核心稳健 2场联合（60 pts）
    top2 = scored_legs[:2]
    tickets.append({
        "title": "核心稳健 2场联合",
        "tag": "核心稳健组",
        "stake": 60 if len(scored_legs) >= 4 else 100,
        "rationale": "精选当日模型概率靠前、无热度偏离警示且参考比达标的样本构建核心稳健 2场联合验证。",
        "legs": [
            {
                "match_num": x[1]["match_num"],
                "market": x[2],
                "pick": x[3],
                "reason": f"模型概率 {x[5]*100:.1f}%，参考系数 {x[4]:.2f}，跨源评估比 {x[6]:.2f}。",
            }
            for x in top2
        ],
    })
    if len(scored_legs) >= 4:
        nxt2 = scored_legs[2:4]
        tickets.append({
            "title": "价值均衡 2场联合",
            "tag": "价值均衡组",
            "stake": 40,
            "rationale": "次优两场价值评估方向独立组合，分散单场随机波动。",
            "legs": [
                {
                    "match_num": x[1]["match_num"],
                    "market": x[2],
                    "pick": x[3],
                    "reason": f"模型概率 {x[5]*100:.1f}%，参考系数 {x[4]:.2f}，跨源评估比 {x[6]:.2f}。",
                }
                for x in nxt2
            ],
        })
    return {
        "risk_level": "balanced",
        "strategy_note": "基于全站概率模型、市场偏离排雷与公开固定系数完成本期模拟分权重研究组合配置。",
        "tickets": tickets,
    }


def _validate_and_build_tickets(raw_plan: dict, candidates: list[dict], date_str: str) -> tuple[list[dict], str, str]:
    """严格用服务端真实竞彩 SP 与规则校对 AI 产出的方案，杜绝幻觉赔率、重复场次与超额投入。"""
    cand_by_num = {str(c["match_num"]).strip(): c for c in candidates}
    cand_by_pair = {(c["home"], c["away"]): c for c in candidates}

    risk_level = str(raw_plan.get("risk_level") or "balanced").strip().lower()
    if risk_level not in _RISK_LABEL:
        risk_level = "balanced"
    strategy_note = odds.sanitize_compliance_text(str(raw_plan.get("strategy_note") or "").strip())

    raw_tickets = raw_plan.get("tickets")
    if not isinstance(raw_tickets, list):
        raw_tickets = []

    built: list[dict] = []
    for idx, rt in enumerate(raw_tickets[:MAX_TICKETS]):
        if not isinstance(rt, dict):
            continue
        raw_legs = rt.get("legs")
        if not isinstance(raw_legs, list):
            continue

        seen_matches: set[tuple[str, str]] = set()
        legs: list[dict] = []
        for rl in raw_legs:
            if not isinstance(rl, dict):
                continue
            mnum = str(rl.get("match_num") or "").strip()
            cand = cand_by_num.get(mnum)
            if cand is None and rl.get("home") and rl.get("away"):
                cand = cand_by_pair.get((str(rl["home"]), str(rl["away"])))
            if cand is None:
                continue
            pair = (cand["home"], cand["away"])
            if pair in seen_matches:
                continue

            market = str(rl.get("market") or "spf").strip().lower()
            if market not in ("spf", "rqspf"):
                market = "spf"
            pick = str(rl.get("pick") or "").strip().upper()
            if pick not in ("H", "D", "A"):
                continue

            jc = cand["jingcai"]
            sp_map = jc["rqspf"] if market == "rqspf" else jc["spf"]
            ev_map = jc["ev_rqspf"] if market == "rqspf" else jc["ev_spf"]
            sp = sp_map.get(pick)
            if sp is None or sp <= 1.0:
                continue

            ev_info = ev_map.get(pick) or {}
            gl = jc["goal_line"] if market == "rqspf" else None
            tv_c = cand.get("triple_verify") or {}
            seen_matches.add(pair)
            legs.append({
                "match_num": cand["match_num"],
                "date": date_str,
                "time_bj": cand["time_bj"],
                "league": cand["league"],
                "league_cn": cand["league_cn"],
                "home": cand["home"],
                "away": cand["away"],
                "home_cn": cand["home_cn"],
                "away_cn": cand["away_cn"],
                "market": market,
                "goal_line": gl,
                "pick": pick,
                "pick_label": _option_label(market, pick, gl),
                "odds": round(float(sp), 2),
                "model_prob": _r(ev_info.get("prob"), 4),
                "ev": _r(ev_info.get("ev"), 4),
                "lineup_verified": bool(cand.get("lineup_verified")),
                "triple_verify_tier": tv_c.get("tier"),
                "triple_verify_short": tv_c.get("label"),
                "both_diverge": bool(tv_c.get("both_diverge")),
                "blind_score_resonance": bool(tv_c.get("blind_score_resonance")),
                "resonance_score": tv_c.get("resonance_score"),
                "reason": odds.sanitize_compliance_text(str(rl.get("reason") or "").strip())[:140],
                "status": "pending",
                "result": None,
            })

        if len(legs) < MIN_LEGS or len(legs) > MAX_LEGS:
            continue

        try:
            stake_raw = int(round(float(rt.get("stake") or 20)))
        except (TypeError, ValueError):
            stake_raw = 20
        stake = max(2, (stake_raw // 2) * 2)

        comb = 1.0
        for lg in legs:
            comb *= float(lg["odds"])
        comb = round(comb, 2)

        parlay_type = f"{len(legs)}场联合"
        title = odds.sanitize_compliance_text(str(rt.get("title") or f"组合 {idx + 1} · {parlay_type}").strip())[:40]
        tag = odds.sanitize_compliance_text(str(rt.get("tag") or "价值均衡组").strip())[:16]
        rationale = odds.sanitize_compliance_text(str(rt.get("rationale") or "").strip())[:240]

        built.append({
            "id": f"T{len(built) + 1}",
            "title": title,
            "tag": tag,
            "parlay_type": parlay_type,
            "stake": stake,
            "combined_odds": comb,
            "potential_payout": round(stake * comb, 2),
            "rationale": rationale,
            "legs": legs,
            "status": "pending",
            "payout": None,
            "profit": None,
        })

    # 若总投入超过 ¥100，按比例收敛回 ¥2 的整数倍且总和 <= 100
    total_stake = sum(t["stake"] for t in built)
    if total_stake > DAILY_BUDGET and built:
        scale = DAILY_BUDGET / total_stake
        for t in built:
            t["stake"] = max(2, int((t["stake"] * scale) // 2) * 2)
        # 仍超额时从后往前每次减 2
        while sum(t["stake"] for t in built) > DAILY_BUDGET:
            reduced = False
            for t in reversed(built):
                if t["stake"] >= 4 and sum(x["stake"] for x in built) > DAILY_BUDGET:
                    t["stake"] -= 2
                    reduced = True
            if not reduced:
                built.pop()
        for t in built:
            t["potential_payout"] = round(t["stake"] * t["combined_odds"], 2)

    if not built:
        risk_level = "skip"
        if not strategy_note:
            strategy_note = "今日缺乏高置信且满足风控条件的多场联合样本，量化实验室暂停采样（0 pts）。"

    return built, risk_level, strategy_note


def _call_deepseek_plan(date_str: str, candidates: list[dict], recent_summary: dict, daily_brief: str | None) -> tuple[dict, str | None]:
    """调用 DeepSeek V4.1 Flash（SSE 流式长推理 + 强制 json_object 模式）生成当日 100 pts 量化研究组合 JSON。

    使用 SSE 流式接收 reasoning_content / content，避免长思考期间 TCP 空闲超过 ~60s 被网关断开，
    并将网络/超时/非 200 异常纳入多轮重试（先带深度思考重试一次，仍失败再关闭思考保底）。
    """
    key = ai.api_key()
    if not key:
        raise RuntimeError("后端尚未配置 DeepSeek API Key")

    cfg = ai.get_config()
    base = cfg["base_url"].rstrip("/")
    url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"

    payload_obj = ai._clean_json({
        "date": date_str,
        "daily_budget": DAILY_BUDGET,
        "recent_ledger_summary": recent_summary,
        "daily_ai_brief_excerpt": daily_brief,
        "candidates": candidates,
    })
    user_msg = (
        f"请基于下方 `{date_str}` 全站完整数据（共 {len(candidates)} 场公开编号赛程样本），"
        f"在每期 **{DAILY_BUDGET} 模拟研究分（pts）** 权重约束内制定今日多场联合验证组合，严格仅返回规定结构的 JSON 对象。\n\n"
        f"<candidates>\n{json.dumps(payload_obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)}\n</candidates>"
    )

    messages = [
        {"role": "system", "content": _ARENA_SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]

    # 3 轮渐进重试：前 2 轮开启长推理深度思考（32768 令牌上限适配 V4.1 Flash 1214 high effort 防截断），
    # 极端情况下第 3 轮关闭思考走快速 JSON 保底，尽量不退化到本地规则兜底
    attempt_specs = [
        {
            "label": "thinking#1",
            "body": {
                "model": ARENA_MODEL,
                "messages": messages,
                "thinking": {"type": "enabled"},
                "response_format": {"type": "json_object"},
                "stream": True,
                "stream_options": {"include_usage": True},
                "max_tokens": 32768,
            },
        },
        {
            "label": "thinking#2",
            "body": {
                "model": ARENA_MODEL,
                "messages": messages,
                "thinking": {"type": "enabled"},
                "response_format": {"type": "json_object"},
                "stream": True,
                "stream_options": {"include_usage": True},
                "max_tokens": 32768,
            },
        },
        {
            "label": "fast_json#3",
            "body": {
                "model": ARENA_MODEL,
                "messages": messages,
                "thinking": {"type": "disabled"},
                "response_format": {"type": "json_object"},
                "temperature": 0.25,
                "stream": True,
                "stream_options": {"include_usage": True},
                "max_tokens": 4096,
            },
        },
    ]

    last_err = "AI 返回为空"
    for idx, spec in enumerate(attempt_specs):
        if idx > 0:
            time.sleep(2.5)
        label = spec["label"]
        try:
            resp = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream",
                },
                json=spec["body"],
                stream=True,
                timeout=(15, 180),
            )
        except requests.exceptions.Timeout as exc:
            last_err = f"连接或读取 DeepSeek 超时（{label}）：{exc}"
            print(f"[arena] {date_str} {last_err}", flush=True)
            continue
        except requests.exceptions.RequestException as exc:
            last_err = f"无法连接 DeepSeek（{label}）：{exc}"
            print(f"[arena] {date_str} {last_err}", flush=True)
            continue

        if resp.status_code != 200:
            err_body = ""
            try:
                err_body = resp.text[:300]
            except Exception:  # noqa: BLE001
                pass
            resp.close()
            last_err = f"{ai._friendly_api_error(resp.status_code, err_body)}（{label}）"
            print(f"[arena] {date_str} {last_err}", flush=True)
            continue

        try:
            usage.record("deepseek", 1, tag="ai_arena")
        except Exception:  # noqa: BLE001
            pass
        ai._mark_balance_dirty()

        resp.encoding = "utf-8"
        rc_parts: list[str] = []
        content_parts: list[str] = []
        total_tokens = 0
        finish_reason = None
        stream_err: str | None = None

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
                c0 = choices[0]
                if c0.get("finish_reason"):
                    finish_reason = c0.get("finish_reason")
                delta = c0.get("delta") or {}

                rc = delta.get("reasoning_content")
                if rc:
                    rc_parts.append(str(rc))
                txt = delta.get("content")
                if txt:
                    content_parts.append(str(txt))
        except requests.exceptions.RequestException as exc:
            stream_err = f"SSE 流式接收中断（{label}，已收思考 {sum(len(x) for x in rc_parts)} 字）：{exc}"
        finally:
            resp.close()

        if total_tokens > 0:
            try:
                usage.record("deepseek_tokens", total_tokens, tag="ai_arena")
            except Exception:  # noqa: BLE001
                pass

        if stream_err:
            last_err = stream_err
            print(f"[arena] {date_str} {last_err}", flush=True)
            continue

        raw_text = ai._strip_dsml("".join(content_parts).strip())
        reasoning_raw = "".join(rc_parts).strip()
        parsed = _extract_json_obj(raw_text)
        if parsed is not None:
            reasoning = odds.sanitize_compliance_text(reasoning_raw) or None
            return parsed, reasoning
        last_err = (
            f"AI 返回非标准 JSON（{label}, finish={finish_reason}, "
            f"content={len(raw_text)}字, reasoning={len(reasoning_raw)}字）：{raw_text[:120]}"
        )
        print(f"[arena] {date_str} {last_err}", flush=True)

    raise RuntimeError(last_err)


def _grade_leg(leg: dict, hg: int, ag: int) -> str:
    market = leg.get("market") or "spf"
    pick = leg.get("pick") or ""
    if market == "rqspf":
        gl = int(leg.get("goal_line") or 0)
        adj = hg + gl - ag
        actual = "H" if adj > 0 else ("D" if adj == 0 else "A")
    else:
        actual = "H" if hg > ag else ("D" if hg == ag else "A")
    return "won" if pick == actual else "lost"


def _recompute_day_metrics(rec: dict) -> dict:
    tickets = rec.get("tickets") or []
    if not tickets:
        rec["total_stake"] = 0
        rec["settled_stake"] = 0
        rec["total_payout"] = 0.0
        rec["net_profit"] = 0.0
        rec["roi"] = None
        rec["status"] = "skipped"
        return rec

    total_stake = 0
    settled_stake = 0
    total_payout = 0.0
    won_n = 0
    lost_n = 0
    pending_n = 0

    for t in tickets:
        st_amt = int(t.get("stake") or 0)
        total_stake += st_amt
        legs = t.get("legs") or []
        statuses = [lg.get("status") or "pending" for lg in legs]
        if any(s == "lost" for s in statuses):
            t["status"] = "lost"
            t["payout"] = 0.0
            t["profit"] = round(-float(st_amt), 2)
            settled_stake += st_amt
            lost_n += 1
        elif legs and all(s == "won" for s in statuses):
            t["status"] = "won"
            comb = float(t.get("combined_odds") or 1.0)
            pay = round(st_amt * comb, 2)
            t["payout"] = pay
            t["profit"] = round(pay - st_amt, 2)
            settled_stake += st_amt
            total_payout += pay
            won_n += 1
        else:
            t["status"] = "pending"
            t["payout"] = None
            t["profit"] = None
            pending_n += 1

    rec["total_stake"] = total_stake
    rec["settled_stake"] = settled_stake
    rec["total_payout"] = round(total_payout, 2)
    if settled_stake > 0:
        net = round(total_payout - settled_stake, 2)
        rec["net_profit"] = net
        rec["roi"] = round(net / settled_stake, 4)
    else:
        rec["net_profit"] = None
        rec["roi"] = None

    if pending_n == 0:
        rec["status"] = "settled"
    elif won_n > 0 or lost_n > 0:
        rec["status"] = "partial"
    else:
        rec["status"] = "pending"
    return rec


def settle_all(df: pd.DataFrame) -> int:
    """用最新已完赛赛果（matches.csv）自动结算所有待定演练记录，返回本次更新的日期数。"""
    if df is None or df.empty:
        return 0
    paths = _list_day_paths()
    if not paths:
        return 0

    # 建快速查表：(home, away) -> [(date_ts, hg, ag), ...]
    res_map: dict[tuple[str, str], list[tuple[pd.Timestamp, int, int]]] = {}
    need_settle = []
    for p in paths:
        rec = _read_day(p)
        if not rec:
            continue
        if rec.get("status") in ("pending", "partial"):
            need_settle.append((p, rec))
    if not need_settle:
        return 0

    min_date = min(pd.Timestamp(r["date"]) for _, r in need_settle) - pd.Timedelta(days=2)
    recent_df = df[df["date"] >= min_date]
    for row in recent_df.itertuples(index=False):
        try:
            hg, ag = int(row.hg), int(row.ag)
        except (TypeError, ValueError):
            continue
        res_map.setdefault((str(row.home), str(row.away)), []).append(
            (pd.Timestamp(row.date).normalize(), hg, ag)
        )

    updated_days = 0
    for _, rec in need_settle:
        orig_json = json.dumps(rec, ensure_ascii=False, sort_keys=True)
        day_ts = pd.Timestamp(rec["date"]).normalize()
        for t in rec.get("tickets") or []:
            for lg in t.get("legs") or []:
                if lg.get("status") in ("won", "lost") and lg.get("result") is not None:
                    continue
                hits = res_map.get((lg.get("home"), lg.get("away"))) or []
                matched_score = None
                for d_ts, hg, ag in hits:
                    if abs((d_ts - day_ts).days) <= 2:
                        matched_score = (hg, ag)
                        break
                if matched_score is not None:
                    hg, ag = matched_score
                    lg["result"] = {"h": hg, "a": ag}
                    lg["status"] = _grade_leg(lg, hg, ag)
        _recompute_day_metrics(rec)
        new_json = json.dumps(rec, ensure_ascii=False, sort_keys=True)
        if new_json != orig_json:
            rec["settled_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _write_day(rec["date"], rec)
            updated_days += 1
    return updated_days


def _compute_ledger(records: list[dict]) -> tuple[dict, list[dict]]:
    """按日期升序计算全局累计统计与每日资金曲线。"""
    asc = sorted(records, key=lambda r: r.get("date") or "")

    days_active = 0
    days_settled = 0
    days_won = 0
    days_lost = 0
    tickets_total = 0
    tickets_won = 0
    tickets_lost = 0
    tickets_pending = 0
    legs_total = 0
    legs_won = 0
    legs_lost = 0
    total_staked = 0.0
    total_payout = 0.0
    cum_profit = 0.0
    streak_type = None
    streak_count = 0

    curve: list[dict] = []
    for rec in asc:
        tickets = rec.get("tickets") or []
        if not tickets:
            continue
        days_active += 1
        for t in tickets:
            tickets_total += 1
            st = t.get("status")
            if st == "won":
                tickets_won += 1
            elif st == "lost":
                tickets_lost += 1
            else:
                tickets_pending += 1
            for lg in t.get("legs") or []:
                legs_total += 1
                if lg.get("status") == "won":
                    legs_won += 1
                elif lg.get("status") == "lost":
                    legs_lost += 1

        st_stake = float(rec.get("settled_stake") or 0.0)
        st_pay = float(rec.get("total_payout") or 0.0)
        if st_stake > 0:
            daily_profit = round(st_pay - st_stake, 2)
            total_staked += st_stake
            total_payout += st_pay
            cum_profit = round(cum_profit + daily_profit, 2)
            if rec.get("status") == "settled":
                days_settled += 1
                if daily_profit > 0:
                    days_won += 1
                    streak_count = streak_count + 1 if streak_type == "win" else 1
                    streak_type = "win"
                elif daily_profit < 0:
                    days_lost += 1
                    streak_count = streak_count + 1 if streak_type == "loss" else 1
                    streak_type = "loss"
            curve.append({
                "date": rec["date"],
                "stake": round(st_stake, 2),
                "payout": round(st_pay, 2),
                "profit": daily_profit,
                "cumulative_profit": cum_profit,
                "status": rec.get("status"),
            })

    settled_tickets = tickets_won + tickets_lost
    settled_legs = legs_won + legs_lost
    summary = {
        "daily_budget": DAILY_BUDGET,
        "days_active": days_active,
        "days_settled": days_settled,
        "days_won": days_won,
        "days_lost": days_lost,
        "tickets_total": tickets_total,
        "tickets_won": tickets_won,
        "tickets_lost": tickets_lost,
        "tickets_pending": tickets_pending,
        "ticket_win_rate": round(tickets_won / settled_tickets, 4) if settled_tickets > 0 else None,
        "legs_total": legs_total,
        "legs_won": legs_won,
        "legs_lost": legs_lost,
        "leg_win_rate": round(legs_won / settled_legs, 4) if settled_legs > 0 else None,
        "total_staked": round(total_staked, 2),
        "total_payout": round(total_payout, 2),
        "cumulative_profit": round(cum_profit, 2),
        "roi": round(cum_profit / total_staked, 4) if total_staked > 0 else None,
        "streak_type": streak_type,
        "streak_count": streak_count,
    }
    return summary, curve


def _redact_for_guest(rec: dict) -> dict:
    """对未激活访客隐藏今日/未来 AI 串关的全部场次、选向与文案，仅保留脱敏后的概览数字用于引导解锁。"""
    tickets = rec.get("tickets") or []
    parlay_types = sorted({t.get("parlay_type") for t in tickets if t.get("parlay_type")})
    max_pay = round(sum(float(t.get("potential_payout") or 0.0) for t in tickets), 2)
    return {
        "date": rec["date"],
        "status": rec.get("status") or "pending",
        "locked": True,
        "generated_at": rec.get("generated_at"),
        "model": rec.get("model"),
        "engine": rec.get("engine"),
        "fallback_reason": None,
        "budget": rec.get("budget", DAILY_BUDGET),
        "candidate_count": rec.get("candidate_count", 0),
        "lineup_verified_count": rec.get("lineup_verified_count", 0),
        "total_stake": rec.get("total_stake", 0),
        "settled_stake": 0,
        "total_payout": 0.0,
        "net_profit": None,
        "roi": None,
        "risk_level": rec.get("risk_level"),
        "risk_label": _RISK_LABEL.get(rec.get("risk_level") or "", "均衡"),
        "ticket_count": len(tickets),
        "total_legs": sum(len(t.get("legs") or []) for t in tickets),
        "max_potential_payout": max_pay,
        "parlay_types": parlay_types,
        "strategy_note": None,
        "reasoning": None,
        "tickets": [],
    }


def _public_record(rec: dict) -> dict:
    tickets = rec.get("tickets") or []
    max_pay = round(sum(float(t.get("potential_payout") or 0.0) for t in tickets), 2)
    return {
        **rec,
        "locked": False,
        "risk_label": _RISK_LABEL.get(rec.get("risk_level") or "", "均衡"),
        "ticket_count": len(tickets),
        "total_legs": sum(len(t.get("legs") or []) for t in tickets),
        "max_potential_payout": max_pay,
        "parlay_types": sorted({t.get("parlay_type") for t in tickets if t.get("parlay_type")}),
    }


def run_daily_plan(
    day: pd.Timestamp,
    ctx,
    snap: dict,
    *,
    refresh: bool = False,
    skip_started: bool = True,
) -> dict:
    """为指定日期生成并落盘 AI ¥100 竞彩串关演练方案（默认已生成则幂等复用）。"""
    day = pd.Timestamp(day).normalize()
    date_str = f"{day:%Y-%m-%d}"
    existing = _read_day(_day_path(date_str))
    if existing and not refresh:
        return existing

    # 无论是定时触发还是后台手动出单，构建候选前都自动走免费 ESPN 主通道补拉一次开赛前 0~85 分钟的官方首发，
    # 并紧接刷一次预算内的多机构首发后临场盘口（若刚由 job_ai_arena 刷过则自动命中冷却、0 重复调用），
    # 彻底避免量化研究拿不到刚公布的首发、轮换评估或首发后二次变盘！
    if skip_started:
        refreshed_any = False
        try:
            from .prematch import fetch_due as _fetch_lu_due
            lu_msg = _fetch_lu_due(window=(0, 85), prioritize_jingcai=True)
            if lu_msg and "新抓 0 场" not in lu_msg and "无待抓" not in lu_msg and "已全部就绪" not in lu_msg:
                refreshed_any = True
        except Exception:  # noqa: BLE001
            pass
        try:
            from . import usage as _usage_mod
            from .odds_api import refresh as _refresh_odds_api
            if _usage_mod.count("api_football") < 92:
                od_msg = _refresh_odds_api(
                    days=0,
                    max_fixtures=12,
                    min_age_hours=0.35,
                    quota_cap=92,
                    include_tomorrow_if_idle=False,
                )
                if od_msg and "条报价" in od_msg:
                    refreshed_any = True
        except Exception:  # noqa: BLE001
            pass
        if refreshed_any:
            try:
                from . import predictions as _preds
                _preds.reset()
                snap = _preds.build(day)
                _preds.save(day, snap)
                ctx = _preds.get_ctx()
            except Exception:  # noqa: BLE001
                pass

    candidates = _build_candidates(day, ctx, snap, skip_started=skip_started)
    if len(candidates) < MIN_LEGS:
        rec = {
            "date": date_str,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "model": ARENA_MODEL,
            "budget": DAILY_BUDGET,
            "candidate_count": len(candidates),
            "risk_level": "skip",
            "strategy_note": (
                f"今日五大联赛未开赛的公开编号样本仅 {len(candidates)} 场（不足 2 场联合验证最低要求），量化实验室自动休测（0 pts）。"
            ),
            "reasoning": None,
            "tickets": [],
            "total_stake": 0,
            "settled_stake": 0,
            "total_payout": 0.0,
            "net_profit": 0.0,
            "roi": None,
            "status": "skipped",
        }
        _write_day(date_str, rec)
        return rec

    all_recs = [r for p in _list_day_paths() if (r := _read_day(p)) and r.get("date") != date_str]
    recent_summary, _ = _compute_ledger(all_recs)
    daily_brief = _daily_brief_excerpt(date_str)

    reasoning = None
    used_fallback = False
    fallback_reason: str | None = None
    try:
        raw_plan, reasoning = _call_deepseek_plan(date_str, candidates, recent_summary, daily_brief)
    except Exception as exc:  # noqa: BLE001
        fallback_reason = str(exc).strip()[:240] or exc.__class__.__name__
        print(f"[arena] {date_str} DeepSeek 调用失败，降级至本地量化兜底：{fallback_reason}", flush=True)
        raw_plan = _fallback_plan(candidates)
        used_fallback = True

    tickets, risk_level, strategy_note = _validate_and_build_tickets(raw_plan, candidates, date_str)
    if not tickets and not used_fallback and str(raw_plan.get("risk_level") or "").lower() != "skip":
        # 模型返回格式异常导致所有票未通过校验时启用量化兜底，避免白白空单
        fallback_reason = "AI 返回方案未通过服务端赛程与参考系数校验，已自动启用量化兜底"
        print(f"[arena] {date_str} {fallback_reason}", flush=True)
        fb = _fallback_plan(candidates)
        tickets, risk_level, strategy_note = _validate_and_build_tickets(fb, candidates, date_str)
        used_fallback = True

    lineup_verified_n = sum(1 for c in candidates if c.get("lineup_verified"))
    rec = {
        "date": date_str,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "model": ARENA_MODEL,
        "engine": "fallback" if used_fallback else "deepseek",
        "fallback_reason": fallback_reason,
        "schedule_mode": "wave_lineup",
        "budget": DAILY_BUDGET,
        "candidate_count": len(candidates),
        "lineup_verified_count": lineup_verified_n,
        "risk_level": risk_level,
        "strategy_note": strategy_note,
        "reasoning": reasoning,
        "tickets": tickets,
    }
    _recompute_day_metrics(rec)
    _write_day(date_str, rec)
    return rec


def today_status(date_str: str | None = None) -> dict:
    d_ts = pd.Timestamp(date_str).normalize() if date_str else active_match_day()
    d_str = f"{d_ts:%Y-%m-%d}"
    sched = plan_schedule_info(d_ts)
    rec = _read_day(_day_path(d_str))
    if not rec:
        return {
            "date": d_str,
            "exists": False,
            "status": "none",
            "ticket_count": 0,
            "total_stake": 0,
            "next_trigger": sched.get("trigger_at"),
            "next_trigger_label": sched.get("trigger_time_label"),
        }
    return {
        "date": d_str,
        "exists": True,
        "status": rec.get("status"),
        "ticket_count": len(rec.get("tickets") or []),
        "total_stake": rec.get("total_stake", 0),
        "lineup_verified_count": rec.get("lineup_verified_count", 0),
        "generated_at": rec.get("generated_at"),
        "net_profit": rec.get("net_profit"),
        "next_trigger": None,
        "next_trigger_label": None,
    }


def overview(df: pd.DataFrame, *, lic_active: bool) -> dict:
    """返回 AI 实战演练全景视图（自动触发待定场次结算，对今日/未来方案做严格服务端 VIP 脱敏）。"""
    try:
        settle_all(df)
    except Exception:  # noqa: BLE001
        pass

    active_day = active_match_day()
    today_str = f"{active_day:%Y-%m-%d}"
    records: list[dict] = []
    for p in _list_day_paths():
        rec = _read_day(p)
        if rec:
            records.append(rec)

    summary, equity_curve = _compute_ledger(records)

    today_raw = next((r for r in records if r.get("date") == today_str), None)
    if today_raw is None:
        today_plan = None
    elif lic_active:
        today_plan = _public_record(today_raw)
    else:
        today_plan = _redact_for_guest(today_raw)

    # 历史记录（仅 date < active_match_day）：对所有访客完全透明公开，且凌晨未开赛场次不会提前泄露
    history = [
        _public_record(r)
        for r in sorted(records, key=lambda x: x.get("date") or "", reverse=True)
        if (r.get("date") or "") < today_str
    ]

    return {
        "today": today_str,
        "vip_active": bool(lic_active),
        "configured": bool(ai.api_key()),
        "daily_budget": DAILY_BUDGET,
        "schedule": plan_schedule_info(active_day),
        "summary": summary,
        "equity_curve": equity_curve,
        "today_plan": today_plan,
        "history": history,
    }
