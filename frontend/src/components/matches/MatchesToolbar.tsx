import { useMemo } from 'react'
import { Link } from 'react-router'
import { AlertTriangle, Award, Check, Star, X } from 'lucide-react'
import { shiftDate, weekday } from '../../lib/format'
import { cx, LEAGUE_META } from '../ui'

export interface Filters {
  /** 联赛代码筛选；null = 全部 */
  league: string | null
  /** 置信度下限，0~1；0 = 全部 */
  minConf: number
  /** 仅显示 🎯 高把握稳胆 */
  steadyOnly: boolean
  /** 仅显示 🥇 模型+AI 双重验证一致场次 */
  dualOnly: boolean
  /** 仅显示风控预警场次 */
  alertsOnly: boolean
  jingcaiOnly: boolean
  /** 预测对错筛选（仅当有已完赛场次时有效） */
  verdict: 'all' | 'correct' | 'wrong'
  query: string
}

export interface LeagueCountItem {
  code: string
  name: string
  count: number
}

const CONF_OPTIONS = [
  { value: 0, label: '全部置信度' },
  { value: 0.45, label: '置信度 ≥45%' },
  { value: 0.5, label: '置信度 ≥50%' },
  { value: 0.55, label: '置信度 ≥55%' },
  { value: 0.6, label: '置信度 ≥60%' },
]

const ctl =
  'h-7 rounded-lg border border-line bg-white px-2.5 text-xs text-ink-2 transition-colors hover:border-ink-3/50 focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent/50 disabled:cursor-not-allowed disabled:opacity-45'

function shortMd(iso: string): string {
  return iso.length >= 10 ? iso.slice(5) : iso
}

