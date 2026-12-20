"""数据管道：下载、清洗、合并赛事数据与未开赛赛程。

数据源：https://www.football-data.co.uk/ （公开、免费，用于研究）
- mmz4281/<season>/<div>.csv  历史赛果
- fixtures.csv                未来几天的赛程（含赔率）
"""

from __future__ import annotations

import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

from . import config

BASE_URL = "https://www.football-data.co.uk/mmz4281/{season}/{div}.csv"
FIXTURES_URL = "https://www.football-data.co.uk/fixtures.csv"

COLUMNS = [
    "date", "league", "home", "away", "hg", "ag", "result", "time",
    "odds_h", "odds_d", "odds_a", "season",
    "hst", "ast", "hr", "ar",
    "hs", "as_", "hc", "ac",
]
UPCOMING_COLUMNS = [
    "date", "time", "league", "home", "away",
    "odds_h", "odds_d", "odds_a", "ah_line", "ah_h", "ah_a",
]

ODDS_SETS = [
    ("PSH", "PSD", "PSA"),
    ("BFEH", "BFED", "BFEA"),
    ("B365H", "B365D", "B365A"),
    ("AvgH", "AvgD", "AvgA"),
    ("BbAvH", "BbAvD", "BbAvA"),
]

TEAM_ALIASES = {
    "Manchester United": "Man United",
    "Manchester City": "Man City",
    "Inter Milan": "Inter",
    "AC Milan": "Milan",
    "Paris Saint Germain": "Paris SG",
}

# 近几个赛季的文件会持续更新，需要定期刷新；更早的赛季数据不会再变
REFRESH_RECENT_SEASONS = 1


def normalize_team(name: str) -> str:
    name = str(name).strip()
    return TEAM_ALIASES.get(name, name)


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def _fetch(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        return resp.read()


def _pick_odds(raw: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n = len(raw)
    oh, od, oa = (np.full(n, np.nan) for _ in range(3))
    for ch, cd, ca in ODDS_SETS:
        if ch not in raw.columns:
            continue
        h = pd.to_numeric(raw[ch], errors="coerce").to_numpy(float)
        d = pd.to_numeric(raw[cd], errors="coerce").to_numpy(float)
        a = pd.to_numeric(raw[ca], errors="coerce").to_numpy(float)
        fill = np.isnan(oh) & ~np.isnan(h)
        oh[fill], od[fill], oa[fill] = h[fill], d[fill], a[fill]
    return oh, od, oa


# --------------------------------------------------------------------------- #
# 下载
# --------------------------------------------------------------------------- #
def download(seasons: list[str] | None = None, leagues: list[str] | None = None,
             force: bool = False, on_progress=None, workers: int = 8) -> list[Path]:
    """并行下载历史赛果 CSV。

    默认只补缺失文件和刷新最近两个赛季（超过 REFRESH_AFTER_HOURS 才重下），
    force=True 时全部重下。
    """
    seasons = seasons or config.SEASONS
    leagues = leagues or list(config.LEAGUES)
    recent = set(seasons[-REFRESH_RECENT_SEASONS:])
    now = time.time()

    tasks: list[tuple[str, str, Path]] = []
    for season in seasons:
        out_dir = config.DATA_RAW / season
        out_dir.mkdir(parents=True, exist_ok=True)
        for div in leagues:
            path = out_dir / f"{div}.csv"
            if path.exists() and not force and season not in recent:
                # 老赛季的数据不会再变，下载过就跳过
                continue
            tasks.append((season, div, path))

    total = len(tasks)
    if total == 0:
        if on_progress:
            on_progress(0, 0, "缓存已是最新", True)
        return [config.DATA_RAW / s / f"{d}.csv" for s in seasons for d in leagues]

    done = 0
    paths: list[Path] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_fetch, BASE_URL.format(season=s, div=d)): (s, d, p)
            for s, d, p in tasks
        }
        for fut in as_completed(futures):
            season, div, path = futures[fut]
            done += 1
            try:
                path.write_bytes(fut.result())
                ok, label = True, f"{season}/{div}"
            except Exception as exc:  # noqa: BLE001
                ok, label = False, f"{season}/{div}: {exc}"
            paths.append(path)
            if on_progress:
                on_progress(done, total, label, ok)

    return paths


