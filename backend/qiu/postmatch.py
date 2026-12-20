"""赛后数据采集：把已完赛比赛的技术统计与首发持久化到本地。

为什么要单独做：API-Football 免费档只能按日期回溯 ±1 天，
比赛结束当天不抓，第二天就再也拿不到了。
所以每天凌晨跑一次，把昨天的比赛存下来，之后永久可读。
"""

from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path

import pandas as pd

from . import config

STORE = config.DATA_PROC / "postmatch"
_DAY_CACHE: dict[str, tuple[float, dict]] = {}
_WRITE_LOCK = threading.Lock()


def _path(day) -> Path:
    d = pd.Timestamp(day).strftime("%Y-%m-%d")
    return STORE / f"{d}.json"


def load(day) -> dict:
    """读取某天的赛后数据（按文件 mtime 内存缓存）；没有则返回空字典。"""
    p = _path(day)
    if not p.exists():
        return {}
    try:
        mt = p.stat().st_mtime
        key = p.stem
        hit = _DAY_CACHE.get(key)
        if hit and hit[0] == mt:
            return hit[1]
        data = json.loads(p.read_text(encoding="utf-8"))
        _DAY_CACHE[key] = (mt, data)
        if len(_DAY_CACHE) > 24:
            _DAY_CACHE.pop(next(iter(_DAY_CACHE)), None)
        return data
    except Exception:  # noqa: BLE001
        return {}


def get(day, home: str, away: str) -> dict | None:
    """取单场赛后数据：{"stats": ..., "lineups": ...}。"""
    d = load(day)
    return d.get(f"{home}|{away}")


def has_lineups(day, home: str, away: str) -> bool:
    item = get(day, home, away) or {}
    return bool(item.get("lineups"))


def save_lineups(day, home: str, away: str, lu: dict) -> None:
    """把某场的首发原子写进当天存档（赛前抓取用，线程安全）。"""
    d = pd.Timestamp(day).normalize()
    STORE.mkdir(parents=True, exist_ok=True)
    with _WRITE_LOCK:
        store = dict(load(d))
        key = f"{home}|{away}"
        item = dict(store.get(key, {}))
        item["lineups"] = lu
        store[key] = item
        p = _path(d)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)


def save_bundle(day, home: str, away: str, bundle: dict) -> None:
    """将完整赛后包（统计+首发+事件+半全场比分）原子持久化。"""
    if not bundle:
        return
    d = pd.Timestamp(day).normalize()
    STORE.mkdir(parents=True, exist_ok=True)
    with _WRITE_LOCK:
        store = dict(load(d))
        key = f"{home}|{away}"
        item = dict(store.get(key, {}))
        if bundle.get("fixture_id"):
            item["fixture_id"] = bundle["fixture_id"]
        if bundle.get("espn_event_id"):
            item["espn_event_id"] = bundle["espn_event_id"]
        if bundle.get("stats"):
            item["stats"] = bundle["stats"]
        if bundle.get("lineups") and (bundle["lineups"].get("teams") or []):
            item["lineups"] = bundle["lineups"]
        if bundle.get("events") is not None:
            item["events"] = bundle["events"]
        if bundle.get("score"):
            item["score"] = bundle["score"]
        if item:
            store[key] = item
            p = _path(d)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(p)


def collect(day, with_lineups: bool = False) -> dict:
    """采集某天全部五大联赛已完赛比赛的赛后数据：
    - 优先走免费无限制 ESPN 通道（0 API-Football 额度，100% 覆盖五大联赛统计/首发/事件），
      把宝贵的 API-Football 每日 100 次配额全部让给实时多机构盘口抓取；
    - 仅在 ESPN 未命中且为近 1 日、额度充裕（< 85/100）时回退 API-Football 补抓。
    """
    from . import espn_source, usage
    from .api_football import fixture_bundle, fixture_id_for
    from .data import load_matches

    df = load_matches()
    d = pd.Timestamp(day).normalize()
    today = pd.Timestamp(date.today())
    can_use_af = (today - d).days <= 1

    rows = df[df["date"].dt.normalize() == d]
    if rows.empty:
        return {"ok": True, "matches": 0, "stats": 0, "lineups": 0, "events": 0}

    STORE.mkdir(parents=True, exist_ok=True)
    store = dict(load(d))
    n_stats = n_lu = n_ev = 0
    for r in rows.itertuples(index=False):
        key = f"{r.home}|{r.away}"
        cur = store.get(key) or {}
        if cur.get("stats") and cur.get("events") is not None and (not with_lineups or cur.get("lineups")):
            continue
        item = dict(cur)
        b = None
        # 1) 免费 ESPN 主通道（0 API-Football 额度，全量覆盖统计+首发+事件）
        try:
            eb = espn_source.fetch_postmatch_bundle(r.league, r.home, r.away, d)
            if eb and (eb.get("stats") or eb.get("events") or eb.get("lineups")):
                b = eb
        except Exception:  # noqa: BLE001
            b = None

        # 2) 仅在 ESPN 未命中时才动用 API-Football 应急兜底
        if (not b or not b.get("stats")) and can_use_af and usage.count("api_football") < 85:
            fid = cur.get("fixture_id")
            if not fid:
                try:
                    fid = fixture_id_for(r.league, r.home, r.away, d)
                except Exception:  # noqa: BLE001
                    fid = None
            if fid:
                try:
                    afb = fixture_bundle(int(fid))
                    if afb:
                        b = afb
                        item["fixture_id"] = int(fid)
                except Exception:  # noqa: BLE001
                    pass

        if b:
            if b.get("stats"):
                item["stats"] = b["stats"]
                n_stats += 1
            if b.get("events") is not None:
                item["events"] = b["events"]
                n_ev += 1
            if b.get("score"):
                item["score"] = b["score"]
            if b.get("espn_event_id"):
                item["espn_event_id"] = b["espn_event_id"]
            if (with_lineups or not item.get("lineups")) and b.get("lineups") and b["lineups"].get("teams"):
                item["lineups"] = b["lineups"]
                n_lu += 1
        if item:
            store[key] = item

    if store:
        with _WRITE_LOCK:
            p = _path(d)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(p)
    return {"ok": True, "matches": len(rows), "stats": n_stats,
            "lineups": n_lu, "events": n_ev, "stored": len(store)}


def coverage() -> dict:
    """已有多少天的赛后数据。"""
    if not STORE.exists():
        return {"days": 0, "matches": 0}
    days = list(STORE.glob("*.json"))
    total = 0
    for f in days:
        try:
            total += len(json.loads(f.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return {"days": len(days), "matches": total,
            "latest": max((f.stem for f in days), default=None)}
