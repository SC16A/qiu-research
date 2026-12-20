"""API 调用计数：按服务、按天统计，落盘持久化，防止超额度。

免费档限制（实测）：
- API-Football：100 次/天，10 次/分钟
- football-data.org：10 次/分钟（无明确日上限，仍记录便于观察）
"""

from __future__ import annotations

import json
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import config

SERVICES: dict[str, dict] = {
    "api_football": {"label": "API-Football", "daily": 100, "per_min": 10, "tz": "utc"},
    "football_data_org": {"label": "FD.org", "daily": None, "per_min": 10, "tz": "local"},
    "deepseek": {"label": "DeepSeek", "daily": None, "per_min": 30, "tz": "local"},
}


def _today_for(service: str) -> str:
    """API-Football 按 UTC 00:00（北京时间 08:00）重置额度；其余服务按本地日期统计。"""
    base = service.split("#", 1)[0]
    if SERVICES.get(base, {}).get("tz") == "utc":
        return datetime.now(timezone.utc).date().isoformat()
    return date.today().isoformat()

_PATH = config.ROOT / "data" / "cache" / "usage.json"
_LOCK = threading.Lock()
_KEEP_DAYS = 30


def _load() -> dict:
    if not _PATH.exists():
        return {}
    try:
        return json.loads(_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(data: dict) -> None:
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    cutoff = (date.today() - timedelta(days=_KEEP_DAYS)).isoformat()
    for svc in list(data):
        data[svc] = {d: n for d, n in data[svc].items() if d >= cutoff}
    tmp = _PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_PATH)


TAGS = {'fixtures': '赛程', 'statistics': '技术统计', 'lineups': '首发',
        'injuries': '伤停', 'players': '球员', 'odds': '赔率',
        'ai_match': '单场AI', 'ai_chat': 'AI追问', 'ai_daily': 'AI简报',
        'other': '其他'}


def record(service: str, n: int = 1, tag: str = "other") -> int:
    """记一次调用（按接口分类），返回当天总数。"""
    day = _today_for(service)
    key = f"{service}#{tag}"
    with _LOCK:
        data = _load()
        bucket = data.setdefault(service, {})
        bucket[day] = bucket.get(day, 0) + n
        b2 = data.setdefault(key, {})
        b2[day] = b2.get(day, 0) + n
        _save(data)
        return bucket[day]


def set_count(service: str, actual: int, day: str | None = None) -> int:
    """用上游响应头或 /status 返回的真实已用次数校准本地计数，杜绝时区错位导致的假性耗尽。"""
    d = day or _today_for(service)
    val = max(0, int(actual))
    with _LOCK:
        data = _load()
        bucket = data.setdefault(service, {})
        bucket[d] = val
        _save(data)
        return val


def breakdown(service: str, day: str | None = None) -> list[list]:
    """当天各接口的调用次数，返回 [[标签, 次数], ...]，按次数降序。"""
    day = day or _today_for(service)
    data = _load()
    merged: dict[str, int] = {}
    for key, bucket in data.items():
        if not key.startswith(service + "#"):
            continue
        n = int(bucket.get(day, 0))
        if not n:
            continue
        tag = key.split("#", 1)[1]
        label = TAGS.get(tag, tag)
        merged[label] = merged.get(label, 0) + n
    return [[k, v] for k, v in sorted(merged.items(), key=lambda x: -x[1])]


def count(service: str, day: str | None = None) -> int:
    day = day or _today_for(service)
    return int(_load().get(service, {}).get(day, 0))


def daily_limit(service: str) -> int | None:
    return SERVICES.get(service, {}).get("daily")


def remaining(service: str) -> int | None:
    limit = daily_limit(service)
    return None if limit is None else max(0, limit - count(service))


def ensure(service: str) -> None:
    """额度用尽时抛错，避免无谓的失败请求。"""
    rem = remaining(service)
    if rem is not None and rem <= 0:
        label = SERVICES.get(service, {}).get("label", service)
        raise RuntimeError(f"{label} 今日额度已用完（{daily_limit(service)}/"
                           f"{daily_limit(service)}），请明天再试或换 key")


def summary() -> list[dict]:
    out = []
    for svc, meta in SERVICES.items():
        used = count(svc)
        limit = meta.get("daily")
        out.append({
            "service": svc,
            "label": meta["label"],
            "used": used,
            "limit": limit,
            "ratio": (used / limit) if limit else 0.0,
        })
    return out


def label_text() -> str:
    parts = []
    for s in summary():
        if s["limit"]:
            parts.append(f"{s['label']} {s['used']}/{s['limit']}")
        else:
            parts.append(f"{s['label']} {s['used']}")
    return "API 今日 " + " · ".join(parts)


def worst_ratio() -> float:
    return max((s["ratio"] for s in summary()), default=0.0)


def history(days: int = 30) -> list[dict]:
    """返回最近 N 天（含今日）各数据源与 DeepSeek 细分调用序列。"""
    data = _load()
    today = date.today()
    out: list[dict] = []
    for i in range(days - 1, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        af = int((data.get("api_football") or {}).get(d, 0))
        fd = int((data.get("football_data_org") or {}).get(d, 0))
        ds_total = int((data.get("deepseek") or {}).get(d, 0))
        ai_match = int((data.get("deepseek#ai_match") or {}).get(d, 0))
        ai_chat = int((data.get("deepseek#ai_chat") or {}).get(d, 0))
        ai_daily = int((data.get("deepseek#ai_daily") or {}).get(d, 0))
        out.append({
            "date": d,
            "api_football": af,
            "football_data_org": fd,
            "deepseek": ds_total,
            "ai_match": ai_match,
            "ai_chat": ai_chat,
            "ai_daily": ai_daily,
        })
    return out