def download_fixtures(on_progress=None) -> Path | None:
    """下载未来几天的赛程（每次都刷新）。"""
    path = config.DATA_RAW / "fixtures.csv"
    try:
        path.write_bytes(_fetch(FIXTURES_URL, timeout=40))
        if on_progress:
            on_progress(1, 1, "赛程", True)
        return path
    except Exception as exc:  # noqa: BLE001
        if on_progress:
            on_progress(1, 1, f"赛程: {exc}", False)
        return None


# --------------------------------------------------------------------------- #
# 清洗
# --------------------------------------------------------------------------- #
ODDS_BOOKS = ["BFE", "PS", "B365", "BW", "IW", "LB", "WH", "VC", "BF", "BV",
              "PP", "SKB", "Max", "Avg"]
# 某些赛季同一家机构用不同列前缀
_ODDS_PREFIX = {"BF": ("BFD", "BF"), "Max": ("Max", "BbMx"), "Avg": ("Avg", "BbAv")}


def _odds_prefixes(cols) -> dict[str, str]:
    out = {}
    for book in ODDS_BOOKS:
        for pre in _ODDS_PREFIX.get(book, (book,)):
            if f"{pre}H" in cols and f"{pre}D" in cols and f"{pre}A" in cols:
                out[book] = pre
                break
    return out


def read_raw(path: Path) -> pd.DataFrame | None:
    if not path.exists() or path.stat().st_size < 200:
        return None
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(path, encoding=enc, on_bad_lines="skip",
                               low_memory=False)
        except Exception:  # noqa: BLE001
            continue
    return None


def parse_matches(raw: pd.DataFrame | None, league: str,
                  season: str) -> pd.DataFrame | None:
    needed = {"Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"}
    if raw is None or not needed.issubset(raw.columns):
        return None

    out = pd.DataFrame({
        "date": pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce",
                               format="mixed"),
        "home": raw["HomeTeam"].map(normalize_team),
        "away": raw["AwayTeam"].map(normalize_team),
        "hg": pd.to_numeric(raw["FTHG"], errors="coerce"),
        "ag": pd.to_numeric(raw["FTAG"], errors="coerce"),
        "result": raw["FTR"].astype(str).str.strip().str.upper(),
        "time": (raw["Time"].astype(str).str.strip()
                 if "Time" in raw.columns else ""),
    })
    out["league"] = league
    out["season"] = season
    out["odds_h"], out["odds_d"], out["odds_a"] = _pick_odds(raw)
    for col, src in (
        ("hst", "HST"), ("ast", "AST"), ("hr", "HR"), ("ar", "AR"),
        ("hs", "HS"), ("as_", "AS"), ("hc", "HC"), ("ac", "AC"),
    ):
        out[col] = (pd.to_numeric(raw[src], errors="coerce")
                    if src in raw.columns else np.nan)

    out = out.dropna(subset=["date", "hg", "ag"])
    out = out[out["result"].isin(list(config.ORDER))]
    out["hg"] = out["hg"].astype(int)
    out["ag"] = out["ag"].astype(int)
    return out[COLUMNS]


def parse_odds(raw: pd.DataFrame | None, league: str | None = None) -> pd.DataFrame | None:
    """把宽表里的各家赔率转成 (date, league, home, away, book, oh, od, oa) 长表。"""
    if raw is None or "Date" not in raw.columns:
        return None
    prefixes = _odds_prefixes(set(raw.columns))
    if not prefixes:
        return None

    base = pd.DataFrame({
        "date": pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce",
                               format="mixed"),
        "league": league if isinstance(league, str) else raw.get("Div"),
        "home": raw["HomeTeam"].map(normalize_team),
        "away": raw["AwayTeam"].map(normalize_team),
    })

    pieces = []
    for book, pre in prefixes.items():
        piece = base.copy()
        piece["book"] = book
        piece["oh"] = pd.to_numeric(raw[f"{pre}H"], errors="coerce")
        piece["od"] = pd.to_numeric(raw[f"{pre}D"], errors="coerce")
        piece["oa"] = pd.to_numeric(raw[f"{pre}A"], errors="coerce")
        piece = piece.dropna(subset=["date", "oh", "od", "oa"])
        piece = piece[(piece["oh"] > 1) & (piece["od"] > 1) & (piece["oa"] > 1)]
        if len(piece):
            pieces.append(piece)

    if not pieces:
        return None
    out = pd.concat(pieces, ignore_index=True)
    return out[["date", "league", "home", "away", "book", "oh", "od", "oa"]]


