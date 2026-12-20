"""赛前官方首发轮换冲击评估引擎（零额外 API 额度）。

原理：
- 赛前 15~50 分钟 prematch.py 会把 API-Football 官方 11 人首发与替补席落盘到 postmatch/<date>.json。
- 本模块将官方首发与 tm_regulars.csv（各队 11 名常规主力 + 4 名核心轮换及身价）逐一比对，
  量化：常规主力出战数（X/11）、核心阵容占比、首发核心身价占比、缺阵/替补席上的高身价主力，
  以及冲击等级（heavy 大幅轮换 / moderate 局部轮换 / normal 常规主力）。
- 若模型/市场主推一方出现 heavy 级别大幅轮换，则自动触发 lineup_rotation 预警并撤回「高置信」标签。
"""

from __future__ import annotations

from typing import Any

from .api_football import TEAM_ALIASES
from .injuries import _fold_name, _name_tokens, match_regular
from .names import cn as cn_team
from .postmatch import get as pm_get
from .standings import squad as squad_of


def _norm_team_key(name: str | None) -> str:
    if not name:
        return ""
    alias = TEAM_ALIASES.get(str(name).strip(), str(name).strip())
    return _fold_name(alias)


def _align_teams(teams_raw: list[dict], home: str, away: str) -> tuple[dict | None, dict | None]:
    """将 API-Football 返回的 2 支球队首发准确对应到 home / away（默认按 [0]/[1]，支持队名纠偏）。"""
    if not isinstance(teams_raw, list) or len(teams_raw) < 2:
        return None, None
    t0, t1 = teams_raw[0], teams_raw[1]
    nh, na = _norm_team_key(home), _norm_team_key(away)
    n0, n1 = _norm_team_key(t0.get("team")), _norm_team_key(t1.get("team"))

    def _same(a: str, b: str) -> bool:
        if not a or not b:
            return False
        return a == b or a in b or b in a

    # 若明显反向则交换，否则保持 API-Football 原序（[0]=主队，[1]=客队）
    if (_same(n0, na) and _same(n1, nh)) and not (_same(n0, nh) and _same(n1, na)):
        return t1, t0
    return t0, t1


def _match_player(team_en: str, player_name: str, players_meta: list[dict]) -> dict | None:
    """优先复用 injuries.match_regular，并补充西葡多词全名子集兜底。"""
    m = match_regular(team_en, player_name)
    if m is not None:
        return m
    f = _fold_name(player_name)
    toks = _name_tokens(f)
    if len(toks) < 2:
        return None
    tok_set = set(toks)
    cands = []
    for r in players_meta:
        rt = r["_tokens"]
        if len(rt) >= 2 and all(t in tok_set for t in rt):
            cands.append(r)
    if len(cands) == 1:
        return cands[0]
    return None


def _analyze_side(team_en: str, team_lu: dict | None, df_proc=None) -> dict[str, Any] | None:
    if not team_lu or not isinstance(team_lu, dict):
        return None
    xi = [str(x).strip() for x in (team_lu.get("startXI") or []) if str(x).strip()]
    subs = [str(x).strip() for x in (team_lu.get("subs") or []) if str(x).strip()]
    if len(xi) < 9:
        return None

    sq = squad_of(df_proc, team_en)
    if not sq or not sq.get("players"):
        return None

    players = sq["players"]
    regulars = [p for p in players if p.get("is_starter")]
    if len(regulars) < 9:
        regulars = sorted(players, key=lambda x: (-float(x.get("value") or 0), -int(x.get("starts") or 0)))[:11]
    if len(regulars) < 9:
        return None

    reg_names = {p["player"] for p in regulars}
    p_by_name = {p["player"]: p for p in players}
    players_meta = [
        {**p, "_tokens": _name_tokens(_fold_name(p["player"]))}
        for p in players
    ]

    matched_xi: list[dict] = []
    seen_xi: set[str] = set()
    for name in xi:
        m = _match_player(team_en, name, players_meta)
        if m and m["player"] in p_by_name and m["player"] not in seen_xi:
            seen_xi.add(m["player"])
            matched_xi.append(p_by_name[m["player"]])

    seen_subs: set[str] = set()
    for name in subs:
        m = _match_player(team_en, name, players_meta)
        if m and m["player"] in p_by_name:
            seen_subs.add(m["player"])

    matchday_hit = len(seen_xi | seen_subs)
    reliable = matchday_hit >= 6

    regulars_in_xi = sum(1 for p in matched_xi if p["player"] in reg_names)
    core_in_xi = len(matched_xi)
    regular_total = len(regulars)

    reg_base_val = float(sum(float(p.get("value") or 0.0) for p in regulars))
    if reg_base_val > 0:
        xi_core_val = float(sum(float(p.get("value") or 0.0) for p in matched_xi))
        xi_reg_val = float(sum(float(p.get("value") or 0.0) for p in matched_xi if p["player"] in reg_names))
        value_pct: float | None = round(min(1.0, xi_core_val / reg_base_val), 3)
        regular_value_pct: float | None = round(min(1.0, xi_reg_val / reg_base_val), 3)
    else:
        value_pct = None
        regular_value_pct = None

    missing_raw = [p for p in regulars if p["player"] not in seen_xi]
    missing_raw.sort(key=lambda x: (-float(x.get("value") or 0.0), str(x.get("player") or "")))
    regulars_on_bench = sum(1 for p in missing_raw if p["player"] in seen_subs)

    missing_regulars = [
        {
            "player": p["player"],
            "player_cn": p.get("player_cn") or p["player"],
            "value_m": round(float(p.get("value") or 0.0) / 1e6, 1) if float(p.get("value") or 0.0) > 0 else None,
            "position": p.get("position"),
            "on_bench": p["player"] in seen_subs,
        }
        for p in missing_raw[:5]
    ]

    # 结合实测 30 支五大联赛球队分布标定阈值：
    # - heavy：常规主力 <= 4，或 <= 5 且核心不足 6 人/身价占比 < 55%，或高身价主力流失导致身价占比 < 45%
    # - moderate：常规主力 <= 5，或核心 <= 6，或常规主力 <= 6 且身价占比 < 62%
    # - normal：常规主力框架完整
    if not reliable:
        shock_level = "normal"
    elif (
        regulars_in_xi <= 4
        or (regulars_in_xi <= 5 and (core_in_xi <= 5 or (value_pct is not None and value_pct < 0.55)))
        or (regulars_in_xi <= 6 and value_pct is not None and value_pct < 0.45)
    ):
        shock_level = "heavy"
    elif (
        regulars_in_xi <= 5
        or core_in_xi <= 6
        or (regulars_in_xi <= 6 and value_pct is not None and value_pct < 0.62)
    ):
        shock_level = "moderate"
    else:
        shock_level = "normal"

    return {
        "team": team_en,
        "team_cn": cn_team(team_en),
        "formation": team_lu.get("formation"),
        "regulars_in_xi": regulars_in_xi,
        "regular_total": regular_total,
        "core_in_xi": core_in_xi,
        "regulars_on_bench": regulars_on_bench,
        "matchday_hit": matchday_hit,
        "reliable": reliable,
        "value_pct": value_pct,
        "regular_value_pct": regular_value_pct,
        "missing_regulars": missing_regulars,
        "shock_level": shock_level,
    }


