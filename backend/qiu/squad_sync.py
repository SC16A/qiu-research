"""同步五大联赛 2026-27 赛季：
1. 官方球队队标（优先 football-data.org，备选 Transfermarkt 官方 crestUrl）-> 保存到前端 public/crests/ 并生成 src/lib/crests.ts
2. 实时主力阵容与最新球员/全队身价（Transfermarkt API 2026-27 赛季）-> 更新 tm_regulars.csv、club_values.json 与 2026-27 tm_values.csv
"""

from __future__ import annotations

import concurrent.futures
import json
import re
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import config
from .tm_map import TM_CLUB

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

FD_COMPS = {"E0": "PL", "D1": "BL1", "SP1": "PD", "I1": "SA", "F1": "FL1"}
TM_COMPS = {"E0": "GB1", "D1": "L1", "SP1": "ES1", "I1": "IT1", "F1": "FR1"}

# 外部队名 -> 本站规范队名补充映射（覆盖 2026-27 全部 96 支五大联赛球队）
EXTRA_ALIASES: dict[str, str] = {
    "arsenal fc": "Arsenal",
    "aston villa fc": "Aston Villa",
    "afc bournemouth": "Bournemouth",
    "brentford fc": "Brentford",
    "brighton & hove albion": "Brighton",
    "brighton & hove albion fc": "Brighton",
    "chelsea fc": "Chelsea",
    "coventry city": "Coventry",
    "coventry city fc": "Coventry",
    "crystal palace fc": "Crystal Palace",
    "everton fc": "Everton",
    "fulham fc": "Fulham",
    "hull city": "Hull",
    "hull city afc": "Hull",
    "ipswich town": "Ipswich",
    "ipswich town fc": "Ipswich",
    "leeds united": "Leeds",
    "leeds united fc": "Leeds",
    "liverpool fc": "Liverpool",
    "manchester city": "Man City",
    "manchester city fc": "Man City",
    "manchester united": "Man United",
    "manchester united fc": "Man United",
    "newcastle united": "Newcastle",
    "newcastle united fc": "Newcastle",
    "nottingham forest": "Nott'm Forest",
    "nottingham forest fc": "Nott'm Forest",
    "sunderland afc": "Sunderland",
    "tottenham hotspur": "Tottenham",
    "tottenham hotspur fc": "Tottenham",
    "fc augsburg": "Augsburg",
    "bayern munich": "Bayern Munich",
    "fc bayern munich": "Bayern Munich",
    "fc bayern münchen": "Bayern Munich",
    "borussia dortmund": "Dortmund",
    "eintracht frankfurt": "Ein Frankfurt",
    "sv 07 elversberg": "Elversberg",
    "sv elversberg": "Elversberg",
    "1.fc köln": "FC Koln",
    "1. fc köln": "FC Koln",
    "1. fc koln": "FC Koln",
    "sc freiburg": "Freiburg",
    "hamburger sv": "Hamburg",
    "tsg 1899 hoffenheim": "Hoffenheim",
    "tsg hoffenheim": "Hoffenheim",
    "bayer 04 leverkusen": "Leverkusen",
    "borussia mönchengladbach": "M'gladbach",
    "borussia monchengladbach": "M'gladbach",
    "1.fsv mainz 05": "Mainz",
    "1. fsv mainz 05": "Mainz",
    "sc paderborn 07": "Paderborn",
    "rb leipzig": "RB Leipzig",
    "fc schalke 04": "Schalke 04",
    "vfb stuttgart": "Stuttgart",
    "1.fc union berlin": "Union Berlin",
    "1. fc union berlin": "Union Berlin",
    "sv werder bremen": "Werder Bremen",
    "deportivo alavés": "Alaves",
    "deportivo alaves": "Alaves",
    "athletic bilbao": "Ath Bilbao",
    "athletic club": "Ath Bilbao",
    "atlético de madrid": "Ath Madrid",
    "atletico de madrid": "Ath Madrid",
    "club atlético de madrid": "Ath Madrid",
    "fc barcelona": "Barcelona",
    "real betis balompié": "Betis",
    "real betis balompie": "Betis",
    "real betis": "Betis",
    "celta de vigo": "Celta",
    "rc celta de vigo": "Celta",
    "elche cf": "Elche",
    "rcd espanyol barcelona": "Espanol",
    "rcd espanyol de barcelona": "Espanol",
    "getafe cf": "Getafe",
    "deportivo de la coruña": "La Coruna",
    "rc deportivo la coruña": "La Coruna",
    "rc deportivo de la coruña": "La Coruna",
    "levante ud": "Levante",
    "málaga cf": "Malaga",
    "malaga cf": "Malaga",
    "ca osasuna": "Osasuna",
    "real madrid": "Real Madrid",
    "real madrid cf": "Real Madrid",
    "racing santander": "Santander",
    "real racing club": "Santander",
    "real racing club de santander": "Santander",
    "sevilla fc": "Sevilla",
    "real sociedad": "Sociedad",
    "real sociedad de fútbol": "Sociedad",
    "valencia cf": "Valencia",
    "rayo vallecano": "Vallecano",
    "villarreal cf": "Villarreal",
    "atalanta bc": "Atalanta",
    "bologna fc 1909": "Bologna",
    "cagliari calcio": "Cagliari",
    "como 1907": "Como",
    "acf fiorentina": "Fiorentina",
    "frosinone calcio": "Frosinone",
    "genoa cfc": "Genoa",
    "inter milan": "Inter",
    "fc internazionale milano": "Inter",
    "juventus fc": "Juventus",
    "ss lazio": "Lazio",
    "us lecce": "Lecce",
    "ac milan": "Milan",
    "ac monza": "Monza",
    "ssc napoli": "Napoli",
    "parma calcio 1913": "Parma",
    "as roma": "Roma",
    "us sassuolo": "Sassuolo",
    "us sassuolo calcio": "Sassuolo",
    "torino fc": "Torino",
    "udinese calcio": "Udinese",
    "venezia fc": "Venezia",
    "angers sco": "Angers",
    "aj auxerre": "Auxerre",
    "stade brestois 29": "Brest",
    "le havre ac": "Le Havre",
    "le mans fc": "Le Mans",
    "rc lens": "Lens",
    "racing club de lens": "Lens",
    "losc lille": "Lille",
    "fc lorient": "Lorient",
    "olympique lyon": "Lyon",
    "olympique lyonnais": "Lyon",
    "olympique marseille": "Marseille",
    "olympique de marseille": "Marseille",
    "as monaco": "Monaco",
    "as monaco fc": "Monaco",
    "ogc nice": "Nice",
    "paris fc": "Paris FC",
    "paris saint-germain": "Paris SG",
    "paris saint-germain fc": "Paris SG",
    "stade rennais fc": "Rennes",
    "stade rennais fc 1901": "Rennes",
    "rc strasbourg alsace": "Strasbourg",
    "fc toulouse": "Toulouse",
    "toulouse fc": "Toulouse",
    "es troyes ac": "Troyes",
    "estac troyes": "Troyes",
}

