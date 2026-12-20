import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router'
import { Check, Crosshair } from 'lucide-react'
import { api, DATA_EVENT } from '../api/client'
import type {
  ArenaDayRecord,
  ArenaEquityPoint,
  ArenaResponse,
  ArenaScheduleInfo,
  ArenaTicket,
} from '../api/types'
import { useLicense } from '../lib/license'
import { pct } from '../lib/format'
import { Card, cx, EmptyState, ErrorState, LeagueBadge, Spinner, Tag, TeamAvatar } from '../components/ui'
import { dualVerifyIcon, dualVerifyTone, SignalPill, stripLeadingEmoji } from '../components/SignalBadge'
import { TermBadge } from '../components/TermHelp'

function fmtPts(v: number | null | undefined, signed = false): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const abs = Math.abs(v).toFixed(2)
  if (signed) {
    if (v > 0.004) return `+${abs} pts`
    if (v < -0.004) return `-${abs} pts`
    return '0.00 pts'
  }
  return `${v.toFixed(2)} pts`
}

function fmtComboType(raw?: string | null): string {
  if (!raw) return '联合样本'
  return raw.replace(/(\d+)串1/g, '$1场联合').replace(/串关/g, '联合验证')
}

function fmtComboTitle(raw?: string | null): string {
  if (!raw) return '量化研究组合'
  return raw.replace(/(\d+)串1/g, '$1场联合').replace(/串关/g, '联合验证')
}

function fmtShortTime(ts?: string | null): string {
  if (!ts) return '—'
  return ts.length >= 16 ? ts.slice(5, 16) : ts
}

