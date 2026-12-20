import type { LineupShock, MatchScheduleContext, TeamLineupShock, TeamScheduleContext } from '../../api/types'
import { Card, cx, Tag } from '../ui'
import { TermBadge } from '../TermHelp'

export function ScheduleFatigueCard({
  schedule,
  homeCn,
  awayCn,
  onlyNotable = false,
}: {
  schedule: MatchScheduleContext
  homeCn: string
  awayCn: string
  onlyNotable?: boolean
}) {
  const hRest = schedule.home.rest_days
  const aRest = schedule.away.rest_days
  const restGap = hRest != null && aRest != null ? Math.abs(hRest - aRest) : 0
  const shortRest = (hRest != null && hRest <= 4) || (aRest != null && aRest <= 4)
  const notable = schedule.has_ucl || restGap >= 2 || shortRest

  if (onlyNotable && !notable) return null
  if (!schedule.has_ucl && hRest == null && aRest == null) return null

  return (
    <Card
      title="双线赛程与体能间隔"
      extra={
        schedule.has_ucl ? (
          <TermBadge term="ucl_fatigue">🏆 欧冠双线周期</TermBadge>
        ) : restGap >= 2 && hRest != null && aRest != null ? (
          <Tag tone="amber">
            {hRest > aRest ? `主队多休 ${restGap} 天` : `客队多休 ${restGap} 天`}
          </Tag>
        ) : (
          <span className="text-[11px] text-ink-3">综合联赛与欧冠赛程</span>
        )
      }
    >
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 sm:gap-3">
        <TeamScheduleBox
          label={homeCn}
          side="主"
          ctx={schedule.home}
          otherRest={aRest}
        />
        <TeamScheduleBox
          label={awayCn}
          side="客"
          ctx={schedule.away}
          otherRest={hRest}
        />
      </div>
    </Card>
  )
}