def parse_ou25(raw: pd.DataFrame | None, league: str | None = None) -> pd.DataFrame | None:
    """提取赛前大小球（Over/Under 2.5）去水隐含大球概率，用于校准泊松总预期进球。"""
    if raw is None or "Date" not in raw.columns:
        return None
    n = len(raw)
    p_ou = np.full(n, np.nan)
    for pre in ("BFE", "P", "Avg", "B365", "BbAv"):
        co, cu = f"{pre}>2.5", f"{pre}<2.5"
        if co in raw.columns and cu in raw.columns:
            oo = pd.to_numeric(raw[co], errors="coerce").to_numpy(float)
            ou = pd.to_numeric(raw[cu], errors="coerce").to_numpy(float)
            ok = np.isnan(p_ou) & np.isfinite(oo) & np.isfinite(ou) & (oo > 1.01) & (ou > 1.01)
            if ok.any():
                inv = np.column_stack([1.0 / oo[ok], 1.0 / ou[ok]])
                p_ou[ok] = inv[:, 0] / inv.sum(axis=1)
    if not np.isfinite(p_ou).any():
        return None
    out = pd.DataFrame({
        "date": pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce", format="mixed"),
        "league": league if isinstance(league, str) else raw.get("Div"),
        "home": raw["HomeTeam"].map(normalize_team),
        "away": raw["AwayTeam"].map(normalize_team),
        "p_over25": np.round(p_ou, 5),
    })
    return out.dropna(subset=["date", "league", "home", "away", "p_over25"])


def write_ou25(ou_frames: list[pd.DataFrame]) -> int:
    frames = [f for f in ou_frames if f is not None and len(f)]
    fx_raw = read_raw(config.DATA_RAW / "fixtures.csv")
    fx = parse_ou25(fx_raw)
    if fx is not None:
        frames.append(fx[fx["league"].isin(config.LEAGUES)])
    if not frames:
        return 0
    out = pd.concat(frames, ignore_index=True)
    out = out.drop_duplicates(subset=["date", "league", "home", "away"], keep="last")
    out = out.sort_values(["date", "league", "home"]).reset_index(drop=True)
    path = config.DATA_PROC / "odds_ou25.csv"
    out.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"[build] {len(out):,} 条大小球概率 -> {path}")
    return len(out)


def write_odds(odds_frames: list[pd.DataFrame]) -> int:
    """合并历史 + 赛程赔率，写 processed/odds.csv。"""
    frames = [f for f in odds_frames if f is not None and len(f)]
    fx_path = config.DATA_RAW / "fixtures.csv"
    fx_raw = read_raw(fx_path)
    fx = parse_odds(fx_raw)
    if fx is not None:
        frames.append(fx[fx["league"].isin(config.LEAGUES)])

    if not frames:
        return 0
    out = pd.concat(frames, ignore_index=True)
    out = out.drop_duplicates(subset=["date", "league", "home", "away", "book"],
                              keep="last")
    out = out.sort_values(["date", "league", "home", "book"]).reset_index(drop=True)
    path = config.DATA_PROC / "odds.csv"
    out.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"[build] {len(out):,} 条机构赔率 -> {path}")
    return len(out)


