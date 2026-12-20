import { useState } from 'react'
import { Link } from 'react-router'
import { api } from '../../api/client'
import type {
  Form5,
  H2h,
  Injury,
  MatchEventItem,
  MatchEvents,
  MatchInfo,
  MatchItem,
  MatchStats,
  SquadValue,
  TeamSquad,
} from '../../api/types'
import { useAsync } from '../../hooks/useAsync'
import { formatEuro, pct } from '../../lib/format'
import { Card, cx, ErrorState, FormSquares, Spinner, Tag, TeamAvatar } from '../ui'
import { LineupShockCard, ScheduleFatigueCard } from './ContextCards'
import { ExtIntelCard } from './ExtIntelCard'
import { PitchLineupCard } from './PitchLineupCard'

export function InfoTab({ match }: { match: MatchItem }) {
  // 按需触发：只在点开「阵容伤停」Tab 时请求；未开赛场次不盲目拉技术统计以节省额度
  const state = useAsync(
    () =>
      api.info(match.date, match.home, match.away, {
        stats: Boolean(match.result || match.stale),
        lineups: true,
      }),
    [match.date, match.home, match.away, Boolean(match.result || match.stale)],
    { autoRefresh: false },
  )

  if (state.status === 'loading' || state.status === 'idle') {
    return <Spinner label="加载阵容与伤停信息…" />
  }
  if (state.status === 'error') {
    return <ErrorState error={state.error} onRetry={state.retry} />
  }

  return <InfoView info={state.data} />
}

