"""中国体彩竞彩足球：拉取胜平负与让球胜平负赔率。

数据源：
1. 官方接口（大陆网络优先）：https://webapi.sporttery.cn/gateway/jc/football/getMatchCalculatorV1.qry
2. 500彩票网同步镜像（海外/香港服务器自动回退，解决体彩官网境外 IP HTTP 567 拦截）：https://trade.500.com/jczq/?playid=312&g=2

竞彩只开售部分比赛，且队名是中文，所以要和本地英文队名做匹配。
匹配不上就原样保留，界面标"未关联"。
"""

from __future__ import annotations

import html as _html
import json
import re
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

from . import config

API = ("https://webapi.sporttery.cn/gateway/jc/football/"
       "getMatchCalculatorV1.qry?poolCode={pool}&channel=c")
FALLBACK_500_URL = "https://trade.500.com/jczq/?playid=312&g=2"
OUT = config.DATA_PROC / "jingcai.csv"
COLS = ["date", "match_num", "league_cn", "home_cn", "away_cn",
        "h", "d", "a", "goal_line", "hh", "hd", "ha",
        "status", "updated", "home", "away"]


_OFFICIAL_BLOCKED_UNTIL = 0.0


def _ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def _get(pool: str) -> dict:
    req = urllib.request.Request(API.format(pool=pool), headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://www.sporttery.cn/",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=8, context=_ssl_ctx()) as resp:
        return json.loads(resp.read().decode("utf-8"))


_TR_500_RE = re.compile(r'<tr\b([^>]*data-matchnum=[\'"][^\'"]+[\'"][^>]*)>([\s\S]*?)</tr>')
_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)=[\'"]([^\'"]*)[\'"]')
_TEAM_L_RE = re.compile(r'class=[\'"]team-l[\'"][^>]*title=[\'"]([^\'"]+)[\'"]')
_TEAM_R_RE = re.compile(r'class=[\'"]team-r[\'"][^>]*title=[\'"]([^\'"]+)[\'"]')
_SP_RE = re.compile(
    r'data-type=[\'"](n?spf)[\'"][^>]*data-value=[\'"]([310])[\'"][^>]*data-sp=[\'"]([0-9.]+)[\'"]'
)