POS_GROUP: dict[str, tuple[str, str]] = {
    "Goalkeeper": ("GK", "门将"),
    "Centre-Back": ("DF", "中卫"),
    "Left-Back": ("DF", "左后卫"),
    "Right-Back": ("DF", "右后卫"),
    "Defender": ("DF", "后卫"),
    "Defensive Midfield": ("MF", "后腰"),
    "Central Midfield": ("MF", "中前卫"),
    "Attacking Midfield": ("MF", "前腰"),
    "Left Midfield": ("MF", "左前卫"),
    "Right Midfield": ("MF", "右前卫"),
    "Midfield": ("MF", "中场"),
    "Left Winger": ("FW", "左边锋"),
    "Right Winger": ("FW", "右边锋"),
    "Second Striker": ("FW", "影锋"),
    "Centre-Forward": ("FW", "中锋"),
    "Attack": ("FW", "前锋"),
}


def _fd_key() -> str:
    p = config.ROOT / "data" / "api_key.txt"
    for ln in p.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s and not s.startswith("#"):
            return s
    raise RuntimeError("Missing football-data.org API key in data/api_key.txt")


def _slug(team: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", team.lower()).strip("-")


def _resolve_team(raw_name: str, short_name: str | None, valid_teams: set[str]) -> str | None:
    from .data import normalize_team

    for cand in (raw_name, short_name or ""):
        if not cand:
            continue
        low = cand.strip().lower()
        if low in EXTRA_ALIASES and EXTRA_ALIASES[low] in valid_teams:
            return EXTRA_ALIASES[low]
        norm = normalize_team(cand)
        if norm in valid_teams:
            return norm
        if cand.strip() in valid_teams:
            return cand.strip()
    # 宽松子串匹配（仅唯一命中时采纳）
    low_raw = (raw_name or "").lower()
    hits = [t for t in valid_teams if t.lower() in low_raw]
    if len(hits) == 1:
        return hits[0]
    return None


def current_season_teams() -> dict[str, set[str]]:
    df = pd.read_csv(config.DATA_PROC / "matches.csv", parse_dates=["date"], encoding="utf-8-sig")
    up = pd.read_csv(config.DATA_PROC / "upcoming.csv", parse_dates=["date"], encoding="utf-8-sig")
    cur = pd.concat([
        df[df["date"] >= "2026-07-01"][["league", "home", "away"]],
        up[["league", "home", "away"]],
    ])
    by_lg: dict[str, set[str]] = {}
    for r in cur.itertuples(index=False):
        by_lg.setdefault(r.league, set()).update([r.home, r.away])
    return by_lg


def _tm_get(url: str, retries: int = 5) -> dict | None:
    for i in range(retries):
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict) and data:
                    return data
            time.sleep(1.5 * (i + 1))
        except Exception:  # noqa: BLE001
            time.sleep(1.5 * (i + 1))
    return None