def build_dataset(seasons: list[str] | None = None,
                  leagues: list[str] | None = None,
                  out_path: Path | None = None) -> pd.DataFrame:
    seasons = seasons or config.SEASONS
    leagues = leagues or list(config.LEAGUES)
    frames, odds_frames, ou_frames = [], [], []
    for season in seasons:
        for div in leagues:
            raw = read_raw(config.DATA_RAW / season / f"{div}.csv")
            df = parse_matches(raw, div, season)
            if df is not None and len(df):
                frames.append(df)
            odds_frames.append(parse_odds(raw, div))
            ou_frames.append(parse_ou25(raw, div))

    if not frames:
        raise RuntimeError("没有可用数据，请先执行 `python -m qiu fetch`")

    all_df = pd.concat(frames, ignore_index=True)
    all_df = all_df.drop_duplicates(subset=["date", "league", "home", "away"])

    out_path = out_path or (config.DATA_PROC / "matches.csv")
    # 增量合并：与已有 processed 取并集，避免 raw 不全时把历史数据覆盖掉
    if out_path.exists():
        try:
            prev = pd.read_csv(out_path, parse_dates=["date"], encoding="utf-8-sig")
            prev = prev.drop(columns=[c for c in ("league_name",) if c in prev.columns])
            for c in COLUMNS:
                if c not in prev.columns:
                    prev[c] = np.nan
            all_df = pd.concat([prev[COLUMNS], all_df[COLUMNS]], ignore_index=True)
            all_df = all_df.drop_duplicates(subset=["date", "league", "home", "away"],
                                            keep="last")
        except Exception:  # noqa: BLE001
            pass

    all_df = all_df.sort_values(["date", "league", "home"]).reset_index(drop=True)
    all_df["league_name"] = all_df["league"].map(config.LEAGUES)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    all_df.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"[build] {len(all_df)} 场赛果 / {all_df['league'].nunique()} 个联赛 -> {out_path}")

    write_odds(odds_frames)
    write_ou25(ou_frames)
    return all_df


def build_upcoming(out_path: Path | None = None,
                   preserve_future: bool = True) -> pd.DataFrame | None:
    """解析 fixtures.csv -> processed/upcoming.csv（只保留本工具建模的联赛）。

    preserve_future=True 时，保留已有 upcoming.csv 中今天及以后、但 fixtures.csv
    尚未发布的未来赛程（例如 football-data.org 提前拉取的下周赛程），同时让
    fixtures.csv 中带完整欧赔/亚盘的新行优先覆盖同名场次。
    """
    raw_path = config.DATA_RAW / "fixtures.csv"
    if not raw_path.exists():
        return None
    try:
        raw = pd.read_csv(raw_path, encoding="utf-8-sig", on_bad_lines="skip",
                          low_memory=False)
    except Exception:  # noqa: BLE001
        return None

    needed = {"Div", "Date", "HomeTeam", "AwayTeam"}
    if not needed.issubset(raw.columns):
        return None

    out = pd.DataFrame({
        "date": pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce",
                               format="mixed"),
        "time": raw["Time"].fillna("").astype(str) if "Time" in raw.columns else "",
        "league": raw["Div"],
        "home": raw["HomeTeam"].map(normalize_team),
        "away": raw["AwayTeam"].map(normalize_team),
    })
    out["odds_h"], out["odds_d"], out["odds_a"] = _pick_odds(raw)
    # 亚盘（优先多机构均值 AvgAHH/AvgAHA 与实时 API 均值同口径，缺失时回退 B365/Max）
    out["ah_line"] = (pd.to_numeric(raw["AHh"], errors="coerce")
                      if "AHh" in raw.columns else float("nan"))
    ah_h = np.full(len(raw), np.nan)
    ah_a = np.full(len(raw), np.nan)
    for ch, ca in (("AvgAHH", "AvgAHA"), ("B365AHH", "B365AHA"), ("MaxAHH", "MaxAHA")):
        if ch in raw.columns and ca in raw.columns:
            vh = pd.to_numeric(raw[ch], errors="coerce").to_numpy(float)
            va = pd.to_numeric(raw[ca], errors="coerce").to_numpy(float)
            fill = np.isnan(ah_h) & np.isfinite(vh) & np.isfinite(va)
            ah_h[fill], ah_a[fill] = vh[fill], va[fill]
    out["ah_h"], out["ah_a"] = ah_h, ah_a
    out = out[out["league"].isin(config.LEAGUES)].dropna(subset=["date"])
    out["home"] = out["home"].astype(str)
    out["away"] = out["away"].astype(str)
    out = out[UPCOMING_COLUMNS]

    out_path = out_path or (config.DATA_PROC / "upcoming.csv")
    if preserve_future and out_path.exists():
        try:
            prev = pd.read_csv(out_path, parse_dates=["date"], encoding="utf-8-sig")
            for c in UPCOMING_COLUMNS:
                if c not in prev.columns:
                    prev[c] = "" if c == "time" else float("nan")
            prev = prev[UPCOMING_COLUMNS].copy()
            prev["date"] = pd.to_datetime(prev["date"], errors="coerce")
            prev["time"] = prev["time"].fillna("").astype(str)
            today = pd.Timestamp.now().normalize()
            prev = prev[prev["date"].dt.normalize() >= today]
            if not prev.empty:
                out = pd.concat([out, prev], ignore_index=True)
        except Exception:  # noqa: BLE001
            pass

    out = out.drop_duplicates(subset=["date", "league", "home", "away"], keep="first")
    out = out.sort_values(["date", "time"]).reset_index(drop=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"[build] {len(out)} 场待赛程 -> {out_path}")
    return out


