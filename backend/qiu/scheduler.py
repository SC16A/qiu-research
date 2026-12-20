"""定时任务：自动拉取赛果、每日全量更新、伤停同步。

在 API 进程里后台运行（启动时自动开启），也可以单独跑：

    python -m qiu.scheduler

任务清单：
    每 15 分钟   拉最近 2 天的赛果（football-data.org，1 次请求）
    每天 05:30   全量更新（重下 CSV + 重建数据集 + 亚盘 + 近期赛果）
    每天 06:10   同步伤停（API-Football，约 4 次请求）

所有任务串行执行在同一个线程，避免并发写文件。
"""

from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime, timedelta

from . import config

_STATE: dict = {"jobs": {}, "started_at": None, "running": False,
                "thread": None, "on_update": None}
_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# 具体任务
# --------------------------------------------------------------------------- #
def _grade_recent_summary(days_back: int = 2) -> str:
    """刷新近期预测快照并统计最新有完赛比赛日的命中情况。"""
    import pandas as pd

    from . import predictions

    predictions.reset()
    res = predictions.build_window(days_back=days_back, days_ahead=1)
    best = ""
    for d_str in reversed(res.get("ok") or []):
        snap = predictions.load(pd.Timestamp(d_str)) or {}
        ms = snap.get("matches") or {}
        ev = int(ms.get("evaluated") or 0)
        cor = int(ms.get("correct") or 0)
        if ev > 0:
            acc = cor / ev * 100
            best = f"{d_str[5:]} 命中 {cor}/{ev} ({acc:.0f}%)"
            break
    return best


