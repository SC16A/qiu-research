import { useRef, useState, type MouseEvent } from 'react'
import { api, ApiError } from '../../api/client'
import type { MatchItem, Odds, OddsCurvePoint, OddsCurveResponse } from '../../api/types'
import { useAsync } from '../../hooks/useAsync'
import { Card } from '../ui'

const SVG_W = 520
const SVG_H = 176
const PAD_L = 42
const PAD_R = 14
const PAD_T = 14
const PAD_B = 26
const PLOT_W = SVG_W - PAD_L - PAD_R
const PLOT_H = SVG_H - PAD_T - PAD_B

const SERIES_META = [
  { key: 'h', short: '主', color: 'var(--color-home)', textClass: 'text-home', dotClass: 'bg-home' },
  { key: 'd', short: '平', color: 'var(--color-draw)', textClass: 'text-draw', dotClass: 'bg-draw' },
  { key: 'a', short: '客', color: 'var(--color-away)', textClass: 'text-away', dotClass: 'bg-away' },
] as const

function formatCurveTime(t: string): string {
  const txt = t.trim().replace(/初盘/g, '初始').replace(/终盘/g, '赛前终值')
  // "2026-11-08 21:30" 或 "2026-11-08 初始" -> 去掉年份更紧凑
  if (txt.length > 10 && txt[4] === '-' && txt[7] === '-') {
    return txt.slice(5)
  }
  return txt
}

function fmtOdd(v: number | null | undefined): string {
  return v != null ? v.toFixed(2) : '—'
}

/** 单场参考系数走势折线图（基于 /odds_curve.svg?fmt=json 数据交互绘制） */
export function OddsCurveCard({ match, odds }: { match: MatchItem; odds?: Odds | null }) {
  const canShowCurve = Boolean(odds && (odds.live || (odds.open && odds.close) || odds.books.length > 0))

  const state = useAsync<OddsCurveResponse>(
    () => (canShowCurve ? api.oddsCurve(match.date, match.home, match.away) : null),
    [match.date, match.home, match.away, canShowCurve],
  )

  if (!canShowCurve || state.status === 'idle') {
    return (
      <Card title="参考系数波动曲线">
        <div className="py-3 text-center text-xs text-ink-3">暂无可用于绘制波动曲线的快照数据</div>
      </Card>
    )
  }

  if (state.status === 'loading') {
    return (
      <Card title="参考系数波动曲线">
        <div className="h-36 animate-pulse rounded bg-canvas" />
      </Card>
    )
  }

  if (state.status === 'error') {
    if (state.error instanceof ApiError && state.error.status === 404) {
      return (
        <Card title="参考系数波动曲线">
          <div className="py-3 text-center text-xs text-ink-3">暂未采集到历史系数变化序列</div>
        </Card>
      )
    }
    return (
      <Card title="参考系数波动曲线">
        <div className="flex items-center justify-between py-2 text-xs text-ink-3">
          <span>暂无法加载波动曲线</span>
          <button
            type="button"
            onClick={state.retry}
            className="text-ink-2 underline-offset-2 hover:text-ink hover:underline"
          >
            重试
          </button>
        </div>
      </Card>
    )
  }

  const { kind, series } = state.data
  const hasValues = series.some((p) => p.h != null || p.d != null || p.a != null)
  if (series.length === 0 || !hasValues) {
    return (
      <Card title="参考系数波动曲线">
        <div className="py-3 text-center text-xs text-ink-3">暂未采集到有效系数点</div>
      </Card>
    )
  }

  const extra =
    kind === 'live'
      ? `实时追踪 · 共 ${series.length} 个采样点`
      : kind === 'open_close'
        ? '初始基准 → 赛前终值'
        : '当前参考快照'

  return (
    <Card title="参考系数波动曲线" extra={<span className="tabular">{extra}</span>}>
      <OddsCurveChart series={series} kind={kind} />
    </Card>
  )
}

