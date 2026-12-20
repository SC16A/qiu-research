"""赔率走势 SVG：把初盘到当前价的变化画成折线图。

设计成独立 SVG 是为了两边都能用：
- 前端可以 <img src="/api/.../odds_curve.svg"> 直接显示，不用装图表库
- 也可以拿 `?format=json` 拿到原始点，自己用 Recharts 画
"""

from __future__ import annotations

from datetime import datetime

W, H = 560, 230
PAD_L, PAD_R, PAD_T, PAD_B = 46, 16, 34, 30

C_HOME = "#2563eb"
C_DRAW = "#94a3b8"
C_AWAY = "#f97316"


def _fmt_t(s: str) -> str:
    txt = str(s)
    try:
        return f"{datetime.fromisoformat(txt):%m-%d %H:%M}"
    except Exception:  # noqa: BLE001
        pass
    # "2026-11-08 初盘" 这类
    if len(txt) > 10 and txt[4] == "-" and txt[7] == "-":
        return txt[5:]
    return txt[-11:]


def odds_curve_svg(points: list[dict], title: str = "",
                   dark: bool = False) -> str:
    """points: [{"t": "2026-11-08 09:00", "h": 2.1, "d": 3.6, "a": 3.3}, ...]"""
    bg = "#0f172a" if dark else "#ffffff"
    fg = "#e2e8f0" if dark else "#0f172a"
    grid = "#1e293b" if dark else "#e5e7eb"
    muted = "#94a3b8" if dark else "#64748b"

    vals = [p[k] for p in points for k in ("h", "d", "a")
            if p.get(k) is not None]
    if not points or not vals:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" '
                f'height="60"><rect width="{W}" height="60" fill="{bg}"/>'
                f'<text x="12" y="34" font-size="13" fill="{muted}">'
                f'暂无赔率记录</text></svg>')

    lo, hi = min(vals), max(vals)
    span = max(hi - lo, 0.2)
    lo, hi = lo - span * 0.12, hi + span * 0.12

    iw = W - PAD_L - PAD_R
    ih = H - PAD_T - PAD_B
    n = len(points)

    def x(i: int) -> float:
        return PAD_L + (iw * i / (n - 1) if n > 1 else iw / 2)

    def y(v: float) -> float:
        return PAD_T + ih * (1 - (v - lo) / (hi - lo))

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}" font-family="-apple-system,Segoe UI,'
           f'Roboto,sans-serif">',
           f'<rect width="{W}" height="{H}" fill="{bg}" rx="8"/>']

    # 横向网格 + Y 轴刻度
    for i in range(4):
        v = lo + (hi - lo) * i / 3
        yy = y(v)
        out.append(f'<line x1="{PAD_L}" y1="{yy:.1f}" x2="{W - PAD_R}" '
                   f'y2="{yy:.1f}" stroke="{grid}" stroke-width="1"/>')
        out.append(f'<text x="{PAD_L - 6}" y="{yy + 4:.1f}" font-size="10" '
                   f'fill="{muted}" text-anchor="end">{v:.2f}</text>')

    # 三条折线
    for key, color, name in (("h", C_HOME, "主"), ("d", C_DRAW, "平"),
                             ("a", C_AWAY, "客")):
        pts = [(x(i), y(p[key])) for i, p in enumerate(points)
               if p.get(key) is not None]
        if not pts:
            continue
        path = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        out.append(f'<polyline points="{path}" fill="none" stroke="{color}" '
                   f'stroke-width="2" stroke-linejoin="round"/>')
        lx, ly = pts[-1]
        out.append(f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="3.5" '
                   f'fill="{color}"/>')

    # 图例（右上）
    last = points[-1]
    legend = [("主", last.get("h"), C_HOME), ("平", last.get("d"), C_DRAW),
              ("客", last.get("a"), C_AWAY)]
    lx = W - PAD_R
    for name, v, color in reversed(legend):
        txt = f"{name} {v:.2f}" if v is not None else name
        tw = 8 + len(txt) * 7
        out.append(f'<circle cx="{lx - tw + 4}" cy="{17}" r="3" fill="{color}"/>')
        out.append(f'<text x="{lx - tw + 12}" y="{21}" font-size="11" '
                   f'fill="{fg}">{txt}</text>')
        lx -= tw + 12

    # 标题与时间轴
    if title:
        out.append(f'<text x="{PAD_L}" y="{18}" font-size="12" fill="{fg}">'
                   f'{title}</text>')
    out.append(f'<text x="{PAD_L}" y="{H - 10}" font-size="10" fill="{muted}">'
               f'{_fmt_t(points[0]["t"])}</text>')
    out.append(f'<text x="{W - PAD_R}" y="{H - 10}" font-size="10" '
               f'fill="{muted}" text-anchor="end">'
               f'{_fmt_t(points[-1]["t"])}</text>')
    out.append(f'<text x="{W / 2}" y="{H - 10}" font-size="10" fill="{muted}" '
               f'text-anchor="middle">共 {n} 个记录点</text>')

    out.append("</svg>")
    return "".join(out)
