import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { api } from '../api/client'
import type { RecentMatch, SquadPlayer, TeamResponse, VenueRecord } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { formatEuro, formatSeason } from '../lib/format'
import {
  Card,
  cx,
  EmptyState,
  ErrorState,
  FormSquares,
  LeagueBadge,
  Spinner,
  Tag,
  TeamAvatar,
} from '../components/ui'

export function TeamPage() {
  const { name } = useParams()
  const [params] = useSearchParams()
  const date = params.get('date') ?? undefined

  const state = useAsync(() => (name ? api.team(name, date) : null), [name, date])

  if (state.status === 'loading' || state.status === 'idle') {
    return <Spinner label="加载球队资料…" />
  }
  if (state.status === 'error') {
    return <ErrorState error={state.error} onRetry={state.retry} />
  }

  return <TeamView t={state.data} />
}

function TeamView({ t }: { t: TeamResponse }) {
  const navigate = useNavigate()
  const totalPlayed = t.home.played + t.away.played
  const totalWon = t.home.won + t.away.won
  const totalDrawn = t.home.drawn + t.away.drawn
  const totalLost = t.home.lost + t.away.lost
  const totalGf = t.home.gf + t.away.gf
  const totalGa = t.home.ga + t.away.ga
  const totalGd = totalGf - totalGa
  const totalPts = totalWon * 3 + totalDrawn
  const totalPpg = totalPlayed > 0 ? totalPts / totalPlayed : 0

  return (
    <div className="mx-auto max-w-5xl space-y-4 animate-(--animate-fade-in)">
      {/* 顶部返回导航条 */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-3">
        <button
          type="button"
          onClick={() => navigate(-1)}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-line bg-white px-2.5 py-1.5 text-xs font-medium text-ink-2 shadow-2xs hover:border-accent/40 hover:text-accent sm:py-1"
        >
          <span>← 返回上一页</span>
        </button>
        <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
          <Link to="/" className="hover:text-accent">
            赛事中心
          </Link>
          <span>/</span>
          <Link
            to={`/standings?league=${encodeURIComponent(t.league)}${t.season ? `&season=${encodeURIComponent(t.season)}` : ''}`}
            className="hover:text-accent"
          >
            {t.league_cn}积分榜
          </Link>
        </div>
      </div>

      {/* 顶部球队名片 */}
      <section className="overflow-hidden rounded-xl border border-line/90 bg-white p-3.5 shadow-(--shadow-card) sm:p-5">
        <div className="flex flex-col gap-3.5 md:flex-row md:items-center md:justify-between md:gap-4">
          <div className="flex min-w-0 items-start gap-3 sm:items-center sm:gap-4">
            <TeamAvatar name={t.team} cn={t.team_cn} size="lg" />

            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                <h1 className="text-base font-bold tracking-tight text-ink sm:text-lg">
                  {t.team_cn}
                </h1>
                <span className="truncate text-xs text-ink-3">{t.team}</span>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                <Link
                  to={`/standings?league=${encodeURIComponent(t.league)}${t.season ? `&season=${encodeURIComponent(t.season)}` : ''}`}
                  className="hover:opacity-85"
                >
                  <LeagueBadge
                    code={t.league}
                    name={t.rank != null ? `${t.league_cn} 第 ${t.rank} 名` : t.league_cn}
                  />
                </Link>
                <Tag>{formatSeason(t.season)} 赛季</Tag>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-3 tabular">
                <span>截至 {t.asof}</span>
                <span>
                  场均进 <b className="font-semibold text-ink-2">{t.scored.mean.toFixed(2)}</b> 球
                </span>
                <span>
                  单场最高 <b className="font-semibold text-ink-2">{t.scored.max}</b> 球
                </span>
                <span>
                  未破门 <b className="font-semibold text-ink-2">{t.scored.blank}</b> 场
                </span>
              </div>
            </div>
          </div>

          {t.season_form && (
            <div className="flex flex-col items-start gap-1.5 border-t border-line-soft pt-3 md:max-w-[260px] md:shrink-0 md:items-end md:border-t-0 md:pt-0">
              <span className="text-[11px] text-ink-3">赛季近期走势（左侧最早）</span>
              <FormSquares form={t.season_form} size="sm" />
            </div>
          )}
        </div>

        {/* 赛季总战绩指标栏 */}
        {totalPlayed > 0 && (
          <div className="mt-3.5 grid grid-cols-2 gap-2 border-t border-line-soft pt-3 sm:mt-4 sm:grid-cols-4 sm:gap-2.5 sm:pt-3.5 tabular">
            <div className="rounded-lg bg-canvas/65 px-2.5 py-2 sm:px-3">
              <div className="text-[11px] text-ink-3">赛季总积分</div>
              <div className="mt-0.5 text-[15px] font-bold text-accent sm:text-base">
                {totalPts} 分{' '}
                <span className="text-[11px] font-normal text-ink-3 sm:text-xs">
                  （{totalPlayed} 场）
                </span>
              </div>
            </div>
            <div className="rounded-lg bg-canvas/65 px-2.5 py-2 sm:px-3">
              <div className="text-[11px] text-ink-3">总胜 / 平 / 负</div>
              <div className="mt-0.5 text-[15px] font-bold text-ink sm:text-base">
                {totalWon} / {totalDrawn} / {totalLost}
              </div>
            </div>
            <div className="rounded-lg bg-canvas/65 px-2.5 py-2 sm:px-3">
              <div className="text-[11px] text-ink-3">总进 / 失球（净胜）</div>
              <div className="mt-0.5 text-[15px] font-bold text-ink sm:text-base">
                {totalGf} / {totalGa}{' '}
                <span
                  className={cx(
                    'text-[11px] sm:text-xs',
                    totalGd > 0 ? 'text-pos' : totalGd < 0 ? 'text-neg' : 'text-ink-3',
                  )}
                >
                  ({totalGd > 0 ? `+${totalGd}` : totalGd})
                </span>
              </div>
            </div>
            <div className="rounded-lg bg-canvas/65 px-2.5 py-2 sm:px-3">
              <div className="text-[11px] text-ink-3">赛季场均积分</div>
              <div className="mt-0.5 text-[15px] font-bold text-ink sm:text-base">
                {totalPpg.toFixed(2)} 分/场
              </div>
            </div>
          </div>
        )}
      </section>

      {/* 主场 / 客场战绩对比 */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <VenueCard title="主场战绩" rec={t.home} />
        <VenueCard title="客场战绩" rec={t.away} />
      </div>

      {/* 近 10 场 + 阵容 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.15fr_0.85fr]">
        <RecentCard recent={t.recent} />
        <SquadCard squad={t.squad} />
      </div>
    </div>
  )
}

function VenueCard({ title, rec }: { title: string; rec: VenueRecord }) {
  const gd = rec.gf - rec.ga
  const total = Math.max(1, rec.played)
  const wPct = (rec.won / total) * 100
  const dPct = (rec.drawn / total) * 100
  const lPct = (rec.lost / total) * 100

  return (
    <Card
      title={title}
      extra={
        <span className="tabular">
          场均 <b className="font-semibold text-ink">{rec.ppg.toFixed(2)}</b> 分
        </span>
      }
    >
      <div className="grid grid-cols-2 gap-2 text-xs tabular sm:grid-cols-4 sm:gap-3">
        <StatCell label="场次" value={String(rec.played)} />
        <StatCell label="胜 / 平 / 负" value={`${rec.won} / ${rec.drawn} / ${rec.lost}`} />
        <StatCell label="进 / 失球" value={`${rec.gf} / ${rec.ga}`} />
        <StatCell label="净胜球" value={gd > 0 ? `+${gd}` : String(gd)} />
      </div>
      <div className="mt-3 flex h-2 w-full gap-0.5 overflow-hidden rounded-full bg-line-soft" title="胜 / 平 / 负 占比">
        {wPct > 0 && <div className="h-full bg-emerald-500" style={{ width: `${wPct}%` }} />}
        {dPct > 0 && <div className="h-full bg-slate-300" style={{ width: `${dPct}%` }} />}
        {lPct > 0 && <div className="h-full bg-rose-400" style={{ width: `${lPct}%` }} />}
      </div>
    </Card>
  )
}

function StatCell({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-canvas/55 px-2.5 py-1.5 sm:rounded-none sm:bg-transparent sm:p-0">
      <div className="text-[11px] text-ink-3">{label}</div>
      <div className="mt-0.5 text-sm font-bold text-ink">{value}</div>
    </div>
  )
}

const RESULT_STYLE: Record<RecentMatch['result'], { text: string; cls: string }> = {
  W: { text: '胜', cls: 'bg-emerald-500 text-white' },
  D: { text: '平', cls: 'bg-slate-200 text-slate-700' },
  L: { text: '负', cls: 'bg-rose-500/90 text-white' },
}

function RecentCard({ recent }: { recent: RecentMatch[] }) {
  return (
    <Card title="近 10 场交战记录" extra={`${recent.length} 场`}>
      {recent.length === 0 ? (
        <EmptyState>暂无比赛记录</EmptyState>
      ) : (
        <>
          {/* 移动端：紧凑单行卡片列表，避免多列表格挤压折行 */}
          <ul className="-mx-3 divide-y divide-line-soft sm:hidden">
            {recent.map((m, idx) => {
              const res = RESULT_STYLE[m.result]
              const shortDate = m.date.length >= 10 ? m.date.slice(5) : m.date
              return (
                <li
                  key={`${m.date}-${m.opponent}-${idx}`}
                  className="flex items-center gap-2 px-3 py-2.5 text-xs tabular"
                >
                  <span className="w-10 shrink-0 text-[11px] text-ink-3">{shortDate}</span>
                  <Tag tone={m.venue === 'home' ? 'accent' : 'neutral'} className="shrink-0">
                    {m.venue === 'home' ? '主' : '客'}
                  </Tag>
                  <div className="flex min-w-0 flex-1 items-center gap-1.5">
                    <TeamAvatar name={m.opponent} cn={m.opponent_cn} size="xs" />
                    <Link
                      to={`/team/${encodeURIComponent(m.opponent)}`}
                      className="truncate font-medium text-ink hover:text-accent"
                    >
                      {m.opponent_cn}
                    </Link>
                  </div>
                  <span className="w-9 shrink-0 text-right font-semibold text-ink">{m.score}</span>
                  <span
                    className={cx(
                      'inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-[4px] text-[11px] font-semibold',
                      res.cls,
                    )}
                  >
                    {res.text}
                  </span>
                </li>
              )
            })}
          </ul>

          {/* 桌面端：完整五列表格 */}
          <div className="hidden overflow-x-auto sm:block">
            <table className="w-full border-collapse text-xs tabular">
              <thead>
                <tr className="border-b border-line-soft text-[11px] font-medium text-ink-3">
                  <th className="py-1.5 text-left font-medium">日期</th>
                  <th className="w-14 py-1.5 text-center font-medium">主客</th>
                  <th className="py-1.5 text-left font-medium">对手</th>
                  <th className="w-16 py-1.5 text-center font-medium">比分</th>
                  <th className="w-12 py-1.5 text-right font-medium">赛果</th>
                </tr>
              </thead>
              <tbody>
                {recent.map((m, idx) => {
                  const res = RESULT_STYLE[m.result]
                  return (
                    <tr
                      key={`${m.date}-${m.opponent}-${idx}`}
                      className="border-b border-line-soft last:border-b-0 hover:bg-canvas/65"
                    >
                      <td className="whitespace-nowrap py-2 text-ink-3">{m.date}</td>
                      <td className="py-2 text-center">
                        <Tag tone={m.venue === 'home' ? 'accent' : 'neutral'}>
                          {m.venue === 'home' ? '主' : '客'}
                        </Tag>
                      </td>
                      <td className="py-2">
                        <div className="flex items-center gap-1.5">
                          <TeamAvatar name={m.opponent} cn={m.opponent_cn} size="xs" />
                          <Link
                            to={`/team/${encodeURIComponent(m.opponent)}`}
                            className="font-medium text-ink hover:text-accent"
                          >
                            {m.opponent_cn}
                          </Link>
                        </div>
                      </td>
                      <td className="whitespace-nowrap py-2 text-center font-semibold text-ink">
                        {m.score}
                      </td>
                      <td className="py-2 text-right">
                        <span
                          className={cx(
                            'inline-flex h-5 w-5 items-center justify-center rounded-[4px] text-[11px] font-semibold',
                            res.cls,
                          )}
                        >
                          {res.text}
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Card>
  )
}

function SquadCard({ squad }: { squad: TeamResponse['squad'] }) {
  if (!squad) {
    return (
      <Card title="主力阵容与身价">
        <EmptyState>暂无阵容数据</EmptyState>
      </Card>
    )
  }

  const players: SquadPlayer[] = [...squad.players].sort((a, b) => {
    const sa = a.is_starter === false ? 0 : 1
    const sb = b.is_starter === false ? 0 : 1
    if (sb !== sa) return sb - sa
    return b.value - a.value
  })
  const maxVal = players.length > 0 ? Math.max(...players.map((p) => p.value), 1) : 1
  const startersCount = players.filter((p) => p.is_starter !== false).length

  return (
    <Card
      title="主力阵容与球员身价"
      extra={
        <span className="tabular text-[11px]">
          全队 <b className="font-semibold text-ink">{formatEuro(squad.total_value)}</b>
          {squad.squad_size ? ` · ${squad.squad_size}人` : ''}
          {squad.updated_at && (
            <span className="hidden sm:inline"> · {squad.updated_at}</span>
          )}
        </span>
      }
    >
      {players.length === 0 ? (
        <EmptyState>暂无阵容数据</EmptyState>
      ) : (
        <div className="space-y-2.5">
          {((squad.starters_value != null && squad.starters_value > 0) || squad.updated_at) && (
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-lg bg-canvas/65 px-2.5 py-1.5 text-[11px] text-ink-3 tabular">
              {squad.starters_value != null && squad.starters_value > 0 ? (
                <span>
                  常规主力 {startersCount} 人身价{' '}
                  <b className="font-semibold text-ink">{formatEuro(squad.starters_value)}</b>
                </span>
              ) : (
                <span>全队球员身价分布</span>
              )}
              {squad.updated_at && (
                <span className="text-[10px] text-ink-3 sm:hidden">更新 {squad.updated_at}</span>
              )}
            </div>
          )}
          <ul className="space-y-3 lg:max-h-[480px] lg:overflow-y-auto lg:pr-1">
            {players.map((p, idx) => {
              const isRot = p.is_starter === false
              return (
                <li key={`${p.player}-${idx}`} className="space-y-1">
                  <div className="flex items-center gap-1.5 text-xs">
                    <span className="w-4 shrink-0 text-[11px] text-ink-3 tabular">{idx + 1}</span>
                    {p.position && (
                      <span
                        className={cx(
                          'inline-flex w-9 shrink-0 justify-center rounded px-1 py-0.5 text-[10px] font-medium sm:w-11',
                          isRot ? 'bg-slate-100 text-ink-3' : 'bg-canvas text-ink-2',
                        )}
                      >
                        {p.position}
                      </span>
                    )}
                    <div className="flex min-w-0 flex-1 items-baseline gap-1.5">
                      <span className="truncate font-medium text-ink" title={p.player}>
                        {p.player_cn || p.player}
                      </span>
                      <span className="hidden truncate text-[11px] text-ink-3 sm:inline">
                        {p.player}
                      </span>
                    </div>
                    {p.is_starter !== undefined && (
                      <Tag tone={isRot ? 'neutral' : 'accent'} className="hidden sm:inline-flex">
                        {isRot ? '轮换' : '主力'}
                      </Tag>
                    )}
                    {p.starts > 0 && (
                      <span className="hidden shrink-0 text-[11px] text-ink-3 tabular sm:inline">
                        首发 {p.starts}
                      </span>
                    )}
                    <span className="shrink-0 text-right font-semibold text-ink tabular sm:w-16">
                      {formatEuro(p.value)}
                    </span>
                  </div>
                  {/* 移动端副信息行：主力/轮换 + 首发次数 + 英文名，避免挤压中文姓名 */}
                  <div className="flex items-center gap-1.5 pl-5.5 text-[10px] text-ink-3 tabular sm:hidden">
                    {p.is_starter !== undefined && (
                      <span
                        className={cx(
                          'shrink-0 rounded px-1 py-px font-medium',
                          isRot
                            ? 'bg-line-soft text-ink-3'
                            : 'bg-accent-soft text-accent',
                        )}
                      >
                        {isRot ? '轮换' : '主力'}
                      </span>
                    )}
                    {p.starts > 0 && <span className="shrink-0">首发 {p.starts} 场</span>}
                    {p.player_cn && p.player && p.player_cn !== p.player && (
                      <span className="min-w-0 truncate text-ink-3/80">{p.player}</span>
                    )}
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-line-soft">
                    <div
                      className={cx(
                        'h-full rounded-full',
                        isRot ? 'bg-slate-300' : 'bg-accent/75',
                      )}
                      style={{ width: `${(p.value / maxVal) * 100}%` }}
                    />
                  </div>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </Card>
  )
}