def _side_brief(side: dict, prefix: str) -> str:
    lvl_cn = "大幅轮换" if side["shock_level"] == "heavy" else "局部轮换"
    parts = [f"{prefix}（{side['team_cn']}）{lvl_cn}，仅 {side['regulars_in_xi']}/{side['regular_total']} 常规主力首发"]
    if side.get("value_pct") is not None:
        parts.append(f"核心身价完整度 {int(round(side['value_pct'] * 100))}%")
    miss = [m["player_cn"] for m in (side.get("missing_regulars") or [])[:3]]
    if miss:
        parts.append(f"缺席核心：{'、'.join(miss)}")
    return "，".join(parts)


def analyze_match_lineups(
    day,
    home: str,
    away: str,
    *,
    lineups_raw: dict | None = None,
    df_proc=None,
) -> dict[str, Any] | None:
    """分析某场官方首发相对常规主力阵容的轮换冲击；无官方首发时返回 None。"""
    lu = lineups_raw
    if lu is None:
        try:
            pm = pm_get(day, home, away) or {}
            lu = pm.get("lineups")
        except Exception:  # noqa: BLE001
            lu = None
    if not lu or not isinstance(lu, dict):
        return None
    teams_raw = lu.get("teams")
    if not teams_raw or len(teams_raw) < 2:
        return None

    lu_h, lu_a = _align_teams(teams_raw, home, away)
    side_h = _analyze_side(home, lu_h, df_proc=df_proc)
    side_a = _analyze_side(away, lu_a, df_proc=df_proc)
    if side_h is None and side_a is None:
        return None

    h_lvl = (side_h or {}).get("shock_level", "normal")
    a_lvl = (side_a or {}).get("shock_level", "normal")

    if h_lvl == "heavy" and a_lvl == "heavy":
        heavy_side = "both"
    elif h_lvl == "heavy":
        heavy_side = "home"
    elif a_lvl == "heavy":
        heavy_side = "away"
    else:
        heavy_side = None

    has_rotation = h_lvl in ("heavy", "moderate") or a_lvl in ("heavy", "moderate")

    notes: list[str] = []
    if side_h and h_lvl in ("heavy", "moderate"):
        notes.append(_side_brief(side_h, "主队"))
    if side_a and a_lvl in ("heavy", "moderate"):
        notes.append(_side_brief(side_a, "客队"))
    if not notes:
        h_s = f"主队 {side_h['regulars_in_xi']}/{side_h['regular_total']}" if side_h else ""
        a_s = f"客队 {side_a['regulars_in_xi']}/{side_a['regular_total']}" if side_a else ""
        join_s = "，".join(x for x in (h_s, a_s) if x)
        note = f"双方主力框架完整（{join_s} 常规主力首发）" if join_s else "双方主力框架完整"
    else:
        note = "；".join(notes)

    return {
        "home": side_h,
        "away": side_a,
        "heavy_side": heavy_side,
        "has_rotation": has_rotation,
        "note": note,
    }