def sync_fixtures_bytes(raw_bytes: bytes) -> dict:
    """将最新下载到的 football-data.co.uk/fixtures.csv 增量合入 upcoming / odds / odds_ou25。

    解决周五欧陆下午上游刚发布周末 fixtures.csv 时，必须等到次日 06:50 全量任务
    才能在页面和模型里看到完整盘口与亚盘的问题。
    """
    raw_path = config.DATA_RAW / "fixtures.csv"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_bytes(raw_bytes)

    up = build_upcoming(preserve_future=True)
    fx_raw = read_raw(raw_path)

    odds_added = 0
    fx_odds = parse_odds(fx_raw)
    if fx_odds is not None and len(fx_odds):
        fx_odds = fx_odds[fx_odds["league"].isin(config.LEAGUES)]
        if len(fx_odds):
            p_odds = config.DATA_PROC / "odds.csv"
            frames = []
            if p_odds.exists():
                try:
                    frames.append(pd.read_csv(p_odds, parse_dates=["date"],
                                              encoding="utf-8-sig"))
                except Exception:  # noqa: BLE001
                    pass
            frames.append(fx_odds)
            merged = pd.concat(frames, ignore_index=True)
            merged["date"] = pd.to_datetime(merged["date"], errors="coerce")
            merged = merged.dropna(subset=["date"])
            merged = merged.drop_duplicates(
                subset=["date", "league", "home", "away", "book"], keep="last"
            )
            merged = merged.sort_values(
                ["date", "league", "home", "book"]
            ).reset_index(drop=True)
            p_odds.parent.mkdir(parents=True, exist_ok=True)
            merged.to_csv(p_odds, index=False, encoding="utf-8-sig")
            odds_added = int(len(fx_odds))

    ou_added = 0
    fx_ou = parse_ou25(fx_raw)
    if fx_ou is not None and len(fx_ou):
        fx_ou = fx_ou[fx_ou["league"].isin(config.LEAGUES)]
        if len(fx_ou):
            p_ou = config.DATA_PROC / "odds_ou25.csv"
            frames = []
            if p_ou.exists():
                try:
                    frames.append(pd.read_csv(p_ou, parse_dates=["date"],
                                              encoding="utf-8-sig"))
                except Exception:  # noqa: BLE001
                    pass
            frames.append(fx_ou)
            merged = pd.concat(frames, ignore_index=True)
            merged["date"] = pd.to_datetime(merged["date"], errors="coerce")
            merged = merged.dropna(subset=["date"])
            merged = merged.drop_duplicates(
                subset=["date", "league", "home", "away"], keep="last"
            )
            merged = merged.sort_values(
                ["date", "league", "home"]
            ).reset_index(drop=True)
            p_ou.parent.mkdir(parents=True, exist_ok=True)
            merged.to_csv(p_ou, index=False, encoding="utf-8-sig")
            ou_added = int(len(fx_ou))

    return {
        "upcoming": 0 if up is None else int(len(up)),
        "odds_rows": odds_added,
        "ou_rows": ou_added,
    }


