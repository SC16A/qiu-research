import type { MatchExtIntel, TeamXgProfile } from '../../api/types'
import { Card, cx, Tag } from '../ui'
import { TermBadge } from '../TermHelp'

export function ExtIntelCard({
  intel,
  homeCn,
  awayCn,
}: {
  intel: MatchExtIntel
  homeCn: string
  awayCn: string
}) {
  const ceH = intel.clubelo?.home ?? null
  const ceA = intel.clubelo?.away ?? null
  const eloDiff = intel.clubelo?.elo_diff ?? null

  return (
    <Card
      title="ClubElo 欧战战力 × xG 攻防六维透视"
      extra={
        <div className="flex flex-wrap items-center gap-1.5">
          <TermBadge term="clubelo" tone="accent">
            ClubElo
          </TermBadge>
          <TermBadge term="xg_regression" tone="emerald">
            xG 回归透视
          </TermBadge>
        </div>
      }
    >
      {/* 1. ClubElo 实时欧战战力对比条 */}
      {(ceH || ceA) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line-soft bg-canvas/55 px-3 py-2 text-xs tabular">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-600" />
            <span className="font-semibold text-ink">{homeCn}</span>
            <span className="font-mono font-bold text-emerald-700">
              {ceH?.elo != null ? ceH.elo.toFixed(0) : '—'}
            </span>
            {ceH?.rank != null && (
              <span className="rounded bg-emerald-50 px-1.5 py-px text-[10px] font-medium text-emerald-700 ring-1 ring-emerald-200/70">
                欧排 #{ceH.rank}
              </span>
            )}
          </div>

          {eloDiff != null && (
            <span
              className={cx(
                'rounded-full px-2 py-0.5 font-mono text-[11px] font-bold',
                eloDiff >= 40
                  ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                  : eloDiff <= -40
                    ? 'bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200'
                    : 'bg-canvas text-ink-2 ring-1 ring-line',
              )}
            >
              Elo 差 {eloDiff > 0 ? `+${eloDiff.toFixed(0)}` : eloDiff.toFixed(0)}
            </span>
          )}

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-block h-2 w-2 rounded-full bg-indigo-600" />
            <span className="font-semibold text-ink">{awayCn}</span>
            <span className="font-mono font-bold text-indigo-700">
              {ceA?.elo != null ? ceA.elo.toFixed(0) : '—'}
            </span>
            {ceA?.rank != null && (
              <span className="rounded bg-indigo-50 px-1.5 py-px text-[10px] font-medium text-indigo-700 ring-1 ring-indigo-200/70">
                欧排 #{ceA.rank}
              </span>
            )}
          </div>
        </div>
      )}

      {/* 2. 六维雷达图 + 双队近期 xG 临门/门将回归卡片 */}
      <div className="grid grid-cols-1 items-center gap-3 md:grid-cols-12">
        <div className="md:col-span-6">
          <HexRadarSvg axes={intel.axes} homeCn={homeCn} awayCn={awayCn} />
        </div>

        <div className="space-y-2.5 md:col-span-6">
          <TeamXgMiniCard teamCn={`${homeCn}（主）`} xg={intel.home_xg} tone="emerald" />
          <TeamXgMiniCard teamCn={`${awayCn}（客）`} xg={intel.away_xg} tone="indigo" />
          <p className="text-[10px] leading-relaxed text-ink-3">
            数据来源：ClubElo 实时欧战排名 + {intel.home_xg.xg_source_label}（严格赛前截断无未来泄露）。
          </p>
        </div>
      </div>
    </Card>
  )
}

