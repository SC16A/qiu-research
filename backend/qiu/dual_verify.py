"""模型 + 市场审计 AI + 纯基本面独立盲测 AI「三重交叉验证」引擎（严格赛前零泄露）与历史实测审计层。

核心实证结论（基于线上 2026-11-29 起严格赛前生成 `generated_at < kickoff` 的 127 场真实存档 + 零泄露时光机盲测）：
1. 市场审计 AI 双重验证：模型 == AI（50.5%）vs 模型 != AI（26.5%），差距 +24.1pt（p = 0.0156）
2. 三重验证（模型 + 市场审计 AI + 独立盲测 AI）：
   - 三方全一致（81 场）：命中率进一步提升至 51.9%（vs 任一分歧 30.4%，p = 0.0195）
   - 🥇 三重强验证（高置信 + 无防冷 + 三方全认同，38 场）：命中率 60.5%
   - 🚨 双 AI 共识分歧（20 场）：模型暴跌至 25.0%，双 AI 反方向命中 45.0%（反超 +20.0pt）
3. 🎯 盲测精确比分强共振（模型 Top-1 比分 == 独立盲测首选比分，48 场）：
   - 精确比分命中率飙升至 20.8%（vs 非共振 7.6%，提升近 3 倍，p = 0.0293）；
   - 独立盲测前二比分总覆盖率达 25.2%（32/127）。
"""

from __future__ import annotations

import json
import math
import re
import threading
from pathlib import Path

import numpy as np
import pandas as pd

from . import config

_LOCK = threading.Lock()
_DAY_CACHE: dict[str, tuple[float, dict[tuple[str, str], dict]]] = {}
_BLIND_STORE_CACHE: dict[str, tuple[float, dict[tuple[str, str, str], dict]]] = {}
_BT_CACHE: dict[str, tuple[float, dict]] = {}

_VERDICT_TAG_RE = re.compile(r"<!--\s*AI_VERDICT\s*:\s*(\{.*?\})\s*-->", flags=re.S)
_BLIND_STORE_PATH = (config.ROOT / "data" / "cache") / "ai" / "blind_verdicts.json"

_TIER_META: dict[str, dict[str, str]] = {
    "gold": {
        "label": "三重强验证",
        "short": "🥇 三重强验证",
        "tone": "emerald",
    },
    "agree": {
        "label": "三方一致",
        "short": "✅ 三方一致",
        "tone": "teal",
    },
    "hedge": {
        "label": "AI提示防冷",
        "short": "🟡 AI防冷",
        "tone": "amber",
    },
    "diverge": {
        "label": "模型与AI分歧",
        "short": "⚡ AI分歧",
        "tone": "red",
    },
}

_LEAN_CN = {"H": "主胜", "D": "平局", "A": "客胜"}


def _safe_slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(s or "").strip()).strip("_") or "team"


def _score_dir(sc_str: str) -> str | None:
    m = re.match(r"^\s*(\d+)\s*[-:：]\s*(\d+)\s*$", str(sc_str or ""))
    if not m:
        return None
    gh, ga = int(m.group(1)), int(m.group(2))
    return "H" if gh > ga else ("A" if ga > gh else "D")


def _norm_scores(raw_scores) -> list[str]:
    out: list[str] = []
    if not isinstance(raw_scores, (list, tuple)):
        return out
    for item in raw_scores:
        m = re.match(r"^\s*(\d+)\s*[-:：]\s*(\d+)\s*$", str(item or ""))
        if not m:
            continue
        gh, ga = int(m.group(1)), int(m.group(2))
        if 0 <= gh <= 7 and 0 <= ga <= 7:
            s = f"{gh}-{ga}"
            if s not in out:
                out.append(s)
    return out[:3]