# --------------------------------------------------------------------------- #
# 读取
# --------------------------------------------------------------------------- #
def load_matches(path: Path | None = None) -> pd.DataFrame:
    path = path or (config.DATA_PROC / "matches.csv")
    if not path.exists():
        raise FileNotFoundError(f"缺少 {path}，请先执行 `python -m qiu build`")
    df = pd.read_csv(path, parse_dates=["date"], encoding="utf-8-sig")
    df["league_name"] = df["league"].map(config.LEAGUES).fillna("")
    return df.sort_values("date").reset_index(drop=True)


def load_upcoming(path: Path | None = None) -> pd.DataFrame:
    path = path or (config.DATA_PROC / "upcoming.csv")
    if not path.exists():
        return pd.DataFrame(columns=["date", "time", "league", "home", "away",
                                     "odds_h", "odds_d", "odds_a"])
    df = pd.read_csv(path, parse_dates=["date"], encoding="utf-8-sig")
    if "time" in df.columns:
        df["time"] = df["time"].fillna("").astype(str)
    return df.sort_values(["date", "time"]).reset_index(drop=True)


def load_fixtures(path: Path) -> pd.DataFrame:
    """读取用户自定义赛程。列：date,league,home,away（league 用 E0/英超 均可）。"""
    fx = pd.read_csv(path, parse_dates=["date"], encoding="utf-8-sig")
    missing = {"date", "home", "away"} - set(fx.columns)
    if missing:
        raise ValueError(f"赛程文件缺少列: {sorted(missing)}")
    if "league" not in fx.columns:
        fx["league"] = list(config.LEAGUES)[0]
    name_to_code = {v: k for k, v in config.LEAGUES.items()}
    fx["league"] = fx["league"].map(lambda x: name_to_code.get(x, x))
    fx["home"] = fx["home"].map(normalize_team)
    fx["away"] = fx["away"].map(normalize_team)
    return fx.sort_values(["date", "league"]).reset_index(drop=True)


def ensure_data(verbose: bool = True) -> pd.DataFrame:
    path = config.DATA_PROC / "matches.csv"
    if path.exists():
        return load_matches(path)
    if verbose:
        print("[data] 未发现本地数据，开始下载 …")
    download()
    download_fixtures()
    return build_dataset()

