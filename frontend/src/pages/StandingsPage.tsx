import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, USE_MOCK } from '../api/client'
import type { LeagueCode, StandingRow } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { formatSeason, parseForm } from '../lib/format'
import {
  cx,
  EmptyState,
  ErrorState,
  FormSquares,
  LEAGUE_META,
  Spinner,
  TeamAvatar,
} from '../components/ui'

const LEAGUES: { code: LeagueCode; label: string }[] = [
  { code: 'E0', label: '英超' },
  { code: 'D1', label: '德甲' },
  { code: 'SP1', label: '西甲' },
  { code: 'I1', label: '意甲' },
  { code: 'F1', label: '法甲' },
]

const SEASONS = ['2627', '2526', '2425', '2324', '2223', '2122', '2021', '1920', '1819', '1718', '1617', '1516']

function isLeagueCode(s: string | null): s is LeagueCode {
  return LEAGUES.some((l) => l.code === s)
}

function isSeasonCode(s: string | null): s is string {
  return s != null && /^\d{4}$/.test(s)
}

export function StandingsPage() {
  const [params, setParams] = useSearchParams()
  const raw = params.get('league')
  const league: LeagueCode = isLeagueCode(raw) ? raw : 'E0'
  const rawSeason = params.get('season')
  const season = !USE_MOCK && isSeasonCode(rawSeason) ? rawSeason : undefined

  const state = useAsync(() => api.standings(league, season ? { season } : {}), [league, season])

  const setLeague = (code: LeagueCode) => {
    const next: Record<string, string> = { league: code }
    if (season) next.season = season
    setParams(next)
  }

  const setSeason = (nextSeason: string) => {
    setParams({ league, season: nextSeason })
  }

  const activeSeason = season ?? (state.status === 'success' ? state.data.season : SEASONS[0])
  const seasonOptions = SEASONS.includes(activeSeason) ? SEASONS : [activeSeason, ...SEASONS]

  return (
    <div className="mx-auto max-w-5xl space-y-3 animate-(--animate-fade-in)">
      {/* 顶部联赛切换 + 赛季信息 */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-line/90 bg-white px-3 py-2.5 shadow-(--shadow-card) sm:gap-3 sm:px-3.5">
        <nav className="grid w-full grid-cols-5 gap-1 sm:flex sm:w-auto sm:flex-wrap sm:items-center sm:gap-1.5" aria-label="联赛切换">
          {LEAGUES.map((l) => {
            const active = league === l.code
            const meta = LEAGUE_META[l.code]
            return (
              <button
                key={l.code}
                type="button"
                onClick={() => setLeague(l.code)}
                className={cx(
                  'inline-flex items-center justify-center gap-1 rounded-lg border px-1.5 py-1.5 text-xs transition-all sm:gap-1.5 sm:px-3',
                  active
                    ? 'border-accent/35 bg-accent-soft font-semibold text-accent shadow-2xs'
                    : 'border-transparent text-ink-2 hover:bg-canvas hover:text-ink',
                )}
              >
                <span className={cx('h-1.5 w-1.5 shrink-0 rounded-full', meta ? meta.dot : 'bg-ink-3')} />
                <span className="truncate">{l.label}</span>
              </button>
            )
          })}
        </nav>

        <div className="flex items-center gap-2.5 text-[11px] text-ink-3 tabular">
          {USE_MOCK ? (
            state.status === 'success' && <span>{formatSeason(state.data.season)} 赛季</span>
          ) : (
            <select
              aria-label="选择赛季"
              value={activeSeason}
              onChange={(e) => setSeason(e.target.value)}
              className="h-7 rounded-lg border border-line bg-canvas px-2.5 text-xs font-medium text-ink outline-none transition-colors focus:border-accent"
            >
              {seasonOptions.map((s) => (
                <option key={s} value={s}>
                  {formatSeason(s)} 赛季
                </option>
              ))}
            </select>
          )}
          {state.status === 'success' && state.data.asof && <span>数据截至 {state.data.asof}</span>}
        </div>
      </div>

      {state.status === 'loading' && <Spinner label="加载积分榜…" />}
      {state.status === 'error' && <ErrorState error={state.error} onRetry={state.retry} />}
      {state.status === 'success' &&
        (state.data.rows.length === 0 ? (
          <div className="rounded-xl border border-line bg-white shadow-(--shadow-card)">
            <EmptyState>暂无该赛季积分榜数据</EmptyState>
          </div>
        ) : (
          <>
            <LeagueSummaryStrip rows={state.data.rows} />
            <StandingsTable rows={state.data.rows} />
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-1 text-[11px] text-ink-3">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-1.5 rounded-xs bg-home" />
                欧战/争冠区（前 4 名）
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-1.5 rounded-xs bg-rose-400" />
                降级区（末 3 名）
              </span>
              <span className="sm:ml-auto">近 5 场：左侧最早 · 点击球队查看主客战绩与阵容身价</span>
            </div>
          </>
        ))}
    </div>
  )
}

function LeagueSummaryStrip({ rows }: { rows: StandingRow[] }) {
  const stats = useMemo(() => {
    const leader = rows[0]
    const bestAttack = [...rows].sort((a, b) => b.gf - a.gf)[0]
    const bestDefense = [...rows].sort((a, b) => a.ga - b.ga)[0]
    const totalGoals = rows.reduce((s, r) => s + r.gf, 0)
    const totalMatches = rows.reduce((s, r) => s + r.played, 0) / 2
    const avgGoals = totalMatches > 0 ? (totalGoals / totalMatches).toFixed(2) : '—'
    return { leader, bestAttack, bestDefense, totalGoals, totalMatches: Math.round(totalMatches), avgGoals }
  }, [rows])

  return (
    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
      <div className="rounded-xl border border-line/90 bg-white px-3.5 py-2.5 shadow-(--shadow-card) tabular">
        <div className="text-[11px] text-ink-3">榜首领跑</div>
        <div className="mt-0.5 flex items-baseline justify-between gap-2">
          <span className="truncate text-sm font-bold text-ink">{stats.leader.team_cn}</span>
          <span className="text-xs font-bold text-accent">{stats.leader.points} 分</span>
        </div>
        <div className="mt-0.5 text-[10px] text-ink-3">
          {stats.leader.played} 轮 {stats.leader.won}胜{stats.leader.drawn}平{stats.leader.lost}负 · 场均 {stats.leader.ppg.toFixed(2)}
        </div>
      </div>

      <div className="rounded-xl border border-line/90 bg-white px-3.5 py-2.5 shadow-(--shadow-card) tabular">
        <div className="text-[11px] text-ink-3">最强进攻火力</div>
        <div className="mt-0.5 flex items-baseline justify-between gap-2">
          <span className="truncate text-sm font-bold text-ink">{stats.bestAttack.team_cn}</span>
          <span className="text-xs font-bold text-pos">{stats.bestAttack.gf} 球</span>
        </div>
        <div className="mt-0.5 text-[10px] text-ink-3">
          场均进 {(stats.bestAttack.gf / Math.max(1, stats.bestAttack.played)).toFixed(2)} 球
        </div>
      </div>

      <div className="rounded-xl border border-line/90 bg-white px-3.5 py-2.5 shadow-(--shadow-card) tabular">
        <div className="text-[11px] text-ink-3">最稳固防线</div>
        <div className="mt-0.5 flex items-baseline justify-between gap-2">
          <span className="truncate text-sm font-bold text-ink">{stats.bestDefense.team_cn}</span>
          <span className="text-xs font-bold text-emerald-700">仅失 {stats.bestDefense.ga} 球</span>
        </div>
        <div className="mt-0.5 text-[10px] text-ink-3">
          场均失 {(stats.bestDefense.ga / Math.max(1, stats.bestDefense.played)).toFixed(2)} 球
        </div>
      </div>

      <div className="rounded-xl border border-line/90 bg-white px-3.5 py-2.5 shadow-(--shadow-card) tabular">
        <div className="text-[11px] text-ink-3">联赛总进球 / 场均</div>
        <div className="mt-0.5 flex items-baseline justify-between gap-2">
          <span className="text-sm font-bold text-ink">{stats.avgGoals} 球/场</span>
          <span className="text-xs font-medium text-ink-2">共 {stats.totalGoals} 球</span>
        </div>
        <div className="mt-0.5 text-[10px] text-ink-3">累计已完赛 {stats.totalMatches} 场</div>
      </div>
    </div>
  )
}

function StandingsTable({ rows }: { rows: StandingRow[] }) {
  const total = rows.length
  const relegFrom = total > 6 ? total - 2 : total + 1
  const maxPts = Math.max(...rows.map((r) => r.points), 1)

  return (
    <section className="overflow-hidden rounded-xl border border-line/90 bg-white shadow-(--shadow-card)">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs tabular">
          <thead>
            <tr className="border-b border-line bg-canvas/60 text-[11px] font-medium text-ink-3 whitespace-nowrap">
              <th className="w-9 px-1.5 py-2.5 text-center font-medium sm:w-12 sm:px-3">排名</th>
              <th className="px-1.5 py-2.5 text-left font-medium sm:px-3">球队</th>
              <th className="w-8 px-1 py-2.5 text-right font-medium sm:w-12 sm:px-2">赛</th>
              <th className="hidden w-10 px-2 py-2.5 text-right font-medium sm:table-cell">胜</th>
              <th className="hidden w-10 px-2 py-2.5 text-right font-medium sm:table-cell">平</th>
              <th className="hidden w-10 px-2 py-2.5 text-right font-medium sm:table-cell">负</th>
              <th className="w-12 px-1 py-2.5 text-right font-medium sm:w-20 sm:px-2">进/失</th>
              <th className="w-10 px-1 py-2.5 text-right font-medium sm:w-16 sm:px-2">净胜</th>
              <th className="w-11 px-1.5 py-2.5 text-right font-medium sm:w-24 sm:px-2">积分</th>
              <th className="hidden w-14 px-2 py-2.5 text-right font-medium md:table-cell">场均</th>
              <th className="hidden w-32 px-3 py-2.5 text-right font-medium sm:table-cell">近 5 场</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const isTop4 = r.rank <= 4
              const isReleg = r.rank >= relegFrom
              const gdText = r.gd > 0 ? `+${r.gd}` : String(r.gd)
              const ptsPct = Math.max(4, Math.round((r.points / maxPts) * 100))

              return (
                <tr
                  key={r.team}
                  className={cx(
                    'border-b border-line-soft last:border-b-0 transition-colors',
                    isTop4
                      ? 'bg-accent-soft/20 hover:bg-accent-soft/45'
                      : isReleg
                        ? 'bg-rose-50/40 hover:bg-rose-50/75'
                        : 'hover:bg-canvas/70',
                  )}
                >
                  <td
                    className={cx(
                      'border-l-3 px-1.5 py-2 text-center font-semibold sm:px-3',
                      isTop4
                        ? 'border-l-home text-home'
                        : isReleg
                          ? 'border-l-rose-400 text-rose-600'
                          : 'border-l-transparent text-ink-3',
                    )}
                  >
                    <span
                      className={cx(
                        'inline-flex h-5 w-5 items-center justify-center rounded-md text-[11px]',
                        r.rank === 1
                          ? 'bg-home text-white font-bold shadow-2xs'
                          : isTop4
                            ? 'bg-accent-soft text-home'
                            : isReleg
                              ? 'bg-rose-100/80 text-rose-700'
                              : '',
                      )}
                    >
                      {r.rank}
                    </span>
                  </td>
                  <td className="px-1.5 py-2 whitespace-nowrap sm:px-3">
                    <div className="flex items-center gap-1.5 sm:gap-2">
                      <TeamAvatar name={r.team} cn={r.team_cn} size="xs" />
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <Link
                            to={`/team/${encodeURIComponent(r.team)}`}
                            className="block max-w-[7.5rem] truncate font-semibold text-ink hover:text-accent sm:max-w-none"
                          >
                            {r.team_cn}
                          </Link>
                          <span className="hidden text-[11px] text-ink-3 sm:inline">{r.team}</span>
                        </div>
                        {/* 移动端：在队名下方以 5 枚色点呈现近 5 场走势，避免表格横向溢出 */}
                        {r.form && (
                          <div className="mt-1 flex items-center gap-1 sm:hidden" aria-label={`近5场走势 ${r.form}`}>
                            {parseForm(r.form).slice(-5).map((res, i) => (
                              <span
                                key={i}
                                className={cx(
                                  'h-1.5 w-2.5 rounded-full',
                                  res === 'W'
                                    ? 'bg-emerald-500'
                                    : res === 'L'
                                      ? 'bg-rose-400'
                                      : 'bg-slate-300',
                                )}
                              />
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </td>
                  <td className="px-1 py-2 text-right text-ink-2 sm:px-2">{r.played}</td>
                  <td className="hidden px-2 py-2 text-right text-ink-2 sm:table-cell">{r.won}</td>
                  <td className="hidden px-2 py-2 text-right text-ink-2 sm:table-cell">{r.drawn}</td>
                  <td className="hidden px-2 py-2 text-right text-ink-2 sm:table-cell">{r.lost}</td>
                  <td className="px-1 py-2 text-right text-ink-2 sm:px-2">
                    {r.gf}/{r.ga}
                  </td>
                  <td
                    className={cx(
                      'px-1 py-2 text-right font-medium sm:px-2',
                      r.gd > 0 ? 'text-pos' : r.gd < 0 ? 'text-neg' : 'text-ink-3',
                    )}
                  >
                    {gdText}
                  </td>
                  <td className="px-1.5 py-2 text-right sm:px-2">
                    <div className="flex flex-col items-end gap-1">
                      <span className="font-bold text-ink">{r.points}</span>
                      <span className="hidden h-1 w-14 overflow-hidden rounded-full bg-line-soft sm:block">
                        <span
                          className={cx(
                            'block h-full rounded-full',
                            isTop4 ? 'bg-home' : isReleg ? 'bg-rose-400' : 'bg-ink-3/55',
                          )}
                          style={{ width: `${ptsPct}%` }}
                        />
                      </span>
                    </div>
                  </td>
                  <td className="hidden px-2 py-2 text-right text-ink-3 md:table-cell">{r.ppg.toFixed(2)}</td>
                  <td className="hidden px-3 py-2 text-right sm:table-cell">
                    <FormSquares form={r.form} size="sm" />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}