function TeamXgMiniCard({
  teamCn,
  xg,
  tone,
}: {
  teamCn: string
  xg: TeamXgProfile
  tone: 'emerald' | 'indigo'
}) {
  const isKeeperHot = xg.keeper_delta5 >= 0.55
  const isFinishHot = xg.finish_delta5 >= 0.4
  const isUnlucky = xg.finish_delta5 <= -0.4

  const badgeTone = isKeeperHot || isFinishHot ? 'amber' : isUnlucky ? 'emerald' : 'neutral'
  const badgeText = isKeeperHot
    ? `门将超常（少丢 ${xg.keeper_delta5.toFixed(2)} 球/场，防回归）`
    : isFinishHot
      ? `终结偏热（超预期 +${xg.finish_delta5.toFixed(2)}，防回调）`
      : isUnlucky
        ? `射门欠运（低预期 ${xg.finish_delta5.toFixed(2)}，具反弹力）`
        : `近10场净 xGD ${xg.xgd10 >= 0 ? '+' : ''}${xg.xgd10.toFixed(2)}/场`

  return (
    <div
      className={cx(
        'rounded-lg border p-2.5 text-xs',
        tone === 'emerald'
          ? 'border-emerald-200/80 bg-emerald-50/30'
          : 'border-indigo-200/80 bg-indigo-50/30',
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span
          className={cx(
            'font-semibold',
            tone === 'emerald' ? 'text-emerald-800' : 'text-indigo-800',
          )}
        >
          {teamCn} · 近 {xg.n5} 场 xG 透视
        </span>
        <Tag tone={badgeTone}>{badgeText}</Tag>
      </div>
      <div className="mt-2 grid grid-cols-3 gap-2 text-center tabular">
        <div className="rounded bg-white/85 px-2 py-1 ring-1 ring-line-soft">
          <div className="text-[10px] text-ink-3">进攻 xG / 实际</div>
          <div className="font-mono text-xs font-bold text-ink">
            {xg.xg5.toFixed(2)} <span className="font-normal text-ink-3">/</span> {xg.gf5.toFixed(2)}
          </div>
        </div>
        <div className="rounded bg-white/85 px-2 py-1 ring-1 ring-line-soft">
          <div className="text-[10px] text-ink-3">防守 xGA / 实丢</div>
          <div className="font-mono text-xs font-bold text-ink">
            {xg.xga5.toFixed(2)} <span className="font-normal text-ink-3">/</span> {xg.ga5.toFixed(2)}
          </div>
        </div>
        <div className="rounded bg-white/85 px-2 py-1 ring-1 ring-line-soft">
          <div className="text-[10px] text-ink-3">近10场净 xGD</div>
          <div
            className={cx(
              'font-mono text-xs font-bold',
              xg.xgd10 > 0.15 ? 'text-emerald-700' : xg.xgd10 < -0.15 ? 'text-rose-600' : 'text-ink-2',
            )}
          >
            {xg.xgd10 >= 0 ? `+${xg.xgd10.toFixed(2)}` : xg.xgd10.toFixed(2)}
          </div>
        </div>
      </div>
    </div>
  )
}

function HexRadarSvg({
  axes,
  homeCn,
  awayCn,
}: {
  axes: MatchExtIntel['axes']
  homeCn: string
  awayCn: string
}) {
  const W = 380
  const H = 276
  const cx0 = W / 2
  const cy0 = 144
  const R = 82
  const n = axes.length
  const angles = axes.map((_, i) => -Math.PI / 2 + (2 * Math.PI * i) / n)

  const pt = (i: number, frac: number) => ({
    x: cx0 + Math.cos(angles[i]) * R * frac,
    y: cy0 + Math.sin(angles[i]) * R * frac,
  })
  const polyStr = (fracs: number[]) =>
    fracs
      .map((f, i) => {
        const p = pt(i, Math.max(0.08, Math.min(1, f)))
        return `${p.x.toFixed(1)},${p.y.toFixed(1)}`
      })
      .join(' ')

  const homeFracs = axes.map((a) => a.home_score / 100)
  const awayFracs = axes.map((a) => a.away_score / 100)

  return (
    <div className="rounded-lg border border-line-soft bg-canvas/35 px-1 py-2">
      <div className="mb-0.5 flex items-center justify-center gap-4 text-[11px] font-semibold">
        <span className="inline-flex items-center gap-1 text-emerald-700">
          <span className="h-2.5 w-2.5 rounded-xs bg-emerald-600" />
          {homeCn}（主）
        </span>
        <span className="inline-flex items-center gap-1 text-indigo-700">
          <span className="h-2.5 w-2.5 rounded-xs bg-indigo-600" />
          {awayCn}（客）
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mx-auto h-auto w-full max-w-[380px] select-none">
        {[1, 0.75, 0.5, 0.25].map((r, idx) => (
          <polygon
            key={r}
            points={polyStr(axes.map(() => r))}
            fill={idx % 2 === 0 ? '#f8fafc' : '#f1f5f9'}
            stroke="#cbd5e1"
            strokeWidth={r === 1 ? 1.2 : 0.8}
          />
        ))}
        {axes.map((_, i) => {
          const end = pt(i, 1)
          return (
            <line
              key={i}
              x1={cx0}
              y1={cy0}
              x2={end.x}
              y2={end.y}
              stroke="#cbd5e1"
              strokeWidth="0.8"
            />
          )
        })}

        {/* 客队多边形（靛蓝） */}
        <polygon
          points={polyStr(awayFracs)}
          fill="rgba(79, 70, 229, 0.18)"
          stroke="#4f46e5"
          strokeWidth="2"
        />
        {/* 主队多边形（翡翠绿） */}
        <polygon
          points={polyStr(homeFracs)}
          fill="rgba(16, 185, 129, 0.22)"
          stroke="#059669"
          strokeWidth="2"
        />

        {awayFracs.map((f, i) => {
          const p = pt(i, Math.max(0.08, Math.min(1, f)))
          return <circle key={`a-${i}`} cx={p.x} cy={p.y} r="3.2" fill="#4f46e5" stroke="#fff" strokeWidth="1" />
        })}
        {homeFracs.map((f, i) => {
          const p = pt(i, Math.max(0.08, Math.min(1, f)))
          return <circle key={`h-${i}`} cx={p.x} cy={p.y} r="3.2" fill="#059669" stroke="#fff" strokeWidth="1" />
        })}

        {/* 6 个顶点标签与真实数值 */}
        {axes.map((ax, i) => {
          const cosA = Math.cos(angles[i])
          const sinA = Math.sin(angles[i])
          const lx = cx0 + cosA * (R + 24)
          const ly = cy0 + sinA * (R + 22)
          const anchor = Math.abs(cosA) < 0.2 ? 'middle' : cosA > 0 ? 'start' : 'end'
          const dyTitle = sinA < -0.5 ? -8 : sinA > 0.5 ? 6 : -2
          return (
            <g key={ax.key}>
              <text
                x={lx}
                y={ly + dyTitle}
                textAnchor={anchor}
                className="fill-ink text-[10px] font-bold"
              >
                {ax.label}
              </text>
              <text
                x={lx}
                y={ly + dyTitle + 12}
                textAnchor={anchor}
                className="font-mono text-[9px] font-semibold"
              >
                <tspan fill="#059669">{ax.home_raw}</tspan>
                <tspan fill="#94a3b8"> / </tspan>
                <tspan fill="#4f46e5">{ax.away_raw}</tspan>
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