function InfoView({ info }: { info: MatchInfo }) {
  const hasFormOrValue = Boolean(
    (info.form5 && (info.form5.home || info.form5.away)) || info.squad_value,
  )
  const hasRegulars = Boolean(info.regulars && (info.regulars.home || info.regulars.away))

  return (
    <div className="space-y-3 animate-(--animate-fade-in)">
      {info.events && info.events.items.length > 0 && (
        <MatchEventsCard
          events={info.events}
          home={info.home}
          away={info.away}
          homeCn={info.home_cn}
          awayCn={info.away_cn}
        />
      )}

      {info.stats && info.stats.rows.length > 0 && (
        <StatsCard stats={info.stats} homeCn={info.home_cn} awayCn={info.away_cn} />
      )}

      {info.lineup_shock && (
        <LineupShockCard shock={info.lineup_shock} homeCn={info.home_cn} awayCn={info.away_cn} />
      )}

      {info.lineups && info.lineups.teams.length > 0 && (
        <PitchLineupCard lineups={info.lineups} homeCn={info.home_cn} awayCn={info.away_cn} />
      )}

      {info.schedule && (
        <ScheduleFatigueCard schedule={info.schedule} homeCn={info.home_cn} awayCn={info.away_cn} />
      )}

      {info.ext_intel && (
        <ExtIntelCard intel={info.ext_intel} homeCn={info.home_cn} awayCn={info.away_cn} />
      )}

      {hasFormOrValue && (
        <FormAndValueCard
          home={info.home}
          away={info.away}
          homeCn={info.home_cn}
          awayCn={info.away_cn}
          form5={info.form5 ?? null}
          squadValue={info.squad_value ?? null}
        />
      )}

      <InjuriesCard
        injuries={info.injuries}
        home={info.home}
        away={info.away}
        homeCn={info.home_cn}
        awayCn={info.away_cn}
      />

      {hasRegulars && info.regulars && (
        <RegularsCompareCard
          home={info.home}
          away={info.away}
          homeCn={info.home_cn}
          awayCn={info.away_cn}
          homeSquad={info.regulars.home}
          awaySquad={info.regulars.away}
          homeInjuries={info.injuries.home}
          awayInjuries={info.injuries.away}
        />
      )}

      {info.h2h && info.h2h.meetings > 0 && <H2hCard h2h={info.h2h} homeCn={info.home_cn} />}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 近期战绩与阵容身价（从核心预测移入阵容伤停）                          */
/* ------------------------------------------------------------------ */

function FormAndValueCard({
  home,
  away,
  homeCn,
  awayCn,
  form5,
  squadValue,
}: {
  home: string
  away: string
  homeCn: string
  awayCn: string
  form5: Form5 | null
  squadValue: SquadValue | null
}) {
  const totalVal = squadValue ? squadValue.home + squadValue.away : 0
  const homeShare = totalVal > 0 && squadValue ? (squadValue.home / totalVal) * 100 : 50
  const mult =
    squadValue && squadValue.home > 0 && squadValue.away > 0
      ? squadValue.home >= squadValue.away
        ? { side: 'home' as const, x: squadValue.home / squadValue.away }
        : { side: 'away' as const, x: squadValue.away / squadValue.home }
      : null

  return (
    <Card
      title="近期战绩与阵容身价"
      extra={
        <span className="tabular text-[11px] text-ink-3">
          {squadValue?.updated_at ? `身价更新 ${squadValue.updated_at}` : '左侧为最早场次'}
        </span>
      }
    >
      <div className="space-y-3">
        {form5 && (form5.home || form5.away) && (
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 sm:gap-4">
            <FormTeamRow team={home} label={homeCn} tag="主" form={form5.home} />
            <FormTeamRow team={away} label={awayCn} tag="客" form={form5.away} />
          </div>
        )}

        {squadValue && (
          <div className="space-y-1.5 border-t border-line-soft pt-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-ink-2">
                <span className="h-2 w-2 rounded-xs bg-home" />
                <span>{homeCn}</span>
                <b className="font-semibold text-ink tabular">{formatEuro(squadValue.home)}</b>
              </span>
              {mult && (
                <Tag tone={mult.x >= 1.35 ? 'accent' : 'neutral'}>
                  {mult.x < 1.1
                    ? '身价接近'
                    : `${mult.side === 'home' ? '主' : '客'}高 ${mult.x.toFixed(2)}×`}
                </Tag>
              )}
              <span className="inline-flex items-center gap-1.5 text-ink-2">
                <b className="font-semibold text-ink tabular">{formatEuro(squadValue.away)}</b>
                <span>{awayCn}</span>
                <span className="h-2 w-2 rounded-xs bg-slate-300" />
              </span>
            </div>
            <div className="flex h-1.5 w-full gap-px overflow-hidden rounded-full bg-line-soft">
              <div
                className="h-full bg-home transition-[width] duration-300"
                style={{ width: `${homeShare}%` }}
              />
              <div
                className="h-full bg-slate-300 transition-[width] duration-300"
                style={{ width: `${100 - homeShare}%` }}
              />
            </div>
          </div>
        )}
      </div>
    </Card>
  )
}

function FormTeamRow({
  team,
  label,
  tag,
  form,
}: {
  team: string
  label: string
  tag: '主' | '客'
  form: string
}) {
  return (
    <div className="flex items-center justify-between gap-2 rounded-lg bg-canvas/55 px-2.5 py-2">
      <Link
        to={`/team/${encodeURIComponent(team)}`}
        className="flex min-w-0 items-center gap-1.5 text-xs font-medium text-ink hover:text-accent"
      >
        <TeamAvatar name={team} cn={label} size="xs" />
        <span className="truncate">{label}</span>
        <span className="shrink-0 text-[10px] text-ink-3">({tag})</span>
      </Link>
      {form ? (
        <FormSquares form={form} size="sm" />
      ) : (
        <span className="text-[11px] text-ink-3">暂无</span>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 常规主力阵容与球员身价对比                                            */
/* ------------------------------------------------------------------ */

function RegularsCompareCard({
  home,
  away,
  homeCn,
  awayCn,
  homeSquad,
  awaySquad,
  homeInjuries,
  awayInjuries,
}: {
  home: string
  away: string
  homeCn: string
  awayCn: string
  homeSquad: TeamSquad | null
  awaySquad: TeamSquad | null
  homeInjuries: Injury[]
  awayInjuries: Injury[]
}) {
  const [showRotation, setShowRotation] = useState(false)
  const updatedAt = homeSquad?.updated_at || awaySquad?.updated_at
  const hasRotation = Boolean(
    (homeSquad?.players.some((p) => p.is_starter === false)) ||
      (awaySquad?.players.some((p) => p.is_starter === false)),
  )

  return (
    <Card
      title="常规主力阵容与身价"
      extra={
        <div className="flex items-center gap-2 text-[11px]">
          {updatedAt && <span className="tabular text-ink-3">更新 {updatedAt}</span>}
          {hasRotation && (
            <button
              type="button"
              onClick={() => setShowRotation((v) => !v)}
              className="rounded border border-line bg-white px-2 py-0.5 text-[11px] font-medium text-ink-2 hover:border-accent/40 hover:text-accent"
            >
              {showRotation ? '仅看主力11人' : '展开核心轮换'}
            </button>
          )}
        </div>
      }
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <RegularsColumn
          team={home}
          teamCn={homeCn}
          squad={homeSquad}
          injuries={homeInjuries}
          showRotation={showRotation}
        />
        <RegularsColumn
          team={away}
          teamCn={awayCn}
          squad={awaySquad}
          injuries={awayInjuries}
          showRotation={showRotation}
        />
      </div>
    </Card>
  )
}

function RegularsColumn({
  team,
  teamCn,
  squad,
  injuries,
  showRotation,
}: {
  team: string
  teamCn: string
  squad: TeamSquad | null
  injuries: Injury[]
  showRotation: boolean
}) {
  // 兜底映射（当后端尚未提供 injury_status 时按姓名兜底）
  const fallbackStatus = new Map<string, 'out' | 'doubt'>()
  for (const inj of injuries) {
    const st: 'out' | 'doubt' = inj.status === 'doubt' ? 'doubt' : 'out'
    const put = (k?: string | null) => {
      if (!k) return
      const key = k.trim().toLowerCase()
      if (!key) return
      if (fallbackStatus.get(key) !== 'out') fallbackStatus.set(key, st)
    }
    put(inj.player)
    put(inj.player_cn)
  }

  if (!squad || squad.players.length === 0) {
    return (
      <div>
        <div className="mb-2 flex items-center gap-1.5 border-b border-line-soft pb-1.5 text-xs font-medium text-ink-2">
          <TeamAvatar name={team} cn={teamCn} size="xs" />
          <span>{teamCn}</span>
        </div>
        <div className="py-3 text-xs text-ink-3">暂无常规阵容数据</div>
      </div>
    )
  }

  const starters = squad.players.filter((p) => p.is_starter !== false)
  const rotation = squad.players.filter((p) => p.is_starter === false)
  const visible = showRotation ? [...starters, ...rotation] : starters.slice(0, 11)
  const startersTotal =
    squad.starters_value ?? starters.reduce((acc, p) => acc + p.value, 0)

  return (
    <div>
      <div className="mb-2 flex items-center justify-between gap-2 border-b border-line-soft pb-1.5 text-xs">
        <Link
          to={`/team/${encodeURIComponent(team)}`}
          className="flex min-w-0 items-center gap-1.5 font-semibold text-ink hover:text-accent"
        >
          <TeamAvatar name={team} cn={teamCn} size="xs" />
          <span className="truncate">{teamCn}</span>
        </Link>
        <span className="shrink-0 text-[11px] text-ink-3 tabular">
          主力 <b className="font-semibold text-ink">{formatEuro(startersTotal)}</b>
        </span>
      </div>

      <ul className="space-y-1.5">
        {visible.map((p, idx) => {
          const injStatus =
            p.injury_status !== undefined
              ? p.injury_status
              : (fallbackStatus.get(p.player.trim().toLowerCase()) ??
                (p.player_cn ? fallbackStatus.get(p.player_cn.trim().toLowerCase()) : undefined) ??
                null)
          const isRot = p.is_starter === false
          return (
            <li
              key={`${p.player}-${idx}`}
              className={cx(
                'flex items-center justify-between gap-2 text-xs',
                isRot && 'opacity-80',
              )}
            >
              <div className="flex min-w-0 items-center gap-1.5">
                {p.position && (
                  <span
                    className={cx(
                      'inline-flex w-11 shrink-0 justify-center rounded px-1 py-0.5 text-[10px] font-medium',
                      isRot ? 'bg-slate-100 text-ink-3' : 'bg-canvas text-ink-2',
                    )}
                  >
                    {p.position}
                  </span>
                )}
                <span className="truncate text-ink" title={p.player}>
                  {p.player_cn || p.player}
                </span>
                {isRot && <Tag tone="neutral">轮换</Tag>}
                {injStatus === 'out' && <Tag tone="neg">缺阵</Tag>}
                {injStatus === 'doubt' && <Tag tone="amber">存疑</Tag>}
              </div>
              <span className="shrink-0 font-medium text-ink-2 tabular">
                {formatEuro(p.value)}
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 完赛关键事件时间轴（进球人/助攻/红黄牌/换人/VAR）                       */
/* ------------------------------------------------------------------ */

function eventBadge(kind: MatchEventItem['kind']) {
  switch (kind) {
    case 'goal':
      return { icon: '⚽', cls: 'bg-emerald-50 text-emerald-800 border-emerald-200' }
    case 'penalty':
      return { icon: '⚽', cls: 'bg-emerald-50 text-emerald-800 border-emerald-300' }
    case 'own_goal':
      return { icon: '⚽', cls: 'bg-red-50 text-red-700 border-red-200' }
    case 'missed_penalty':
      return { icon: '✖', cls: 'bg-amber-50 text-amber-800 border-amber-200' }
    case 'yellow':
      return { icon: '🟨', cls: 'bg-amber-50/70 text-amber-900 border-amber-200/80' }
    case 'red':
    case 'second_yellow':
      return { icon: '🟥', cls: 'bg-red-50 text-red-700 border-red-200' }
    case 'subst':
      return { icon: '⇄', cls: 'bg-slate-50 text-ink-2 border-line-soft' }
    case 'var':
      return { icon: 'VAR', cls: 'bg-indigo-50 text-indigo-700 border-indigo-200' }
    default:
      return { icon: '•', cls: 'bg-canvas text-ink-2 border-line-soft' }
  }
}

function EventCell({ ev, align }: { ev: MatchEventItem; align: 'left' | 'right' }) {
  const b = eventBadge(ev.kind)
  const isRight = align === 'right'

  if (ev.kind === 'subst') {
    return (
      <div
        className={cx(
          'inline-flex max-w-full flex-col gap-0.5 rounded-lg border px-2 py-1 text-[11px]',
          b.cls,
          isRight ? 'items-end text-right' : 'items-start text-left',
        )}
      >
        <div className="flex items-center gap-1 text-emerald-700">
          <span className="text-[10px]">↑</span>
          <span className="truncate font-medium" title={ev.assist || undefined}>
            {ev.assist_cn || ev.assist || '替补登场'}
          </span>
        </div>
        <div className="flex items-center gap-1 text-ink-3">
          <span className="text-[10px] text-red-500">↓</span>
          <span className="truncate" title={ev.player || undefined}>
            {ev.player_cn || ev.player}
          </span>
        </div>
      </div>
    )
  }

  return (
    <div
      className={cx(
        'inline-flex max-w-full flex-col gap-0.5 rounded-lg border px-2 py-1 text-[11px]',
        b.cls,
        isRight ? 'items-end text-right' : 'items-start text-left',
      )}
    >
      <div className={cx('flex items-center gap-1', isRight && 'flex-row-reverse')}>
        <span className={cx('shrink-0', ev.kind === 'var' ? 'font-mono text-[10px] font-bold' : 'text-xs')}>
          {b.icon}
        </span>
        <span className="truncate font-semibold text-ink" title={ev.player || undefined}>
          {ev.player_cn || ev.player || ev.label}
        </span>
        {(ev.kind === 'penalty' || ev.kind === 'own_goal' || ev.kind === 'missed_penalty' || ev.kind === 'second_yellow' || ev.kind === 'var') && (
          <span className="shrink-0 rounded bg-white/75 px-1 text-[10px] font-medium">
            {ev.label}
          </span>
        )}
      </div>
      {ev.assist_cn && (ev.kind === 'goal' || ev.kind === 'penalty') && (
        <span className="truncate text-[10px] text-ink-3" title={ev.assist || undefined}>
          助攻：{ev.assist_cn}
        </span>
      )}
    </div>
  )
}

function MatchEventsCard({
  events,
  home,
  away,
  homeCn,
  awayCn,
}: {
  events: MatchEvents
  home: string
  away: string
  homeCn: string
  awayCn: string
}) {
  const [mode, setMode] = useState<'key' | 'all'>(events.key_count > 0 ? 'key' : 'all')
  const visible = mode === 'key' ? events.items.filter((x) => x.is_key) : events.items
  const hasGoals = events.goals.home.length > 0 || events.goals.away.length > 0

  // 找到第一个下半场事件索引以插入「半场分隔线」
  const secondHalfIdx = visible.findIndex((x) => (x.elapsed ?? 0) > 45)
  const hasFirstHalf = visible.some((x) => (x.elapsed ?? 99) <= 45)

  return (
    <Card
      title="比赛事件与进球时间轴"
      extra={
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {events.halftime && (
            <Tag tone="neutral" className="tabular">
              半场 {events.halftime.home}-{events.halftime.away}
            </Tag>
          )}
          <div className="inline-flex rounded-md border border-line bg-canvas p-0.5 text-[10px]">
            <button
              type="button"
              onClick={() => setMode('key')}
              className={cx(
                'rounded px-1.5 py-0.5 transition-colors',
                mode === 'key' ? 'bg-white font-semibold text-ink shadow-2xs' : 'text-ink-3 hover:text-ink',
              )}
            >
              关键 ({events.key_count})
            </button>
            <button
              type="button"
              onClick={() => setMode('all')}
              className={cx(
                'rounded px-1.5 py-0.5 transition-colors',
                mode === 'all' ? 'bg-white font-semibold text-ink shadow-2xs' : 'text-ink-3 hover:text-ink',
              )}
            >
              全部 ({events.total})
            </button>
          </div>
        </div>
      }
    >
      {/* 顶部进球人速览 */}
      {hasGoals && (
        <div className="mb-3 grid grid-cols-2 gap-2 rounded-lg border border-emerald-200/70 bg-emerald-50/40 px-2.5 py-2 text-xs sm:gap-3 sm:px-3">
          <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold text-ink-2">
              <TeamAvatar name={home} cn={homeCn} size="xs" />
              <span className="truncate">{homeCn}</span>
            </div>
            {events.goals.home.length === 0 ? (
              <div className="text-[11px] text-ink-3">无进球</div>
            ) : (
              events.goals.home.map((g, i) => (
                <div key={i} className="flex flex-wrap items-baseline gap-1 text-[11px]">
                  <span>⚽</span>
                  <span className="font-mono text-[10px] font-semibold text-emerald-800 tabular">{g.minute}</span>
                  <span className="font-semibold text-ink" title={g.player}>{g.player_cn}</span>
                  {g.kind === 'penalty' && <span className="text-[10px] text-emerald-700">(点)</span>}
                  {g.kind === 'own_goal' && <span className="text-[10px] text-red-600">(乌龙)</span>}
                  {g.assist_cn && <span className="text-[10px] text-ink-3">助:{g.assist_cn}</span>}
                </div>
              ))
            )}
          </div>
          <div className="min-w-0 space-y-1 border-l border-emerald-200/60 pl-2 sm:pl-3">
            <div className="flex items-center justify-end gap-1.5 text-[11px] font-semibold text-ink-2">
              <span className="truncate">{awayCn}</span>
              <TeamAvatar name={away} cn={awayCn} size="xs" />
            </div>
            {events.goals.away.length === 0 ? (
              <div className="text-right text-[11px] text-ink-3">无进球</div>
            ) : (
              events.goals.away.map((g, i) => (
                <div key={i} className="flex flex-wrap items-baseline justify-end gap-1 text-[11px]">
                  {g.assist_cn && <span className="text-[10px] text-ink-3">助:{g.assist_cn}</span>}
                  {g.kind === 'penalty' && <span className="text-[10px] text-emerald-700">(点)</span>}
                  {g.kind === 'own_goal' && <span className="text-[10px] text-red-600">(乌龙)</span>}
                  <span className="font-semibold text-ink" title={g.player}>{g.player_cn}</span>
                  <span className="font-mono text-[10px] font-semibold text-emerald-800 tabular">{g.minute}</span>
                  <span>⚽</span>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* 左右分栏事件时间轴 */}
      {visible.length === 0 ? (
        <div className="py-3 text-center text-xs text-ink-3">
          本场无关键事件，可点击右上角「全部 ({events.total})」查看换人明细
        </div>
      ) : (
        <div className="relative space-y-2">
          <div className="pointer-events-none absolute inset-y-1 left-1/2 w-px -translate-x-1/2 bg-line-soft" />
          {visible.map((ev, idx) => (
            <div key={`${ev.minute}-${ev.side}-${ev.player}-${idx}`}>
              {hasFirstHalf && secondHalfIdx === idx && (
                <div className="relative z-10 my-2 flex items-center justify-center">
                  <span className="rounded-full border border-line bg-canvas px-2.5 py-0.5 text-[10px] font-medium text-ink-3 tabular">
                    半场休息{events.halftime ? ` · ${events.halftime.home} - ${events.halftime.away}` : ''}
                  </span>
                </div>
              )}
              <div className="relative z-10 grid grid-cols-[minmax(0,1fr)_2.5rem_minmax(0,1fr)] items-center gap-1.5 sm:grid-cols-[minmax(0,1fr)_3.2rem_minmax(0,1fr)] sm:gap-2">
                <div className="flex justify-end">
                  {ev.side === 'home' && <EventCell ev={ev} align="right" />}
                </div>
                <div className="flex justify-center">
                  <span className="inline-flex min-w-[2.2rem] justify-center rounded-full border border-line bg-white px-1 py-0.5 font-mono text-[10px] font-semibold text-ink-2 tabular sm:min-w-[2.6rem] sm:px-1.5">
                    {ev.minute || '—'}
                  </span>
                </div>
                <div className="flex justify-start">
                  {ev.side === 'away' && <EventCell ev={ev} align="left" />}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 底部汇总 */}
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-2 text-[10px] text-ink-3 tabular">
        <span>
          🟨 黄牌 {events.yellow_count} · 🟥 红牌 {events.red_count} · ⇄ 换人 {events.subst_count}
        </span>
        <span>左侧主队（{homeCn}）· 右侧客队（{awayCn}）</span>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 技术统计：左右分栏条形图（主队蓝、客队灰）                              */
/* ------------------------------------------------------------------ */

function StatsCard({ stats, homeCn, awayCn }: { stats: MatchStats; homeCn: string; awayCn: string }) {
  return (
    <Card
      title="技术统计"
      extra={
        <span className="inline-flex items-center gap-3 text-[11px]">
          {stats.halftime && (
            <span className="text-ink-3 tabular">半场 {stats.halftime.home}-{stats.halftime.away}</span>
          )}
          <span className="inline-flex items-center gap-1 text-ink-2">
            <span className="h-2 w-2 rounded-xs bg-home" />
            {homeCn}
          </span>
          <span className="inline-flex items-center gap-1 text-ink-3">
            <span className="h-2 w-2 rounded-xs bg-slate-300" />
            {awayCn}
          </span>
        </span>
      }
    >
      <ul className="space-y-2.5">
        {stats.rows.map((r) => {
          const share = Math.max(0, Math.min(1, r.share))
          const homePct = share * 100
          const awayPct = 100 - homePct
          const homeLead = share > 0.505
          const awayLead = share < 0.495
          return (
            <li key={r.label} className="space-y-1">
              <div className="grid grid-cols-[4rem_1fr_4rem] items-center text-xs">
                <span className={cx('tabular', homeLead ? 'font-semibold text-ink' : 'text-ink-2')}>
                  {r.home != null ? String(r.home) : '—'}
                </span>
                <span className="text-center text-[11px] text-ink-3">{r.label}</span>
                <span className={cx('text-right tabular', awayLead ? 'font-semibold text-ink' : 'text-ink-2')}>
                  {r.away != null ? String(r.away) : '—'}
                </span>
              </div>
              <div className="flex h-1.5 w-full gap-px overflow-hidden rounded-sm bg-line-soft">
                <div className="h-full bg-home transition-[width] duration-300" style={{ width: `${homePct}%` }} />
                <div className="h-full bg-slate-300 transition-[width] duration-300" style={{ width: `${awayPct}%` }} />
              </div>
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 伤停名单                                                             */
/* ------------------------------------------------------------------ */

const ROLE_META: Record<string, { label: string; tone: 'accent' | 'neutral' }> = {
  main: { label: '主力', tone: 'accent' },
  starter: { label: '主力', tone: 'accent' },
  rotation: { label: '轮换', tone: 'neutral' },
  sub: { label: '替补', tone: 'neutral' },
  bench: { label: '替补', tone: 'neutral' },
  unknown: { label: '未知', tone: 'neutral' },
}

function InjuriesCard({
  injuries,
  home,
  away,
  homeCn,
  awayCn,
}: {
  injuries: MatchInfo['injuries']
  home: string
  away: string
  homeCn: string
  awayCn: string
}) {
  const { home: homeList, away: awayList, penalty } = injuries
  const hasAny = homeList.length > 0 || awayList.length > 0
  const penParts = [
    penalty.home != null && penalty.home > 0 ? `主 -${pct(penalty.home)}` : null,
    penalty.away != null && penalty.away > 0 ? `客 -${pct(penalty.away)}` : null,
  ].filter(Boolean)

  return (
    <Card
      title="伤停名单"
      extra={penParts.length > 0 && <span className="tabular">影响：{penParts.join(' · ')}</span>}
    >
      {!hasAny ? (
        <div className="py-2 text-center text-xs text-ink-3">双方暂无伤停记录</div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <InjuryColumn team={home} title={homeCn} items={homeList} />
          <InjuryColumn team={away} title={awayCn} items={awayList} />
        </div>
      )}
    </Card>
  )
}

function InjuryColumn({ team, title, items }: { team: string; title: string; items: Injury[] }) {
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between border-b border-line-soft pb-1 text-xs font-medium text-ink-2">
        <span className="inline-flex min-w-0 items-center gap-1.5">
          <TeamAvatar name={team} cn={title} size="xs" />
          <span className="truncate">{title}</span>
        </span>
        <span className="shrink-0 text-[11px] font-normal text-ink-3 tabular">{items.length} 人</span>
      </div>
      {items.length === 0 ? (
        <div className="py-2 text-xs text-ink-3">暂无伤停</div>
      ) : (
        <ul className="space-y-1.5">
          {items.map((p) => {
            const role = p.role ? (ROLE_META[p.role] ?? { label: p.role, tone: 'neutral' as const }) : null
            return (
              <li key={p.player} className="flex items-center justify-between gap-2 text-xs">
                <div className="flex min-w-0 items-center gap-1.5">
                  <span className="truncate text-ink" title={p.player}>
                    {p.player_cn || p.player}
                  </span>
                  {role && <Tag tone={role.tone}>{role.label}</Tag>}
                  {p.status === 'doubt' ? <Tag tone="amber">存疑</Tag> : <Tag tone="neg">缺阵</Tag>}
                </div>
                {p.impact != null && (
                  <span className="shrink-0 tabular text-[11px] text-ink-3" title="对胜率的影响">
                    -{pct(p.impact)}
                  </span>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 历史交锋                                                             */
/* ------------------------------------------------------------------ */

function H2hCard({ h2h, homeCn }: { h2h: H2h; homeCn: string }) {
  return (
    <Card
      title="历史交锋"
      extra={
        <span className="tabular">
          近 {h2h.meetings} 次 · {homeCn} {h2h.record.home}胜 {h2h.record.draw}平 {h2h.record.away}负
        </span>
      }
    >
      <ul className="divide-y divide-line-soft text-xs">
        {h2h.games.map((g, idx) => (
          <li key={`${g.date}-${idx}`} className="grid grid-cols-[4.5rem_minmax(0,1fr)_2.6rem] items-center gap-1.5 py-1.5 first:pt-0 last:pb-0 sm:grid-cols-[5.5rem_minmax(0,1fr)_3rem] sm:gap-2">
            <span className="tabular text-[10px] text-ink-3 sm:text-[11px]">{g.date}</span>
            <span className="truncate text-ink-2">
              <span className={g.home === homeCn ? 'font-medium text-ink' : undefined}>{g.home}</span>{' '}
              <span className="text-ink-3">vs</span>{' '}
              <span className={g.away === homeCn ? 'font-medium text-ink' : undefined}>{g.away}</span>
            </span>
            <span className="text-right font-medium text-ink tabular">{g.score}</span>
          </li>
        ))}
      </ul>
    </Card>
  )
}
