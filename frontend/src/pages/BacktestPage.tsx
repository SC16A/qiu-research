import { Link, useSearchParams } from 'react-router'
import { api } from '../api/client'
import type {
  BacktestBenchmarkRow,
  BacktestLeagueRow,
  BacktestMonthlyPoint,
  BacktestRecentMatch,
  BacktestReliabilityPoint,
  BacktestTierRow,
} from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { formatSeason, LEAN_LABEL, pct } from '../lib/format'
import { Card, cx, EmptyState, ErrorState, LEAGUE_META, LeagueBadge, Spinner, TeamAvatar } from '../components/ui'
import { TermBadge } from '../components/TermHelp'
import { DualVerifyBacktestSection } from '../components/backtest/DualVerifyBacktestSection'

const LEAGUE_TABS = [
  { code: 'ALL', label: '全部五大联赛' },
  { code: 'E0', label: '英超' },
  { code: 'D1', label: '德甲' },
  { code: 'SP1', label: '西甲' },
  { code: 'I1', label: '意甲' },
  { code: 'F1', label: '法甲' },
]

export function BacktestPage() {
  const [params, setParams] = useSearchParams()
  const league = params.get('league') || 'ALL'
  const season = params.get('season') || 'ALL'

  const state = useAsync(() => api.backtest({ league, season }), [league, season])

  const updateFilter = (nextLg: string, nextSn: string) => {
    const q: Record<string, string> = {}
    if (nextLg !== 'ALL') q.league = nextLg
    if (nextSn !== 'ALL') q.season = nextSn
    setParams(q)
  }

  return (
    <div className="mx-auto max-w-6xl space-y-3.5 animate-(--animate-fade-in)">
      {/* 顶部：方法论声明 + 联赛与赛季筛选栏 */}
      <section className="rounded-xl border border-line/90 bg-white p-4 shadow-(--shadow-card)">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-base font-bold tracking-tight text-ink">
                模型历史回测与真实准确率验证
              </h1>
              <TermBadge term="walk_forward">严格样本外 · 零未来数据泄漏</TermBadge>
            </div>
            <p className="mt-1 text-xs leading-relaxed text-ink-3">
              采用时间序列逐月滚动重训（Walk-Forward）：评估任一场比赛时，仅使用开赛前已存在的历史战绩与公开市场基准，绝不掺入赛后信息。
              {state.status === 'success' && state.data.range.start && (
                <span className="ml-1 font-medium text-ink-2 tabular">
                  验证区间：{state.data.range.start} 至 {state.data.range.end}
                </span>
              )}
            </p>
          </div>

          {state.status === 'success' && (
            <select
              aria-label="回测赛季筛选"
              value={season}
              onChange={(e) => updateFilter(league, e.target.value)}
              className="h-8 rounded-lg border border-line bg-canvas px-3 text-xs font-medium text-ink outline-none transition-colors focus:border-accent"
            >
              <option value="ALL">全部回测赛季汇总</option>
              {state.data.available_seasons.map((s) => (
                <option key={s} value={s}>
                  {formatSeason(s)} 赛季
                </option>
              ))}
            </select>
          )}
        </div>

        <nav className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-line-soft pt-3" aria-label="回测联赛筛选">
          {LEAGUE_TABS.map((item) => {
            const active = league === item.code
            const meta = LEAGUE_META[item.code]
            return (
              <button
                key={item.code}
                type="button"
                onClick={() => updateFilter(item.code, season)}
                className={cx(
                  'inline-flex h-7 items-center gap-1.5 rounded-lg border px-3 text-xs transition-all',
                  active
                    ? 'border-accent/35 bg-accent-soft font-semibold text-accent shadow-2xs'
                    : 'border-line-soft bg-canvas/70 text-ink-2 hover:border-line hover:bg-white hover:text-ink',
                )}
              >
                {item.code !== 'ALL' && (
                  <span className={cx('h-1.5 w-1.5 rounded-full', meta ? meta.dot : 'bg-ink-3')} />
                )}
                <span>{item.label}</span>
              </button>
            )
          })}
        </nav>
      </section>

      {state.status === 'loading' || state.status === 'idle' ? (
        <Spinner label="正在加载样本外回测审计数据…" />
      ) : state.status === 'error' ? (
        <ErrorState error={state.error} onRetry={state.retry} />
      ) : !state.data.kpis ? (
        <EmptyState>当前筛选条件下暂无回测样本</EmptyState>
      ) : (
        <>
          {/* 1. 顶部五大核心实证指标卡 */}
          <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <HeroKpi
              label="样本外验证总场次"
              value={`${state.data.kpis.total.toLocaleString()} 场`}
              sub="逐场赛前留痕 · 可交叉核验"
            />
            <HeroKpi
              label="全场次 1X2 命中率"
              value={state.data.kpis.acc != null ? pct(state.data.kpis.acc, 2) : '—'}
              sub={
                state.data.kpis.close_acc != null
                  ? `临场刷新终态达 ${pct(state.data.kpis.close_acc, 2)}`
                  : '远超随机主客基线 43.3%'
              }
              tone="accent"
            />
            <HeroKpi
              label="⭐ 高置信样本吻合率"
              value={state.data.kpis.steady_acc != null ? pct(state.data.kpis.steady_acc, 2) : '—'}
              sub={`共 ${state.data.kpis.steady_n.toLocaleString()} 场（占 ${pct(state.data.kpis.steady_coverage ?? 0, 0)}）`}
              tone="emerald"
            />
            <HeroKpi
              label="精确比分命中率"
              value={state.data.kpis.score_top1 != null ? pct(state.data.kpis.score_top1, 2) : '—'}
              sub={
                state.data.kpis.score_top3 != null
                  ? `前三比分覆盖率 ${pct(state.data.kpis.score_top3, 2)}`
                  : '三参数联合泊松矩阵'
              }
              tone="accent"
            />
            <HeroKpi
              label="概率校准误差 (ECE)"
              value={state.data.kpis.ece != null ? state.data.kpis.ece.toFixed(4) : '—'}
              sub={`Brier 误差 ${state.data.kpis.brier != null ? state.data.kpis.brier.toFixed(4) : '—'}（越小越准）`}
              tone="emerald"
              className="col-span-2 lg:col-span-1"
            />
          </section>

          {/* 2. 模型 + AI 双重验证历史实测看板（严格赛前零泄露） */}
          <DualVerifyBacktestSection />

          {/* 3. 把握度阶梯实测 + 概率可靠性校准曲线 */}
          <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
            <ConfidenceTiersCard tiers={state.data.tiers} />
            <ReliabilityCurveCard points={state.data.reliability} ece={state.data.kpis.ece} />
          </div>

          {/* 3. 逐月滚动命中率历史曲线 */}
          {state.data.monthly.length > 1 && <MonthlyTrendCard items={state.data.monthly} />}

          {/* 4. 五大联赛分项成绩单 + 算法演进基准对比 */}
          <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <LeagueBreakdownCard
                rows={state.data.leagues}
                activeLeague={league}
                onSelectLeague={(lg) => updateFilter(lg === league ? 'ALL' : lg, season)}
              />
            </div>
            <div className="lg:col-span-5">
              <BenchmarkCompareCard rows={state.data.benchmarks} />
            </div>
          </div>

          {/* 5. 最近 30 场真实完赛逐场留痕核对表 */}
          <RecentAuditTable matches={state.data.recent_matches} />
        </>
      )}
    </div>
  )
}