def update_all(force: bool = False, on_progress=None, workers: int = 8) -> dict:
    """并行刷新赛果与赛程，再重建 processed 文件（界面/命令行共用）。"""
    def prog_main(done, total, label, ok):
        if on_progress and total:
            on_progress(done, total, f"赛果 {label}", ok)

    def prog_fx(done, total, label, ok):
        if on_progress:
            on_progress(done, total, "赛程", ok)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(download, None, None, force, prog_main, workers)
        f2 = pool.submit(download_fixtures, prog_fx)
        f1.result()
        f2.result()

    df_all = build_dataset()
    up_df = build_upcoming()
    try:                       # 亚盘随原始 CSV 一起刷新
        from .ah import build as build_ah
        build_ah(force=True)
    except Exception:          # noqa: BLE001
        pass
    try:                       # 欧盘开盘/收盘
        from .odds_path import build as build_oc
        build_oc()
    except Exception:          # noqa: BLE001
        pass
    try:                       # 竞彩赔率
        from .jingcai import update as update_jc
        update_jc()
    except Exception:          # noqa: BLE001
        pass
    try:                       # 本地 Transfermarkt 身价映射随最新赛程同步刷新
        from .tm_values import build as build_tm
        build_tm(force=True)
    except Exception:          # noqa: BLE001
        pass
    try:                       # 若伤停缓存缺失或超过 12 小时未同步，顺带自动补齐今明两天伤停
        from . import usage
        from .api_football import api_key as af_key, sync_injuries
        inj_p = config.DATA_PROC / "injuries_auto.csv"
        inj_age_h = (time.time() - inj_p.stat().st_mtime) / 3600 if inj_p.exists() else 999.0
        if inj_age_h >= 12.0 and af_key() and usage.count("api_football") <= 80:
            sync_injuries(days=2)
    except Exception:          # noqa: BLE001
        pass

    # 未来赛程多源补齐：优先用免费 football-data.org 补齐未来 8 天（覆盖下周五及周中赛程），
    # 仅在官方 API 失败时降级到 API-Football 兜底，避免浪费日配额。
    fd_upcoming_ok = False
    try:
        from .api_source import sync_upcoming as sync_upcoming_fd
        res = sync_upcoming_fd(days_ahead=8)
        fd_upcoming_ok = bool(res.get("ok"))
        if on_progress and res.get("added"):
            on_progress(1, 1, f"补赛程 +{res['added']} 场", True)
    except Exception:  # noqa: BLE001
        pass

    if not fd_upcoming_ok:
        try:
            from .api_football import sync_upcoming as sync_upcoming_af
            res = sync_upcoming_af(days=3, on_progress=None)
            if on_progress and res.get("added"):
                on_progress(1, 1, f"兜底补赛程 +{res['added']} 场", True)
        except Exception:  # noqa: BLE001
            pass

    # 上游 CSV 有延迟，再用官方 API 补最近几天赛果（失败不影响主流程）
    try:
        from .api_source import sync_recent
        res = sync_recent()
        if on_progress:
            if res.get("ok"):
                on_progress(1, 1, f"最近赛果 +{res.get('added', 0)}", True)
            else:
                on_progress(1, 1, f"最近赛果失败: {res.get('error')}", False)
    except Exception as exc:  # noqa: BLE001
        if on_progress:
            on_progress(1, 1, f"最近赛果跳过: {exc}", False)

    try:                       # 增量刷新回测审计表（约 2 秒），包含刚同步的最新完赛场次
        from .backtest_view import build_audit_table
        build_audit_table(incremental=True)
    except Exception:          # noqa: BLE001
        pass

    try:
        total_matches = len(load_matches())
    except Exception:  # noqa: BLE001
        total_matches = len(df_all)
    try:
        total_upcoming = len(load_upcoming())
    except Exception:  # noqa: BLE001
        total_upcoming = 0 if up_df is None else len(up_df)
    return {
        "matches": total_matches,
        "upcoming": total_upcoming,
    }

def import_fixtures(path: Path) -> int:
    """把用户提供的赛程 CSV 合并进 processed/upcoming.csv，返回新增条数。"""
    fx = load_fixtures(path)
    out_path = config.DATA_PROC / "upcoming.csv"
    cols = list(UPCOMING_COLUMNS)
    cur = pd.read_csv(out_path, parse_dates=["date"], encoding="utf-8-sig") \
        if out_path.exists() else pd.DataFrame(columns=cols)
    for c in cols:
        if c not in cur.columns:
            cur[c] = "" if c == "time" else float("nan")

    rows = []
    for r in fx.itertuples(index=False):
        rows.append({"date": pd.Timestamp(r.date), "time": str(getattr(r, "time", "") or ""),
                     "league": r.league, "home": r.home, "away": r.away,
                     "odds_h": float("nan"), "odds_d": float("nan"),
                     "odds_a": float("nan"), "ah_line": float("nan"),
                     "ah_h": float("nan"), "ah_a": float("nan")})
    add_df = pd.DataFrame(rows, columns=cols)
    out = pd.concat([cur[cols], add_df], ignore_index=True)
    out = out.drop_duplicates(subset=["date", "league", "home", "away"],
                              keep="first")
    out = out.sort_values(["date", "time"]).reset_index(drop=True)
    out.to_csv(out_path, index=False, encoding="utf-8-sig")
    return len(add_df)