function TeamScheduleBox({
  label,
  side,
  ctx,
  otherRest,
}: {
  label: string
  side: '主' | '客'
  ctx: TeamScheduleContext
  otherRest: number | null
}) {
  const rest = ctx.rest_days
  const restAdv = rest != null && otherRest != null ? rest - otherRest : 0
  const isFatigued = (rest != null && rest <= 3) || ctx.level === 'high'

  return (
    <div
      className={cx(
        'rounded-lg border px-2.5 py-2 text-xs',
        ctx.level === 'high'
          ? 'border-indigo-200 bg-indigo-50/55'
          : ctx.level === 'medium'
            ? 'border-sky-200 bg-sky-50/45'
            : 'border-line-soft bg-canvas/45',
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex min-w-0 items-center gap-1.5 font-semibold text-ink">
          <span className="truncate">{label}</span>
          <span className="shrink-0 text-[10px] font-normal text-ink-3">({side})</span>
        </div>
        <div className="flex items-center gap-1 tabular">
          {rest != null && (
            <span
              className={cx(
                'rounded px-1.5 py-px text-[10px] font-semibold',
                isFatigued
                  ? 'bg-amber-100 text-amber-800'
                  : restAdv >= 2
                    ? 'bg-emerald-100 text-emerald-800'
                    : 'bg-white text-ink-2 ring-1 ring-line-soft',
              )}
              title="距离上一场正式比赛（联赛或欧冠）间隔天数"
            >
              休 {rest} 天
            </span>
          )}
          {ctx.tag && (
            <span className="rounded bg-indigo-100/90 px-1.5 py-px text-[10px] font-semibold text-indigo-800">
              🏆 {ctx.tag}
            </span>
          )}
        </div>
      </div>
      {ctx.note ? (
        <p className="mt-1.5 text-[11px] leading-relaxed text-ink-2">{ctx.note}</p>
      ) : (
        <p className="mt-1.5 text-[11px] text-ink-3">近期前后 4 天内无欧冠双线赛程</p>
      )}
    </div>
  )
}

export function LineupShockCard({
  shock,
  homeCn,
  awayCn,
}: {
  shock: LineupShock
  homeCn: string
  awayCn: string
}) {
  const isHeavy = Boolean(shock.heavy_side)
  const isMod = !isHeavy && shock.has_rotation

  return (
    <Card
      title="官方首发完整度与轮换评估"
      extra={
        isHeavy ? (
          <TermBadge term="lineup_rotation" tone="red" detail={shock.note}>
            🔄 大幅轮换预警
          </TermBadge>
        ) : isMod ? (
          <TermBadge term="lineup_rotation" tone="amber" detail={shock.note}>
            ⚠ 局部轮换
          </TermBadge>
        ) : (
          <Tag tone="emerald">✓ 主力框架完整</Tag>
        )
      }
    >
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 sm:gap-3">
        {shock.home && <TeamShockBox side="主" label={homeCn} data={shock.home} />}
        {shock.away && <TeamShockBox side="客" label={awayCn} data={shock.away} />}
      </div>

      {shock.note && (
        <div
          className={cx(
            'mt-2.5 rounded-lg border px-2.5 py-1.5 text-[11px] leading-relaxed',
            isHeavy
              ? 'border-rose-200 bg-rose-50/70 text-rose-800'
              : isMod
                ? 'border-amber-200 bg-amber-50/70 text-amber-900'
                : 'border-line-soft bg-canvas/45 text-ink-2',
          )}
        >
          {shock.note}
        </div>
      )}
    </Card>
  )
}

function TeamShockBox({
  side,
  label,
  data,
}: {
  side: '主' | '客'
  label: string
  data: TeamLineupShock
}) {
  const isHeavy = data.shock_level === 'heavy'
  const isMod = data.shock_level === 'moderate'
  const barPct =
    data.value_pct != null
      ? Math.max(5, Math.min(100, Math.round(data.value_pct * 100)))
      : Math.max(5, Math.min(100, Math.round((data.regulars_in_xi / Math.max(1, data.regular_total)) * 100)))

  return (
    <div
      className={cx(
        'rounded-lg border p-2.5 text-xs',
        isHeavy
          ? 'border-rose-200 bg-rose-50/45'
          : isMod
            ? 'border-amber-200 bg-amber-50/40'
            : 'border-line-soft bg-canvas/40',
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="truncate font-semibold text-ink">{label}</span>
          <span className="shrink-0 text-[10px] text-ink-3">({side})</span>
          {data.formation && (
            <span className="rounded bg-white px-1.5 py-px font-mono text-[10px] text-ink-3 ring-1 ring-line-soft">
              {data.formation}
            </span>
          )}
        </div>
        <span
          className={cx(
            'rounded px-1.5 py-px text-[10px] font-semibold',
            isHeavy
              ? 'bg-rose-100 text-rose-700'
              : isMod
                ? 'bg-amber-100 text-amber-800'
                : 'bg-emerald-100 text-emerald-700',
          )}
        >
          {isHeavy ? '大幅轮换' : isMod ? '局部轮换' : '常规主力'}
        </span>
      </div>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] tabular">
        <span className="text-ink-2">
          常规主力{' '}
          <b className="font-semibold text-ink">
            {data.regulars_in_xi}/{data.regular_total}
          </b>
          <span className="ml-1.5 text-ink-3">核心 {data.core_in_xi}/11</span>
        </span>
        {data.value_pct != null && (
          <span className="text-ink-2">
            核心身价完整度{' '}
            <b
              className={cx(
                'font-semibold',
                isHeavy ? 'text-rose-700' : isMod ? 'text-amber-800' : 'text-emerald-700',
              )}
            >
              {Math.round(data.value_pct * 100)}%
            </b>
          </span>
        )}
      </div>

      <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-line-soft">
        <div
          className={cx(
            'h-full rounded-full transition-all',
            isHeavy ? 'bg-rose-500' : isMod ? 'bg-amber-500' : 'bg-emerald-500',
          )}
          style={{ width: `${barPct}%` }}
        />
      </div>

      {data.missing_regulars.length > 0 && (
        <div className="mt-2">
          <div className="mb-1 text-[10px] text-ink-3">
            未首发的常规主力（{data.regulars_on_bench > 0 ? `含 ${data.regulars_on_bench} 人坐替补席` : '全部缺席首发'}）：
          </div>
          <div className="flex flex-wrap gap-1">
            {data.missing_regulars.map((p) => (
              <span
                key={p.player}
                className="inline-flex items-center gap-1 rounded bg-white px-1.5 py-0.5 text-[10px] text-ink-2 ring-1 ring-line-soft"
              >
                <span className="font-medium text-ink">{p.player_cn}</span>
                {p.value_m != null && <span className="text-ink-3 tabular">€{p.value_m}M</span>}
                <span
                  className={cx(
                    'rounded px-1 text-[9px] font-medium',
                    p.on_bench
                      ? 'bg-amber-50 text-amber-700'
                      : 'bg-rose-50 text-rose-700',
                  )}
                >
                  {p.on_bench ? '替补' : '缺阵'}
                </span>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