def sync_crests(frontend_root: Path) -> dict[str, str]:
    """下载 2026-27 五大联赛全部 96 队 + 历史常见队官方队标至 public/crests/ 并生成 src/lib/crests.ts。"""
    crest_dir = frontend_root / "public" / "crests"
    crest_dir.mkdir(parents=True, exist_ok=True)
    key = _fd_key()
    by_lg = current_season_teams()
    all_cur = {t for s in by_lg.values() for t in s}

    team_crest_urls: dict[str, str] = {}
    for lg, comp in FD_COMPS.items():
        r = requests.get(
            f"https://api.football-data.org/v4/competitions/{comp}/teams",
            headers={"X-Auth-Token": key},
            timeout=20,
        )
        r.raise_for_status()
        valid = by_lg.get(lg, all_cur)
        for item in r.json().get("teams") or []:
            canon = _resolve_team(item.get("name") or "", item.get("shortName"), valid)
            url = (item.get("crest") or "").strip()
            if canon and url:
                team_crest_urls[canon] = url
        time.sleep(0.3)

    # 补充未匹配或历史常见五大联赛球队（从 Transfermarkt 官方 API 取 crestUrl）
    hist_extra = {
        "Leicester", "Wolves", "West Ham", "Southampton", "Burnley", "Luton", "Sheffield United",
        "Wolfsburg", "Heidenheim", "St Pauli", "Bochum", "Holstein Kiel", "Darmstadt",
        "Mallorca", "Girona", "Las Palmas", "Leganes", "Valladolid", "Almeria", "Cadiz", "Granada",
        "Empoli", "Verona", "Salernitana", "Cremonese", "Spezia", "Sampdoria", "Pisa",
        "Montpellier", "Nantes", "Reims", "St Etienne", "Metz", "Clermont", "Lorient",
    }
    rev_tm = {v: k for k, v in TM_CLUB.items()}
    need_tm = (all_cur - set(team_crest_urls)) | (hist_extra - set(team_crest_urls))

    def _fetch_tm_crest(team_name: str):
        cid = rev_tm.get(team_name)
        if not cid:
            return team_name, None
        d = _tm_get(f"https://tmapi-alpha.transfermarkt.technology/club/{cid}", retries=2)
        u = ((d or {}).get("data") or {}).get("crestUrl") if isinstance(d, dict) else None
        return team_name, u

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for tname, u in pool.map(_fetch_tm_crest, sorted(need_tm)):
            if u:
                team_crest_urls[tname] = u

    # 并发下载图片到 public/crests/{slug}.{ext}
    manifest: dict[str, str] = {}

    def _download_one(pair: tuple[str, str]):
        team_name, url = pair
        slug = _slug(team_name)
        ext = ".svg" if ".svg" in url.lower().split("?")[0] else ".png"
        out_p = crest_dir / f"{slug}{ext}"
        if out_p.exists() and out_p.stat().st_size > 200:
            return team_name, f"/crests/{slug}{ext}"
        for i in range(3):
            try:
                resp = requests.get(url, headers={"User-Agent": UA}, timeout=15)
                if resp.status_code == 200 and len(resp.content) > 150:
                    ct = (resp.headers.get("content-type") or "").lower()
                    real_ext = ".svg" if "svg" in ct else (".webp" if "webp" in ct else ".png")
                    final_p = crest_dir / f"{slug}{real_ext}"
                    final_p.write_bytes(resp.content)
                    return team_name, f"/crests/{slug}{real_ext}"
            except Exception:  # noqa: BLE001
                time.sleep(0.8 * (i + 1))
        return team_name, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        for tname, rel in pool.map(_download_one, sorted(team_crest_urls.items())):
            if rel:
                manifest[tname] = rel

    # 生成 TypeScript 静态映射文件
    ts_lines = [
        "// 自动生成：五大联赛球队本地队标清单（由 qiu.squad_sync 同步）",
        "export const TEAM_CRESTS: Record<string, string> = {",
    ]
    for k in sorted(manifest):
        ts_lines.append(f"  {json.dumps(k)}: {json.dumps(manifest[k])},")
    ts_lines.extend([
        "}",
        "",
        "export function getTeamCrest(name: string): string | null {",
        "  if (!name) return null",
        "  return TEAM_CRESTS[name] ?? null",
        "}",
        "",
    ])
    ts_out = frontend_root / "src" / "lib" / "crests.ts"
    ts_out.write_text("\n".join(ts_lines), encoding="utf-8")

    missing_cur = sorted(all_cur - set(manifest))
    print(f"[crests] synced {len(manifest)} crests ({len(all_cur) - len(missing_cur)}/{len(all_cur)} current 2026-27 teams); missing={missing_cur}")
    return manifest