def job_quick_sync() -> str:
    """拉最近两天的赛果（便宜，可频繁跑），如有新赛果立即自动校对预测命中率。"""
    from .api_source import sync_recent
    res = sync_recent(days_back=2)
    if not res.get("ok"):
        return f"失败：{res.get('error')}"
    added = int(res.get("added", 0))
    if added > 0:
        try:
            from .backtest_view import build_audit_table
            build_audit_table(incremental=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            from . import arena
            from .data import load_matches
            arena.settle_all(load_matches())
        except Exception:  # noqa: BLE001
            pass
        try:
            grade_info = _grade_recent_summary(days_back=2)
            if grade_info:
                return f"新增 {added} 场（{grade_info}，已同步回测）"
        except Exception:  # noqa: BLE001
            pass
    return f"新增 {added} 场"


def job_full_update() -> str:
    """全量：重下 CSV、重建数据集与赛程、重建亚盘、同步赛果并校对近期预测对错。"""
    from .data import load_matches, update_all
    res = update_all() or {}
    n_matches = res.get("matches", 0) if isinstance(res, dict) else 0
    try:
        from . import arena
        arena.settle_all(load_matches())
    except Exception:  # noqa: BLE001
        pass
    try:
        grade_info = _grade_recent_summary(days_back=2)
        if grade_info:
            return f"完成：{n_matches} 场赛果（{grade_info}）"
    except Exception:  # noqa: BLE001
        pass
    return f"完成：{n_matches} 场赛果"


def job_injuries() -> str:
    """同步未来两天的伤停（消耗 API-Football 额度）。"""
    from .api_football import sync_injuries
    res = sync_injuries(days=2)
    return f"{res.get('rows', 0)} 条 / {res.get('fixtures', 0)} 场"


def _quick_interval(now: datetime) -> int:
    """比赛时段（欧洲晚间 = 北京 18:00–06:00）15 分钟，其余 2 小时。"""
    return 15 * 60 if (now.hour >= 18 or now.hour < 6) else 2 * 3600


def job_postmatch() -> str:
    """采集昨天的赛后数据（技术统计 + 首发），永久保存。"""
    from datetime import date, timedelta

    from .postmatch import collect
    day = date.today() - timedelta(days=1)
    res = collect(day, with_lineups=True)
    if not res.get("ok"):
        return f"跳过：{res.get('error')}"
    return (f"{res.get('matches', 0)} 场，统计 {res.get('stats', 0)}，"
            f"首发 {res.get('lineups', 0)}")


def job_prematch() -> str:
    """开赛前 80~0 分钟高频抓首发（免费 ESPN 主通道 0 额度 + 赛前 ≤40 分钟 API-Football 应急兜底），抓到即刷轮换快照。"""
    from .prematch import fetch_due
    return fetch_due(window=(0, 80), prioritize_jingcai=True)


def _reload_runtime_cache() -> None:
    """在任务内部主动刷新文件后，立刻刷新共享 Ctx 与预测缓存，避免同次任务继续读旧赛程。"""
    from . import predictions

    cb = _STATE.get("on_update")
    if cb:
        try:
            cb()
        except Exception:  # noqa: BLE001
            pass
    predictions.reset()


def job_sync_upcoming() -> str:
    """用免费 football-data.org 补齐未来 8 天五大联赛赛程与欧冠周中赛程，失败时自动降级到 API-Football。"""
    from . import ucl
    from .api_source import sync_upcoming as sync_fd

    ucl_note = ""
    try:
        u_res = ucl.sync_ucl()
        if u_res.get("ok") and u_res.get("fetched"):
            ucl_note = f"，欧冠 {u_res['fetched']} 场次记录"
    except Exception:  # noqa: BLE001
        pass

    res = sync_fd(days_ahead=8)
    if res.get("ok"):
        added = int(res.get("added", 0))
        days_n = int(res.get("days", 0))
        t_upd = int(res.get("time_updated", 0))
        tail = f"，补齐时间 {t_upd} 场" if t_upd else ""
        return f"覆盖 {days_n} 个比赛日，新增 {added} 场{tail}{ucl_note}"

    try:
        from .api_football import sync_upcoming as sync_af
        af_res = sync_af(days=3)
        return (
            f"主源失败({res.get('error')})，备用源新增 {af_res.get('added', 0)} 场"
            f"（覆盖 {af_res.get('days', 0)} 天）"
        )
    except Exception as exc:  # noqa: BLE001
        return f"失败：{res.get('error')} / 备用源异常：{exc}"


def _ensure_day_fixtures(day) -> bool:
    """在 AI 综述 / 量化实验前二次确认当日赛程，避免上游发布延迟造成 0 场误判。"""
    import pandas as pd

    from .data import load_matches, load_upcoming

    day_ts = pd.Timestamp(day).normalize()
    try:
        df_m = load_matches()
        if (df_m["date"].dt.normalize() == day_ts).any():
            return False
    except Exception:  # noqa: BLE001
        pass
    try:
        df_u = load_upcoming()
        if not df_u.empty and (df_u["date"].dt.normalize() == day_ts).any():
            return False
    except Exception:  # noqa: BLE001
        pass

    added = 0
    try:
        from .api_source import sync_upcoming as sync_fd
        res = sync_fd(days_ahead=4)
        if res.get("ok"):
            added = int(res.get("added", 0))
        else:
            from .api_football import sync_upcoming as sync_af
            added = int((sync_af(days=2) or {}).get("added", 0))
    except Exception:  # noqa: BLE001
        pass

    if added > 0:
        _reload_runtime_cache()
        return True
    return False


def job_predict() -> str:
    """生成昨天～未来 7 天的预测快照（每天一次，先确保未来 8 天赛程已入库）。"""
    from .predictions import build_window, reset

    try:
        from .api_source import sync_upcoming as sync_fd
        res = sync_fd(days_ahead=8)
        if res.get("ok") and (res.get("added") or res.get("time_updated")):
            _reload_runtime_cache()
    except Exception:  # noqa: BLE001
        pass

    reset()
    res = build_window(days_back=1, days_ahead=7)
    return (f"{len(res['ok'])} 天完成"
            + (f"，{len(res['failed'])} 天失败" if res["failed"] else ""))


def job_backtest() -> str:
    """每日增量同步样本外回测审计表，让前台「回测验证」板块自动纳入昨日完赛场次。"""
    from . import backtest_view
    backtest_view.build_audit_table(incremental=True)
    cov = backtest_view.coverage()
    if cov.get("acc") is not None and cov.get("steady_acc") is not None:
        return (
            f"{cov['rows']} 场（至 {cov['end']}）· "
            f"吻合 {cov['acc'] * 100:.2f}% · 高置信 {cov['steady_acc'] * 100:.2f}%"
        )
    return f"{cov['rows']} 场"


def job_jingcai() -> str:
    """拉竞彩赔率（1 次请求）。"""
    from .jingcai import update
    return update()


def job_odds_live() -> str:
    """追踪未开赛比赛的当前赔率（每 30 分钟）。"""
    from .odds_live import refresh
    return refresh()


def job_odds_api() -> str:
    """API-Football 实时多机构参考系数/亚盘/大小球：首发与赛后已切至免费 ESPN 主通道，
    释放全部盈余配额（上限 92/100）专攻盘口，由 odds_api 内置 5 档开赛倒计时冷却与自适应留存护栏精细分配。"""
    from . import api_football, usage
    from .odds_api import refresh

    cap = 92
    used = usage.count("api_football")
    if used >= cap - 8:
        synced = api_football.sync_quota()
        if synced is not None:
            used = synced
    if used >= cap:
        return f"跳过：保留应急缓冲额度（已用 {used}/100，盘口主上限 {cap}）"
    try:
        return refresh(
            days=0,
            max_fixtures=8,
            min_age_hours=None,
            quota_cap=cap,
            include_tomorrow_if_idle=True,
        )
    except Exception as exc:  # noqa: BLE001
        return f"失败：{exc}"


def job_daily_ai() -> str:
    """每天 18:10 自动一键分析当日全部比赛与焦点简报并落盘缓存。"""
    import pandas as pd

    from . import ai, predictions

    if not ai.api_key():
        return "跳过：未配置 DeepSeek Key"
    day = pd.Timestamp.now().normalize()
    _ensure_day_fixtures(day)
    snap = predictions.load(day)
    if not snap or not predictions.is_fresh(day):
        predictions.reset()
        snap = predictions.build(day)
        predictions.save(day, snap)
    day_payload = (snap or {}).get("matches") or {}
    if int(day_payload.get("total") or 0) == 0:
        return "今日无比赛，跳过"

    matches_res = ai.run_daily_match_batch_job(
        day,
        predictions.build_ai_contexts,
        web_search_enabled=True,
        refresh=False,
    )
    brief_res = ai.run_daily_brief_job(day, day_payload)
    # 量化实验室改为“主波次拿齐官方首发后再动态出单”，此处仅同步核验往期赛果，不再在 18:10 提前发车
    arena_note = ""
    try:
        from . import arena
        ctx = predictions.get_ctx()
        settled = arena.settle_all(ctx.df)
        sched = arena.plan_schedule_info(day)
        if settled:
            arena_note = f"；核验往期 {settled} 期"
        if sched.get("trigger_time_label") and not arena.today_status(f"{day:%Y-%m-%d}").get("exists"):
            arena_note += f"；量化实验预约 {sched['trigger_time_label']} 拿首发后出单"
    except Exception:  # noqa: BLE001
        pass
    if "复用缓存" in matches_res and "复用缓存" in brief_res:
        return f"{day:%Y-%m-%d}：全部单场与综述复用缓存{arena_note}"
    return f"{brief_res}；{matches_res}{arena_note}"


def job_ext_intel() -> str:
    """每日同步免费 ClubElo 实时欧战战力与多源 xG 库（零 API-Football 额度消耗）。"""
    from . import ext_intel
    ce_msg = ext_intel.sync_clubelo()
    xg_msg = ext_intel.sync_xg(try_understat=True)
    return f"ClubElo：{ce_msg}；xG：{xg_msg}"


def _arena_next_run(now: datetime) -> datetime:
    from . import arena
    return arena.next_trigger_datetime(now)


def job_ai_arena(*, force: bool = False) -> str:
    """按当日主波次动态唤醒：赛前拿齐官方首发并刷新轮换快照后，启动 AI 量化实验室出单（100 pts，幂等不可篡改）。"""
    from . import ai, arena, jingcai, predictions
    from .prematch import fetch_due

    if not ai.api_key():
        return "跳过：未配置 DeepSeek Key"
    day = arena.active_match_day()
    date_str = f"{day:%Y-%m-%d}"
    _ensure_day_fixtures(day)

    # 先同步最新公开编号系数（若刚到 18:30 复核点，确保波次计算准确）
    try:
        jingcai.update()
    except Exception:  # noqa: BLE001
        pass

    ctx = predictions.get_ctx()
    settled = arena.settle_all(ctx.df)
    tail = f"（同步核验 {settled} 期）" if settled else ""

    # 已出单则绝不覆盖，仅核验赛果
    existing = arena.today_status(date_str)
    if existing.get("exists") and not force:
        return f"{date_str}：本期方案已发布，跳过重跑{tail}"

    # 若尚未到主波次拿首发时间且非管理员强跑，则仅重算预约时刻并继续等待
    if not force:
        sched = arena.plan_schedule_info(day)
        try:
            trig_dt = datetime.strptime(sched["trigger_at"], "%Y-%m-%d %H:%M:%S")
        except Exception:  # noqa: BLE001
            trig_dt = None
        if trig_dt is not None and datetime.now() < trig_dt - timedelta(minutes=2):
            return f"{date_str}：已对齐主波次，等待 {sched.get('trigger_time_label')} 拿齐官方首发后出单{tail}"

    # 临门一脚：立即走免费 ESPN 主通道补抓开赛前 0~85 分钟窗口内的全部官方首发（涵盖英超提前 75 分钟早发首发），
    # 若距开赛 ≤40 分钟仍缺失则自动走 API-Football 应急兜底，确保量化实验室绝不漏拿官方首发！
    lu_note = ""
    try:
        lu_res = fetch_due(window=(0, 85), prioritize_jingcai=True)
        if lu_res and lu_res != "无待抓比赛":
            lu_note = f"；首发抓取：{lu_res}"
    except Exception:  # noqa: BLE001
        pass

    # 紧接首发公布后再刷一次临场参考系数与让球指数（免费 football-data + 预算内敏锐源），捕捉首发后的二次变盘异动
    try:
        from .odds_live import refresh as refresh_odds_live
        refresh_odds_live()
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import usage as usage_mod
        from .odds_api import refresh as refresh_odds_api
        if usage_mod.count("api_football") < 92:
            refresh_odds_api(
                days=0,
                max_fixtures=14,
                min_age_hours=0.35,
                quota_cap=92,
                include_tomorrow_if_idle=False,
            )
    except Exception:  # noqa: BLE001
        pass

    # 重建当日快照，让刚落盘的首发轮换预警（lineup_shock / lineup_rotation）与首发后最新临场异动立即生效
    predictions.reset()
    snap = predictions.build(day)
    predictions.save(day, snap)
    ctx = predictions.get_ctx()

    rec = arena.run_daily_plan(day, ctx, snap, refresh=False, skip_started=True)
    n_t = len(rec.get("tickets") or [])
    st = int(rec.get("total_stake") or 0)
    lu_v = int(rec.get("lineup_verified_count") or 0)
    eng_note = f" [兜底：{rec.get('fallback_reason') or 'fallback'}]" if rec.get("engine") == "fallback" else ""
    if n_t == 0:
        return f"{date_str}：本期休测 0 pts{eng_note}{tail}{lu_note}"
    return f"{date_str}：{n_t} 组联合样本，分配权重 {st} pts（核验官方首发 {lu_v} 场）{eng_note}{tail}{lu_note}"


def _odds_next_run(now: datetime) -> datetime:
    from . import odds_api
    return odds_api.next_check(now)


JOBS = [
    {"name": "quick_sync", "label": "快速同步赛果", "fn": job_quick_sync,
     "interval": _quick_interval},
    {"name": "full_update", "label": "每日全量更新", "fn": job_full_update,
     "at": "06:50"},
    {"name": "sync_upcoming", "label": "同步未来赛程", "fn": job_sync_upcoming,
     "every": 4 * 3600},
    {"name": "injuries", "label": "同步伤停", "fn": job_injuries,
     "at": "08:20"},
    {"name": "postmatch", "label": "采集赛后数据", "fn": job_postmatch,
     "at": "08:15"},
    {"name": "ext_intel", "label": "同步ClubElo与xG数据", "fn": job_ext_intel,
     "at": "08:30"},
    {"name": "backtest", "label": "更新历史回测", "fn": job_backtest,
     "at": "07:10"},
    {"name": "predict", "label": "生成模型快照", "fn": job_predict,
     "at": "08:40"},
    {"name": "daily_ai", "label": "每日 AI 资讯整理与综述", "fn": job_daily_ai,
     "at": "18:10"},
    {"name": "ai_arena", "label": "AI 量化组合实验（100 pts）", "fn": job_ai_arena,
     "dynamic": True, "dynamic_fn": _arena_next_run,
     "schedule_label": "按主波次拿首发动态触发", "accepts_force": True},
    {"name": "jingcai", "label": "同步公开赛程参考系数", "fn": job_jingcai,
     "every": 60 * 60},
    {"name": "odds_api", "label": "同步实时参考系数(API)", "fn": job_odds_api,
     "dynamic": True, "dynamic_fn": _odds_next_run,
     "schedule_label": "临场每 12 分钟 / 智能分层控流（92/100 盘口主配额）"},
    {"name": "odds_live", "label": "同步系数快照(football-data)", "fn": job_odds_live,
     "every": 30 * 60},
    {"name": "prematch", "label": "赛前采集首发", "fn": job_prematch,
     "dynamic": True, "schedule_label": "赛前 80 分钟起每 3 分钟（免费 ESPN 主通道）"},
]


# --------------------------------------------------------------------------- #
# 调度
# --------------------------------------------------------------------------- #
def _interval_of(job: dict, now: datetime) -> int:
    if "interval" in job:
        return int(job["interval"](now))
    return int(job.get("every", 900))


def _dynamic_next(job: dict, now: datetime) -> datetime | None:
    """按赛程算下一次唤醒时间（支持自定义 dynamic_fn，如 prematch / ai_arena）。"""
    if not job.get("dynamic"):
        return None
    fn = job.get("dynamic_fn")
    try:
        if callable(fn):
            return fn(now)
        from .prematch import next_check
        return next_check(now)
    except Exception:  # noqa: BLE001
        return now + timedelta(minutes=10)


def _next_run(job: dict, now: datetime) -> datetime:
    dyn = _dynamic_next(job, now)
    if dyn is not None:
        return dyn
    if "interval" in job or "every" in job:
        last = _STATE["jobs"].get(job["name"], {}).get("last_run")
        step = _interval_of(job, now)
        if last is None:
            base = now + timedelta(seconds=10)
        else:
            base = last + timedelta(seconds=step)
        return base if base > now else now
    hh, mm = (int(x) for x in job["at"].split(":"))
    nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(days=1)
    return nxt


_WATCH_FILES = (
    "matches.csv", "upcoming.csv", "odds.csv", "odds_ou25.csv",
    "injuries_auto.csv", "odds_ah.csv", "tm_values.csv",
    "odds_api_history.csv", "odds_history.csv", "ah_history.csv",
    "jingcai.csv", "backtest_audit.csv",
)
_SNAP_TRIGGER_FILES = (
    "matches.csv", "upcoming.csv", "odds.csv", "odds_ou25.csv",
    "injuries_auto.csv", "odds_ah.csv", "tm_values.csv",
    "odds_api_history.csv", "odds_history.csv", "ah_history.csv",
)


def _file_sig(names: tuple[str, ...]) -> tuple:
    out = []
    for name in names:
        p = config.DATA_PROC / name
        if p.exists():
            st = p.stat()
            out.append((name, st.st_mtime_ns, st.st_size))
    pm_dir = config.DATA_PROC / "postmatch"
    if pm_dir.exists() and names is _WATCH_FILES:
        latest_pm = max((f.stat().st_mtime_ns for f in pm_dir.glob("*.json")), default=0)
        out.append(("postmatch", latest_pm, 0))
    return tuple(out)


def _run(job: dict, *, force: bool = False) -> None:
    sig_all_before = _file_sig(_WATCH_FILES)
    sig_snap_before = _file_sig(_SNAP_TRIGGER_FILES)
    slot = _STATE["jobs"].setdefault(job["name"], {})
    slot["last_run"] = datetime.now()
    slot["last_error"] = None
    try:
        slot["last_result"] = job["fn"](force=True) if (force and job.get("accepts_force")) else job["fn"]()
        print(f"[sched] {job['label']}: {slot['last_result']}", flush=True)
    except Exception as exc:  # noqa: BLE001
        slot["last_error"] = str(exc)[:200]
        slot["last_result"] = f"失败：{exc}"
        print(f"[sched] {job['label']} 失败: {exc}", flush=True)
        traceback.print_exc()

    # 若赛程或公开编号刚更新，顺手刷新 ai_arena 的动态下次唤醒时刻
    if job["name"] in ("sync_upcoming", "jingcai", "daily_ai"):
        arena_job = next((j for j in JOBS if j["name"] == "ai_arena"), None)
        if arena_job is not None and "ai_arena" in _STATE["jobs"]:
            _STATE["jobs"]["ai_arena"]["next_run"] = _next_run(arena_job, datetime.now())

    sig_all_after = _file_sig(_WATCH_FILES)
    sig_snap_after = _file_sig(_SNAP_TRIGGER_FILES)
    # 若仅是例行检查且无任何数据文件变动，绝不清空内存缓存（避免无故让接口重新建模）
    if sig_all_after == sig_all_before and job["name"] not in ("daily_ai", "ai_arena"):
        return

    cb = _STATE.get("on_update")
    if cb:
        try:
            cb()
        except Exception:  # noqa: BLE001
            pass

    # 若影响预测的数据文件（例如赔率/伤停/赛果）发生实质更新，则在后台立即重算近两天过期快照，不把耗时留给访客请求
    if sig_snap_after != sig_snap_before and job["name"] not in ("predict", "quick_sync", "full_update"):
        try:
            from . import predictions
            predictions.reset()
            predictions.build_window(days_back=1, days_ahead=3, only_stale=True)
        except Exception:  # noqa: BLE001
            pass


def _loop() -> None:
    _STATE["running"] = True
    while _STATE["running"]:
        now = datetime.now()
        for job in JOBS:
            slot = _STATE["jobs"].setdefault(job["name"], {})
            nxt = slot.get("next_run")
            if nxt is None or now >= nxt:
                with _LOCK:
                    _run(job)
                slot["next_run"] = _next_run(job, datetime.now())
                break
        time.sleep(20)


def start(on_update=None) -> None:
    """启动后台调度（幂等）。"""
    if _STATE["thread"] is not None:
        return
    _STATE["on_update"] = on_update
    _STATE["started_at"] = datetime.now()
    for job in JOBS:
        slot = _STATE["jobs"].setdefault(job["name"], {})
        slot["next_run"] = _next_run(job, datetime.now())
        slot["label"] = job["label"]
    t = threading.Thread(target=_loop, name="qiu-scheduler", daemon=True)
    _STATE["thread"] = t
    t.start()
    print("[sched] 定时任务已启动", flush=True)


def stop() -> None:
    _STATE["running"] = False


def _schedule_text(job: dict, now: datetime) -> str:
    if job.get("schedule_label"):
        return str(job["schedule_label"])
    if job.get("dynamic"):
        return "按赛程唤醒（开赛前 60 分钟）"
    if "interval" in job:
        sec = _interval_of(job, now)
        tail = "（当前时段）"
    else:
        sec = int(job.get("every", 0))
        tail = ""
    if sec >= 3600:
        return f"每 {sec // 3600} 小时{tail}"
    return f"每 {sec // 60} 分钟{tail}"


def status() -> dict:
    out = []
    now = datetime.now()
    for job in JOBS:
        slot = _STATE["jobs"].get(job["name"], {})
        nxt = slot.get("next_run")
        out.append({
            "name": job["name"],
            "label": job["label"],
            "schedule": (_schedule_text(job, now)
                         if "at" not in job else f"每天 {job['at']}"),
            "last_run": slot["last_run"].strftime("%Y-%m-%d %H:%M:%S")
            if slot.get("last_run") else None,
            "last_result": slot.get("last_result"),
            "next_run": nxt.strftime("%Y-%m-%d %H:%M:%S") if nxt else None,
            "in_seconds": int((nxt - now).total_seconds()) if nxt else None,
        })
    return {"enabled": _STATE["running"],
            "started_at": _STATE["started_at"].strftime("%Y-%m-%d %H:%M:%S")
            if _STATE["started_at"] else None,
            "jobs": out}


def run_now(name: str) -> str:
    job = next((j for j in JOBS if j["name"] == name), None)
    if job is None:
        raise KeyError(name)
    with _LOCK:
        _run(job, force=True)
    _STATE["jobs"][name]["next_run"] = _next_run(job, datetime.now())
    return _STATE["jobs"][name].get("last_result") or ""


if __name__ == "__main__":
    print("定时任务独立运行中（Ctrl+C 停止）")
    start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        stop()
