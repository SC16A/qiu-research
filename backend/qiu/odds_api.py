"""API-Football 实时赔率：按五大联赛赛程逐场拉取多家机构实时欧赔与亚盘。

说明：
- 旧版 /odds?date= 无联赛过滤时，API-Football 仅返回第 1 页（挪超/瑞超/巴甲等），
  完全拉不到五大联赛；而免费档又限制 league+season 查询 2026 赛季。
- 通过 api_football.fixtures_of_date() 取出当日五大联赛 fixture_id（1 次日缓存），
  再对未开赛场次按 /odds?fixture={id} 拉取，既准确又控制额度。
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import config

HIST = config.DATA_PROC / "odds_api_history.csv"
COLS = ["match_date", "home", "away", "book", "h", "d", "a",
        "ah_line", "ah_h", "ah_a", "ou25_o", "ou25_u", "observed_at"]

MW_IDS = {1, 12}          # Match Winner / 1x2
AH_IDS = {4}              # Full-time Asian Handicap (5/6 为大小球，绝不能混用)
OU_IDS = {5}              # Goals Over/Under (Over 2.5 / Under 2.5，零额外 API 额度顺带提取)

_AH_SHARP_BOOKS = {"Pinnacle", "PS", "Bet365", "B365", "SBO", "Marathonbet", "1xBet", "Betfair", "BFE"}
_AH_SERIES_CACHE: dict[str, tuple[float, dict]] = {}
_OU_CACHE: dict[str, tuple[float, dict]] = {}


def _key() -> str:
    from .api_football import api_key
    return api_key()


def _num(v) -> float:
    try:
        f = float(v)
        return f if math.isfinite(f) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def _pick(bets: list[dict], ids: set[int]) -> dict | None:
    for b in bets:
        if b.get("id") in ids:
            return b
    return None


def _parse_ah(values):
    """从 ["Home -0.75" -> 1.82, "Away -0.75" -> 2.02] 取最均衡的主盘让球线与主客系数。

    API-Football bet id=4 中 Home/Away 均按主队让球符号标注（同一条盘口 line 相同）。
    主盘定义：主客系数最接近均等（|ln(h/a)| 最小），绝不是 |line| 最小（否则恒选中 0.0 平手盘）。
    """
    pool: dict[float, dict[str, float]] = {}
    for v in values:
        txt = str(v.get("value") or "").strip()
        parts = txt.split()
        if len(parts) != 2:
            continue
        side = parts[0].lower()
        if side not in ("home", "away"):
            continue
        try:
            line = float(parts[1].replace("+", ""))
        except ValueError:
            continue
        odd = _num(v.get("odd"))
        if not math.isfinite(odd) or odd <= 1.02:
            continue
        pool.setdefault(line, {})[side] = odd

    pairs = []
    for line, d in pool.items():
        if "home" not in d or "away" not in d:
            continue
        oh, oa = d["home"], d["away"]
        bal = abs(math.log(oh / oa))
        # 剔除严重失衡的边缘盘（如仅开 0.0 盘的 1.25 / 3.70）
        if bal > 0.72:
            continue
        mid_err = abs(oh - 1.93) + abs(oa - 1.93)
        pairs.append((bal, mid_err, abs(line), line, oh, oa))
    if not pairs:
        return np.nan, np.nan, np.nan
    pairs.sort()
    _, _, _, line, oh, oa = pairs[0]
    return line, oh, oa


def _parse_ou25(values) -> tuple[float, float]:
    """从 Goals Over/Under (bet id=5) 中提取 Over 2.5 / Under 2.5 系数（零额外 API 额度）。"""
    ov = un = float("nan")
    for v in values or []:
        txt = str(v.get("value") or "").strip().lower()
        odd = _num(v.get("odd"))
        if not math.isfinite(odd) or odd <= 1.02:
            continue
        if txt == "over 2.5":
            ov = odd
        elif txt == "under 2.5":
            un = odd
    if math.isfinite(ov) and math.isfinite(un):
        return ov, un
    return float("nan"), float("nan")


def _last_observed_map(df: pd.DataFrame) -> dict[tuple[str, str, str], datetime]:
    if df.empty or "observed_at" not in df.columns:
        return {}
    out: dict[tuple[str, str, str], datetime] = {}
    for (md, h, a), g in df.groupby(["match_date", "home", "away"]):
        ts = pd.to_datetime(g["observed_at"], errors="coerce").max()
        if pd.notna(ts):
            out[(str(md)[:10], str(h), str(a))] = ts.to_pydatetime()
    return out


def fetch_fixture_odds(fid: int, match_date: str, home: str, away: str,
                       observed_at: str) -> list[dict]:
    """拉取单场 API-Football 赔率（复用统一限速、预算与 SSL）。"""
    from .api_football import _get

    payload = _get("/odds", {"fixture": fid})
    rows: list[dict] = []
    for blk in payload.get("response") or []:
        for bm in blk.get("bookmakers") or []:
            bets = bm.get("bets") or []
            mw = _pick(bets, MW_IDS)
            if not mw:
                continue
            vals = {v.get("value"): _num(v.get("odd"))
                    for v in mw.get("values") or []}
            h, d, a = vals.get("Home"), vals.get("Draw"), vals.get("Away")
            if not (h and d and a and math.isfinite(h) and math.isfinite(d) and math.isfinite(a)):
                continue
            row = {"match_date": match_date, "home": home, "away": away,
                   "book": bm.get("name"), "h": h, "d": d, "a": a,
                   "ah_line": np.nan, "ah_h": np.nan, "ah_a": np.nan,
                   "ou25_o": np.nan, "ou25_u": np.nan,
                   "observed_at": observed_at}
            ah = _pick(bets, AH_IDS)
            if ah:
                line, oh, oa = _parse_ah(ah.get("values") or [])
                row["ah_line"], row["ah_h"], row["ah_a"] = line, oh, oa
            ou = _pick(bets, OU_IDS)
            if ou:
                ov, un = _parse_ou25(ou.get("values") or [])
                row["ou25_o"], row["ou25_u"] = ov, un
            rows.append(row)
    return rows


def _today_utc() -> date:
    """API-Football 赛程与日额度均按 UTC 00:00（北京时间 08:00）划分，必须以 UTC 日期为锚点，
    否则北京时间 00:00 过后会丢失当夜 00:30~04:00 开球的欧陆焦点战临场与终盘赔率。"""
    return datetime.now(timezone.utc).date()


def _atomic_to_csv(df: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(path)


def fetch_day(day, max_fixtures: int = 10, min_age_hours: float | None = None,
              quota_cap: int = 92, force: bool = False,
              only_missing: bool = False) -> pd.DataFrame:
    """按五大联赛当日未开赛赛程逐场抓多机构实时欧赔/亚盘/大小球：
    - 首发与赛后统计已迁移至免费 ESPN 主通道，释放出 ~85~90 次/天 API-Football 配额专攻盘口追踪；
    - 采用 5 档开赛倒计时动态分层冷却 + 自适应留存保护：
      Tier 0 (T-22..2m  终盘冲刺)：每 ~16 分钟，上限 quota_cap (92)，确保每场拿齐临场终盘；
      Tier 1 (T-65..22m 首发消化)：每 ~25 分钟，上限 min(cap, 90)，捕捉首发公布后敏锐机构变盘；
      Tier 2 (T-115..65m 首发前哨)：每 ~45 分钟，上限 min(cap, 88)，覆盖英超提前 75 分钟早发；
      Tier 3 (首次开盘底数 prev is None)：上限 min(cap, 88)，确保全部场次尽早建立初盘基准；
      Tier 4 (T>115m 日间中盘)：自适应冷却(1.5h~3.2h) 且受 `cap - 2 * 未开赛场数` 留存护栏保护，
             大比赛日绝不在晚间开赛前提前烧光额度，始终为所有晚场保留首发+终盘双次抓取空间。
    """
    from . import api_football, jingcai, usage

    if not api_football.api_key():
        return pd.DataFrame(columns=COLS)
    used = usage.count("api_football")
    if used >= quota_cap:
        return pd.DataFrame(columns=COLS)

    day_str = f"{pd.Timestamp(day):%Y-%m-%d}"
    known = api_football.known_teams()
    fixtures = api_football.fixtures_of_date(day, known, ttl_hours=12.0)
    if not fixtures:
        return pd.DataFrame(columns=COLS)

    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now()
    last_obs = _last_observed_map(load())
    jc_pairs = set(jingcai.index().keys())

    # 统计当日尚未开赛的场次数，用于计算自适应留存护栏（保证每场至少留足 2 次临场/终盘额度）
    upcoming_fxs: list[tuple[dict, float, str]] = []
    for fx in fixtures:
        utc_raw = fx.get("utc") or ""
        try:
            ko = datetime.fromisoformat(utc_raw.replace("Z", "+00:00"))
        except ValueError:
            ko = None
        if ko is not None and ko < now_utc - timedelta(minutes=2):
            continue
        mins_to_ko = (ko - now_utc).total_seconds() / 60.0 if ko is not None else 9999.0
        upcoming_fxs.append((fx, mins_to_ko, utc_raw))

    if not upcoming_fxs:
        return pd.DataFrame(columns=COLS)

    remaining_n = len(upcoming_fxs)
    # 远期重复刷新冷却：场次少时加密（1.5h），周末大比赛日自动放宽（2.5h~3.2h）把火力留给晚间临场
    if min_age_hours is not None:
        far_age = float(min_age_hours)
    elif remaining_n <= 8:
        far_age = 1.5
    elif remaining_n <= 14:
        far_age = 2.5
    else:
        far_age = 3.2

    # 自适应远期留存护栏：保证即使 17 场大周末，也至少留出 2*remaining_n 次额度给 T-65..2m 首发+终盘窗口
    non_imminent_cap = min(max(quota_cap - 6, 40), max(42, quota_cap - 2 * remaining_n))
    cur_used = usage.count("api_football")

    candidates = []
    for fx, mins_to_ko, utc_raw in upcoming_fxs:
        key = (day_str, fx["home"], fx["away"])
        prev = last_obs.get(key)
        if only_missing and prev is not None:
            continue
        age_h = (now_local - prev).total_seconds() / 3600.0 if prev else 999.0

        # 分层确定冷却时长、优先级档位与该档允许的配额上限
        if 2.0 <= mins_to_ko <= 22.0:
            tier, eff_age, tier_cap = 0, 0.26, quota_cap
        elif 22.0 < mins_to_ko <= 65.0:
            tier, eff_age, tier_cap = 1, 0.42, min(quota_cap, 90)
        elif 65.0 < mins_to_ko <= 115.0:
            tier, eff_age, tier_cap = 2, 0.75, min(quota_cap, 88)
        elif prev is None:
            tier, eff_age, tier_cap = 3, 0.0, min(quota_cap, 88)
        else:
            tier, eff_age, tier_cap = 4, far_age, non_imminent_cap

        if min_age_hours is not None and tier in (1, 2):
            eff_age = min(eff_age, float(min_age_hours))

        if not force and age_h < eff_age:
            continue
        if cur_used >= tier_cap:
            continue

        is_jc = 0 if (fx["home"], fx["away"]) in jc_pairs else 1
        # 优先：终盘冲刺(0) > 首发消化(1) > 首发前哨(2) > 首次开盘(3) > 日间趋势(4)；同档内临场按开球最近，远期按距今最久
        sub_key = mins_to_ko if tier <= 2 else -age_h
        priority = (tier, is_jc if tier == 3 else 0, sub_key, is_jc, utc_raw)
        candidates.append((priority, tier_cap, fx))

    if not candidates:
        return pd.DataFrame(columns=COLS)

    candidates.sort(key=lambda x: x[0])
    observed_at = f"{now_local:%Y-%m-%d %H:%M}"
    rows: list[dict] = []
    fetched = 0
    for _, tier_cap, fx in candidates:
        if fetched >= max_fixtures:
            break
        if usage.count("api_football") >= min(quota_cap, tier_cap):
            continue
        try:
            rows.extend(fetch_fixture_odds(
                fx["id"], day_str, fx["home"], fx["away"], observed_at))
            fetched += 1
        except Exception:  # noqa: BLE001
            break
    return pd.DataFrame(rows, columns=COLS)


def consensus(day) -> dict:
    """当天各场的共识赔率（去水后）。"""
    df = load()
    if df.empty:
        return {}
    d = pd.Timestamp(day).normalize()
    sub = df[df["match_date"].astype(str).str[:10] == f"{d:%Y-%m-%d}"]
    out = {}
    for (home, away), g in sub.groupby(["home", "away"]):
        p = 1 / g[["h", "d", "a"]].to_numpy(float)
        p = p / p.sum(1, keepdims=True)
        out[(home, away)] = {"n": int(len(g)),
                             "probs": [round(float(x), 4) for x in p.mean(0)]}
    return out


def _write_consensus(new: pd.DataFrame) -> int:
    """把每家机构聚合成一条共识行，写进 odds_history.csv（供走势图共用）。"""
    from .odds_live import HIST as LIVE_HIST, COLS as LIVE_COLS

    agg = (new.groupby(["match_date", "home", "away", "observed_at"],
                       as_index=False)[["h", "d", "a"]].mean())
    agg["league"] = ""
    agg["book"] = "avg"
    for col in ("h", "d", "a"):
        agg[col] = pd.to_numeric(agg[col], errors="coerce").round(2)
    agg = agg.dropna(subset=["match_date", "home", "away", "h", "d", "a"])
    rows = agg[LIVE_COLS]
    old = (pd.read_csv(LIVE_HIST, encoding="utf-8-sig")
           if LIVE_HIST.exists() else pd.DataFrame(columns=LIVE_COLS))
    out = pd.concat([old, rows], ignore_index=True)
    out["match_date"] = out["match_date"].astype(str).str[:10]
    out = out.drop_duplicates(subset=["match_date", "home", "away", "observed_at"])
    out = out.sort_values(["match_date", "home", "away", "observed_at"])
    _atomic_to_csv(out, LIVE_HIST)
    return len(rows)


def _agg_ah_group(g: pd.DataFrame) -> tuple[float, float, float, int] | None:
    """从单时间点多家机构亚盘报价中聚合共识主盘：过滤失衡边缘盘，按众数（低溢价源加权）定主盘线。"""
    sub = g.copy()
    for col in ("ah_line", "ah_h", "ah_a"):
        sub[col] = pd.to_numeric(sub[col], errors="coerce")
    sub = sub.dropna(subset=["ah_line", "ah_h", "ah_a"])
    sub = sub[(sub["ah_h"] > 1.05) & (sub["ah_a"] > 1.05)]
    if sub.empty:
        return None
    bal = np.abs(np.log(sub["ah_h"].to_numpy(float) / sub["ah_a"].to_numpy(float)))
    sub = sub[bal <= 0.45]
    if sub.empty:
        return None

    # 低溢价/主流源权重 2，其余 1，按加权票数选主盘线，平票取最均衡盘线
    scores: dict[float, tuple[float, float]] = {}
    for r in sub.itertuples(index=False):
        ln = round(float(r.ah_line) * 4) / 4.0
        w = 2.0 if str(getattr(r, "book", "")) in _AH_SHARP_BOOKS else 1.0
        b = abs(math.log(float(r.ah_h) / float(r.ah_a)))
        prev_w, prev_b = scores.get(ln, (0.0, 0.0))
        scores[ln] = (prev_w + w, prev_b + b * w)
    best_line = max(scores.items(), key=lambda kv: (kv[1][0], -kv[1][1] / max(kv[1][0], 1e-6)))[0]

    same = sub[np.abs(sub["ah_line"] - best_line) < 1e-6]
    if same.empty:
        return None
    mh = float(same["ah_h"].mean())
    ma = float(same["ah_a"].mean())
    if not (math.isfinite(mh) and math.isfinite(ma)):
        return None
    return round(float(best_line), 2), round(mh, 2), round(ma, 2), int(len(same))


def _write_ah_consensus(new: pd.DataFrame) -> int:
    """把每轮 API-Football 亚盘聚合成共识主盘行，写入 ah_history.csv（实时亚盘时间序列）。"""
    from .odds_live import AH_COLS, AH_HIST

    rows = []
    for (md, home, away, obs), g in new.groupby(["match_date", "home", "away", "observed_at"]):
        agg = _agg_ah_group(g)
        if not agg:
            continue
        ln, mh, ma, _ = agg
        rows.append({
            "match_date": str(md)[:10],
            "league": "",
            "home": str(home),
            "away": str(away),
            "line": ln,
            "h": mh,
            "a": ma,
            "book": "api_avg",
            "observed_at": str(obs),
        })
    if not rows:
        return 0
    add_df = pd.DataFrame(rows, columns=AH_COLS)
    old = (pd.read_csv(AH_HIST, encoding="utf-8-sig")
           if AH_HIST.exists() else pd.DataFrame(columns=AH_COLS))
    out = pd.concat([old, add_df], ignore_index=True)
    out["match_date"] = out["match_date"].astype(str).str[:10]
    out = out.drop_duplicates(subset=["match_date", "home", "away", "observed_at"], keep="last")
    out = out.sort_values(["match_date", "home", "away", "observed_at"])
    _atomic_to_csv(out, AH_HIST)
    return len(rows)


def _remaining_upcoming_count(day: date) -> int:
    """利用已缓存的当日赛程（0 额外调用）估算该 UTC 比赛日剩余未开赛场数。"""
    from . import api_football
    try:
        known = api_football.known_teams()
        fxs = api_football.fixtures_of_date(day, known, ttl_hours=12.0)
    except Exception:  # noqa: BLE001
        return 0
    now_utc = datetime.now(timezone.utc)
    n = 0
    for fx in fxs or []:
        utc_raw = fx.get("utc") or ""
        try:
            ko = datetime.fromisoformat(utc_raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if ko >= now_utc - timedelta(minutes=2):
            n += 1
    return n


def refresh(days: int = 0, max_fixtures: int = 10,
            min_age_hours: float | None = None, quota_cap: int = 92,
            force: bool = False, include_tomorrow_if_idle: bool = True) -> str:
    """按 UTC 比赛日抓五大联赛实时多机构欧赔/亚盘/大小球并原子落盘：
    - 默认以 UTC 当日为锚点，彻底解决北京时间 00:00 过后丢失 00:30~04:00 欧陆焦点战临场/终盘的问题；
    - 当日空闲且在留存护栏外仍有富余额度时（如 04:30~07:55 UTC 重置前或小比赛日），自动顺延抓次日初盘底数。
    """
    from . import usage

    base_day = _today_utc()
    frames = []
    budget_left = max_fixtures
    for k in range(days + 1):
        if budget_left <= 0:
            break
        d = base_day + timedelta(days=k)
        f = fetch_day(d, max_fixtures=budget_left,
                      min_age_hours=min_age_hours,
                      quota_cap=quota_cap, force=force)
        if not f.empty:
            frames.append(f)
            budget_left -= int(f[["match_date", "home", "away"]].drop_duplicates().shape[0])

    # 当日暂无到期更新且不影响今日临场留存护栏时，利用富余/临重置额度预先为次日建立开盘初盘底数
    rolled_note = ""
    if include_tomorrow_if_idle and not frames and days == 0:
        rem_today = _remaining_upcoming_count(base_day)
        used = usage.count("api_football")
        tom_cap = min(quota_cap - 4, 86)
        if used + rem_today * 3 < tom_cap:
            f_tom = fetch_day(
                base_day + timedelta(days=1),
                max_fixtures=min(max_fixtures, 8),
                min_age_hours=None,
                quota_cap=tom_cap,
                force=False,
                only_missing=True,
            )
            if not f_tom.empty:
                frames.append(f_tom)
                rolled_note = "（顺延建立次日初盘）"

    if not frames:
        return "暂无待更新的五大联赛赛前赔率"

    new = pd.concat(frames, ignore_index=True)
    old = load()
    allr = pd.concat([old, new], ignore_index=True)
    allr["match_date"] = allr["match_date"].astype(str).str[:10]
    allr = allr.drop_duplicates(
        subset=["match_date", "home", "away", "book", "observed_at"])
    allr = allr.sort_values(["match_date", "home", "away", "observed_at"])
    _atomic_to_csv(allr, HIST)
    _AH_SERIES_CACHE.clear()
    _OU_CACHE.clear()
    try:
        _write_consensus(new)
    except Exception:  # noqa: BLE001
        pass
    try:
        _write_ah_consensus(new)
    except Exception:  # noqa: BLE001
        pass
    n_fx = new[["match_date", "home", "away"]].drop_duplicates().shape[0]
    return f"{n_fx} 场五大联赛 / {len(new)} 条报价{rolled_note}"


def next_check(now: datetime | None = None) -> datetime:
    """按赛程开球波次动态计算下一次盘口巡检时间（纯本地计算，0 网络消耗）：
    - 有比赛处于 T-115m..T-2m 临场/首发/终盘窗口：每 12 分钟巡检（具体是否发起 API 请求由单场分层冷却精确控流）；
    - 有比赛处于 T-6h..T-115m 赛前预热窗口：每 25 分钟巡检；
    - 晚间高峰（17:00–04:30）：每 30 分钟；凌晨重置前（04:30–08:00）：每 45 分钟（顺延次日初盘）；其余白天每 60 分钟。
    """
    from .data import load_upcoming
    from .timeutil import uk_to_beijing

    now = now or datetime.now()
    mins_list: list[float] = []
    try:
        up = load_upcoming()
        if not up.empty:
            for r in up.itertuples(index=False):
                t = getattr(r, "time", "") or ""
                if not str(t).strip():
                    continue
                bj = uk_to_beijing(pd.Timestamp(r.date).date(), str(t))
                if bj is None:
                    continue
                m = (bj - now).total_seconds() / 60.0
                if m >= 2.0:
                    mins_list.append(m)
    except Exception:  # noqa: BLE001
        mins_list = []

    if any(2.0 <= m <= 115.0 for m in mins_list):
        return now + timedelta(minutes=12)

    if any(115.0 < m <= 360.0 for m in mins_list):
        step_min = 25
    elif now.hour >= 17 or now.hour < 4 or (now.hour == 4 and now.minute < 30):
        step_min = 30
    elif now.hour < 8:
        step_min = 45
    else:
        step_min = 60

    nxt = now + timedelta(minutes=step_min)
    # 若下一场比赛将比常规步长更早进入 T-115m 窗口，则精准提前到 T-112m 唤醒
    future = [m for m in mins_list if m > 115.0]
    if future:
        enter_imminent = now + timedelta(minutes=min(future) - 112.0)
        if now < enter_imminent < nxt:
            return enter_imminent
    return nxt


def load() -> pd.DataFrame:
    if not HIST.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_csv(HIST, encoding="utf-8-sig")
    for c in COLS:
        if c not in df.columns:
            df[c] = np.nan
    return df


def live_ou25(match_date, home: str, away: str) -> float | None:
    """获取某场最新的 API-Football 实时去溢价 P(Over 2.5)（按文件 mtime 缓存，优先低溢价机构）。"""
    if not HIST.exists():
        return None
    mt = HIST.stat().st_mtime
    cached = _OU_CACHE.get("idx")
    if not cached or cached[0] != mt:
        idx: dict[tuple[str, str, str], float] = {}
        try:
            df = pd.read_csv(HIST, encoding="utf-8-sig")
            if not df.empty and "ou25_o" in df.columns and "ou25_u" in df.columns:
                df["ou25_o"] = pd.to_numeric(df["ou25_o"], errors="coerce")
                df["ou25_u"] = pd.to_numeric(df["ou25_u"], errors="coerce")
                sub = df.dropna(subset=["match_date", "home", "away", "ou25_o", "ou25_u"])
                sub = sub[(sub["ou25_o"] > 1.02) & (sub["ou25_u"] > 1.02)]
                if not sub.empty:
                    sub = sub.copy()
                    sub["d_str"] = sub["match_date"].astype(str).str[:10]
                    for (ds, hm, aw), g in sub.groupby(["d_str", "home", "away"]):
                        latest_t = g["observed_at"].max()
                        cur = g[g["observed_at"] == latest_t]
                        ps, ws = [], []
                        for r in cur.itertuples(index=False):
                            inv_o = 1.0 / float(r.ou25_o)
                            inv_u = 1.0 / float(r.ou25_u)
                            tot = inv_o + inv_u
                            over = max(tot - 1.0, 0.015)
                            w = 1.0 / (over ** 1.5)
                            if str(getattr(r, "book", "")) in _AH_SHARP_BOOKS:
                                w *= 1.35
                            ps.append(inv_o / tot)
                            ws.append(w)
                        if ps:
                            p_val = float(np.sum(np.array(ps) * np.array(ws)) / np.sum(ws))
                            idx[(str(ds), str(hm), str(aw))] = round(p_val, 5)
        except Exception:  # noqa: BLE001
            idx = {}
        _OU_CACHE["idx"] = (mt, idx)
    d = pd.Timestamp(match_date).strftime("%Y-%m-%d")
    return _OU_CACHE["idx"][1].get((d, str(home), str(away)))


def series(match_date, home: str, away: str) -> list[dict]:
    """某场比赛的共识赔率时间序列。"""
    df = load()
    if df.empty:
        return []
    d = pd.Timestamp(match_date).strftime("%Y-%m-%d")
    sub = df[(df["match_date"].astype(str).str[:10] == d)
             & (df["home"] == home) & (df["away"] == away)]
    if sub.empty:
        return []
    rows = []
    for t, g in sub.groupby("observed_at"):
        # 若同一观察点各家报价完全有效则取最新均值
        avg = g[["h", "d", "a"]].apply(pd.to_numeric, errors="coerce").mean()
        if any(not math.isfinite(float(avg[k])) for k in ("h", "d", "a")):
            continue
        rows.append({
            "t": str(t),
            "h": round(float(avg["h"]), 2),
            "d": round(float(avg["d"]), 2),
            "a": round(float(avg["a"]), 2),
            "n": int(len(g)),
        })
    return sorted(rows, key=lambda x: x["t"])


def ah_series(match_date, home: str, away: str) -> list[dict]:
    """某场比赛的 API-Football 共识亚盘主盘时间序列（按文件 mtime 缓存，过滤旧版失衡行）。"""
    if not HIST.exists():
        return []
    mt = HIST.stat().st_mtime
    cached = _AH_SERIES_CACHE.get("idx")
    if not cached or cached[0] != mt:
        idx: dict[tuple[str, str, str], list[dict]] = {}
        try:
            df = pd.read_csv(HIST, encoding="utf-8-sig")
            if not df.empty and "ah_line" in df.columns:
                df["d_str"] = df["match_date"].astype(str).str[:10]
                for (ds, hm, aw, t), g in df.groupby(["d_str", "home", "away", "observed_at"]):
                    agg = _agg_ah_group(g)
                    if not agg:
                        continue
                    ln, mh, ma, n_b = agg
                    idx.setdefault((str(ds), str(hm), str(aw)), []).append({
                        "t": str(t),
                        "line": ln,
                        "h": mh,
                        "a": ma,
                        "n": n_b,
                    })
                for arr in idx.values():
                    arr.sort(key=lambda x: x["t"])
        except Exception:  # noqa: BLE001
            idx = {}
        _AH_SERIES_CACHE["idx"] = (mt, idx)
    d = pd.Timestamp(match_date).strftime("%Y-%m-%d")
    return list(_AH_SERIES_CACHE["idx"][1].get((d, str(home), str(away)), []))