def _pick_regulars(players: list[dict], limit: int = 15) -> list[dict]:
    """按位置平衡挑选 11 名主力首发框架（1 门将 + 4 后卫 + 3 中场 + 3 前锋）+ 高身价核心轮换，共最多 15 人。"""
    enriched = []
    for p in players:
        name = str(p.get("name") or "").strip()
        if not name:
            continue
        mv = float(p.get("marketValue") or 0.0)
        pos_en = str(p.get("position") or "").strip()
        grp, pos_cn = POS_GROUP.get(pos_en, ("MF", pos_en or "中场"))
        enriched.append({
            "player_id": int(p["id"]) if str(p.get("id") or "").isdigit() else 0,
            "player": name,
            "value": mv,
            "pos_group": grp,
            "position": pos_cn,
        })
    enriched.sort(key=lambda x: x["value"], reverse=True)

    quotas = {"GK": 1, "DF": 4, "MF": 3, "FW": 3}
    chosen: list[dict] = []
    chosen_names: set[str] = set()
    for grp, q in quotas.items():
        for p in enriched:
            if p["pos_group"] == grp and p["player"] not in chosen_names:
                chosen.append({**p, "is_starter": 1})
                chosen_names.add(p["player"])
                q -= 1
                if q <= 0:
                    break
    for p in enriched:
        if len(chosen) >= limit:
            break
        if p["player"] not in chosen_names:
            chosen.append({**p, "is_starter": 1 if len(chosen) < 11 else 0})
            chosen_names.add(p["player"])

    chosen.sort(key=lambda x: (-x["is_starter"], -x["value"]))
    return chosen