export function MatchesToolbar({
  date,
  today,
  days,
  onDateChange,
  filters,
  onFiltersChange,
  summary,
  leagueCounts = [],
  jingcaiCount = 0,
  aiCachedCount = 0,
  dualCount = 0,
}: {
  date: string
  today: string
  days: string[] | null
  onDateChange: (d: string) => void
  filters: Filters
  onFiltersChange: (f: Filters) => void
  summary: {
    total: number
    steady: number
    alerts: number
    shown: number
    finished?: number
    evaluated?: number
    correct?: number
  } | null
  leagueCounts?: LeagueCountItem[]
  jingcaiCount?: number
  aiCachedCount?: number
  dualCount?: number
}) {
  const set = (patch: Partial<Filters>) => onFiltersChange({ ...filters, ...patch })
  const isToday = date === today

  const prevDate = days ? ([...days].reverse().find((d) => d < date) ?? null) : shiftDate(date, -1)
  const nextDate = days ? (days.find((d) => d > date) ?? null) : shiftDate(date, 1)

  const nearbyDays = useMemo(() => {
    if (!days || days.length === 0) return []
    const idx = days.findIndex((d) => d >= date)
    const center = idx === -1 ? days.length - 1 : idx
    const start = Math.max(0, Math.min(days.length - 7, center - 3))
    return days.slice(start, start + 7)
  }, [days, date])

  const hasActiveFilter =
    filters.league !== null ||
    filters.minConf > 0 ||
    filters.steadyOnly ||
    filters.dualOnly ||
    filters.alertsOnly ||
    filters.jingcaiOnly ||
    filters.verdict !== 'all' ||
    filters.query.trim().length > 0

  const resetFilters = () =>
    onFiltersChange({
      league: null,
      minConf: 0,
      steadyOnly: false,
      dualOnly: false,
      alertsOnly: false,
      jingcaiOnly: false,
      verdict: 'all',
      query: '',
    })

  const evaluatedCount = summary?.evaluated ?? 0
  const correctCount = summary?.correct ?? 0
  const wrongCount = Math.max(0, evaluatedCount - correctCount)
  const accPct = evaluatedCount > 0 ? Math.round((correctCount / evaluatedCount) * 100) : null

  return (
    <div className="rounded-xl border border-line/90 bg-white p-3 shadow-(--shadow-card)">
      {/* 第一行：日期选择器 + 邻近比赛日快捷胶囊 */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex shrink-0 items-center">
          <button
            type="button"
            className={cx(ctl, 'rounded-r-none px-2')}
            disabled={!prevDate}
            onClick={() => prevDate && onDateChange(prevDate)}
            title={prevDate ? `上一比赛日：${prevDate}` : '没有更早的比赛日'}
          >
            ◀
          </button>
          <label className={cx(ctl, '-ml-px flex cursor-pointer items-center gap-1.5 rounded-none font-medium text-ink tabular')}>
            <input
              type="date"
              value={date}
              onChange={(e) => e.target.value && onDateChange(e.target.value)}
              className="w-[6.8rem] bg-transparent outline-none"
            />
            <span className="font-normal text-ink-3">{weekday(date)}</span>
          </label>
          <button
            type="button"
            className={cx(ctl, '-ml-px rounded-l-none px-2')}
            disabled={!nextDate}
            onClick={() => nextDate && onDateChange(nextDate)}
            title={nextDate ? `下一比赛日：${nextDate}` : '没有更新的比赛日'}
          >
            ▶
          </button>
        </div>

        <button
          type="button"
          className={cx(
            ctl,
            'shrink-0 whitespace-nowrap font-medium',
            isToday ? 'bg-canvas text-ink-3' : 'border-accent/30 bg-accent-soft/60 text-accent hover:bg-accent-soft',
          )}
          disabled={isToday}
          onClick={() => onDateChange(today)}
        >
          今天
        </button>

        {nearbyDays.length > 1 && (
          <div className="no-scrollbar flex w-full items-center gap-1 overflow-x-auto pt-1 sm:w-auto sm:pt-0 sm:pl-1">
            {nearbyDays.map((d) => {
              const active = d === date
              const isTd = d === today
              return (
                <button
                  key={d}
                  type="button"
                  onClick={() => onDateChange(d)}
                  className={cx(
                    'inline-flex h-7 shrink-0 items-center gap-1 rounded-lg border px-2 text-[11px] transition-colors tabular',
                    active
                      ? 'border-brand-1 bg-brand-1 font-semibold text-white shadow-2xs'
                      : isTd
                        ? 'border-accent/35 bg-accent-soft/50 font-medium text-accent hover:bg-accent-soft'
                        : 'border-transparent bg-canvas/80 text-ink-2 hover:border-line hover:bg-white hover:text-ink',
                  )}
                >
                  <span>{shortMd(d)}</span>
                  <span className={cx('text-[10px]', active ? 'text-white/80' : 'text-ink-3')}>
                    {isTd ? '今' : weekday(d).replace('周', '')}
                  </span>
                </button>
              )
            })}
          </div>
        )}
      </div>

      {/* 第二行：五大联赛快捷胶囊 + 稳胆/风控/竞彩筛选 + 搜索 */}
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-line-soft pt-2.5">
        {leagueCounts.length > 0 && (
          <div className="flex flex-wrap items-center gap-1">
            <button
              type="button"
              onClick={() => set({ league: null })}
              className={cx(
                'inline-flex h-7 items-center gap-1 rounded-lg border px-2.5 text-xs transition-colors',
                filters.league === null
                  ? 'border-accent/30 bg-accent-soft font-semibold text-accent'
                  : 'border-line-soft bg-canvas/70 text-ink-2 hover:border-line hover:bg-white hover:text-ink',
              )}
            >
              <span>全部</span>
              {summary && <span className="text-[11px] opacity-75 tabular">{summary.total}</span>}
            </button>
            {leagueCounts.map((lg) => {
              const active = filters.league === lg.code
              const meta = LEAGUE_META[lg.code]
              return (
                <button
                  key={lg.code}
                  type="button"
                  onClick={() => set({ league: active ? null : lg.code })}
                  className={cx(
                    'inline-flex h-7 items-center gap-1.5 rounded-lg border px-2.5 text-xs transition-colors',
                    active
                      ? 'border-accent/35 bg-accent-soft font-semibold text-accent shadow-2xs'
                      : 'border-line-soft bg-canvas/70 text-ink-2 hover:border-line hover:bg-white hover:text-ink',
                  )}
                >
                  <span className={cx('h-1.5 w-1.5 rounded-full', meta ? meta.dot : 'bg-ink-3')} />
                  <span>{lg.name}</span>
                  <span className="text-[11px] text-ink-3 tabular">{lg.count}</span>
                </button>
              )
            })}
          </div>
        )}

        <div className="mx-0.5 hidden h-4 w-px shrink-0 bg-line sm:block" />

        {/* 核心快捷筛选：高置信 / 波动预警 / 重点收录 */}
        <FilterPill
          active={filters.steadyOnly}
          onClick={() => set({ steadyOnly: !filters.steadyOnly })}
          tone="emerald"
        >
          <Star className="h-3.5 w-3.5" />
          <span>高置信</span>
          {summary && summary.steady > 0 && (
            <span className="font-semibold tabular">({summary.steady})</span>
          )}
        </FilterPill>

        {dualCount > 0 && (
          <FilterPill
            active={filters.dualOnly}
            onClick={() => set({ dualOnly: !filters.dualOnly })}
            tone="emerald"
          >
            <Award className="h-3.5 w-3.5" />
            <span>三重验证</span>
            <span className="font-semibold tabular">({dualCount})</span>
          </FilterPill>
        )}

        <FilterPill
          active={filters.alertsOnly}
          onClick={() => set({ alertsOnly: !filters.alertsOnly })}
          tone="amber"
        >
          <AlertTriangle className="h-3.5 w-3.5" />
          <span>偏离预警</span>
          <span className="font-semibold tabular">({summary?.alerts ?? 0})</span>
        </FilterPill>

        {jingcaiCount > 0 && (
          <FilterPill
            active={filters.jingcaiOnly}
            onClick={() => set({ jingcaiOnly: !filters.jingcaiOnly })}
            tone="accent"
          >
            <span>仅看重点赛程</span>
            <span className="font-semibold tabular">({jingcaiCount})</span>
          </FilterPill>
        )}

        {evaluatedCount > 0 && (
          <>
            <FilterPill
              active={filters.verdict === 'correct'}
              onClick={() =>
                set({ verdict: filters.verdict === 'correct' ? 'all' : 'correct' })
              }
              tone="emerald"
            >
              <Check className="h-3.5 w-3.5" />
              <span>命中</span>
              <span className="font-semibold tabular">({correctCount})</span>
            </FilterPill>
            <FilterPill
              active={filters.verdict === 'wrong'}
              onClick={() =>
                set({ verdict: filters.verdict === 'wrong' ? 'all' : 'wrong' })
              }
              tone="rose"
            >
              <X className="h-3.5 w-3.5" />
              <span>未中</span>
              <span className="font-semibold tabular">({wrongCount})</span>
            </FilterPill>
          </>
        )}

        <select
          aria-label="把握度筛选"
          className={cx(ctl, 'px-2 text-xs')}
          value={filters.minConf}
          onChange={(e) => set({ minConf: Number(e.target.value) })}
        >
          {CONF_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>

        {hasActiveFilter && (
          <button
            type="button"
            onClick={resetFilters}
            className="h-7 rounded-lg px-2 text-xs font-medium text-accent hover:bg-accent-soft/60"
          >
            重置
          </button>
        )}

        <div className="relative flex w-full items-center sm:ml-auto sm:w-auto">
          <input
            type="search"
            placeholder="搜索主客队名…"
            value={filters.query}
            onChange={(e) => set({ query: e.target.value })}
            className={cx(ctl, 'h-8 w-full pr-6 text-[14px] sm:h-7 sm:w-36 sm:text-xs xl:w-44 placeholder:text-ink-3')}
          />
          {filters.query && (
            <button
              type="button"
              onClick={() => set({ query: '' })}
              aria-label="清空搜索"
              className="absolute right-1.5 text-xs text-ink-3 hover:text-ink"
            >
              ×
            </button>
          )}
        </div>
      </div>

      {/* 第三行：当日核心数据摘要条 */}
      {summary && (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft pt-2 text-[11px] text-ink-3 tabular">
          <span>
            共 <b className="font-semibold text-ink">{summary.total}</b> 场
            {summary.shown !== summary.total && (
              <>
                （当前显示 <b className="font-semibold text-accent">{summary.shown}</b> 场）
              </>
            )}
          </span>
          {summary.steady > 0 && (
            <span className="text-emerald-700">
              ⭐ 高置信 <b className="font-semibold">{summary.steady}</b> 场
            </span>
          )}
          {evaluatedCount > 0 && accPct != null && (
            <span className="text-emerald-700">
              模型吻合{' '}
              <b className="font-semibold">
                {correctCount}/{evaluatedCount} ({accPct}%)
              </b>
            </span>
          )}
          {summary.alerts > 0 && (
            <span className="text-amber-700">
              偏离预警 <b className="font-semibold">{summary.alerts}</b> 场
            </span>
          )}
          {jingcaiCount > 0 && (
            <span className="text-accent">
              重点编号赛程 <b className="font-semibold">{jingcaiCount}</b> 场
            </span>
          )}
          {aiCachedCount > 0 && (
            <span className="text-emerald-700">
              AI 已缓存 <b className="font-semibold">{aiCachedCount}/{summary.total}</b>
            </span>
          )}
          <Link
            to="/guide"
            className="ml-auto font-medium text-accent hover:underline sm:ml-0"
          >
            📖 术语说明
          </Link>
          <span className="hidden sm:ml-auto sm:inline">支持 ↑↓ 方向键快速切换场次</span>
        </div>
      )}
    </div>
  )
}

function FilterPill({
  active,
  onClick,
  tone,
  children,
}: {
  active: boolean
  onClick: () => void
  tone: 'amber' | 'accent' | 'emerald' | 'rose'
  children: React.ReactNode
}) {
  const activeStyle =
    tone === 'amber'
      ? 'border-amber-300 bg-amber-50 text-amber-800 font-semibold shadow-2xs'
      : tone === 'emerald'
        ? 'border-emerald-300 bg-emerald-50 text-emerald-700 font-semibold shadow-2xs'
        : tone === 'rose'
          ? 'border-rose-300 bg-rose-50 text-rose-700 font-semibold shadow-2xs'
          : 'border-accent/35 bg-accent-soft text-accent font-semibold shadow-2xs'
  return (
    <button
      type="button"
      role="switch"
      aria-checked={active}
      onClick={onClick}
      className={cx(
        'inline-flex h-7 shrink-0 items-center gap-1 rounded-lg border px-2.5 text-xs transition-colors whitespace-nowrap',
        active
          ? activeStyle
          : 'border-line bg-white text-ink-2 hover:border-ink-3/50 hover:text-ink',
      )}
    >
      {children}
    </button>
  )
}
