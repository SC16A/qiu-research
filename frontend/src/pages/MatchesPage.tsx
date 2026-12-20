import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, DATA_EVENT, invalidateAiCache, MATCH_AI_EVENT, MOCK_DATE, USE_MOCK } from '../api/client'
import type { AiDailyBatchStatusResponse, JingcaiSaleMatch, LeagueGroup, MatchItem } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { formatAhLine, isValidISODate, LEAN_LABEL, matchCorrect, pct, shiftDate, todayISO } from '../lib/format'
import { useLicense } from '../lib/license'
import { Card, cx, DetailSkeleton, EmptyState, ErrorState, LeagueBadge, MatchListSkeleton, Tag, TeamAvatar } from '../components/ui'
import { MatchesToolbar, type Filters } from '../components/matches/MatchesToolbar'
import { MatchList, type MatchAiBadge } from '../components/matches/MatchList'
import { MatchDetail } from '../components/matches/MatchDetail'
import { DailyAiBrief } from '../components/matches/DailyAiBrief'

const DEFAULT_FILTERS: Filters = {
  league: null,
  minConf: 0,
  steadyOnly: false,
  dualOnly: false,
  alertsOnly: false,
  jingcaiOnly: false,
  verdict: 'all',
  query: '',
}

function matchFilter(f: Filters, jingcaiByKey: Map<string, JingcaiSaleMatch>) {
  const q = f.query.trim().toLowerCase()
  const filterByJingcai = f.jingcaiOnly && jingcaiByKey.size > 0
  return (m: MatchItem) => {
    if (f.league && m.league !== f.league) return false
    if (f.steadyOnly && m.conviction !== 'high') return false
    if (f.dualOnly && m.dual_verify?.tier !== 'gold' && m.dual_verify?.tier !== 'agree') return false
    if (f.minConf > 0 && (m.confidence == null || m.confidence < f.minConf)) return false
    if (f.alertsOnly && m.alerts.length === 0) return false
    if (filterByJingcai && !jingcaiByKey.has(`${m.home}::${m.away}`)) return false
    if (f.verdict !== 'all') {
      const v = matchCorrect(m)
      if (f.verdict === 'correct' && v !== true) return false
      if (f.verdict === 'wrong' && v !== false) return false
    }
    if (q) {
      const hay = [m.home, m.away, m.home_cn, m.away_cn, m.league_cn].join(' ').toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  }
}

export function MatchesPage() {
  const { status: license, openModal: openLicenseModal } = useLicense()
  const [params, setParams] = useSearchParams()
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS)

  const rawDate = params.get('date')
  const explicitDate = isValidISODate(rawDate) ? rawDate : null
  const selHome = params.get('home')
  const selAway = params.get('away')

  const daysState = useAsync(() => api.days(), [])
  const days = useMemo(
    () => (daysState.status === 'success' ? daysState.data.days.map((d) => d.date) : null),
    [daysState],
  )
  const serverToday = daysState.status === 'success' ? daysState.data.today : todayISO()
  // 默认落地日：优先今天，其次离今天最近的下一个即将开赛日（>= today），若无未来赛程再回退最近已完赛日
  const defaultMatchDay = useMemo(() => {
    if (!days || days.length === 0) return null
    return days.find((d) => d >= serverToday) ?? days[days.length - 1]
  }, [days, serverToday])

  let date: string | null = explicitDate
  if (!date) {
    if (daysState.status === 'success') {
      date = defaultMatchDay ?? serverToday
    } else if (daysState.status === 'error') {
      date = USE_MOCK ? MOCK_DATE : todayISO()
    } else {
      // 首屏不等待 /api/days 返回，乐观并发直接拉取今日赛程，消除串行瀑布延迟
      date = USE_MOCK ? MOCK_DATE : todayISO()
    }
  }

  const prevMatchDay = useMemo(() => {
    if (!days || !date) return null
    for (let i = days.length - 1; i >= 0; i -= 1) {
      if (days[i] < date) return days[i]
    }
    return null
  }, [days, date])

  const nextMatchDay = useMemo(() => {
    if (!days || !date) return null
    return days.find((d) => d > date) ?? null
  }, [days, date])

  const state = useAsync(() => (date ? api.matches(date) : null), [date])
  const jingcaiState = useAsync(() => api.jingcai(), [])

  // 严格校验响应日期与当前选中日期一致，切日期时先进入加载态再呈现，彻底杜绝日期与赛程错位
  const readyData = state.status === 'success' && date && state.data.date === date ? state.data : null
  const isDateLoading =
    !date ||
    state.status === 'loading' ||
    state.status === 'idle' ||
    (state.status === 'success' && state.data.date !== date)

  // 首屏并发预热当日简报与 AI 状态（未激活且访问今天/未来日期时跳过简报预热）
  useEffect(() => {
    if (!date || USE_MOCK) return
    void api.aiStatus().catch(() => {})
    if (license.active || date < serverToday) {
      void api.dailyAiCache(date).catch(() => {})
    }
  }, [date, license.active, serverToday])

  const [batchStatus, setBatchStatus] = useState<AiDailyBatchStatusResponse | null>(null)
  const prevCacheSigRef = useRef('')
  const batchReqIdRef = useRef(0)

  const loadBatchStatus = useCallback(
    async (notifyIfChanged: boolean) => {
      if (!date) return
      const reqId = ++batchReqIdRef.current
      const targetDate = date
      try {
        const res = await api.dailyAiBatchStatus(targetDate)
        if (reqId !== batchReqIdRef.current || res.date !== targetDate) return
        setBatchStatus(res)
        const sig = `${res.date}:${res.cached_count}:${res.stale_count}:${res.batch?.status ?? 'none'}:${res.batch?.succeeded ?? 0}`
        if (notifyIfChanged && prevCacheSigRef.current && prevCacheSigRef.current !== sig) {
          invalidateAiCache()
          window.dispatchEvent(new Event(MATCH_AI_EVENT))
        }
        prevCacheSigRef.current = sig
      } catch {
        // 批处理状态增强展示，网络抖动时不干扰列表主体
      }
    },
    [date],
  )

  useEffect(() => {
    batchReqIdRef.current += 1
    setBatchStatus(null)
    prevCacheSigRef.current = ''
    void loadBatchStatus(false)
  }, [loadBatchStatus])

  const activeBatchStatus = batchStatus && batchStatus.date === date ? batchStatus : null
  const batchRunState = activeBatchStatus?.batch?.status
  const isBatchActive =
    batchRunState === 'preparing' ||
    batchRunState === 'running' ||
    batchRunState === 'stopping'

  useEffect(() => {
    if (!isBatchActive) return
    const timer = window.setInterval(() => {
      void loadBatchStatus(true)
    }, 1200)
    return () => window.clearInterval(timer)
  }, [isBatchActive, loadBatchStatus])

  useEffect(() => {
    const onRefresh = () => {
      void loadBatchStatus(false)
    }
    window.addEventListener(DATA_EVENT, onRefresh)
    window.addEventListener(MATCH_AI_EVENT, onRefresh)
    return () => {
      window.removeEventListener(DATA_EVENT, onRefresh)
      window.removeEventListener(MATCH_AI_EVENT, onRefresh)
    }
  }, [loadBatchStatus])

  const aiMap = useMemo(() => {
    const map = new Map<string, MatchAiBadge>()
    if (!activeBatchStatus) return map
    for (const it of activeBatchStatus.items) {
      if (it.cached) {
        map.set(`${it.home}::${it.away}`, it.stale ? 'stale' : 'fresh')
      }
    }
    for (const a of activeBatchStatus.batch?.active_matches ?? []) {
      map.set(`${a.home}::${a.away}`, 'running')
    }
    return map
  }, [activeBatchStatus])

  const setDate = (d: string) => {
    setFilters((prev) => ({ ...prev, league: null, verdict: 'all' }))
    setParams({ date: d })
  }
  const select = useCallback(
    (m: MatchItem) => {
      if (m.locked) {
        openLicenseModal(`「${m.home_cn} vs ${m.away_cn}」需要登录后兑换一次性激活码解锁；未激活用户可免费查看历史比赛与当天最早一场比赛。`)
        return
      }
      if (date) setParams({ date, home: m.home, away: m.away })
      if (typeof window !== 'undefined' && window.innerWidth < 1024) {
        window.scrollTo({ top: 0, behavior: 'instant' })
      }
    },
    [date, setParams, openLicenseModal],
  )
  const clearSelection = useCallback(() => {
    if (date) setParams({ date })
    if (typeof window !== 'undefined' && window.innerWidth < 1024) {
      window.scrollTo({ top: 0, behavior: 'instant' })
    }
  }, [date, setParams])

  const matchedJingcaiByKey = useMemo(() => {
    const map = new Map<string, JingcaiSaleMatch>()
    if (!readyData || jingcaiState.status !== 'success' || !date) return map

    const jcData = jingcaiState.data
    const byTeamPair = new Map<string, JingcaiSaleMatch>()
    for (const item of jcData.matches) {
      if (item.matched && item.home && item.away) {
        byTeamPair.set(`${item.home}::${item.away}`, item)
      }
    }
    if (byTeamPair.size === 0) return map

    if (!jcData.date || date < shiftDate(jcData.date, -1) || date > shiftDate(jcData.date, 4)) return map

    for (const g of readyData.leagues) {
      for (const m of g.matches) {
        if (m.result) continue
        const hit = byTeamPair.get(`${m.home}::${m.away}`)
        if (hit) map.set(`${m.home}::${m.away}`, hit)
      }
    }
    return map
  }, [readyData, jingcaiState, date])

  const groups = useMemo(() => {
    if (!readyData) return []
    const pass = matchFilter(filters, matchedJingcaiByKey)
    return readyData.leagues
      .map((g) => ({ group: g, matches: g.matches.filter(pass) }))
      .filter((x) => x.matches.length > 0)
  }, [readyData, filters, matchedJingcaiByKey])

  const flatMatches = useMemo(() => groups.flatMap((g) => g.matches), [groups])

  const selected = useMemo(() => {
    if (!readyData || !selHome || !selAway) return null
    for (const g of readyData.leagues) {
      const m = g.matches.find((x) => x.home === selHome && x.away === selAway)
      if (m) return m
    }
    return null
  }, [readyData, selHome, selAway])

  const selectedIdx = useMemo(
    () =>
      selected
        ? flatMatches.findIndex((m) => m.home === selected.home && m.away === selected.away)
        : -1,
    [flatMatches, selected],
  )

  const prevMatch = selectedIdx > 0 ? flatMatches[selectedIdx - 1] : null
  const nextMatch =
    selectedIdx >= 0 && selectedIdx < flatMatches.length - 1 ? flatMatches[selectedIdx + 1] : null

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
      if (flatMatches.length === 0) return
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        const next = selectedIdx < 0 ? flatMatches[0] : flatMatches[Math.min(flatMatches.length - 1, selectedIdx + 1)]
        if (next) select(next)
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        const prev = selectedIdx <= 0 ? flatMatches[0] : flatMatches[selectedIdx - 1]
        if (prev) select(prev)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [flatMatches, selectedIdx, select])

  const leagueCounts = useMemo(
    () =>
      readyData
        ? readyData.leagues.map((g) => ({ code: g.code, name: g.name, count: g.count }))
        : [],
    [readyData],
  )

  const { finishedCount, evaluatedCount, correctCount, steadyCount, steadyEval, steadyCor } = useMemo(() => {
    if (!readyData) {
      return { finishedCount: 0, evaluatedCount: 0, correctCount: 0, steadyCount: 0, steadyEval: 0, steadyCor: 0 }
    }
    let fin = 0
    let ev = 0
    let cor = 0
    let st = 0
    let stEv = 0
    let stCor = 0
    for (const g of readyData.leagues) {
      for (const m of g.matches) {
        if (m.result != null) fin += 1
        const isSt = m.conviction === 'high'
        if (isSt) st += 1
        const v = matchCorrect(m)
        if (v !== null) {
          ev += 1
          if (v) cor += 1
          if (isSt) {
            stEv += 1
            if (v) stCor += 1
          }
        }
      }
    }
    return {
      finishedCount: fin,
      evaluatedCount: ev,
      correctCount: cor,
      steadyCount: st,
      steadyEval: stEv,
      steadyCor: stCor,
    }
  }, [readyData])

  const shown = groups.reduce((n, g) => n + g.matches.length, 0)

  return (
    <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-[54fr_46fr] lg:gap-4">
      {/* 左栏：工具栏 + 每日简报 + 清爽单轨赛程列表（移动端进入单场详情时隐藏列表，避免详情掉在 20 场比赛下面） */}
      <div className={cx('min-w-0 space-y-3', selected && 'hidden lg:block')}>
        <MatchesToolbar
          date={date ?? serverToday}
          today={serverToday}
          days={days}
          onDateChange={setDate}
          filters={filters}
          onFiltersChange={setFilters}
          leagueCounts={leagueCounts}
          jingcaiCount={matchedJingcaiByKey.size}
          aiCachedCount={activeBatchStatus?.cached_count ?? 0}
          dualCount={
            (readyData?.dual_verify_counts?.gold ?? 0) + (readyData?.dual_verify_counts?.agree ?? 0)
          }
          summary={
            readyData
              ? {
                  total: readyData.total,
                  steady: steadyCount,
                  alerts: readyData.alerts,
                  shown,
                  finished: finishedCount,
                  evaluated: evaluatedCount,
                  correct: correctCount,
                }
              : null
          }
        />

        {isDateLoading && <MatchListSkeleton rows={8} />}
        {!isDateLoading && state.status === 'error' && <ErrorState error={state.error} onRetry={state.retry} />}
        {readyData && readyData.leagues.length > 0 && date && (
          <DailyAiBrief
            date={date}
            total={readyData.total}
            alerts={readyData.alerts}
            jingcaiCount={matchedJingcaiByKey.size}
            batchStatus={activeBatchStatus}
            locked={Boolean(readyData.daily_overview_locked)}
          />
        )}
        {readyData &&
          (readyData.leagues.length === 0 ? (
            <div className="rounded-xl border border-line bg-white shadow-(--shadow-card)">
              <EmptyState>
                <div className="space-y-2.5">
                  <div className="text-sm font-medium text-ink-2">当日无五大联赛比赛</div>
                  {(nextMatchDay || prevMatchDay) && (
                    <div className="flex flex-wrap items-center justify-center gap-2">
                      {nextMatchDay && (
                        <button
                          type="button"
                          onClick={() => setDate(nextMatchDay)}
                          className="rounded-lg border border-accent/30 bg-accent-soft px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent hover:text-white"
                        >
                          前往下一比赛日（{nextMatchDay}）
                        </button>
                      )}
                      {prevMatchDay && (
                        <button
                          type="button"
                          onClick={() => setDate(prevMatchDay)}
                          className={
                            nextMatchDay
                              ? 'rounded-lg border border-line bg-canvas px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-white hover:text-ink'
                              : 'rounded-lg border border-accent/30 bg-accent-soft px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent hover:text-white'
                          }
                        >
                          {nextMatchDay ? `上一比赛日（${prevMatchDay}）` : `前往最近比赛日（${prevMatchDay}）`}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </EmptyState>
            </div>
          ) : groups.length === 0 ? (
            <div className="rounded-xl border border-line bg-white shadow-(--shadow-card)">
              <EmptyState>
                <div className="space-y-2">
                  <div>没有符合当前筛选条件的比赛</div>
                  <button
                    type="button"
                    onClick={() => setFilters(DEFAULT_FILTERS)}
                    className="rounded-lg border border-line bg-canvas px-3 py-1 text-xs text-ink-2 hover:bg-white hover:text-ink"
                  >
                    清空筛选条件
                  </button>
                </div>
              </EmptyState>
            </div>
          ) : (
            <MatchList
              groups={groups}
              selected={selected}
              onSelect={select}
              jingcaiMap={matchedJingcaiByKey.size > 0 ? matchedJingcaiByKey : null}
              aiMap={aiMap.size > 0 ? aiMap : null}
            />
          ))}
      </div>

      {/* 右栏：选中比赛详情 或 当日赛程精选与风控看板（未激活用户当日/未来显示激活解锁卡片） */}
      <div className="min-w-0">
        <div className="rounded-xl pr-0.5 lg:sticky lg:top-16 lg:max-h-[calc(100vh-5.5rem)] lg:overflow-y-auto">
          {isDateLoading ? (
            <DetailSkeleton />
          ) : selected ? (
            <MatchDetail
              key={`${date}/${selected.home}/${selected.away}`}
              match={selected}
              jingcai={matchedJingcaiByKey.get(`${selected.home}::${selected.away}`) ?? null}
              aiBadge={aiMap.get(`${selected.home}::${selected.away}`) ?? null}
              onPrev={prevMatch ? () => select(prevMatch) : null}
              onNext={nextMatch ? () => select(nextMatch) : null}
              onClose={clearSelection}
            />
          ) : readyData && readyData.leagues.length > 0 ? (
            <MatchdaySpotlight
              date={readyData.date}
              leagues={readyData.leagues}
              total={readyData.total}
              alerts={readyData.alerts}
              finishedCount={finishedCount}
              evaluatedCount={evaluatedCount}
              correctCount={correctCount}
              steadyCount={steadyCount}
              steadyEval={steadyEval}
              steadyCor={steadyCor}
              jingcaiMap={matchedJingcaiByKey}
              aiCachedCount={activeBatchStatus?.cached_count ?? 0}
              onSelect={select}
            />
          ) : (
            <div className="rounded-xl border border-dashed border-line bg-white/70 shadow-(--shadow-card)">
              <EmptyState>选择左侧一场比赛查看详情</EmptyState>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 右栏默认视图：当日高置信精选与市场因子看板（无任何旧算法冗余模块）      */
/* ------------------------------------------------------------------ */

function MatchdaySpotlight({
  date,
  leagues,
  total,
  alerts,
  finishedCount,
  evaluatedCount,
  correctCount,
  steadyCount,
  steadyEval,
  steadyCor,
  jingcaiMap,
  aiCachedCount,
  onSelect,
}: {
  date: string
  leagues: LeagueGroup[]
  total: number
  alerts: number
  finishedCount: number
  evaluatedCount: number
  correctCount: number
  steadyCount: number
  steadyEval: number
  steadyCor: number
  jingcaiMap: Map<string, JingcaiSaleMatch>
  aiCachedCount: number
  onSelect: (m: MatchItem) => void
}) {
  const allMatches = useMemo(() => leagues.flatMap((g) => g.matches), [leagues])

  // 1. 今日高置信样本精选（优先高置信，不足时按置信度补齐前 4 场）
  const steadyTop = useMemo(() => {
    return [...allMatches]
      .filter((m) => m.confidence != null)
      .sort((a, b) => {
        const aSt = a.conviction === 'high' ? 1 : 0
        const bSt = b.conviction === 'high' ? 1 : 0
        if (aSt !== bSt) return bSt - aSt
        return (b.confidence ?? 0) - (a.confidence ?? 0)
      })
      .slice(0, 6)
  }, [allMatches])

  // 2. 赛前阵容轮换与市场异动监控（大幅轮换 / 深升过热 / 方向分歧 / 临场异动 / 正向强化）
  const pnlWatchList = useMemo(() => {
    return [...allMatches]
      .filter(
        (m) =>
          m.alerts.length > 0 ||
          Boolean(m.lineup_heavy_side) ||
          m.pnl_signal === 'retail_trap' ||
          m.pnl_signal === 'sharp_shield' ||
          (m.move_signal != null && m.move_signal !== 'stable'),
      )
      .sort((a, b) => {
        const score = (x: MatchItem) =>
          (x.alerts.includes('lineup_rotation') ? 5 : 0) +
          (x.alerts.includes('hot_favorite') ? 4 : 0) +
          (x.lineup_heavy_side ? 3.5 : 0) +
          (x.pnl_signal === 'retail_trap' ? 3 : 0) +
          (x.alerts.includes('live_drift') || x.move_signal === 'drift' ? 2.5 : 0) +
          (x.move_signal === 'steam' || x.pnl_signal === 'sharp_shield' || x.move_signal === 'ah_retreat' ? 2 : 0)
        return score(b) - score(a)
      })
      .slice(0, 6)
  }, [allMatches])

  const jingcaiList = useMemo(() => {
    const out: { match: MatchItem; jc: JingcaiSaleMatch }[] = []
    for (const m of allMatches) {
      const jc = jingcaiMap.get(`${m.home}::${m.away}`)
      if (jc) out.push({ match: m, jc })
    }
    return out.slice(0, 8)
  }, [allMatches, jingcaiMap])

  return (
    <div className="space-y-3 animate-(--animate-fade-in)">
      {/* 顶部概览横幅 */}
      <section className="rounded-xl border border-line/90 bg-white p-4 shadow-(--shadow-card)">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold tracking-tight text-ink">{date} 赛事量化数据看板</h2>
            <p className="mt-0.5 text-[11px] text-ink-3">
              多源概率基准引擎（低溢价 Shin 申氏去溢价模型 + 赛前自动同步）
            </p>
          </div>
          <Tag tone="accent">实时同步</Tag>
        </div>

        <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <KpiBox
            label="今日赛程"
            value={`${total} 场`}
            sub={finishedCount > 0 ? `完赛 ${finishedCount} · 未赛 ${total - finishedCount}` : `${leagues.length} 个联赛`}
          />
          {evaluatedCount > 0 ? (
            <KpiBox
              label="模型吻合率"
              value={`${Math.round((correctCount / evaluatedCount) * 100)}%`}
              sub={`吻合 ${correctCount}/${evaluatedCount}${steadyEval > 0 ? ` · 高置信 ${steadyCor}/${steadyEval}` : ''}`}
              tone="emerald"
            />
          ) : (
            <KpiBox
              label="⭐ 高置信样本"
              value={`${steadyCount} 场`}
              sub={steadyCount > 0 ? '历史高置信样本吻合约 67%' : '暂无 ≥55% 高置信样本'}
              tone={steadyCount > 0 ? 'emerald' : 'neutral'}
            />
          )}
          <KpiBox
            label="市场偏离预警"
            value={`${alerts} 场`}
            sub={alerts > 0 ? '热度偏离 / 极端过热加深' : '多源定价基准一致'}
            tone={alerts > 0 ? 'amber' : 'neutral'}
          />
          <KpiBox
            label={jingcaiMap.size > 0 ? '重点收录赛程' : 'AI 资讯缓存'}
            value={jingcaiMap.size > 0 ? `${jingcaiMap.size} 场` : `${aiCachedCount}/${total}`}
            sub={jingcaiMap.size > 0 ? `AI 缓存 ${aiCachedCount}/${total}` : '每天 18:10 自动整理'}
            tone={jingcaiMap.size > 0 || aiCachedCount > 0 ? 'accent' : 'neutral'}
          />
        </div>
      </section>

      {/* 1. 高置信与重点研究样本 */}
      {steadyTop.length > 0 && (
        <Card
          title={steadyCount > 0 ? '⭐ 高置信研究样本' : '当日最高置信度场次'}
          extra="点击查看单场数据与 AI 情报整理"
        >
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {steadyTop.map((m) => {
              const verdict = matchCorrect(m)
              const isSt = m.conviction === 'high'
              return (
                <button
                  key={`${m.home}-${m.away}`}
                  type="button"
                  onClick={() => onSelect(m)}
                  className="flex flex-col justify-between rounded-lg border border-line-soft bg-canvas/55 p-2.5 text-left text-xs transition-all hover:border-accent/40 hover:bg-white"
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="text-[11px] text-ink-3">{m.league_cn}</span>
                    <div className="flex items-center gap-1">
                      {isSt && <Tag tone="emerald">⭐ 高置信</Tag>}
                      {verdict === true && <Tag tone="emerald">✓ 吻合</Tag>}
                      {verdict === false && <Tag tone="red">✗ 未中</Tag>}
                      {m.confidence != null && (
                        <Tag tone="accent" className="tabular">
                          {pct(m.confidence, 0)}
                        </Tag>
                      )}
                    </div>
                  </div>
                  <div className="mt-1.5 flex items-center gap-1.5 font-semibold text-ink">
                    <TeamAvatar name={m.home} cn={m.home_cn} size="xs" tone="home" />
                    <span className="truncate">{m.home_cn}</span>
                    {m.result ? (
                      <span className="rounded bg-ink px-1.5 py-px text-[10px] font-bold text-white tabular">
                        {m.result.h}-{m.result.a}
                      </span>
                    ) : (
                      <span className="text-[11px] font-normal text-ink-3">vs</span>
                    )}
                    <span className="truncate">{m.away_cn}</span>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-ink-3 tabular">
                    <span>
                      倾向 <b className="text-ink-2">{m.lean ? LEAN_LABEL[m.lean] : '—'}</b>
                    </span>
                    {m.score_top && <span>首选 {m.score_top}</span>}
                    {m.ah && <span>让 {formatAhLine(m.ah.line)}</span>}
                  </div>
                </button>
              )
            })}
          </div>
        </Card>
      )}

      {/* 2. 赛前阵容轮换与市场异动监控榜 */}
      {pnlWatchList.length > 0 && (
        <Card
          title="赛前阵容轮换与市场异动监控"
          extra={
            <span className="inline-flex items-center gap-2">
              <span className="hidden sm:inline">官方首发完整度 · 临场系数 · 让球变动</span>
              <Link to="/guide" className="font-medium text-accent hover:underline">
                📖 术语说明
              </Link>
            </span>
          }
        >
          <ul className="divide-y divide-line-soft">
            {pnlWatchList.map((m) => {
              const hot = m.alerts.includes('hot_favorite')
              const trap = m.pnl_signal === 'retail_trap'
              const shield = m.pnl_signal === 'sharp_shield'
              const rotFav = m.alerts.includes('lineup_rotation')
              const rotSide = m.lineup_heavy_side ?? null
              const hasHeavyRot = Boolean(rotFav || rotSide)
              const rotLabel =
                rotSide === 'both'
                  ? '双方大幅轮换'
                  : rotSide === 'home'
                    ? '主大幅轮换'
                    : rotSide === 'away'
                      ? '客大幅轮换'
                      : '首发大幅轮换'
              const drift = m.alerts.includes('live_drift') || m.move_signal === 'drift'
              const steam = m.move_signal === 'steam' && !hot && !drift
              const ahRetreat = m.move_signal === 'ah_retreat'
              const verdict = matchCorrect(m)
              const detailNote =
                (hasHeavyRot && m.lineup_note) ||
                m.move_note ||
                m.pnl_note ||
                (hot ? '深让强队最新基准继续加深，历史样本存在显著偏离风险' : null)
              return (
                <li key={`${m.home}-${m.away}`}>
                  <button
                    type="button"
                    onClick={() => onSelect(m)}
                    className="flex w-full items-start justify-between gap-2 py-2 text-left text-xs transition-colors first:pt-0 last:pb-0 hover:text-accent"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <LeagueBadge code={m.league} name={m.league_cn} />
                        <span className="truncate font-semibold text-ink">
                          {m.home_cn} vs {m.away_cn}
                        </span>
                        {m.result && (
                          <span className="rounded bg-ink px-1.5 py-px text-[10px] font-bold text-white tabular">
                            {m.result.h}-{m.result.a}
                          </span>
                        )}
                      </div>
                      {detailNote && (
                        <p className="mt-1 line-clamp-2 text-[11px] text-ink-3">{detailNote}</p>
                      )}
                    </div>

                    <div className="flex shrink-0 flex-col items-end gap-1">
                      {verdict === true && <Tag tone="emerald">✓ 吻合</Tag>}
                      {verdict === false && <Tag tone="red">✗ 未中</Tag>}
                      {hasHeavyRot && <Tag tone={rotFav ? 'red' : 'amber'}>🔄 {rotLabel}</Tag>}
                      {hot && <Tag tone="red">🚫 极端过热加深</Tag>}
                      {trap && <Tag tone="amber">⚡ 方向分歧警示</Tag>}
                      {drift && <Tag tone="amber">📉 临场系数异动</Tag>}
                      {steam && <Tag tone="emerald">📈 临场正向强化</Tag>}
                      {ahRetreat && <Tag tone="neutral">↩ 让球回退</Tag>}
                      {shield && <Tag tone="accent">🛡 基准一致强化</Tag>}
                    </div>
                  </button>
                </li>
              )
            })}
          </ul>
        </Card>
      )}

      {/* 3. 当日官方编号重点赛程速览 */}
      {jingcaiList.length > 0 && (
        <Card title="重点收录赛程参考系数速览" extra={`共 ${jingcaiMap.size} 场已匹配`}>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs tabular">
              <thead>
                <tr className="border-b border-line-soft text-[11px] text-ink-3">
                  <th className="py-1.5 text-left font-normal">编号</th>
                  <th className="py-1.5 text-left font-normal">对阵</th>
                  <th className="py-1.5 text-right font-normal">胜 / 平 / 负</th>
                  <th className="py-1.5 text-right font-normal">让球</th>
                </tr>
              </thead>
              <tbody>
                {jingcaiList.map(({ match: m, jc }) => (
                  <tr
                    key={jc.match_num}
                    onClick={() => onSelect(m)}
                    className="cursor-pointer border-b border-line-soft last:border-b-0 hover:bg-canvas/70"
                  >
                    <td className="py-1.5 font-medium text-accent">{jc.match_num}</td>
                    <td className="py-1.5 font-medium text-ink">
                      {m.home_cn} <span className="text-ink-3">vs</span> {m.away_cn}
                    </td>
                    <td className="py-1.5 text-right text-ink-2">
                      {jc.h != null ? `${jc.h.toFixed(2)} / ${jc.d?.toFixed(2)} / ${jc.a?.toFixed(2)}` : '—'}
                    </td>
                    <td className="py-1.5 text-right text-ink-3">
                      {jc.goal_line ? `(${jc.goal_line}) ${jc.hh?.toFixed(2) ?? '—'}` : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  )
}

function KpiBox({
  label,
  value,
  sub,
  tone = 'neutral',
}: {
  label: string
  value: string
  sub: string
  tone?: 'neutral' | 'accent' | 'amber' | 'emerald'
}) {
  const valColor =
    tone === 'amber'
      ? 'text-amber-700'
      : tone === 'accent'
        ? 'text-accent'
        : tone === 'emerald'
          ? 'text-emerald-700'
          : 'text-ink'

  return (
    <div className="rounded-lg border border-line-soft bg-canvas/55 px-3 py-2">
      <div className="text-[11px] text-ink-3">{label}</div>
      <div className={cx('mt-0.5 text-base font-bold tabular', valColor)}>{value}</div>
      <div className="mt-0.5 truncate text-[10px] text-ink-3">{sub}</div>
    </div>
  )
}