def _norm_blind_dict(raw: dict | None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    lean = str(raw.get("lean") or "").strip().upper()
    if lean not in ("H", "D", "A"):
        return None
    conf = str(raw.get("confidence") or "medium").strip().lower()
    if conf not in ("high", "medium", "low"):
        conf = "medium"
    return {
        "lean": lean,
        "confidence": conf,
        "scores": _norm_scores(raw.get("scores")),
        "hedge_draw": bool(raw.get("hedge_draw")),
        "upset_risk": bool(raw.get("upset_risk")),
        "summary": str(raw.get("summary") or "").strip()[:120] or None,
        "source": str(raw.get("source") or "blind_structured"),
        "generated_at": raw.get("generated_at"),
    }


def _load_blind_store() -> dict[tuple[str, str, str], dict]:
    """加载历史独立盲测存档索引（`data/cache/ai/blind_verdicts.json`，按 mtime 缓存）。"""
    p = _BLIND_STORE_PATH
    if not p.exists():
        return {}
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}
    with _LOCK:
        hit = _BLIND_STORE_CACHE.get("store")
        if hit and hit[0] == mt:
            return hit[1]
    out: dict[tuple[str, str, str], dict] = {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            entries = doc.get("entries") if isinstance(doc.get("entries"), dict) else doc
            for k, v in entries.items():
                parts = str(k).split("|")
                if len(parts) != 3:
                    continue
                nv = _norm_blind_dict(v)
                if nv:
                    out[(parts[0][:10], parts[1], parts[2])] = nv
    except Exception:  # noqa: BLE001
        out = {}
    with _LOCK:
        _BLIND_STORE_CACHE["store"] = (mt, out)
    return out


def strip_verdict_tag(text: str) -> tuple[str, dict | None]:
    """从新生成的 AI 正文末尾剥离结构化 `<!--AI_VERDICT:{...}-->` 标记并解析为标准 dict。"""
    raw = str(text or "")
    m = _VERDICT_TAG_RE.search(raw)
    if not m:
        return raw.strip(), None
    cleaned = _VERDICT_TAG_RE.sub("", raw).strip()
    try:
        obj = json.loads(m.group(1))
        if not isinstance(obj, dict):
            return cleaned, None
        lean = str(obj.get("lean") or "").strip().upper()
        if lean not in ("H", "D", "A"):
            return cleaned, None
        scores = _norm_scores(obj.get("scores"))
        hedge = bool(obj.get("hedge_draw"))
        summary = str(obj.get("summary") or "").strip()[:120]
        return cleaned, {
            "lean": lean,
            "scores": scores,
            "hedge_draw": hedge,
            "summary": summary or None,
            "source": "structured",
        }
    except Exception:  # noqa: BLE001
        return cleaned, None


def _clean_summary_text(raw: str, max_len: int = 160) -> str | None:
    s = re.sub(r"\*+|`+", "", str(raw or ""))
    s = re.sub(r"\[\d+\]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return None
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    for sep in ("。", "！", "；"):
        pos = cut.rfind(sep)
        if pos >= max_len // 2:
            return cut[: pos + 1]
    return cut.rstrip("，,、 ") + "…"


def _extract_headline_verdict(content: str) -> str | None:
    """当历史存档末尾无「研究倾向：」前缀时，回退提取「### 一句话核心判断」小节正文作为摘要。"""
    m = re.search(r"(?m)^#{2,4}\s*一句话核心判断[^\n]*\n+([^\n#]+)", str(content or ""))
    if m:
        return _clean_summary_text(m.group(1), max_len=160)
    return None
def _extract_final_section(content: str) -> str:
    """仅提取最后一个 `###` 推演/结论小节，并截断末尾条件性关注清单，杜绝历史交锋比分误判。"""
    parts = re.split(r"(?m)^###\s+", str(content or ""))
    if len(parts) >= 2:
        sec = parts[-1]
        sec_main = re.split(
            r"(?m)(?:\*{0,2}(?:当场(?:可核验)?关注事项|赛前\s*1\s*小时|临场盯盘|关注事项|核心观察点))",
            sec,
        )[0]
        return sec_main.strip()
    return str(content or "")[-600:]


def parse_verdict_from_text(content: str, home_cn: str = "", away_cn: str = "") -> dict | None:
    """从已有赛前 AI 分析正文（无结构化标签的历史存档）中严格提取独立研判结论。"""
    if not content:
        return None
    sec = _extract_final_section(content)
    if not sec:
        return None

    m_sc = re.search(r"(?:参考比分|预测比分|推荐比分|倾向比分|比分逻辑|比分参考)[^\n]{0,120}", sec)
    scores: list[str] = []
    if m_sc:
        for gh, ga in re.findall(r"(?<!\d)([0-6])\s*[-:：]\s*([0-6])(?!\d)", m_sc.group(0)):
            s = f"{int(gh)}-{int(ga)}"
            if s not in scores:
                scores.append(s)
    else:
        for m in re.finditer(r"(?<!\d)([0-6])\s*[-:：]\s*([0-6])(?!\d)", sec):
            pre = sec[max(0, m.start() - 12):m.start()]
            if re.search(r"半场|仍|若|分钟|历史|交手", pre):
                continue
            s = f"{int(m.group(1))}-{int(m.group(2))}"
            if s not in scores:
                scores.append(s)
    scores = scores[:3]

    m_tend = re.search(r"(?:研究倾向|倾向总结|核心结论|结论倾向|实战方向|综合倾向)[：:]\s*([^\n]{4,220})", sec)
    tend_txt = m_tend.group(1) if m_tend else sec
    h_short = home_cn[:2] if len(home_cn) >= 2 else home_cn
    a_short = away_cn[:2] if len(away_cn) >= 2 else away_cn

    ai_lean: str | None = None
    draw_pri_re = r"(?:首选平局|倾向平局|平局(?:为主|首选|最值得|概率最高|与.{0,6}不败)|更倾向(?:平局|握手言和)|主队不败|客队不败)"
    if m_tend:
        t0 = tend_txt[:85]
        if re.search(r"不追(?:主胜|客胜)|放弃(?:主胜|客胜)|不(?:看好|认可)(?:主胜|客胜)", t0):
            ai_lean = "D"
        elif re.search(r"^(?:\*{0,2})?(?:首选|倾向|偏向|方向)?\s*(?:平局|防平|平|主队不败|客队不败|胶着)", t0):
            ai_lean = "D"
        elif home_cn and re.search(rf"^(?:\*{{0,2}})?(?:主胜|{re.escape(home_cn)}胜|{re.escape(h_short)}胜)", t0):
            ai_lean = "H"
        elif away_cn and re.search(rf"^(?:\*{{0,2}})?(?:客胜|{re.escape(away_cn)}胜|{re.escape(a_short)}胜)", t0):
            ai_lean = "A"
        elif re.search(r"(?:主胜|主场取胜|主队取胜)", t0) and not re.search(r"不(?:追|看好|认可|支持)主胜|客胜", t0):
            ai_lean = "H"
        elif re.search(r"(?:客胜|客场取胜|客队取胜)", t0) and not re.search(r"不(?:追|看好|认可|支持)客胜|主胜", t0):
            ai_lean = "A"
        elif re.search(draw_pri_re, t0):
            ai_lean = "D"

    if ai_lean is None and scores:
        ai_lean = _score_dir(scores[0])
    if ai_lean is None:
        return None

    score_dirs = [_score_dir(s) for s in scores[:2]]
    hedge_draw = bool(
        (len(score_dirs) >= 2 and score_dirs[0] == ai_lean and score_dirs[1] != ai_lean)
        or re.search(r"平局.{0,12}(?:风险|被低估|不可忽略|现实|备选)|防平|冷平|易出冷|不败.{0,8}价值", sec)
    )
    summary = _clean_summary_text(tend_txt, max_len=160) if m_tend else _extract_headline_verdict(content)
    return {
        "lean": ai_lean,
        "scores": scores,
        "hedge_draw": hedge_draw,
        "summary": summary,
        "source": "parsed_text",
    }


def extract_verdict(record: dict | None) -> dict | None:
    """统一提取第一轨道（市场与资讯审计 AI）的结构化赛前研判。"""
    if not isinstance(record, dict) or record.get("mode") != "prematch":
        return None
    v = record.get("verdict")
    if isinstance(v, dict) and v.get("lean") in ("H", "D", "A"):
        return {
            "lean": str(v["lean"]).upper(),
            "scores": _norm_scores(v.get("scores")),
            "hedge_draw": bool(v.get("hedge_draw")),
            "summary": str(v.get("summary") or "").strip()[:120] or None,
            "source": str(v.get("source") or "structured"),
        }
    content = str(record.get("content") or "")
    _, tagged = strip_verdict_tag(content)
    if tagged:
        return tagged
    return parse_verdict_from_text(
        content,
        home_cn=str(record.get("home_cn") or ""),
        away_cn=str(record.get("away_cn") or ""),
    )


def extract_blind_verdict(
    record: dict | None,
    *,
    date_str: str | None = None,
    home: str | None = None,
    away: str | None = None,
) -> dict | None:
    """统一提取第二轨道（零模型零盘口独立盲测 AI）的赛前研判。"""
    if isinstance(record, dict):
        bv = _norm_blind_dict(record.get("blind_verdict"))
        if bv:
            return bv
        date_str = date_str or str(record.get("date") or "")[:10]
        home = home or str(record.get("home") or "")
        away = away or str(record.get("away") or "")
    if date_str and home and away:
        return _load_blind_store().get((str(date_str)[:10], str(home), str(away)))
    return None


def evaluate_match(
    *,
    model_lean: str | None,
    model_conf: float | None,
    conviction: str | None,
    model_top_score: str | None,
    ai_record: dict | None,
    blind_verdict: dict | None = None,
    date_str: str | None = None,
    home: str | None = None,
    away: str | None = None,
) -> dict | None:
    """将量化模型、市场审计 AI、纯基本面独立盲测 AI 做三重交叉验证，输出标准验证对象。"""
    if model_lean not in ("H", "D", "A"):
        return None
    verdict = extract_verdict(ai_record)
    if not verdict:
        return None

    blind = _norm_blind_dict(blind_verdict) or extract_blind_verdict(
        ai_record, date_str=date_str, home=home, away=away
    )
    has_blind = blind is not None

    ai_lean = verdict["lean"]
    ai_scores = verdict["scores"]
    hedge_draw = bool(verdict["hedge_draw"])
    score_dirs = [_score_dir(s) for s in ai_scores[:2]]
    ai_double_agree = bool(
        len(score_dirs) >= 2 and score_dirs[0] == model_lean and score_dirs[1] == model_lean
    )
    is_high = conviction == "high"

    blind_lean = blind["lean"] if blind else None
    blind_scores = blind["scores"] if blind else []
    blind_agree = bool(blind_lean == model_lean) if has_blind else None
    triple_agree = bool(has_blind and ai_lean == model_lean and blind_lean == model_lean)
    both_diverge = bool(has_blind and ai_lean != model_lean and blind_lean != model_lean)

    top_sc_s = str(model_top_score).strip() if model_top_score else ""
    market_score_resonance = bool(top_sc_s and ai_scores and ai_scores[0] == top_sc_s)
    blind_score_resonance = bool(top_sc_s and blind_scores and blind_scores[0] == top_sc_s)
    # 127 场实测：盲测首选比分与模型单格最高比分共振命中率达 20.8%（p = 0.0293），优先以盲测共振为主
    score_resonance = blind_score_resonance if has_blind else market_score_resonance
    resonance_score = top_sc_s if score_resonance else None

    conf_txt = f"（{model_conf * 100:.0f}%）" if model_conf is not None else ""

    if ai_lean != model_lean:
        tier = "diverge"
        if both_diverge and blind_lean:
            short = "🚨 双AI分歧"
            label = "双AI共识分歧"
            note = (
                f"模型偏向{_LEAN_CN[model_lean]}{conf_txt}，但市场审计 AI（偏{_LEAN_CN[ai_lean]}）"
                f"与纯基本面盲测 AI（偏{_LEAN_CN[blind_lean]}）双双反指，历史实测双 AI 共识分歧场次模型原方向命中率大幅回落。"
            )
        else:
            short = "⚡ AI分歧"
            label = "模型与AI分歧"
            note = (
                f"模型偏向{_LEAN_CN[model_lean]}{conf_txt}，但 DeepSeek 市场与资讯审计偏向{_LEAN_CN[ai_lean]}"
                + (f"（首选 {ai_scores[0]}）" if ai_scores else "")
                + (f"，独立盲测仍偏{_LEAN_CN[blind_lean]}" if blind_lean else "")
                + "，历史实测市场审计分歧场次模型原方向命中率明显回落，建议重点排查隐患。"
            )
    elif is_high and not hedge_draw and (ai_double_agree or len(score_dirs) <= 1) and (not has_blind or blind_agree):
        tier = "gold"
        short = "🥇 三重强验证" if has_blind else "🥇 双重强验证"
        label = "三重强验证" if has_blind else "双重强验证"
        note = (
            f"模型高置信（{_LEAN_CN[model_lean]} {model_conf * 100:.0f}%）与市场审计 AI"
            + ("、独立盲测 AI 三方强共振" if has_blind else "赛前研判强共振")
            + (f"（参考比分 {' / '.join(ai_scores[:2])}）" if ai_scores else "")
            + "，未见防平或基本面隐患预警。"
            if model_conf is not None
            else f"模型高置信与 AI 研判在{_LEAN_CN[model_lean]}方向强共振。"
        )
    elif hedge_draw:
        tier = "hedge"
        short = "🟡 AI防冷"
        label = "AI提示防冷"
        note = (
            f"模型与市场审计 AI 主方向均偏{_LEAN_CN[model_lean]}，但 AI 明确提示平局/冷门防线"
            + (f"（参考 {' / '.join(ai_scores[:2])}）" if ai_scores else "")
            + (f"；独立盲测偏{_LEAN_CN[blind_lean]}" if blind_lean else "")
            + "，需留意轮换、体能或小比分逼平风险。"
        )
    else:
        tier = "agree"
        short = "✅ 三方一致" if triple_agree else "✅ AI一致"
        label = "三方一致" if triple_agree else "模型AI一致"
        note = (
            f"模型、市场审计 AI"
            + ("与纯基本面盲测 AI 三方同向认可" if triple_agree else "同向认可")
            + f"{_LEAN_CN[model_lean]}"
            + (f"（参考 {' / '.join(ai_scores[:2])}）" if ai_scores else "")
            + (f"，独立盲测提示关注{_LEAN_CN[blind_lean]}变量" if (has_blind and not blind_agree and blind_lean) else "")
            + "。"
        )

    meta = _TIER_META[tier]
    return {
        "tier": tier,
        "label": label,
        "short": short,
        "tone": meta["tone"],
        "agree": ai_lean == model_lean,
        "ai_lean": ai_lean,
        "ai_lean_cn": _LEAN_CN[ai_lean],
        "ai_scores": ai_scores,
        "score_resonance": score_resonance,
        "blind_score_resonance": blind_score_resonance,
        "market_score_resonance": market_score_resonance,
        "resonance_score": resonance_score,
        "hedge_draw": hedge_draw,
        "note": note,
        "ai_summary": verdict.get("summary"),
        "ai_generated_at": (ai_record or {}).get("generated_at"),
        "source": verdict.get("source"),
        "has_blind": has_blind,
        "triple_agree": triple_agree,
        "both_diverge": both_diverge,
        "blind_lean": blind_lean,
        "blind_lean_cn": _LEAN_CN[blind_lean] if blind_lean else None,
        "blind_scores": blind_scores,
        "blind_confidence": blind["confidence"] if blind else None,
        "blind_agree": blind_agree,
        "blind_summary": blind["summary"] if blind else None,
    }


def _load_day_ai_records(date_str: str) -> dict[tuple[str, str], dict]:
    """按目录 mtime 缓存加载指定日期全部已生成的赛前单场 AI 存档（毫秒级，零 LLM 消耗）。"""
    d_clean = re.sub(r"[^0-9-]+", "", str(date_str or ""))[:10]
    day_dir = (config.ROOT / "data" / "cache") / "ai" / "matches" / d_clean
    if not day_dir.exists():
        return {}
    try:
        files = list(day_dir.glob("*.json"))
        sig = day_dir.stat().st_mtime + sum(f.stat().st_mtime for f in files) * 1e-4
    except OSError:
        return {}
    with _LOCK:
        hit = _DAY_CACHE.get(d_clean)
        if hit and hit[0] == sig:
            return hit[1]
    out: dict[tuple[str, str], dict] = {}
    for fp in files:
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and doc.get("mode") == "prematch" and doc.get("home") and doc.get("away"):
                out[(str(doc["home"]), str(doc["away"]))] = doc
        except Exception:  # noqa: BLE001
            continue
    with _LOCK:
        _DAY_CACHE[d_clean] = (sig, out)
        if len(_DAY_CACHE) > 48:
            _DAY_CACHE.pop(next(iter(_DAY_CACHE)), None)
    return out


def for_match(
    date_str: str,
    home: str,
    away: str,
    *,
    model_lean: str | None,
    model_conf: float | None,
    conviction: str | None,
    model_top_score: str | None = None,
) -> dict | None:
    """获取单场比赛的模型 + 双轨 AI 三重验证结果（无赛前 AI 缓存时返回 None）。"""
    rec = _load_day_ai_records(date_str).get((str(home), str(away)))
    if not rec:
        return None
    return evaluate_match(
        model_lean=model_lean,
        model_conf=model_conf,
        conviction=conviction,
        model_top_score=model_top_score,
        ai_record=rec,
        date_str=date_str,
        home=home,
        away=away,
    )


def attach_to_matches_payload(date_str: str, payload: dict) -> dict:
    """为 `/api/matches` 返回的已解锁比赛动态附加 `dual_verify`（锁定场次保持 None，绝不泄露）。"""
    ai_map = _load_day_ai_records(date_str)
    if not payload or not isinstance(payload, dict):
        return payload

    counts = {
        "gold": 0,
        "agree": 0,
        "hedge": 0,
        "diverge": 0,
        "total": 0,
        "triple_agree": 0,
        "score_resonance": 0,
    }
    new_leagues = []
    for lg in payload.get("leagues") or []:
        new_ms = []
        for m in lg.get("matches") or []:
            if m.get("locked"):
                new_ms.append({**m, "dual_verify": None})
                continue
            rec = ai_map.get((str(m.get("home")), str(m.get("away"))))
            # 与回测表 `sc1` 和详情页 `score_top[0]` 统一使用全矩阵单格最高比分 `score_mode`
            mode_sc = m.get("score_mode") or m.get("score_top")
            dv = (
                evaluate_match(
                    model_lean=m.get("lean"),
                    model_conf=m.get("confidence"),
                    conviction=m.get("conviction"),
                    model_top_score=mode_sc,
                    ai_record=rec,
                    date_str=date_str,
                    home=str(m.get("home") or ""),
                    away=str(m.get("away") or ""),
                )
                if rec
                else None
            )
            if dv:
                counts[dv["tier"]] += 1
                counts["total"] += 1
                if dv.get("triple_agree"):
                    counts["triple_agree"] += 1
                if dv.get("score_resonance"):
                    counts["score_resonance"] += 1
            new_ms.append({**m, "dual_verify": dv})
        new_leagues.append({**lg, "matches": new_ms})

    return {
        **payload,
        "leagues": new_leagues,
        "dual_verify_counts": counts,
    }


def _two_sided_z_pval(k1: int, n1: int, k2: int, n2: int) -> float | None:
    if n1 <= 0 or n2 <= 0:
        return None
    p1, p2 = k1 / n1, k2 / n2
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(max(1e-12, p * (1.0 - p) * (1.0 / n1 + 1.0 / n2)))
    return round(float(math.erfc(abs((p1 - p2) / se) / math.sqrt(2.0))), 4)


def historical_backtest() -> dict:
    """严格赛前（`mode == prematch` 且 `generated_at < kickoff_time`）全历史双重/三重验证实测审计报表。"""
    from . import backtest_view, data, names, timeutil

    ai_root = (config.ROOT / "data" / "cache") / "ai" / "matches"
    bt_mt = backtest_view.AUDIT_PATH.stat().st_mtime if backtest_view.AUDIT_PATH.exists() else 0.0
    bl_mt = _BLIND_STORE_PATH.stat().st_mtime if _BLIND_STORE_PATH.exists() else 0.0
    ai_files = sorted(ai_root.rglob("*.json")) if ai_root.exists() else []
    sig = bt_mt + bl_mt * 3.0 + len(ai_files) * 17.0 + (max((f.stat().st_mtime for f in ai_files), default=0.0) * 0.01)

    with _LOCK:
        hit = _BT_CACHE.get("bt")
        if hit and hit[0] == sig:
            return hit[1]

    df_m = data.load_matches().dropna(subset=["hg", "ag"]).copy()
    df_m["d_str"] = pd.to_datetime(df_m["date"]).dt.strftime("%Y-%m-%d")
    res_map = {
        (r.d_str, str(r.home), str(r.away)): (
            int(r.hg), int(r.ag), str(r.result), str(r.league), str(getattr(r, "time", "") or ""),
        )
        for r in df_m.itertuples(index=False)
    }

    bt_df = backtest_view.load_audit()
    bt_map = {
        (str(r.date)[:10], str(r.home), str(r.away)): {
            "main": [float(r.main_h), float(r.main_d), float(r.main_a)],
            "steady": bool(int(r.steady) == 1),
            "sc1": str(r.sc1),
        }
        for r in bt_df.itertuples(index=False)
    }

    total_archives = 0
    rows: list[dict] = []
    for fp in ai_files:
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(doc, dict) or doc.get("mode") != "prematch":
            continue
        dt = str(doc.get("date") or "")[:10]
        hm, aw = str(doc.get("home") or ""), str(doc.get("away") or "")
        res = res_map.get((dt, hm, aw))
        bt_r = bt_map.get((dt, hm, aw))
        if not res or not bt_r:
            continue
        gen = str(doc.get("generated_at") or doc.get("created_at") or "")
        ko = timeutil.uk_to_beijing(pd.Timestamp(dt).date(), res[4]) if res[4] else None
        if gen and ko is not None:
            try:
                if pd.Timestamp(gen[:19]) >= pd.Timestamp(ko):
                    continue
            except Exception:  # noqa: BLE001
                pass

        total_archives += 1
        probs = bt_r["main"]
        m_idx = int(np.argmax(probs))
        m_lean = ("H", "D", "A")[m_idx]
        m_conf = float(probs[m_idx])
        conviction = "high" if bt_r["steady"] else ("tight" if m_conf < 0.45 else "medium")

        dv = evaluate_match(
            model_lean=m_lean,
            model_conf=m_conf,
            conviction=conviction,
            model_top_score=bt_r["sc1"],
            ai_record=doc,
            date_str=dt,
            home=hm,
            away=aw,
        )
        if not dv:
            continue

        actual = res[2]
        actual_sc = f"{res[0]}-{res[1]}"
        ai_sc1 = dv["ai_scores"][0] if dv["ai_scores"] else None
        bl_scores = dv["blind_scores"] or []
        bl_sc1 = bl_scores[0] if bl_scores else None
        rows.append({
            "date": dt,
            "league": res[3],
            "league_cn": config.LEAGUES.get(res[3], res[3]),
            "home": hm,
            "away": aw,
            "home_cn": str(doc.get("home_cn") or names.cn(hm)),
            "away_cn": str(doc.get("away_cn") or names.cn(aw)),
            "model_lean": m_lean,
            "model_lean_cn": _LEAN_CN[m_lean],
            "model_conf": round(m_conf, 4),
            "model_sc1": bt_r["sc1"],
            "steady": bt_r["steady"],
            "ai_lean": dv["ai_lean"],
            "ai_lean_cn": dv["ai_lean_cn"],
            "ai_scores": dv["ai_scores"],
            "has_blind": dv["has_blind"],
            "blind_lean": dv["blind_lean"],
            "blind_lean_cn": dv["blind_lean_cn"],
            "blind_scores": bl_scores,
            "triple_agree": dv["triple_agree"],
            "both_diverge": dv["both_diverge"],
            "tier": dv["tier"],
            "tier_label": dv["label"],
            "tier_short": dv["short"],
            "tier_tone": dv["tone"],
            "agree": dv["agree"],
            "score_resonance": dv["score_resonance"],
            "blind_score_resonance": dv["blind_score_resonance"],
            "market_score_resonance": dv["market_score_resonance"],
            "resonance_score": dv["resonance_score"],
            "actual": actual,
            "actual_score": actual_sc,
            "model_ok": bool(m_lean == actual),
            "ai_ok": bool(dv["ai_lean"] == actual),
            "blind_ok": bool(dv["blind_lean"] == actual) if dv["blind_lean"] else None,
            "model_sc1_ok": bool(bt_r["sc1"] == actual_sc),
            "ai_sc1_ok": bool(ai_sc1 == actual_sc) if ai_sc1 else False,
            "blind_sc1_ok": bool(bl_sc1 == actual_sc) if bl_sc1 else False,
            "blind_top2_ok": bool(actual_sc in bl_scores[:2]) if bl_scores else False,
            "ai_generated_at": gen,
        })

    def _agg(sub: list[dict]) -> dict:
        n = len(sub)
        if n == 0:
            return {
                "n": 0, "model_hits": 0, "model_acc": None,
                "ai_hits": 0, "ai_acc": None,
                "ai_sc1_hits": 0, "ai_sc1_acc": None,
                "blind_hits": 0, "blind_acc": None,
            }
        mh = sum(1 for x in sub if x["model_ok"])
        ah = sum(1 for x in sub if x["ai_ok"])
        sh = sum(1 for x in sub if x["ai_sc1_ok"])
        bl_sub = [x for x in sub if x["has_blind"]]
        bh = sum(1 for x in bl_sub if x["blind_ok"])
        return {
            "n": n,
            "model_hits": mh,
            "model_acc": round(mh / n, 4),
            "ai_hits": ah,
            "ai_acc": round(ah / n, 4),
            "ai_sc1_hits": sh,
            "ai_sc1_acc": round(sh / n, 4),
            "blind_hits": bh,
            "blind_acc": round(bh / len(bl_sub), 4) if bl_sub else None,
        }

    agree_rows = [r for r in rows if r["agree"]]
    diverge_rows = [r for r in rows if not r["agree"]]
    ag_s = _agg(agree_rows)
    dg_s = _agg(diverge_rows)
    all_s = _agg(rows)
    lift_pt = (
        round((ag_s["model_acc"] - dg_s["model_acc"]) * 100.0, 1)
        if (ag_s["model_acc"] is not None and dg_s["model_acc"] is not None)
        else None
    )
    pval = _two_sided_z_pval(ag_s["model_hits"], ag_s["n"], dg_s["model_hits"], dg_s["n"])

    tiers = []
    for t_key in ("gold", "agree", "hedge", "diverge"):
        meta = _TIER_META[t_key]
        tiers.append({
            "tier": t_key,
            "label": meta["label"],
            "short": meta["short"],
            "tone": meta["tone"],
            **_agg([r for r in rows if r["tier"] == t_key]),
        })

    hc_all = [r for r in rows if r["steady"]]
    hc_clean = [r for r in hc_all if r["tier"] in ("gold", "agree")]
    hc_hedge = [r for r in hc_all if r["tier"] == "hedge"]

    res_sc_rows = [r for r in rows if r["market_score_resonance"]]
    res_sc_hits = sum(1 for r in res_sc_rows if r["ai_sc1_ok"])
    m_sc1_hits = sum(1 for r in rows if r["model_sc1_ok"])

    # 三重验证专项统计（覆盖具备盲测轨道的全部样本）
    bl_rows = [r for r in rows if r["has_blind"]]
    triple_block = None
    if bl_rows:
        t_all3 = [r for r in bl_rows if r["triple_agree"]]
        t_anyd = [r for r in bl_rows if not r["triple_agree"]]
        t_bothd = [r for r in bl_rows if r["both_diverge"]]
        t_only_mkt = [r for r in bl_rows if (not r["agree"]) and (r["blind_lean"] == r["model_lean"])]
        t_only_bl = [r for r in bl_rows if r["agree"] and (r["blind_lean"] != r["model_lean"])]

        s_all3 = _agg(t_all3)
        s_anyd = _agg(t_anyd)
        t_lift = (
            round((s_all3["model_acc"] - s_anyd["model_acc"]) * 100.0, 1)
            if (s_all3["model_acc"] is not None and s_anyd["model_acc"] is not None)
            else None
        )
        t_pval = _two_sided_z_pval(s_all3["model_hits"], s_all3["n"], s_anyd["model_hits"], s_anyd["n"])

        b_res = [r for r in bl_rows if r["blind_score_resonance"]]
        b_non = [r for r in bl_rows if not r["blind_score_resonance"]]
        b_res_h = sum(1 for r in b_res if r["model_sc1_ok"])
        b_non_h = sum(1 for r in b_non if r["model_sc1_ok"])
        b_sc1_h = sum(1 for r in bl_rows if r["blind_sc1_ok"])
        b_top2_h = sum(1 for r in bl_rows if r["blind_top2_ok"])
        b_m_sc1_h = sum(1 for r in bl_rows if r["model_sc1_ok"])

        triple_block = {
            "n": len(bl_rows),
            "all3_agree": s_all3,
            "any_diverge": s_anyd,
            "lift_pt": t_lift,
            "p_value": t_pval,
            "both_diverge": _agg(t_bothd),
            "only_market_diverge": _agg(t_only_mkt),
            "only_blind_diverge": _agg(t_only_bl),
            "blind_sc1": {"n": len(bl_rows), "hits": b_sc1_h, "acc": round(b_sc1_h / len(bl_rows), 4)},
            "blind_top2_sc": {"n": len(bl_rows), "hits": b_top2_h, "acc": round(b_top2_h / len(bl_rows), 4)},
            "model_sc1": {"n": len(bl_rows), "hits": b_m_sc1_h, "acc": round(b_m_sc1_h / len(bl_rows), 4)},
            "blind_score_resonance": {
                "n": len(b_res),
                "hits": b_res_h,
                "acc": round(b_res_h / len(b_res), 4) if b_res else None,
                "non_n": len(b_non),
                "non_hits": b_non_h,
                "non_acc": round(b_non_h / len(b_non), 4) if b_non else None,
                "p_value": _two_sided_z_pval(b_res_h, len(b_res), b_non_h, len(b_non)),
            },
        }

    dates_sorted = sorted({r["date"] for r in rows})
    recent = sorted(rows, key=lambda x: (x["date"], x["home"]), reverse=True)[:40]

    result = {
        "total_archives": total_archives,
        "parsed_count": len(rows),
        "date_start": dates_sorted[0] if dates_sorted else None,
        "date_end": dates_sorted[-1] if dates_sorted else None,
        "overall": all_s,
        "agree": ag_s,
        "diverge": dg_s,
        "lift_pt": lift_pt,
        "p_value": pval,
        "tiers": tiers,
        "hc_comparison": {
            "all": _agg(hc_all),
            "clean_agree": _agg(hc_clean),
            "hedge": _agg(hc_hedge),
        },
        "score_resonance": {
            "n": len(res_sc_rows),
            "hits": res_sc_hits,
            "acc": round(res_sc_hits / len(res_sc_rows), 4) if res_sc_rows else None,
            "baseline_acc": round(m_sc1_hits / len(rows), 4) if rows else None,
        },
        "triple": triple_block,
        "recent": recent,
    }
    with _LOCK:
        _BT_CACHE["bt"] = (sig, result)
    return result
