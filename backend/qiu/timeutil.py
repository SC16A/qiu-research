"""时间换算：数据源的开球时间是英国时间（GMT/BST），展示统一转北京时间。

不依赖 zoneinfo/tzdata，直接按欧盟夏令时规则计算（3 月最后一个周日 01:00
到 10 月最后一个周日 01:00 为 BST，UTC+1；其余为 GMT，UTC+0）。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta


def _last_sunday(year: int, month: int) -> date:
    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - 6) % 7)


def uk_offset_hours(dt: datetime) -> int:
    """返回英国在该时刻的 UTC 偏移（0 或 1 小时）。"""
    start = datetime.combine(_last_sunday(dt.year, 3), time(1, 0))
    end = datetime.combine(_last_sunday(dt.year, 10), time(1, 0))
    return 1 if start <= dt < end else 0


def parse_hhmm(value: str) -> time | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in ("nan", "none"):
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).time()
        except ValueError:
            continue
    return None


def uk_to_beijing(day: date, hhmm: str) -> datetime | None:
    """英国当地 date + HH:MM -> 北京时间 datetime。"""
    t = parse_hhmm(hhmm)
    if t is None:
        return None
    local = datetime.combine(day, t)
    return local - timedelta(hours=uk_offset_hours(local)) + timedelta(hours=8)


def beijing_label(day: date, hhmm: str, mark_next_day: bool = True) -> str:
    """列表展示用：'20:30' 或 '次日00:30'（相对 day 而言）。"""
    bj = uk_to_beijing(day, hhmm)
    if bj is None:
        return ""
    if mark_next_day and bj.date() != day:
        return f"次日{bj:%H:%M}"
    return f"{bj:%H:%M}"


def beijing_full(day: date, hhmm: str) -> str:
    """详情展示用：'2026-11-02 00:30'。"""
    bj = uk_to_beijing(day, hhmm)
    return f"{bj:%Y-%m-%d %H:%M}" if bj else ""
