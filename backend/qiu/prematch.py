"""赛前首发抓取：免费 ESPN 主通道（Opta 同源、零 API-Football 额度）+ API-Football 临场应急兜底。

为什么这样设计：
- 英超官方赛前 75 分钟公布首发，西/德/意/法甲赛前 60 分钟公布；
- 旧版受限于 API-Football 100 次/天配额，每 10 分钟查一次且单场最多查 3 次，
  极易在开赛前 40 分钟提前耗尽 3 次机会或触发 94/100 额度上限，导致赛前 30 分钟仍看不到首发；
- 新版在开赛前 80~0 分钟窗口内，每 3 分钟并发走免费 ESPN 通道（~0.35s/场，零配额、不限次），
  仅在距开赛 ≤40 分钟且 ESPN 仍未出时才调用 API-Football 兜底（最多 2 次），
  抓到即刻落盘并重算当日预测快照，第一时间点亮首页轮换预警并同步给量化实验室。
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path as _P

import pandas as pd

from .data import load_upcoming
from .timeutil import uk_to_beijing

ATTEMPT_FILE = "data/cache/prematch_attempts.json"
MAX_AF_ATTEMPTS = 2       # API-Football 应急兜底单场最多查 2 次（仅在距开赛 ≤40 分钟且 ESPN 未出时触发）
AF_FALLBACK_MINS = 40     # 仅在开赛前 40 分钟内允许动用 API-Football 兜底
QUOTA_CAP = 94            # 为手动/应急保留 6 次 API-Football 缓冲额度
_ATTEMPT_LOCK = threading.Lock()


def due(window: tuple[int, int] = (0, 80),
        now: datetime | None = None) -> list[dict]:
    """返回即将开赛（落在窗口内）的比赛，按开球时间由近及远排序。"""
    now = now or datetime.now()
    up = load_upcoming()
    if up.empty:
        return []
    out = []
    for r in up.itertuples(index=False):
        time_s = getattr(r, "time", "") or ""
        if not str(time_s).strip():
            continue
        bj = uk_to_beijing(pd.Timestamp(r.date).date(), str(time_s))
        if bj is None:
            continue
        mins = (bj - now).total_seconds() / 60.0
        if window[0] <= mins <= window[1]:
            out.append({
                "date": pd.Timestamp(r.date).normalize(),
                "league": r.league,
                "home": r.home,
                "away": r.away,
                "kickoff_bj": bj,
                "minutes": int(mins),
            })
    out.sort(key=lambda m: m["minutes"])
    return out


def _attempts() -> dict:
    from . import config
    p = _P(config.ROOT) / ATTEMPT_FILE
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        today = datetime.now().strftime("%Y-%m-%d")
        if data.get("_date") != today:
            return {"_date": today}
        return data
    except Exception:  # noqa: BLE001
        return {}


def _bump(key: str) -> int:
    from . import config
    p = _P(config.ROOT) / ATTEMPT_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    with _ATTEMPT_LOCK:
        data = _attempts()
        today = datetime.now().strftime("%Y-%m-%d")
        if data.get("_date") != today:
            data = {"_date": today}
        data[key] = int(data.get(key, 0)) + 1
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
        return data[key]


def fetch_due(
    window: tuple[int, int] = (0, 80),
    *,
    prioritize_jingcai: bool = True,
    allow_af_fallback: bool = True,
) -> str:
    """抓取窗口内比赛的官方首发：
    1) 全员优先并发走免费 ESPN 主通道（零 API-Football 额度、不计入失败次数）；
    2) 仅对距开赛 ≤40 分钟且 ESPN 尚未出的场次，按需启动 API-Football 应急兜底；
    3) 只要有新首发落盘，立即刷新当日预测快照使首页轮换预警与量化实验室同步生效。
    """
    from . import espn_source, jingcai, usage
    from .api_football import fixture_id_for, lineups as af_lineups
    from .postmatch import has_lineups, save_lineups

    waiting = due(window)
    if not waiting:
        return "无待抓比赛"

    if prioritize_jingcai and len(waiting) > 1:
        try:
            jc_idx = jingcai.index() or {}
            waiting.sort(key=lambda m: (0 if (m["home"], m["away"]) in jc_idx else 1, m["minutes"]))
        except Exception:  # noqa: BLE001
            waiting.sort(key=lambda m: m["minutes"])

    pending: list[dict] = []
    skipped = 0
    for m in waiting:
        if has_lineups(m["date"], m["home"], m["away"]):
            skipped += 1
        else:
            pending.append(m)

    if not pending:
        return f"已全部就绪（已存 {skipped} 场）"

    got_espn = 0
    got_af = 0
    failed = 0
    capped = 0
    affected_days: set[pd.Timestamp] = set()

    # Stage 1: 免费 ESPN 主通道（并发拉取，零配额消耗）
    still_missing: list[dict] = []
    def _try_espn(m: dict):
        try:
            return m, espn_source.fetch_lineups(m["league"], m["home"], m["away"], m["date"])
        except Exception:  # noqa: BLE001
            return m, None

    with ThreadPoolExecutor(max_workers=min(4, len(pending)), thread_name_prefix="espn-lu") as pool:
        futs = [pool.submit(_try_espn, m) for m in pending]
        for fut in as_completed(futs):
            m, lu = fut.result()
            if lu and lu.get("teams"):
                save_lineups(m["date"], m["home"], m["away"], lu)
                affected_days.add(pd.Timestamp(m["date"]).normalize())
                got_espn += 1
            else:
                still_missing.append(m)

    # Stage 2: 临场应急兜底（仅距开赛 ≤40 分钟且 ESPN 仍未出时，才动用 API-Football）
    if allow_af_fallback and still_missing:
        tried = _attempts()
        still_missing.sort(key=lambda m: m["minutes"])
        for m in still_missing:
            day, home, away = m["date"], m["home"], m["away"]
            if m["minutes"] > AF_FALLBACK_MINS:
                failed += 1  # 距开赛仍 >40 分钟，下个 3 分钟继续免费刷 ESPN，绝不白烧 API-Football
                continue
            key = f"af|{day:%Y-%m-%d}|{home}|{away}"
            if int(tried.get(key, 0)) >= MAX_AF_ATTEMPTS:
                capped += 1
                continue
            if usage.count("api_football") >= QUOTA_CAP:
                capped += 1
                continue
            _bump(key)
            try:
                fid = fixture_id_for(m["league"], home, away, day)
            except Exception:  # noqa: BLE001
                fid = None
            if not fid:
                failed += 1
                continue
            try:
                lu = af_lineups(fid, ttl_hours=6)
            except Exception:  # noqa: BLE001
                lu = None
            if lu and lu.get("teams"):
                save_lineups(day, home, away, lu)
                affected_days.add(pd.Timestamp(day).normalize())
                got_af += 1
            else:
                failed += 1
    else:
        failed += len(still_missing)

    got_total = got_espn + got_af
    rebuilt_note = ""
    if got_total > 0 and affected_days:
        try:
            from . import predictions
            predictions.build_days(sorted(affected_days), only_stale=False)
            rebuilt_note = f"，已刷新 {len(affected_days)} 日轮换快照"
        except Exception:  # noqa: BLE001
            rebuilt_note = ""

    src_detail = f"ESPN {got_espn}" + (f" / AF兜底 {got_af}" if got_af else "")
    extra = f"，兜底上限 {capped}" if capped else ""
    return f"新抓 {got_total} 场（{src_detail}；已存 {skipped}，待公布 {failed}{extra}）{rebuilt_note}"


def next_check(now: datetime | None = None,
               kickoffs: list[datetime] | None = None) -> datetime:
    """动态计算下一次免费首发巡检时刻：
    - 80 分钟内有尚未拿到首发的比赛：每 3 分钟高频巡检一次（免费 ESPN 主通道，0 额度）；
    - 80 分钟内比赛均已拿到首发（或暂无 80 分钟内场次）：精准休眠到下一场缺首发比赛的开赛前 80 分钟；
    - 未来无未开赛场次：每 30 分钟复查一次赛程。
    """
    from .postmatch import has_lineups

    now = now or datetime.now()
    if kickoffs is None:
        kickoffs = []
        up = load_upcoming()
        if not up.empty:
            for r in up.itertuples(index=False):
                t = getattr(r, "time", "") or ""
                if not str(t).strip():
                    continue
                bj = uk_to_beijing(pd.Timestamp(r.date).date(), str(t))
                if bj is None or bj <= now:
                    continue
                if has_lineups(pd.Timestamp(r.date).normalize(), str(r.home), str(r.away)):
                    continue
                kickoffs.append(bj)

    soon = [k for k in kickoffs if k > now]
    if not soon:
        return now + timedelta(minutes=30)

    first = min(soon)
    lead = first - timedelta(minutes=80)
    if lead > now:
        return min(lead, now + timedelta(hours=3))
    return now + timedelta(minutes=3)