export function ArenaPage() {
  const { status: license, openModal: openLicenseModal } = useLicense()
  const [data, setData] = useState<ArenaResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<Error | null>(null)
  const [expandedDate, setExpandedDate] = useState<string | null>(null)

  const load = useCallback(async (force = false) => {
    try {
      setError(null)
      const res = await api.arena(force)
      setData(res)
      setExpandedDate((prev) => prev ?? res.history[0]?.date ?? null)
    } catch (err) {
      setError(err instanceof Error ? err : new Error('加载 AI 足球研究项目失败'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load(false)
    const onData = () => void load(true)
    window.addEventListener(DATA_EVENT, onData)
    return () => window.removeEventListener(DATA_EVENT, onData)
  }, [load, license.active])

  return (
    <div className="mx-auto max-w-6xl space-y-3.5 animate-(--animate-fade-in)">
      {/* 顶部研究项目说明横幅 */}
      <section className="rounded-xl border border-line/90 bg-white p-4 shadow-(--shadow-card)">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-base font-bold tracking-tight text-ink">
                AI 足球赛事量化研究实验室
              </h1>
              <TermBadge term="arena_pts">单期 100 模拟分权重</TermBadge>
              <TermBadge term="lineup_rotation" tone="emerald">
                主波次核验官方首发后动态出单
              </TermBadge>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-ink-3">
              本项目是一项公开的 <b className="font-semibold text-ink-2">AI 足球赛事预测与多场组合决策研究实验</b>：
              系统每日整合全站概率模型、Dixon-Coles 对齐比分矩阵、市场因子波动、欧冠双线体能与<b className="font-semibold text-ink-2">赛前官方首发轮换评估</b>，
              优先等待主波次官方首发公布并严格于晚间研究窗口前动态发布（<b className="font-semibold text-ink-2">周中不晚于 21:30、周末不晚于 22:30</b>），由 DeepSeek 长推理模型在每期{' '}
              <b className="font-semibold text-ink-2">100 模拟研究分（pts）</b> 权重约束下自主构建 2~4 场联合验证样本（参照公开固定参考系数），完赛后自动核验净值变动。
              往期实验档案与当日量化研究组合在开源自托管版本中均完整开放可审计。
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Tag tone="emerald">Open-Core 完整开放</Tag>
          </div>
        </div>
      </section>

      {loading && !data ? (
        <Spinner label="正在加载 AI 量化研究档案…" />
      ) : error && !data ? (
        <ErrorState error={error} onRetry={() => void load(true)} />
      ) : !data ? (
        <EmptyState>暂无研究实验记录</EmptyState>
      ) : (
        <>
          {/* 1. 核心研究验证指标 KPI */}
          <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <KpiCard
              label="累计实验净值"
              value={data.summary.total_staked > 0 ? fmtPts(data.summary.cumulative_profit, true) : '0.00 pts'}
              sub={
                data.summary.total_staked > 0
                  ? `已核验权重 ${data.summary.total_staked.toFixed(0)} · 得分 ${data.summary.total_payout.toFixed(2)}`
                  : '等待首期实验完赛核验'
              }
              tone={
                data.summary.cumulative_profit > 0
                  ? 'emerald'
                  : data.summary.cumulative_profit < 0
                    ? 'red'
                    : 'neutral'
              }
            />
            <KpiCard
              label="累计净值变动率"
              value={data.summary.roi != null ? `${data.summary.roi > 0 ? '+' : ''}${pct(data.summary.roi, 1)}` : '—'}
              sub={data.summary.days_settled > 0 ? `按 ${data.summary.days_settled} 个已核验比赛日统计` : '待完赛核算'}
              tone={
                data.summary.roi != null
                  ? data.summary.roi > 0
                    ? 'emerald'
                    : data.summary.roi < 0
                      ? 'red'
                      : 'neutral'
                  : 'neutral'
              }
            />
            <KpiCard
              label="组合样本通过率"
              value={data.summary.ticket_win_rate != null ? pct(data.summary.ticket_win_rate, 1) : '—'}
              sub={`通过 ${data.summary.tickets_won} / 未通过 ${data.summary.tickets_lost}${data.summary.tickets_pending > 0 ? ` · 待核验 ${data.summary.tickets_pending}` : ''}`}
              tone="accent"
            />
            <KpiCard
              label="单场子项吻合率"
              value={data.summary.leg_win_rate != null ? pct(data.summary.leg_win_rate, 1) : '—'}
              sub={`吻合 ${data.summary.legs_won} / 已核验 ${data.summary.legs_won + data.summary.legs_lost} 场`}
              tone="accent"
            />
            <KpiCard
              label="实验周期与表现"
              value={`${data.summary.days_active} 期`}
              sub={
                data.summary.days_settled > 0
                  ? `正向 ${data.summary.days_won} 期 · 回撤 ${data.summary.days_lost} 期${
                      data.summary.streak_count >= 2
                        ? ` · 连续${data.summary.streak_count}期${data.summary.streak_type === 'win' ? '正向' : '回撤'}`
                        : ''
                    }`
                  : `单期模拟权重 ${data.daily_budget} pts`
              }
              className="col-span-2 lg:col-span-1"
            />
          </section>

          {/* 2. 当日 AI 研究组合方案（研究版专属区域） */}
          <TodayPlanSection
            today={data.today}
            plan={data.today_plan}
            schedule={data.schedule ?? null}
            onUnlock={() =>
              openLicenseModal('当日 AI 足球量化研究组合仅限研究版查阅，请先登录账号并兑换激活码即可解锁完整组合与推理笔记')
            }
          />

          {/* 3. 实验累计净值曲线 */}
          <EquityCurveCard points={data.equity_curve} />

          {/* 4. 历史实验复盘档案（全员公开透明可审计） */}
          <HistoryLedgerCard
            records={data.history}
            expandedDate={expandedDate}
            onToggle={(d) => setExpandedDate((prev) => (prev === d ? null : d))}
          />

          <p className="pb-2 text-center text-[11px] text-ink-3">
            研究与合规声明：本项目为 AI 足球赛事概率模型与多场组合决策量化研究实验，所有记录均基于抽象模拟积分（pts）与公开赛程固定系数进行样本外自动核验，不涉及任何真实或虚拟货币交易，不构成任何投注或购彩建议。
          </p>
        </>
      )}
    </div>
  )
}

function KpiCard({
  label,
  value,
  sub,
  tone = 'neutral',
  className,
}: {
  label: string
  value: string
  sub: string
  tone?: 'neutral' | 'accent' | 'emerald' | 'red'
  className?: string
}) {
  const color =
    tone === 'emerald'
      ? 'text-emerald-700'
      : tone === 'red'
        ? 'text-rose-600'
        : tone === 'accent'
          ? 'text-accent'
          : 'text-ink'
  return (
    <div className={cx('rounded-xl border border-line/90 bg-white p-3 shadow-(--shadow-card) sm:p-3.5', className)}>
      <div className="text-[11px] text-ink-3 sm:text-xs">{label}</div>
      <div className={cx('mt-1 text-lg font-bold tracking-tight tabular sm:text-xl', color)}>{value}</div>
      <div className="mt-1 text-[11px] text-ink-3 tabular">{sub}</div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 当日 AI 研究组合方案区（未激活服务端严格脱敏，VIP 展示完整方案与推理）       */
/* ------------------------------------------------------------------ */

function TodayPlanSection({
  today,
  plan,
  schedule,
  onUnlock,
}: {
  today: string
  plan: ArenaDayRecord | null
  schedule: ArenaScheduleInfo | null
  onUnlock: () => void
}) {
  if (!plan) {
    return (
      <Card
        title={`${today} 今日 AI 足球策略研究方案`}
        extra={
          <Tag tone="accent">
            {schedule?.trigger_time_label ? `⏳ 预约 ${schedule.trigger_time_label} 出单` : '等待主波次首发'}
          </Tag>
        }
      >
        <div className="rounded-lg border border-line-soft bg-canvas/55 px-4 py-5 text-center">
          <p className="text-xs font-semibold text-ink">
            {schedule?.trigger_time_label
              ? `等待主波次官方首发公布 · 预计 ${schedule.trigger_time_label} 自动发布`
              : '今日 AI 策略研究方案尚未发布'}
          </p>
          <p className="mt-1.5 text-[11px] leading-relaxed text-ink-3">
            {schedule?.reason ||
              '系统优先等待当日主波次开赛前约 25 分钟抓取官方首发与临场终盘系数后自动发布（周中不晚于 21:30，周末不晚于 22:30）。'}
          </p>
          {schedule && schedule.total_candidates > 0 && (
            <div className="mt-3 flex flex-wrap items-center justify-center gap-2 text-[11px] tabular">
              <span className="rounded-md border border-line-soft bg-white px-2 py-0.5 text-ink-2">
                今日候选 <b className="font-semibold text-ink">{schedule.total_candidates}</b> 场
              </span>
              {schedule.wave_kickoff_label && schedule.wave_match_count > 0 && (
                <span className="rounded-md border border-indigo-200/80 bg-indigo-50/70 px-2 py-0.5 text-indigo-800">
                  主波次 <b className="font-semibold">{schedule.wave_kickoff_label}</b>（{schedule.wave_match_count} 场集中开球）
                </span>
              )}
              <span className="rounded-md border border-emerald-200/80 bg-emerald-50/70 px-2 py-0.5 text-emerald-800">
                已获取官方首发 <b className="font-semibold">{schedule.lineup_ready_count}</b> 场
              </span>
            </div>
          )}
        </div>
      </Card>
    )
  }

  // 非研究版访客：严格锁定态（服务端已剥离全部比赛、选向、理由与思考链）
  if (plan.locked) {
    const isSkipped = plan.status === 'skipped' || plan.ticket_count === 0
    const fewMatches = isSkipped && plan.candidate_count < 2
    return (
      <Card
        title={`${plan.date} 今日 AI 足球量化研究方案`}
        extra={
          <div className="flex items-center gap-1.5">
            <Tag tone="amber">🔒 研究版专享</Tag>
            {plan.generated_at && (
              <span className="hidden text-[11px] text-ink-3 tabular sm:inline">
                发布于 {fmtShortTime(plan.generated_at)}
              </span>
            )}
          </div>
        }
      >
        <div className="rounded-xl border border-amber-200/80 bg-linear-to-br from-amber-50/75 via-white to-accent-soft/35 p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-bold text-ink">
                  {fewMatches
                    ? '今日五大联赛符合联合验证条件的公开赛程不足 2 场，实验室自动休测（0 pts）'
                    : isSkipped
                      ? '今日 AI 风险评估偏高，实验模型本期暂停采样（0 pts）'
                      : `今日 AI 已完成 ${plan.total_stake} pts 模拟研究权重组合配置`}
                </span>
                {plan.risk_label && <Tag tone="accent">风格：{plan.risk_label === '空仓' ? '休测' : plan.risk_label}</Tag>}
                {plan.parlay_types?.map((pt) => (
                  <Tag key={pt} tone="neutral">
                    {fmtComboType(pt)}
                  </Tag>
                ))}
              </div>
              <p className="mt-1 text-xs text-ink-2">
                {fewMatches
                  ? '五大联赛主要集中于周末比赛日；下方历史实验档案对所有访客公开开放。'
                  : isSkipped
                    ? '激活研究版可查阅 AI 今日风控评估笔记及后续每期完整研究组合。'
                    : `已从当日 ${plan.candidate_count} 场候选样本中构建 ${plan.ticket_count} 组联合验证样本（共 ${plan.total_legs} 场），理论最高评估得分 ${(plan.max_potential_payout ?? 0).toFixed(2)} pts。`}
              </p>
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={onUnlock}
                className="rounded-lg bg-accent px-4 py-2 text-xs font-semibold text-white shadow-xs transition-opacity hover:opacity-90"
              >
                查看完整方案
              </button>
            </div>
          </div>

          {!isSkipped && (
            <div className="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: Math.min(3, Math.max(1, plan.ticket_count)) }).map((_, i) => (
                <div
                  key={i}
                  className="rounded-lg border border-dashed border-amber-300/80 bg-white/80 p-3 backdrop-blur-xs"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-ink-2">🔒 研究组合样本 #{i + 1}</span>
                    <span className="rounded bg-amber-100 px-1.5 py-px text-[10px] font-medium text-amber-800">
                      研究版可见
                    </span>
                  </div>
                  <div className="mt-2.5 space-y-1.5">
                    <div className="h-3 w-4/5 rounded bg-line-soft/90" />
                    <div className="h-3 w-3/5 rounded bg-line-soft/75" />
                    <div className="h-2.5 w-2/3 rounded bg-line-soft/60" />
                  </div>
                </div>
              ))}
            </div>
          )}

          <p className="mt-3 text-[11px] text-ink-3">
            提示：下方「历史实验复盘档案」对所有访客完全开放，支持逐期核验 AI 赛前留痕与实际赛果表现。
          </p>
        </div>
      </Card>
    )
  }

  // 研究版完整展示今日研究方案
  const statusTag =
    plan.status === 'settled' ? (
      <Tag tone={(plan.net_profit ?? 0) >= 0 ? 'emerald' : 'red'}>
        已核验 · {fmtPts(plan.net_profit, true)}
      </Tag>
    ) : plan.status === 'partial' ? (
      <Tag tone="amber">部分已核验</Tag>
    ) : plan.status === 'skipped' ? (
      <Tag tone="neutral">本期休测</Tag>
    ) : (
      <Tag tone="accent">待赛果核验</Tag>
    )

  return (
    <Card
      title={`${plan.date} 今日 AI 足球量化研究方案`}
      extra={
        <div className="flex flex-wrap items-center gap-1.5">
          {statusTag}
          {(plan.lineup_verified_count ?? 0) > 0 && (
            <Tag tone="emerald" title="生成当日组合前已核验官方 11 人首发并完成轮换冲击评估">
              ✓ 核验首发 {plan.lineup_verified_count} 场
            </Tag>
          )}
          {plan.risk_label && <Tag tone="neutral">风格：{plan.risk_label === '空仓' ? '休测' : plan.risk_label}</Tag>}
          <span className="hidden text-[11px] text-ink-3 tabular sm:inline">
            分配权重 {plan.total_stake} / {plan.budget} pts · 样本池 {plan.candidate_count} 场 · {fmtShortTime(plan.generated_at)}
          </span>
        </div>
      }
    >
      <DayPlanBody plan={plan} />
    </Card>
  )
}

function DayPlanBody({ plan }: { plan: ArenaDayRecord }) {
  const budgetPct = Math.min(100, Math.round((plan.total_stake / Math.max(1, plan.budget)) * 100))
  const isFallback = plan.engine === 'fallback'

  return (
    <div className="space-y-3">
      {/* AI 研究总笔记 + 权重分配概览 + 折叠推理过程 */}
      {plan.strategy_note && (
        <div
          className={cx(
            'rounded-lg border p-3',
            isFallback
              ? 'border-amber-200/90 bg-amber-50/45'
              : 'border-accent/20 bg-accent-soft/35',
          )}
        >
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className={cx('font-semibold', isFallback ? 'text-amber-800' : 'text-accent')}>
                {isFallback ? '⚙️ 本地量化规则兜底笔记' : '🧪 DeepSeek 量化研究笔记'}
              </span>
              {isFallback && <Tag tone="amber">未走 DeepSeek · 无长推理链</Tag>}
            </div>
            <span className="text-ink-3 tabular">
              模拟权重分配 {plan.total_stake} / {plan.budget} pts（{budgetPct}%）
              {plan.max_potential_payout != null && plan.max_potential_payout > 0
                ? ` · 最高理论得分 ${plan.max_potential_payout.toFixed(2)} pts`
                : ''}
            </span>
          </div>
          <p className="mt-1 text-xs leading-relaxed text-ink-2">{plan.strategy_note}</p>
          {isFallback && plan.fallback_reason && (
            <p className="mt-1.5 rounded border border-amber-200/80 bg-white/80 px-2 py-1 text-[11px] text-amber-900">
              降级原因：{plan.fallback_reason}
            </p>
          )}
          {plan.reasoning && (
            <details className="mt-2 rounded-md border border-line-soft bg-white/75 px-2.5 py-1.5 text-[11px] text-ink-3">
              <summary className="cursor-pointer select-none font-medium text-ink-2 hover:text-accent">
                查看 DeepSeek 长推理分析过程（{plan.reasoning.length} 字）
              </summary>
              <div className="mt-1.5 max-h-56 overflow-y-auto whitespace-pre-wrap leading-relaxed text-ink-3">
                {plan.reasoning}
              </div>
            </details>
          )}
        </div>
      )}

      {plan.tickets.length === 0 ? (
        <div className="rounded-lg border border-line-soft bg-canvas/55 px-4 py-5 text-center text-xs text-ink-3">
          本期 AI 未配置联合样本（分配权重 0 pts，暂停采样观望）。
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {plan.tickets.map((t) => (
            <TicketCard key={t.id} ticket={t} />
          ))}
        </div>
      )}
    </div>
  )
}

function TicketCard({ ticket: t }: { ticket: ArenaTicket }) {
  const borderTone =
    t.status === 'won'
      ? 'border-emerald-300 bg-emerald-50/25'
      : t.status === 'lost'
        ? 'border-rose-200 bg-rose-50/20'
        : 'border-line bg-white'

  const badge =
    t.status === 'won' ? (
      <Tag tone="emerald">✓ 样本通过 {fmtPts(t.profit, true)}</Tag>
    ) : t.status === 'lost' ? (
      <Tag tone="red">✗ 未通过 -{t.stake.toFixed(0)} pts</Tag>
    ) : (
      <Tag tone="accent">⏳ 待核验</Tag>
    )

  return (
    <div className={cx('flex flex-col overflow-hidden rounded-xl border shadow-2xs', borderTone)}>
      {/* 组合头部 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft bg-canvas/60 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="rounded bg-ink px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
            {fmtComboType(t.parlay_type)}
          </span>
          <span className="text-xs font-bold text-ink">{fmtComboTitle(t.title)}</span>
          {t.tag && <Tag tone="neutral">{t.tag}</Tag>}
        </div>
        {badge}
      </div>

      {/* 模拟权重与组合系数条 */}
      <div className="grid grid-cols-3 divide-x divide-line-soft border-b border-line-soft bg-white/75 text-center text-[11px] tabular">
        <div className="py-1.5">
          <div className="text-[10px] text-ink-3">分配权重</div>
          <div className="font-bold text-ink">{t.stake} pts</div>
        </div>
        <div className="py-1.5">
          <div className="text-[10px] text-ink-3">组合系数</div>
          <div className="font-bold text-accent">{t.combined_odds.toFixed(2)}x</div>
        </div>
        <div className="py-1.5">
          <div className="text-[10px] text-ink-3">{t.status === 'pending' ? '理论评估得分' : '实际核验得分'}</div>
          <div
            className={cx(
              'font-bold',
              t.status === 'won'
                ? 'text-emerald-700'
                : t.status === 'lost'
                  ? 'text-ink-3 line-through'
                  : 'text-ink',
            )}
          >
            {t.status === 'pending' ? fmtPts(t.potential_payout) : fmtPts(t.payout)}
          </div>
        </div>
      </div>

      {/* 逐场样本明细 */}
      <div className="divide-y divide-line-soft px-3 py-1">
        {t.legs.map((lg, idx) => {
          const legTone =
            lg.status === 'won'
              ? 'text-emerald-700 bg-emerald-50 border-emerald-200'
              : lg.status === 'lost'
                ? 'text-rose-700 bg-rose-50 border-rose-200'
                : 'text-accent bg-accent-soft/70 border-accent/25'
          return (
            <div key={`${lg.match_num}-${idx}`} className="py-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                  <span className="rounded bg-canvas px-1.5 py-px font-mono text-[10px] font-semibold text-ink-2 tabular">
                    {lg.match_num}
                  </span>
                  <LeagueBadge code={lg.league} name={lg.league_cn} />
                  <Link
                    to={`/?date=${encodeURIComponent(lg.date)}&home=${encodeURIComponent(lg.home)}&away=${encodeURIComponent(lg.away)}`}
                    className="inline-flex max-w-full flex-wrap items-center gap-1 font-semibold text-ink hover:text-accent hover:underline"
                  >
                    <TeamAvatar name={lg.home} cn={lg.home_cn} size="xs" />
                    <span>{lg.home_cn}</span>
                    <span className="font-normal text-ink-3">vs</span>
                    <span>{lg.away_cn}</span>
                    <TeamAvatar name={lg.away} cn={lg.away_cn} size="xs" />
                  </Link>
                  {lg.result ? (
                    <span className="rounded bg-ink px-1.5 py-px font-mono text-[10px] font-bold text-white tabular">
                      {lg.result.h}:{lg.result.a}
                    </span>
                  ) : (
                    <span className="text-[10px] text-ink-3 tabular">{lg.time_bj}</span>
                  )}
                  {lg.lineup_verified && (
                    <span
                      className="inline-flex items-center gap-0.5 rounded-md border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium leading-tight text-emerald-700"
                      title="出单前已核验官方 11 人首发及常规主力完整度"
                    >
                      <Check className="h-3 w-3" strokeWidth={2.5} />
                      <span>官方首发</span>
                    </span>
                  )}
                  {lg.triple_verify_short && lg.triple_verify_tier && (
                    <SignalPill
                      icon={dualVerifyIcon(lg.triple_verify_tier, lg.both_diverge)}
                      label={stripLeadingEmoji(lg.triple_verify_short)}
                      tone={dualVerifyTone(lg.triple_verify_tier, lg.both_diverge, false)}
                      title="模型 + 市场审计 AI + 独立盲测 AI 三重交叉验证结论"
                    />
                  )}
                  {lg.blind_score_resonance && lg.resonance_score && (
                    <SignalPill
                      icon={Crosshair}
                      label={lg.resonance_score}
                      tone="score"
                      title={`盲测精确比分强共振 ${lg.resonance_score}（127 场历史实测 20.8% vs 基线 7.6%）`}
                    />
                  )}
                </div>

                <div className="flex shrink-0 items-center gap-1.5 tabular">
                  <span className={cx('rounded border px-1.5 py-0.5 text-[11px] font-bold', legTone)}>
                    {lg.pick_label} @{lg.odds.toFixed(2)}
                  </span>
                  {lg.status === 'won' && <span className="text-xs font-bold text-emerald-700">✓</span>}
                  {lg.status === 'lost' && <span className="text-xs font-bold text-rose-600">✗</span>}
                </div>
              </div>

              <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-3">
                <span className="leading-snug text-ink-2">{lg.reason || '模型胜率与公开系数综合评估'}</span>
                {lg.model_prob != null && (
                  <span className="shrink-0 font-mono text-[10px] tabular">
                    模型胜率 {pct(lg.model_prob, 0)}
                    {lg.ev != null ? ` · 返还系数 ${lg.ev.toFixed(2)}` : ''}
                  </span>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {/* 组合研究依据 */}
      {t.rationale && (
        <div className="mt-auto border-t border-line-soft bg-canvas/45 px-3 py-2 text-[11px] leading-relaxed text-ink-3">
          <span className="font-medium text-ink-2">研究依据：</span>
          {t.rationale}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 实验累计净值走势 SVG                                                 */
/* ------------------------------------------------------------------ */

function EquityCurveCard({ points }: { points: ArenaEquityPoint[] }) {
  if (points.length === 0) {
    return (
      <Card title="实验累计净值走势" extra="按已核验比赛日自动绘制">
        <div className="py-5 text-center text-xs text-ink-3">
          首期 AI 研究组合完赛核验后，将在此自动生成每日净值变动与累计实验收益曲线。
        </div>
      </Card>
    )
  }

  const W = 920
  const H = 205
  const padL = 52
  const padR = 20
  const padT = 18
  const padB = 30
  const pw = W - padL - padR
  const ph = H - padT - padB

  const vals = [0, ...points.map((p) => p.cumulative_profit)]
  const rawMin = Math.min(...vals)
  const rawMax = Math.max(...vals)
  const span = Math.max(rawMax - rawMin, 40)
  const lo = rawMin - span * 0.14
  const hi = rawMax + span * 0.14

  const sx = (i: number) => padL + (points.length <= 1 ? pw / 2 : (i / (points.length - 1)) * pw)
  const sy = (v: number) => padT + (1 - (v - lo) / (hi - lo)) * ph
  const zeroY = sy(0)
  const poly = points.map((p, i) => `${sx(i).toFixed(1)},${sy(p.cumulative_profit).toFixed(1)}`).join(' ')
  const lastProfit = points[points.length - 1]?.cumulative_profit ?? 0
  const strokeColor = lastProfit >= 0 ? '#059669' : '#e11d48'
  const ticks = [lo, lo + (hi - lo) / 3, lo + ((hi - lo) * 2) / 3, hi]
  const step = Math.max(1, Math.ceil(points.length / 10))

  return (
    <Card
      title="实验累计净值走势"
      extra={
        <span className={cx('font-semibold tabular', lastProfit >= 0 ? 'text-emerald-700' : 'text-rose-600')}>
          当前累计 {fmtPts(lastProfit, true)}（{points.length} 个核验日）
        </span>
      }
    >
      <div className="overflow-x-auto">
        <div className="min-w-[520px]">
          <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full select-none">
            {ticks.map((v, idx) => (
              <g key={idx}>
                <line x1={padL} y1={sy(v)} x2={padL + pw} y2={sy(v)} stroke="#e5e7eb" strokeWidth="1" />
                <text x={padL - 6} y={sy(v) + 3} textAnchor="end" className="fill-ink-3 text-[10px]">
                  {v >= 0 ? `+${Math.round(v)}` : Math.round(v)}
                </text>
              </g>
            ))}

            {/* 零基准参考线 */}
            <line
              x1={padL}
              y1={zeroY}
              x2={padL + pw}
              y2={zeroY}
              stroke="#94a3b8"
              strokeWidth="1.2"
              strokeDasharray="4 3"
            />

            {points.length > 1 && (
              <polyline fill="none" stroke={strokeColor} strokeWidth="2.4" points={poly} />
            )}

            {points.map((p, i) => {
              const up = p.profit >= 0
              return (
                <g key={p.date}>
                  <circle
                    cx={sx(i)}
                    cy={sy(p.cumulative_profit)}
                    r="4"
                    fill={up ? '#059669' : '#e11d48'}
                    stroke="#ffffff"
                    strokeWidth="1.3"
                  >
                    <title>
                      {p.date}：权重 {p.stake.toFixed(0)} pts · 核验得分 {p.payout.toFixed(2)} pts · 当期{' '}
                      {fmtPts(p.profit, true)} · 累计 {fmtPts(p.cumulative_profit, true)}
                    </title>
                  </circle>
                  {i % step === 0 && (
                    <text
                      x={sx(i)}
                      y={padT + ph + 16}
                      textAnchor="middle"
                      className="fill-ink-3 text-[10px]"
                    >
                      {p.date.slice(5)}
                    </text>
                  )}
                </g>
              )
            })}
          </svg>
        </div>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 历史研究实验复盘档案（所有人公开可查，点击展开完整组合明细）              */
/* ------------------------------------------------------------------ */

function HistoryLedgerCard({
  records,
  expandedDate,
  onToggle,
}: {
  records: ArenaDayRecord[]
  expandedDate: string | null
  onToggle: (date: string) => void
}) {
  return (
    <Card
      title={`历史研究实验复盘档案（共 ${records.length} 期）`}
      extra="赛前留痕公开可审计 · 点击任意日期展开组合明细"
    >
      {records.length === 0 ? (
        <div className="py-6 text-center text-xs text-ink-3">
          研究实验账本已初始化就绪；每期赛程完赛核验后将自动归档至此处，供所有访客公开复盘验证。
        </div>
      ) : (
        <div className="divide-y divide-line-soft">
          {records.map((rec) => {
            const open = expandedDate === rec.date
            const profit = rec.net_profit
            const wonCnt = rec.tickets.filter((t) => t.status === 'won').length
            return (
              <div key={rec.date} className="py-2 first:pt-0 last:pb-0">
                <button
                  type="button"
                  onClick={() => onToggle(rec.date)}
                  className="flex w-full flex-wrap items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors hover:bg-canvas/75"
                >
                  <div className="flex flex-wrap items-center gap-2 tabular">
                    <span className="font-mono font-bold text-ink">{rec.date}</span>
                    {rec.engine === 'fallback' && <Tag tone="amber">规则兜底</Tag>}
                    {rec.status === 'skipped' ? (
                      <Tag tone="neutral">休测 0 pts</Tag>
                    ) : (
                      <>
                        <Tag tone="neutral">{rec.ticket_count} 组研究样本</Tag>
                        <span className="text-ink-3">
                          权重 <b className="text-ink-2">{rec.total_stake} pts</b> · 核验得分{' '}
                          <b className="text-ink-2">{rec.total_payout.toFixed(2)} pts</b>
                        </span>
                        {rec.status === 'settled' && (
                          <span className="text-[11px] text-ink-3">
                            （通过 {wonCnt}/{rec.ticket_count}）
                          </span>
                        )}
                      </>
                    )}
                  </div>

                  <div className="flex items-center gap-2.5 tabular">
                    {rec.status === 'pending' ? (
                      <Tag tone="accent">待核验</Tag>
                    ) : rec.status === 'skipped' ? (
                      <span className="text-ink-3">0.00 pts</span>
                    ) : (
                      <span
                        className={cx(
                          'font-bold',
                          (profit ?? 0) > 0
                            ? 'text-emerald-700'
                            : (profit ?? 0) < 0
                              ? 'text-rose-600'
                              : 'text-ink-2',
                        )}
                      >
                        {fmtPts(profit, true)}
                        {rec.roi != null ? ` (${rec.roi > 0 ? '+' : ''}${pct(rec.roi, 0)})` : ''}
                      </span>
                    )}
                    <span className="text-[11px] text-ink-3">{open ? '收起 ▴' : '展开 ▾'}</span>
                  </div>
                </button>

                {open && (
                  <div className="mt-2 rounded-xl border border-line-soft bg-canvas/35 p-2 sm:p-3">
                    <DayPlanBody plan={rec} />
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </Card>
  )
}