function OddsCurveChart({ series, kind }: { series: OddsCurvePoint[]; kind: OddsCurveResponse['kind'] }) {
  const svgRef = useRef<SVGSVGElement>(null)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const values: number[] = []
  for (const pt of series) {
    for (const { key } of SERIES_META) {
      const v = pt[key]
      if (v != null) values.push(v)
    }
  }
  if (values.length === 0) return null

  const rawMin = Math.min(...values)
  const rawMax = Math.max(...values)
  const span = Math.max(rawMax - rawMin, 0.2)
  const lo = rawMin - span * 0.14
  const hi = rawMax + span * 0.14

  const n = series.length
  const xAt = (i: number) => PAD_L + (n > 1 ? (PLOT_W * i) / (n - 1) : PLOT_W / 2)
  const yAt = (v: number) => PAD_T + PLOT_H * (1 - (v - lo) / (hi - lo))

  const activeIdx = hoverIdx != null && hoverIdx < n ? hoverIdx : n - 1
  const activePoint = series[activeIdx]

  const handleMouseMove = (e: MouseEvent<SVGSVGElement>) => {
    const svg = svgRef.current
    if (!svg) return
    const rect = svg.getBoundingClientRect()
    if (rect.width <= 0) return
    const svgX = ((e.clientX - rect.left) / rect.width) * SVG_W
    if (n === 1) {
      setHoverIdx(0)
      return
    }
    const frac = Math.max(0, Math.min(1, (svgX - PAD_L) / PLOT_W))
    setHoverIdx(Math.round(frac * (n - 1)))
  }

  const ticks = [0, 1, 2, 3].map((i) => lo + ((hi - lo) * i) / 3)

  return (
    <div>
      {/* 顶部即时读数条（默认显示最新点，悬停时跟随对应时间点） */}
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs tabular">
        <span className="text-[11px] text-ink-3">
          {hoverIdx != null
            ? formatCurveTime(activePoint.t)
            : kind === 'live'
              ? `最新 ${formatCurveTime(activePoint.t)}`
              : formatCurveTime(activePoint.t)}
        </span>
        <div className="flex items-center gap-3">
          {SERIES_META.map(({ key, short, textClass, dotClass }) => (
            <span key={key} className="inline-flex items-center gap-1">
              <span className={`h-2 w-2 rounded-full ${dotClass}`} />
              <span className="text-ink-3">{short}</span>
              <span className={`font-medium ${textClass}`}>{fmtOdd(activePoint[key])}</span>
            </span>
          ))}
        </div>
      </div>

      <svg
        ref={svgRef}
        viewBox={`0 0 ${SVG_W} ${SVG_H}`}
        className="block w-full select-none overflow-visible"
        role="img"
        aria-label="参考系数波动折线图"
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setHoverIdx(null)}
      >
        {/* 横向网格与 Y 轴刻度 */}
        {ticks.map((v, i) => {
          const yy = yAt(v)
          return (
            <g key={i}>
              <line
                x1={PAD_L}
                y1={yy}
                x2={SVG_W - PAD_R}
                y2={yy}
                stroke="var(--color-line-soft)"
                strokeWidth={1}
              />
              <text
                x={PAD_L - 6}
                y={yy + 3.5}
                fontSize={10}
                fill="var(--color-ink-3)"
                textAnchor="end"
                className="tabular"
              >
                {v.toFixed(2)}
              </text>
            </g>
          )
        })}

        {/* 悬停准星竖线 */}
        {hoverIdx != null && n > 1 && (
          <line
            x1={xAt(activeIdx)}
            y1={PAD_T}
            x2={xAt(activeIdx)}
            y2={PAD_T + PLOT_H}
            stroke="var(--color-line)"
            strokeWidth={1}
            strokeDasharray="3 3"
          />
        )}

        {/* 主 / 平 / 客 三条折线（仅 1 个点时绘制横向基线参考，避免只剩三个孤立圆点） */}
        {SERIES_META.map(({ key, short, color }) => {
          const pts = series
            .map((p, i) => (p[key] != null ? { i, v: p[key]!, x: xAt(i), y: yAt(p[key]!) } : null))
            .filter((p): p is NonNullable<typeof p> => p !== null)
          if (pts.length === 0) return null

          const polyline = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
          const showAllDots = n <= 16

          return (
            <g key={key}>
              {pts.length === 1 && (
                <>
                  <line
                    x1={PAD_L}
                    y1={pts[0].y}
                    x2={SVG_W - PAD_R}
                    y2={pts[0].y}
                    stroke={color}
                    strokeWidth={1.75}
                    strokeDasharray="5 4"
                    strokeOpacity={0.75}
                  />
                  <text
                    x={SVG_W - PAD_R - 2}
                    y={Math.max(PAD_T + 10, pts[0].y - 5)}
                    fontSize={10}
                    fill={color}
                    textAnchor="end"
                    fontWeight={600}
                    className="tabular"
                  >
                    {short} {pts[0].v.toFixed(2)}
                  </text>
                </>
              )}
              {pts.length >= 2 && (
                <polyline
                  points={polyline}
                  fill="none"
                  stroke={color}
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              )}
              {pts.map((pt) => {
                const isActive = pt.i === activeIdx
                const isLast = pt.i === n - 1
                if (!showAllDots && !isActive && !isLast) return null
                return (
                  <circle
                    key={pt.i}
                    cx={pt.x}
                    cy={pt.y}
                    r={n === 1 ? 4 : isActive ? 4 : isLast ? 3 : 2}
                    fill={color}
                    stroke="#ffffff"
                    strokeWidth={isActive ? 1.5 : 1}
                  />
                )
              })}
            </g>
          )
        })}

        {/* X 轴时间标注 */}
        {n === 1 ? (
          <text
            x={PAD_L + PLOT_W / 2}
            y={SVG_H - 6}
            fontSize={10}
            fill="var(--color-ink-3)"
            textAnchor="middle"
            className="tabular"
          >
            {formatCurveTime(series[0].t)} · 仅 1 个快照（有新报价后将自动连成折线）
          </text>
        ) : (
          <>
            <text
              x={PAD_L}
              y={SVG_H - 6}
              fontSize={10}
              fill="var(--color-ink-3)"
              textAnchor="start"
              className="tabular"
            >
              {formatCurveTime(series[0].t)}
            </text>
            {n > 2 && (
              <text
                x={PAD_L + PLOT_W / 2}
                y={SVG_H - 6}
                fontSize={10}
                fill="var(--color-ink-3)"
                textAnchor="middle"
              >
                悬停曲线查看各时点
              </text>
            )}
            <text
              x={SVG_W - PAD_R}
              y={SVG_H - 6}
              fontSize={10}
              fill="var(--color-ink-3)"
              textAnchor="end"
              className="tabular"
            >
              {formatCurveTime(series[n - 1].t)}
            </text>
          </>
        )}
      </svg>
    </div>
  )
}