def _fetch_500_rows() -> list[dict]:
    """海外/香港节点回退源：解析 500 镜像实时赛程参考系数（带 3 次重试抗抖动）。"""
    req = urllib.request.Request(FALLBACK_500_URL, headers={
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Referer": "https://trade.500.com/",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    raw_html = ""
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20, context=_ssl_ctx()) as resp:
                raw_html = resp.read().decode("gb18030", errors="replace")
            if raw_html and "data-matchnum" in raw_html:
                break
            last_exc = RuntimeError("镜像页未返回有效赛程节点")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
        if attempt < 2:
            time.sleep(2.0 * (attempt + 1))
    else:
        if last_exc is not None:
            raise last_exc

    active_rows: list[dict] = []
    all_rows: list[dict] = []
    for m in _TR_500_RE.finditer(raw_html):
        attrs = {k.lower(): _html.unescape(v.strip()) for k, v in _ATTR_RE.findall(m.group(1))}
        body = m.group(2)

        sp_map: dict[tuple[str, str], float | None] = {}
        for ptype, pval, psp in _SP_RE.findall(body):
            sp_map[(ptype, pval)] = _num(psp)

        h, d, a = sp_map.get(("nspf", "3")), sp_map.get(("nspf", "1")), sp_map.get(("nspf", "0"))
        hh, hd, ha = sp_map.get(("spf", "3")), sp_map.get(("spf", "1")), sp_map.get(("spf", "0"))
        if h is None and hh is None:
            continue

        rq_raw = attrs.get("data-rangqiu", "").strip()
        goal_line = ""
        if rq_raw and rq_raw != "0":
            try:
                rq_i = int(float(rq_raw))
                goal_line = f"+{rq_i}" if rq_i > 0 else str(rq_i)
            except ValueError:
                goal_line = rq_raw

        ml = _TEAM_L_RE.search(body)
        mr = _TEAM_R_RE.search(body)
        home_full = _html.unescape(ml.group(1).strip()) if ml else ""
        away_full = _html.unescape(mr.group(1).strip()) if mr else ""
        home_short = attrs.get("data-homesxname") or home_full
        away_short = attrs.get("data-awaysxname") or away_full

        is_end = attrs.get("data-isend") == "1"
        mdate = attrs.get("data-matchdate") or attrs.get("data-processdate") or ""
        mtime = attrs.get("data-matchtime") or ""
        row = {
            "date": attrs.get("data-processdate") or mdate,
            "match_num": attrs.get("data-matchnum") or "",
            "league_cn": attrs.get("data-simpleleague") or "",
            "home_cn": home_short,
            "away_cn": away_short,
            "_home_full": home_full,
            "_away_full": away_full,
            "h": h, "d": d, "a": a,
            "goal_line": goal_line,
            "hh": hh, "hd": hd, "ha": ha,
            "status": "Ended" if is_end else "Selling",
            "updated": f"{mdate} {mtime}".strip(),
        }
        all_rows.append(row)
        if not is_end:
            active_rows.append(row)

    return all_rows if all_rows else active_rows


def _rows(payload: dict) -> list[dict]:
    out = []
    value = (payload or {}).get("value") or {}
    for day in value.get("matchInfoList") or []:
        for m in day.get("subMatchList") or []:
            had = m.get("had") or {}
            hhad = m.get("hhad") or {}
            if not had.get("h"):
                continue
            out.append({
                "date": m.get("businessDate") or day.get("businessDate"),
                "match_num": m.get("matchNumStr") or "",
                "league_cn": m.get("leagueAbbName") or "",
                "home_cn": m.get("homeTeamAbbName") or "",
                "away_cn": m.get("awayTeamAbbName") or "",
                "h": _num(had.get("h")), "d": _num(had.get("d")),
                "a": _num(had.get("a")),
                "goal_line": hhad.get("goalLine") or "",
                "hh": _num(hhad.get("h")), "hd": _num(hhad.get("d")),
                "ha": _num(hhad.get("a")),
                "status": m.get("matchStatus") or "",
                "updated": f"{m.get('matchDate', '')} {m.get('matchTime', '')}",
            })
    return out


def _num(v):
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


_JC_ALIASES: dict[str, str] = {
    "不来梅": "Werder Bremen",
    "不莱梅": "Werder Bremen",
    "弗洛西诺": "Frosinone",
    "赫塔费": "Getafe",
    "赫塔菲": "Getafe",
    "马竞": "Ath Madrid",
    "布伦特": "Brentford",
    "布伦特福德": "Brentford",
    "皇马": "Real Madrid",
    "巴萨": "Barcelona",
    "拜仁": "Bayern Munich",
    "多特": "Dortmund",
    "国米": "Inter",
    "大巴黎": "Paris SG",
    "巴黎": "Paris SG",
    "巴黎圣曼": "Paris SG",
    "门兴": "M'gladbach",
    "热刺": "Tottenham",
    "纽卡": "Newcastle",
    "纽卡斯尔": "Newcastle",
    "毕尔巴鄂": "Ath Bilbao",
    "拉科": "La Coruna",
    "西汉姆": "West Ham",
    "法兰克福": "Ein Frankfurt",
    "美因茨": "Mainz",
    "霍芬海姆": "Hoffenheim",
    "奥格斯堡": "Augsburg",
    "沃尔夫斯堡": "Wolfsburg",
    "狼堡": "Wolfsburg",
    "圣保利": "St Pauli",
    "海登海姆": "Heidenheim",
    "埃尔弗斯": "Elversberg",
    "埃沃斯堡": "Elversberg",
    "埃弗顿": "Everton",
    "森林": "Nott'm Forest",
    "诺丁汉": "Nott'm Forest",
    "狼队": "Wolves",
    "维拉": "Aston Villa",
    "伯恩茅斯": "Bournemouth",
    "莱切斯特": "Leicester",
    "马赛": "Marseille",
    "摩纳哥": "Monaco",
    "里尔": "Lille",
    "尼斯": "Nice",
    "雷恩": "Rennes",
    "斯特拉斯": "Strasbourg",
    "圣埃蒂安": "St Etienne",
    "社会": "Sociedad",
    "皇家社会": "Sociedad",
    "贝蒂斯": "Betis",
    "比利亚雷": "Villarreal",
    "塞尔塔": "Celta",
    "马略卡": "Mallorca",
    "阿拉维斯": "Alaves",
    "西班牙人": "Espanol",
    "巴伦西亚": "Valencia",
    "米兰": "Milan",
    "AC米兰": "Milan",
    "那不勒斯": "Napoli",
    "亚特兰大": "Atalanta",
    "尤文": "Juventus",
    "罗马": "Roma",
    "拉齐奥": "Lazio",
    "佛罗伦萨": "Fiorentina",
    "博洛尼亚": "Bologna",
    "都灵": "Torino",
    "乌迪内斯": "Udinese",
    "热那亚": "Genoa",
    "科莫": "Como",
    "帕尔马": "Parma",
    "卡利亚里": "Cagliari",
    "维罗纳": "Verona",
    "莱切": "Lecce",
    "恩波利": "Empoli",
}


def _cn_index() -> dict[str, str]:
    """中文队名 -> 英文队名（用本地翻译表反查）。"""
    from .names import cn

    teams = set()
    for p in (config.DATA_PROC / "matches.csv", config.DATA_PROC / "upcoming.csv"):
        if not p.exists():
            continue
        try:
            d = pd.read_csv(p, encoding="utf-8-sig", usecols=["home", "away"])
            teams |= set(d["home"].dropna()) | set(d["away"].dropna())
        except Exception:  # noqa: BLE001
            pass
    idx: dict[str, str] = {}
    for en in sorted(teams):
        zh = cn(en)
        if zh and zh != en:
            idx[zh] = en
            idx[_squash(zh)] = en
    for zh, en in _JC_ALIASES.items():
        if en in teams:
            idx.setdefault(zh, en)
            idx.setdefault(_squash(zh), en)
    return idx


def _squash(s: str) -> str:
    """去掉常见后缀，提高匹配率。"""
    for suf in ("足球俱乐部", "俱乐部", "竞技", "联", "队"):
        s = s.replace(suf, "")
    return s


def _match_en(idx: dict[str, str], *candidates: str) -> str | None:
    for c in candidates:
        if not c:
            continue
        hit = idx.get(c) or idx.get(_squash(c))
        if hit:
            return hit
    return None


def fetch() -> pd.DataFrame:
    """拉当天公开编号赛程参考系数（优先直连，境外节点遇 HTTP 567 拦截自动切镜像并带重试）。"""
    global _OFFICIAL_BLOCKED_UNTIL
    rows: list[dict] = []
    primary_err: Exception | None = None

    if time.time() >= _OFFICIAL_BLOCKED_UNTIL:
        try:
            had = _get("had")
            rows = _rows(had)
            if rows:
                try:
                    hhad = {f"{r['date']}|{r['home_cn']}|{r['away_cn']}": r
                            for r in _rows(_get("hhad"))}
                except Exception:  # noqa: BLE001
                    hhad = {}
                for r in rows:
                    extra = hhad.get(f"{r['date']}|{r['home_cn']}|{r['away_cn']}")
                    if extra:
                        r["goal_line"] = extra.get("goal_line") or r["goal_line"]
                        for k in ("hh", "hd", "ha"):
                            if extra.get(k):
                                r[k] = extra[k]
        except Exception as exc:  # noqa: BLE001
            primary_err = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (403, 567):
                _OFFICIAL_BLOCKED_UNTIL = time.time() + 6 * 3600

    if not rows:
        try:
            rows = _fetch_500_rows()
        except Exception as fb_exc:  # noqa: BLE001
            if primary_err is not None:
                raise RuntimeError(f"公开赛程接口暂不可用: 主源({primary_err}); 镜像({fb_exc})") from fb_exc
            raise RuntimeError(f"公开赛程镜像暂不可用: {fb_exc}") from fb_exc

    if not rows:
        return pd.DataFrame(columns=COLS)

    idx = _cn_index()
    for r in rows:
        r["home"] = _match_en(idx, r.get("home_cn", ""), r.get("_home_full", ""))
        r["away"] = _match_en(idx, r.get("away_cn", ""), r.get("_away_full", ""))

    df = pd.DataFrame(rows)
    for c in COLS:
        if c not in df.columns:
            df[c] = None
    return df[COLS]


_DF_CACHE: dict = {"mtime": -1.0, "df": None}
_IDX_CACHE: dict = {"mtime": -1.0, "idx": {}}


def save(df: pd.DataFrame) -> Path:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(OUT)
    _DF_CACHE["mtime"] = -1.0
    _IDX_CACHE["mtime"] = -1.0
    return OUT


def load() -> pd.DataFrame:
    if not OUT.exists():
        return pd.DataFrame(columns=COLS)
    mt = OUT.stat().st_mtime
    if _DF_CACHE["mtime"] == mt and _DF_CACHE["df"] is not None:
        return _DF_CACHE["df"]
    df = pd.read_csv(OUT, parse_dates=["date"], dtype={"goal_line": str}, encoding="utf-8-sig")
    _DF_CACHE["mtime"] = mt
    _DF_CACHE["df"] = df
    return df


def _opt_float(v) -> float | None:
    if v is None or pd.isna(v):
        return None
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _opt_str(v) -> str | None:
    if v is None or pd.isna(v):
        return None
    s = str(v).strip()
    return s or None


def index() -> dict:
    """(home_en, away_en) -> 竞彩赔率。不按日期，避免北京时间与英国日期错位（按文件 mtime 内存缓存）。"""
    if not OUT.exists():
        return {}
    mt = OUT.stat().st_mtime
    if _IDX_CACHE["mtime"] == mt:
        return _IDX_CACHE["idx"]
    df = load()
    if df.empty:
        _IDX_CACHE["mtime"] = mt
        _IDX_CACHE["idx"] = {}
        return {}
    out = {}
    for r in df.dropna(subset=["home", "away"]).itertuples(index=False):
        out[(r.home, r.away)] = {
            "date": f"{pd.Timestamp(r.date):%Y-%m-%d}",
            "match_num": _opt_str(r.match_num) or "",
            "h": _opt_float(r.h),
            "d": _opt_float(r.d),
            "a": _opt_float(r.a),
            "goal_line": _opt_str(r.goal_line),
            "hh": _opt_float(r.hh),
            "hd": _opt_float(r.hd),
            "ha": _opt_float(r.ha),
        }
    _IDX_CACHE["mtime"] = mt
    _IDX_CACHE["idx"] = out
    return out


def update() -> str:
    """拉取并保存，返回简短描述。"""
    df = fetch()
    if df.empty:
        return "暂无公开编号赛程"
    save(df)
    matched = int(df.dropna(subset=["home", "away"]).shape[0])
    return f"{len(df)} 场（已匹配 {matched}）"