def sync_squads_and_values(force_all: bool = False) -> dict:
    """从 Transfermarkt 实时接口拉取 2026-27 全部 96 队最新主力阵容与身价，支持增量补齐缺失球队。"""
    by_lg = current_season_teams()
    all_cur = {t for s in by_lg.values() for t in s}
    now_str = datetime.now().strftime("%Y-%m-%d")

    cv_p = config.DATA_PROC / "club_values.json"
    existing_clubs: dict[str, dict] = {}
    if cv_p.exists() and not force_all:
        try:
            raw_cv = json.loads(cv_p.read_text(encoding="utf-8"))
            if isinstance(raw_cv, dict):
                existing_clubs = {
                    k: v for k, v in raw_cv.items()
                    if isinstance(v, dict) and v.get("updated_at") == now_str and float(v.get("total_value") or 0) > 0
                }
        except Exception:  # noqa: BLE001
            existing_clubs = {}

    # 1. 获取 2026-27 全部 96 队 TM club_id
    club_ids: dict[str, tuple[str, str]] = {}  # canon -> (tm_id, league)
    for lg, comp in TM_COMPS.items():
        d = _tm_get(f"https://transfermarkt-api.fly.dev/competitions/{comp}/clubs?season_id=2026")
        valid = by_lg.get(lg, all_cur)
        for c in (d or {}).get("clubs") or []:
            canon = _resolve_team(c.get("name") or "", None, valid)
            if canon:
                club_ids[canon] = (str(c["id"]), lg)

    # 兜底从 tm_map.py 补齐未在列表命中的球队
    rev_tm = {v: str(k) for k, v in TM_CLUB.items()}
    for lg, ts in by_lg.items():
        for t in ts:
            if t not in club_ids and t in rev_tm:
                club_ids[t] = (rev_tm[t], lg)

    todo_items = [(t, club_ids[t]) for t in sorted(club_ids) if t not in existing_clubs]
    print(f"[squads] matched {len(club_ids)}/{len(all_cur)} clubs; cached_today={len(existing_clubs)}, fetching={len(todo_items)}")

    # 2. 温和节奏拉取未缓存球队实时球员名单与最新身价（max_workers=2 + 0.5s 间隔，避免触发 fly.dev 限流）
    def _fetch_club(item: tuple[str, tuple[str, str]]):
        team, (cid, lg) = item
        time.sleep(0.45)
        d = _tm_get(f"https://transfermarkt-api.fly.dev/clubs/{cid}/players?season_id=2026", retries=5)
        players = (d or {}).get("players") or []
        return team, cid, lg, players

    live_clubs: dict[str, dict] = dict(existing_clubs)
    new_reg_rows: list[dict] = []
    updated_teams: set[str] = set()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for team, cid, lg, players in pool.map(_fetch_club, todo_items):
            if not players:
                print(f"  WARN: empty players for {team} (tm_id={cid})")
                continue
            total_mv = float(sum(float(p.get("marketValue") or 0.0) for p in players))
            picked = _pick_regulars(players, limit=15)
            live_clubs[team] = {
                "team": team,
                "league": lg,
                "tm_id": int(cid) if cid.isdigit() else cid,
                "squad_size": len(players),
                "total_value": total_mv,
                "starters_value": float(sum(p["value"] for p in picked if p["is_starter"])),
                "updated_at": now_str,
            }
            updated_teams.add(team)
            for p in picked:
                new_reg_rows.append({
                    "team": team,
                    "player_id": p["player_id"],
                    "player": p["player"],
                    "value": p["value"],
                    "starts": 0,
                    "position": p["position"],
                    "is_starter": p["is_starter"],
                })

    # 3. 合并写入 tm_regulars.csv（仅替换本次新拉到的球队，保留已缓存的今日球队和历史降级队）
    reg_p = config.DATA_PROC / "tm_regulars.csv"
    old_reg = pd.read_csv(reg_p, encoding="utf-8-sig") if reg_p.exists() else pd.DataFrame()
    if not old_reg.empty:
        if "position" not in old_reg.columns:
            old_reg["position"] = ""
        if "is_starter" not in old_reg.columns:
            old_reg["is_starter"] = 1
        old_keep = old_reg[~old_reg["team"].isin(updated_teams)]
        merged_reg = pd.concat([old_keep, pd.DataFrame(new_reg_rows)], ignore_index=True) if new_reg_rows else old_keep
    else:
        merged_reg = pd.DataFrame(new_reg_rows)

    tmp_reg = reg_p.with_suffix(".tmp")
    merged_reg.to_csv(tmp_reg, index=False, encoding="utf-8-sig")
    tmp_reg.replace(reg_p)

    # 4. 写入 club_values.json（实时全队身价主表）
    tmp_cv = cv_p.with_suffix(".tmp")
    tmp_cv.write_text(json.dumps(live_clubs, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_cv.replace(cv_p)

    # 5. 更新 tm_values.csv 中 2026-27 赛季（>= 2026-07-01）与未来赛程的全部身价行，保留历史赛季原值不动
    tv_p = config.DATA_PROC / "tm_values.csv"
    old_tv = pd.read_csv(tv_p, parse_dates=["date"], encoding="utf-8-sig") if tv_p.exists() else pd.DataFrame(
        columns=["date", "league", "home", "away", "value_h", "value_a", "value_ratio"]
    )
    hist_tv = old_tv[old_tv["date"] < "2026-07-01"].copy()

    frames = []
    for name in ("matches.csv", "upcoming.csv"):
        fp = config.DATA_PROC / name
        if fp.exists():
            d_tmp = pd.read_csv(fp, encoding="utf-8-sig", usecols=["date", "league", "home", "away"], parse_dates=["date"])
            frames.append(d_tmp[d_tmp["date"] >= "2026-07-01"])
    cur_m = pd.concat(frames, ignore_index=True).drop_duplicates(subset=["date", "home", "away"])

    val_map = {t: info["total_value"] for t, info in live_clubs.items() if info["total_value"] > 0}
    cur_m["value_h"] = cur_m["home"].map(val_map)
    cur_m["value_a"] = cur_m["away"].map(val_map)
    cur_m["value_ratio"] = np.log1p(cur_m["value_h"]) - np.log1p(cur_m["value_a"])

    merged_tv = pd.concat([hist_tv, cur_m], ignore_index=True).sort_values("date")
    tmp_tv = tv_p.with_suffix(".tmp")
    merged_tv.to_csv(tmp_tv, index=False, encoding="utf-8-sig")
    tmp_tv.replace(tv_p)

    missing_val = sorted(all_cur - set(live_clubs))
    print(f"[squads] total live clubs={len(live_clubs)}/{len(all_cur)} (newly_fetched={len(updated_teams)}), missing={missing_val}")
    return {"clubs": len(live_clubs), "newly_fetched": len(updated_teams), "missing": missing_val}


if __name__ == "__main__":
    fe = Path(r"c:\let")
    sync_crests(fe)
    sync_squads_and_values()