function HeroKpi({
  label,
  value,
  sub,
  tone = 'neutral',
  className,
}: {
  label: string
  value: string
  sub: string
  tone?: 'neutral' | 'accent' | 'emerald'
  className?: string
}) {
  const color =
    tone === 'emerald' ? 'text-emerald-700' : tone === 'accent' ? 'text-accent' : 'text-ink'
  return (
    <div className={cx('rounded-xl border border-line/90 bg-white p-3 shadow-(--shadow-card) sm:p-3.5', className)}>
      <div className="text-[11px] text-ink-3 sm:text-xs">{label}</div>
      <div className={cx('mt-1 text-lg font-bold tracking-tight tabular sm:text-xl', color)}>{value}</div>
      <div className="mt-1 text-[11px] text-ink-3 tabular">{sub}</div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 把握度阶梯实测：直观证明把握度越高，真实命中率单调递增                  */
/* ------------------------------------------------------------------ */

function ConfidenceTiersCard({ tiers }: { tiers: BacktestTierRow[] }) {
  return (
    <Card
      title="把握度分档实测（把握越高，命中越稳）"
      extra="覆盖率 vs 实际命中率"
    >
      <div className="space-y-3">
        {tiers.map((t) => {
          const accVal = t.acc ?? 0
          const confVal = t.avg_conf ?? 0
          const isSteady = t.threshold === 0.55
          return (
            <div
              key={t.threshold}
              className={cx(
                'rounded-lg border px-3 py-2 text-xs',
                isSteady
                  ? 'border-emerald-200 bg-emerald-50/55'
                  : 'border-line-soft bg-canvas/45',
              )}
            >
              <div className="flex flex-wrap items-center justify-between gap-2 tabular">
                <div className="flex items-center gap-1.5">
                  <span className={cx('font-semibold', isSteady ? 'text-emerald-800' : 'text-ink')}>
                    {t.label}
                  </span>
                  <span className="text-[11px] text-ink-3">
                    （{t.n.toLocaleString()} 场 · 占 {pct(t.coverage ?? 0, 0)}）
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-ink-3">预期 {pct(confVal, 1)}</span>
                  <span
                    className={cx(
                      'rounded px-1.5 py-0.5 font-bold',
                      accVal >= 0.65
                        ? 'bg-emerald-100 text-emerald-800'
                        : 'bg-accent-soft text-accent',
                    )}
                  >
                    实测 {pct(accVal, 2)}
                  </span>
                </div>
              </div>
              <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-line-soft">
                <div
                  className={cx(
                    'h-full rounded-full transition-all',
                    accVal >= 0.65 ? 'bg-emerald-600' : 'bg-accent',
                  )}
                  style={{ width: `${Math.min(100, Math.round(accVal * 100))}%` }}
                />
              </div>
            </div>
          )
        })}
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 可靠性校准曲线 SVG：预测概率 vs 真实发生频率（贴近对角线 = 不虚标）      */
/* ------------------------------------------------------------------ */

function ReliabilityCurveCard({
  points,
  ece,
}: {
  points: BacktestReliabilityPoint[]
  ece: number | null
}) {
  const W = 460
  const H = 265
  const padL = 46
  const padR = 20
  const padT = 18
  const padB = 34
  const pw = W - padL - padR
  const ph = H - padT - padB

  const minV = 0.3
  const maxV = 0.9
  const sx = (v: number) => padL + ((v - minV) / (maxV - minV)) * pw
  const sy = (v: number) => padT + (1 - (v - minV) / (maxV - minV)) * ph
  const nMax = Math.max(...points.map((p) => p.n), 1)
  const poly = points.map((p) => `${sx(p.conf).toFixed(1)},${sy(p.acc).toFixed(1)}`).join(' ')

  const ticks = [0.3, 0.45, 0.6, 0.75, 0.9]

  return (
    <Card
      title="概率可靠性校准曲线"
      extra={ece != null ? `校准误差 ECE = ${(ece * 100).toFixed(2)}%` : undefined}
    >
      <p className="mb-2 text-[11px] text-ink-3">
        横轴为模型给出的胜率，纵轴为历史真实赢球比例；蓝点紧贴灰色对角虚线代表<strong>给 60% 就真赢 60%</strong>，绝不夸大胜率。
      </p>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto select-none">
        {ticks.map((t) => (
          <g key={t}>
            <line
              x1={sx(t)}
              y1={padT}
              x2={sx(t)}
              y2={padT + ph}
              stroke="#e5e7eb"
              strokeWidth="1"
            />
            <line
              x1={padL}
              y1={sy(t)}
              x2={padL + pw}
              y2={sy(t)}
              stroke="#e5e7eb"
              strokeWidth="1"
            />
            <text
              x={sx(t)}
              y={padT + ph + 15}
              textAnchor="middle"
              className="fill-ink-3 text-[10px]"
            >
              {Math.round(t * 100)}%
            </text>
            <text
              x={padL - 6}
              y={sy(t) + 3}
              textAnchor="end"
              className="fill-ink-3 text-[10px]"
            >
              {Math.round(t * 100)}%
            </text>
          </g>
        ))}

        {/* 完美校准对角线 y = x */}
        <line
          x1={sx(minV)}
          y1={sy(minV)}
          x2={sx(maxV)}
          y2={sy(maxV)}
          stroke="#94a3b8"
          strokeWidth="1.5"
          strokeDasharray="5 4"
        />
        <text x={sx(maxV) - 4} y={sy(maxV) + 14} textAnchor="end" className="fill-ink-3 text-[10px]">
          完美校准线 (y = x)
        </text>

        {points.length > 1 && (
          <polyline fill="none" stroke="#2563eb" strokeWidth="2" points={poly} />
        )}

        {points.map((p, idx) => {
          const r = 3.5 + 5.5 * Math.sqrt(p.n / nMax)
          return (
            <circle
              key={idx}
              cx={sx(p.conf)}
              cy={sy(p.acc)}
              r={r}
              fill="#2563eb"
              fillOpacity="0.6"
              stroke="#1d4ed8"
              strokeWidth="1.2"
            >
              <title>
                预测均值 {pct(p.conf, 1)} → 真实命中 {pct(p.acc, 1)}（样本 {p.n} 场）
              </title>
            </circle>
          )
        })}

        <text
          x={padL + pw / 2}
          y={H - 4}
          textAnchor="middle"
          className="fill-ink-2 text-[10px] font-medium"
        >
          模型预测胜率 →
        </text>
      </svg>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 逐月滚动命中率趋势图                                                 */
/* ------------------------------------------------------------------ */

function MonthlyTrendCard({ items }: { items: BacktestMonthlyPoint[] }) {
  const W = 920
  const H = 215
  const padL = 42
  const padR = 18
  const padT = 18
  const padB = 30
  const pw = W - padL - padR
  const ph = H - padT - padB

  const minY = 0.35
  const maxY = 0.9
  const sx = (i: number) => padL + (items.length <= 1 ? pw / 2 : (i / (items.length - 1)) * pw)
  const sy = (v: number) => padT + (1 - (Math.max(minY, Math.min(maxY, v)) - minY) / (maxY - minY)) * ph

  const mainLine = items.map((d, i) => `${sx(i).toFixed(1)},${sy(d.acc).toFixed(1)}`).join(' ')
  const steadyPts = items
    .map((d, i) => (d.steady_acc != null ? { i, v: d.steady_acc, m: d.month } : null))
    .filter((x): x is { i: number; v: number; m: string } => x !== null)
  const steadyLine = steadyPts.map((p) => `${sx(p.i).toFixed(1)},${sy(p.v).toFixed(1)}`).join(' ')

  const step = Math.max(1, Math.ceil(items.length / 10))

  return (
    <Card
      title="逐月滚动样本外命中率走势"
      extra={
        <div className="flex items-center gap-3 text-[11px]">
          <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
            <span className="h-2 w-2 rounded-full bg-emerald-600" />
            ⭐ 高置信样本吻合率
          </span>
          <span className="inline-flex items-center gap-1 text-accent font-medium">
            <span className="h-2 w-2 rounded-full bg-accent" />
            全场次整体吻合率
          </span>
        </div>
      }
    >
      <div className="overflow-x-auto">
        <div className="min-w-[540px]">
          <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full select-none">
        {[0.4, 0.55, 0.7, 0.85].map((yVal) => (
          <g key={yVal}>
            <line
              x1={padL}
              y1={sy(yVal)}
              x2={padL + pw}
              y2={sy(yVal)}
              stroke="#e5e7eb"
              strokeWidth="1"
            />
            <text
              x={padL - 6}
              y={sy(yVal) + 3}
              textAnchor="end"
              className="fill-ink-3 text-[10px]"
            >
              {Math.round(yVal * 100)}%
            </text>
          </g>
        ))}

        {steadyPts.length > 1 && (
          <polyline
            fill="none"
            stroke="#059669"
            strokeWidth="2"
            strokeDasharray="4 3"
            points={steadyLine}
          />
        )}
        <polyline fill="none" stroke="#2563eb" strokeWidth="2.2" points={mainLine} />

        {steadyPts.map((p) => (
          <circle key={`st-${p.m}`} cx={sx(p.i)} cy={sy(p.v)} r="3" fill="#059669">
            <title>
              {p.m} 高置信样本吻合率：{pct(p.v, 1)}
            </title>
          </circle>
        ))}

        {items.map((d, i) => (
          <g key={d.month}>
            <circle cx={sx(i)} cy={sy(d.acc)} r="3.2" fill="#2563eb">
              <title>
                {d.month}（{d.n} 场）：整体吻合 {pct(d.acc, 1)} · 赛前终值 {pct(d.close_acc, 1)}
                {d.steady_acc != null ? ` · 高置信 ${pct(d.steady_acc, 1)}` : ''}
              </title>
            </circle>
            {i % step === 0 && (
              <text
                x={sx(i)}
                y={padT + ph + 16}
                textAnchor="middle"
                className="fill-ink-3 text-[10px]"
              >
                {d.month.slice(2)}
              </text>
            )}
          </g>
        ))}
      </svg>
        </div>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 五大联赛横向成绩单                                                   */
/* ------------------------------------------------------------------ */

function LeagueBreakdownCard({
  rows,
  activeLeague,
  onSelectLeague,
}: {
  rows: BacktestLeagueRow[]
  activeLeague: string
  onSelectLeague: (lg: string) => void
}) {
  return (
    <Card title="五大联赛分项准确率对比" extra="点击任意联赛可联动筛选全页">
      <div className="mb-1 text-right text-[10px] text-ink-3 sm:hidden">← 左右滑动查看全部指标 →</div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[480px] border-collapse text-xs tabular">
          <thead>
            <tr className="border-b border-line-soft text-[11px] text-ink-3">
              <th className="py-2 text-left font-normal">联赛</th>
              <th className="py-2 text-right font-normal">样本</th>
              <th className="py-2 text-right font-normal">初始基准</th>
              <th className="py-2 text-right font-normal">赛前终值</th>
              <th className="py-2 text-right font-normal">⭐ 高置信样本</th>
              <th className="py-2 text-right font-normal">首选比分</th>
              <th className="py-2 text-right font-normal">前三比分</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const selected = activeLeague === r.league
              return (
                <tr
                  key={r.league}
                  onClick={() => onSelectLeague(r.league)}
                  className={cx(
                    'cursor-pointer border-b border-line-soft transition-colors last:border-b-0',
                    selected ? 'bg-accent-soft/55 font-medium' : 'hover:bg-canvas/65',
                  )}
                >
                  <td className="py-2">
                    <LeagueBadge code={r.league} name={r.league_cn} />
                  </td>
                  <td className="py-2 text-right text-ink-2">{r.n.toLocaleString()}</td>
                  <td className="py-2 text-right font-medium text-ink">
                    {r.acc != null ? pct(r.acc, 2) : '—'}
                  </td>
                  <td className="py-2 text-right font-semibold text-accent">
                    {r.close_acc != null ? pct(r.close_acc, 2) : '—'}
                  </td>
                  <td className="py-2 text-right font-bold text-emerald-700">
                    {r.steady_acc != null ? pct(r.steady_acc, 1) : '—'}
                  </td>
                  <td className="py-2 text-right text-ink-2">
                    {r.score_top1 != null ? pct(r.score_top1, 1) : '—'}
                  </td>
                  <td className="py-2 text-right text-ink-2">
                    {r.score_top3 != null ? pct(r.score_top3, 1) : '—'}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 算法演进与基线对照                                                   */
/* ------------------------------------------------------------------ */

function BenchmarkCompareCard({ rows }: { rows: BacktestBenchmarkRow[] }) {
  return (
    <Card title="引擎准确率与基线对照" extra="为什么当前主引擎最优">
      <div className="space-y-2.5">
        {rows.map((b) => (
          <div
            key={b.id}
            className={cx(
              'rounded-lg border px-3 py-2 text-xs',
              b.is_active
                ? 'border-accent/35 bg-accent-soft/35'
                : 'border-line-soft bg-canvas/45',
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <span className={cx('font-semibold', b.is_active ? 'text-accent' : 'text-ink-2')}>
                {b.name}
              </span>
              <span className="font-bold text-ink tabular">
                {b.acc != null ? pct(b.acc, 2) : '—'}
              </span>
            </div>
            <p className="mt-0.5 text-[11px] text-ink-3">{b.desc}</p>
            <div className="mt-1 flex items-center gap-3 text-[10px] text-ink-3 tabular">
              <span>Brier: {b.brier != null ? b.brier.toFixed(4) : '—'}</span>
              <span>LogLoss: {b.logloss != null ? b.logloss.toFixed(4) : '—'}</span>
              {b.is_active && <span className="ml-auto font-semibold text-emerald-700">● 线上采用</span>}
            </div>
          </div>
        ))}
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 最近 30 场已完赛实盘逐场核验流水                                     */
/* ------------------------------------------------------------------ */

function RecentAuditTable({ matches }: { matches: BacktestRecentMatch[] }) {
  if (!matches.length) return null
  const hits = matches.filter((m) => m.correct).length
  const sc3Hits = matches.filter((m) => m.score_top3_hit).length

  return (
    <Card
      title="近期已完赛样本逐场验算流水（最近 30 场）"
      extra={
        <span className="tabular text-xs">
          近 {matches.length} 场：胜平负命中{' '}
          <b className="text-emerald-700">
            {hits}/{matches.length} ({Math.round((hits / matches.length) * 100)}%)
          </b>{' '}
          · 前三比分命中 <b className="text-accent">{sc3Hits}</b> 场
        </span>
      }
    >
      {/* 移动端：纵向卡片流，无需横向滚动 */}
      <ul className="-mx-3 divide-y divide-line-soft md:hidden">
        {matches.map((m) => (
          <li key={`${m.date}-${m.home}-${m.away}`} className="space-y-1.5 px-3 py-2.5 text-xs tabular">
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex items-center gap-1.5">
                <span className="text-[11px] text-ink-3">{m.date.slice(5)}</span>
                <LeagueBadge code={m.league} name={m.league_cn} />
                {m.steady && (
                  <span className="rounded bg-emerald-100 px-1.5 py-px text-[10px] font-semibold text-emerald-800">
                    ⭐ 高置信
                  </span>
                )}
              </div>
              {m.correct ? (
                <span className="inline-flex items-center gap-0.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                  ✓ 命中{m.score_top1_hit ? '·首选比分' : m.score_top3_hit ? '·候选比分' : ''}
                </span>
              ) : (
                <span className="inline-flex items-center gap-0.5 rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                  ✗ 未中{m.score_top3_hit ? '·中候选' : ''}
                </span>
              )}
            </div>

            <div className="flex items-center justify-between gap-2">
              <Link
                to={`/?date=${encodeURIComponent(m.date)}&home=${encodeURIComponent(m.home)}&away=${encodeURIComponent(m.away)}`}
                className="flex min-w-0 flex-1 items-center gap-1.5 font-semibold text-ink hover:text-accent"
              >
                <TeamAvatar name={m.home} cn={m.home_cn} size="xs" />
                <span className="truncate">{m.home_cn}</span>
                <span className="shrink-0 text-[11px] font-normal text-ink-3">vs</span>
                <span className="truncate">{m.away_cn}</span>
                <TeamAvatar name={m.away} cn={m.away_cn} size="xs" />
              </Link>
              <span className="shrink-0 rounded bg-ink px-2 py-0.5 text-[11px] font-bold text-white">
                {m.result.h} - {m.result.a}
              </span>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 text-[11px] text-ink-3">
              <span>
                倾向 <b className="font-semibold text-ink">{LEAN_LABEL[m.lean]}</b> ({pct(m.confidence, 0)}) ·{' '}
                {pct(m.probs.h, 0)}/{pct(m.probs.d, 0)}/{pct(m.probs.a, 0)}
              </span>
              {m.scores.length > 0 && (
                <span className="font-mono text-[10px] text-ink-2">候选 {m.scores.join(' / ')}</span>
              )}
            </div>
          </li>
        ))}
      </ul>

      {/* 桌面端：完整七列审计表 */}
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full min-w-[660px] border-collapse text-xs tabular">
          <thead>
            <tr className="border-b border-line-soft text-[11px] text-ink-3">
              <th className="py-2 text-left font-normal">日期 / 联赛</th>
              <th className="py-2 text-left font-normal">对阵（点击跳转详情）</th>
              <th className="py-2 text-right font-normal">赛前胜 / 平 / 负</th>
              <th className="py-2 text-center font-normal">赛前倾向</th>
              <th className="py-2 text-center font-normal">候选比分 (Top 3)</th>
              <th className="py-2 text-center font-normal">真实比分</th>
              <th className="py-2 text-right font-normal">核验结果</th>
            </tr>
          </thead>
          <tbody>
            {matches.map((m) => (
              <tr
                key={`${m.date}-${m.home}-${m.away}`}
                className="border-b border-line-soft last:border-b-0 hover:bg-canvas/65"
              >
                <td className="py-2 whitespace-nowrap">
                  <div className="flex items-center gap-1.5">
                    <span className="text-ink-3">{m.date.slice(5)}</span>
                    <LeagueBadge code={m.league} name={m.league_cn} />
                  </div>
                </td>
                <td className="py-2 font-semibold text-ink">
                  <Link
                    to={`/?date=${encodeURIComponent(m.date)}&home=${encodeURIComponent(m.home)}&away=${encodeURIComponent(m.away)}`}
                    className="inline-flex items-center gap-1.5 hover:text-accent hover:underline"
                  >
                    <TeamAvatar name={m.home} cn={m.home_cn} size="xs" />
                    <span>{m.home_cn}</span>
                    <span className="font-normal text-ink-3">vs</span>
                    <span>{m.away_cn}</span>
                    <TeamAvatar name={m.away} cn={m.away_cn} size="xs" />
                  </Link>
                  {m.steady && (
                    <span className="ml-1.5 rounded bg-emerald-100 px-1.5 py-px text-[10px] font-semibold text-emerald-800">
                      ⭐ 高置信
                    </span>
                  )}
                </td>
                <td className="py-2 text-right text-ink-2">
                  {pct(m.probs.h, 0)} / {pct(m.probs.d, 0)} / {pct(m.probs.a, 0)}
                </td>
                <td className="py-2 text-center">
                  <span className="font-semibold text-ink">
                    {LEAN_LABEL[m.lean]} ({pct(m.confidence, 0)})
                  </span>
                </td>
                <td className="py-2 text-center font-mono text-[11px] text-ink-2">
                  {m.scores.join(' / ')}
                </td>
                <td className="py-2 text-center">
                  <span className="rounded bg-ink px-2 py-0.5 font-bold text-white">
                    {m.result.h} - {m.result.a}
                  </span>
                </td>
                <td className="py-2 text-right whitespace-nowrap">
                  {m.correct ? (
                    <span className="inline-flex items-center gap-1 rounded bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                      ✓ 命中{m.score_top1_hit ? '·中首选比分' : m.score_top3_hit ? '·中候选比分' : ''}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
                      ✗ 未中{m.score_top3_hit ? '（中候选比分）' : ''}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}
