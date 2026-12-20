import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import {
  ArrowLeft,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  Crosshair,
  Flame,
  RefreshCw,
  Star,
  TrendingDown,
  TrendingUp,
  Trophy,
  X,
  Zap,
} from 'lucide-react'
import { api } from '../../api/client'
import type { JingcaiSaleMatch, MatchItem } from '../../api/types'
import { formatAhLine, LEAN_LABEL, matchCorrect, matchOutcome, pct } from '../../lib/format'
import { cx, LeagueBadge, Tag, TeamAvatar } from '../ui'
import { dualVerifyIcon, dualVerifyTone, SignalPill, stripLeadingEmoji } from '../SignalBadge'
import { TermBadge } from '../TermHelp'
import { PredictionTab } from './PredictionTab'
import { MarketTab } from './MarketTab'
import { InfoTab } from './InfoTab'
import { AiTab } from './AiTab'
import type { MatchAiBadge } from './MatchList'

type TabKey = 'prediction' | 'market' | 'info' | 'ai'

export function MatchDetail({
  match: m,
  jingcai,
  aiBadge,
  onPrev,
  onNext,
  onClose,
}: {
  match: MatchItem
  jingcai?: JingcaiSaleMatch | null
  aiBadge?: MatchAiBadge | null
  onPrev?: (() => void) | null
  onNext?: (() => void) | null
  onClose?: () => void
}) {
  const [tab, setTab] = useState<TabKey>('prediction')

  // 点开一场比赛时静默并发预热「市场因子（零外部额度）」与「AI 解读缓存」，切页签零等待
  useEffect(() => {
    void api.info(m.date, m.home, m.away, { stats: false, lineups: false }).catch(() => {})
    void api.matchAiCache(m.date, m.home, m.away).catch(() => {})
    void api.aiStatus().catch(() => {})
  }, [m.date, m.home, m.away])

  const statusText = m.result ? '已完场' : m.stale ? '赛果待更新' : '未开赛'
  const hot = m.alerts.includes('hot_favorite')
  const trap = m.alerts.includes('retail_trap') || m.pnl_signal === 'retail_trap'
  const drift = m.alerts.includes('live_drift')
  const rotFav = m.alerts.includes('lineup_rotation')
  const rotSide = m.lineup_heavy_side ?? null
  const hasHeavyRot = Boolean(rotFav || rotSide)
  const rotSideLabel =
    rotSide === 'both' ? '双方大幅轮换' : rotSide === 'home' ? '主大幅轮换' : rotSide === 'away' ? '客大幅轮换' : '首发大幅轮换'
  const steam = m.move_signal === 'steam' && !hot && !drift
  const steady = m.conviction === 'high'
  const uclText =
    m.ucl_home && m.ucl_away
      ? `主:${m.ucl_home} · 客:${m.ucl_away}`
      : m.ucl_home
        ? `主:${m.ucl_home}`
        : m.ucl_away
          ? `客:${m.ucl_away}`
          : null
  const verdict = matchCorrect(m)
  const actualOutcome = m.outcome ?? matchOutcome(m.result)

  return (
    <div className="space-y-3 animate-(--animate-fade-in)">
      {/* 头部：记分牌卡片 */}
      <section className="overflow-hidden rounded-xl border border-line/85 bg-white shadow-(--shadow-card)">
        {/* 顶栏：移动端返回按钮 + 联赛 + 时间 + 状态标签 + 上下场导航 */}
        <div className="flex flex-wrap items-center gap-1.5 border-b border-line-soft bg-canvas/55 px-3.5 py-2 text-xs text-ink-3 tabular sm:gap-2 sm:px-4">
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-accent/30 bg-accent-soft px-2 text-xs font-semibold text-accent lg:hidden"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>赛程</span>
            </button>
          )}
          <LeagueBadge code={m.league} name={m.league_cn} />
          <span
            className="font-medium text-ink-2"
            title={
              m.time && m.time_bj && m.time !== m.time_bj
                ? `英国时间 ${m.time} · 北京时间 ${m.time_bj}`
                : undefined
            }
          >
            {m.time_bj || m.time ? `${m.date.slice(5)} ${m.time_bj || m.time}` : m.date}
          </span>
          {jingcai && (
            <Tag tone="neutral" title="公开赛程官方收录编号">
              {jingcai.match_num}
            </Tag>
          )}
          <Tag tone={m.result ? 'emerald' : m.stale ? 'amber' : 'neutral'}>{statusText}</Tag>
          {steady && (
            <TermBadge term="high_conviction">
              <span className="inline-flex items-center gap-1">
                <Star className="h-3 w-3" />
                高置信
              </span>
            </TermBadge>
          )}
          {steam && (
            <TermBadge term="steam" detail={m.move_note}>
              <span className="inline-flex items-center gap-1">
                <TrendingUp className="h-3 w-3" />
                正向强化
              </span>
            </TermBadge>
          )}
          {hasHeavyRot && (
            <TermBadge
              term="lineup_rotation"
              tone={rotFav ? 'red' : 'amber'}
              detail={m.lineup_note}
            >
              <span className="inline-flex items-center gap-1">
                <RefreshCw className="h-3 w-3" />
                {rotSideLabel}
              </span>
            </TermBadge>
          )}
          {uclText && (
            <TermBadge
              term="ucl_fatigue"
              detail={`本场欧冠双线提示：${uclText}（4 天内涉及欧冠赛事）`}
            >
              <span className="inline-flex items-center gap-1">
                <Trophy className="h-3 w-3" />
                {uclText}
              </span>
            </TermBadge>
          )}
          {verdict === true && (
            <Tag
              tone="neutral"
              title={`模型倾向 ${m.lean ? LEAN_LABEL[m.lean] : ''}，实际赛果 ${actualOutcome ? LEAN_LABEL[actualOutcome] : ''}`}
            >
              <Check className="h-3 w-3 text-emerald-600" strokeWidth={2.5} />
              <span>模型吻合</span>
            </Tag>
          )}
          {verdict === false && (
            <Tag
              tone="neutral"
              title={`模型倾向 ${m.lean ? LEAN_LABEL[m.lean] : ''}，实际赛果 ${actualOutcome ? LEAN_LABEL[actualOutcome] : ''}`}
            >
              <X className="h-3 w-3 text-rose-500" strokeWidth={2.5} />
              <span>模型未中</span>
            </Tag>
          )}
          {m.score_correct && <Tag tone="indigo">精确比分吻合</Tag>}

          <div className="ml-auto flex items-center gap-1">
            {(onPrev || onNext) && (
              <div className="flex items-center">
                <button
                  type="button"
                  disabled={!onPrev}
                  onClick={() => onPrev?.()}
                  title="上一场比赛 (↑)"
                  className="inline-flex h-7 items-center justify-center rounded-l-md border border-line bg-white px-2 text-ink-2 hover:bg-canvas hover:text-ink disabled:opacity-35 sm:h-6 sm:px-1.5"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  disabled={!onNext}
                  onClick={() => onNext?.()}
                  title="下一场比赛 (↓)"
                  className="-ml-px inline-flex h-7 items-center justify-center rounded-r-md border border-line bg-white px-2 text-ink-2 hover:bg-canvas hover:text-ink disabled:opacity-35 sm:h-6 sm:px-1.5"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                title="返回当日赛程全景看板"
                className="hidden h-6 rounded-md border border-line bg-white px-2 text-[11px] text-ink-2 hover:border-accent/40 hover:text-accent lg:inline-flex lg:items-center"
              >
                当日看板
              </button>
            )}
          </div>
        </div>

        {/* 主客队大记分牌 */}
        <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2 px-3.5 py-3.5 sm:gap-3 sm:px-4 sm:py-4">
          <TeamSide name={m.home} cn={m.home_cn} side="主队" align="right" tone="home" />

          <div className="flex min-w-18 flex-col items-center justify-center text-center tabular sm:min-w-22">
            {m.result ? (
              <div className="rounded-xl bg-brand-1 px-3 py-1.5 font-mono text-lg font-bold tracking-tight text-white sm:px-3.5 sm:text-xl">
                {m.result.h} : {m.result.a}
              </div>
            ) : (
              <div className="rounded-xl border border-line bg-canvas px-2.5 py-1.5 sm:px-3">
                <div className="text-xs font-bold tracking-widest text-ink-3">VS</div>
                {m.score_top && (
                  <div className="mt-0.5 font-mono text-xs font-semibold text-accent" title="最可能比分">
                    首选 {m.score_top}
                  </div>
                )}
              </div>
            )}

            <div className="mt-1.5 flex flex-wrap items-center justify-center gap-1 text-[11px] text-ink-3">
              {m.lean && (
                <span>
                  倾向{LEAN_LABEL[m.lean]}
                  {m.confidence != null ? ` ${pct(m.confidence, 0)}` : ''}
                </span>
              )}
              {m.ah && <span className="font-mono">· 让 {formatAhLine(m.ah.line)}</span>}
            </div>
          </div>

          <TeamSide name={m.away} cn={m.away_cn} side="客队" align="left" tone="away" />
        </div>

        {/* 顶部一行核心速览条：1 秒看完「方向 + 三重验证 + 比分共振 + 风险状态」 */}
        {m.lean && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line-soft bg-canvas/35 px-3.5 py-2 text-xs tabular sm:px-4">
            <span className="font-semibold text-ink">
              {LEAN_LABEL[m.lean]}
              {m.confidence != null ? ` ${pct(m.confidence, 0)}` : ''}
            </span>
            <span className="text-line">|</span>
            {m.dual_verify ? (
              <>
                <SignalPill
                  icon={dualVerifyIcon(m.dual_verify.tier, m.dual_verify.both_diverge)}
                  label={stripLeadingEmoji(m.dual_verify.short)}
                  tone={dualVerifyTone(m.dual_verify.tier, m.dual_verify.both_diverge)}
                  title={m.dual_verify.note}
                />
                {m.dual_verify.score_resonance && (
                  <SignalPill
                    icon={Crosshair}
                    label={`${m.dual_verify.blind_score_resonance ? '比分强共振' : '比分共振'} ${
                      m.dual_verify.resonance_score ??
                      m.dual_verify.blind_scores?.[0] ??
                      m.dual_verify.ai_scores[0] ??
                      ''
                    }`}
                    tone="score"
                  />
                )}
              </>
            ) : !m.result ? (
              <SignalPill icon={Clock} label="等待三重验证 (18:10)" tone="neutral" />
            ) : null}
            {hot ? (
              <SignalPill icon={Flame} label="极端过热" tone="risk" />
            ) : trap ? (
              <SignalPill icon={Zap} label="方向分歧" tone="caution" />
            ) : drift ? (
              <SignalPill icon={TrendingDown} label="临场异动" tone="caution" />
            ) : hasHeavyRot ? (
              <SignalPill icon={RefreshCw} label={rotSideLabel} tone={rotFav ? 'risk' : 'caution'} />
            ) : (
              <span className="ml-auto hidden text-[11px] text-ink-3 sm:inline">无市场红线预警</span>
            )}
          </div>
        )}

        {/* 市场因子偏离提醒横条（仅在存在明确风控警报时展开） */}
        {(hot || trap || drift) && (
          <div
            className={cx(
              'mx-3.5 mb-2.5 mt-2 flex flex-wrap items-center gap-2 rounded-lg border px-3 py-1.5 text-xs sm:mx-4',
              hot
                ? 'border-rose-200 bg-rose-50/75 text-rose-800'
                : 'border-amber-200 bg-amber-50/75 text-amber-900',
            )}
          >
            <span className="inline-flex items-center gap-1 font-semibold">
              {hot ? <Flame className="h-3.5 w-3.5" /> : trap ? <Zap className="h-3.5 w-3.5" /> : <TrendingDown className="h-3.5 w-3.5" />}
              <span>{hot ? '极端过热加深' : trap ? '方向分歧警示' : '临场系数异动'}</span>
            </span>
            <span className="text-[11px] opacity-90">
              {hot
                ? '历史回测显示此类深度让球且继续加深的强队样本偏差显著，建议结合基本面谨慎研判。'
                : (m.pnl_note ?? '低溢价核心基准与主流参考源看好方向相反，存在显著方向分歧。')}
            </span>
          </div>
        )}

        {hasHeavyRot && (
          <div
            className={cx(
              'mx-3.5 mb-2.5 mt-1 flex flex-wrap items-center gap-2 rounded-lg border px-3 py-1.5 text-xs sm:mx-4',
              rotFav
                ? 'border-rose-200 bg-rose-50/75 text-rose-800'
                : 'border-amber-200 bg-amber-50/75 text-amber-900',
            )}
          >
            <span className="inline-flex items-center gap-1 font-semibold">
              <RefreshCw className="h-3.5 w-3.5" />
              <span>{rotFav ? `官方首发大幅轮换预警（${rotSideLabel}）` : `官方首发大幅轮换提示（${rotSideLabel}）`}</span>
            </span>
            <span className="text-[11px] opacity-95">
              {m.lineup_note ?? '官方首发显示常规主力缺席较多，建议结合阵容完整度与赛前市场基准综合评估。'}
            </span>
          </div>
        )}
      </section>

      {/* 吸顶四页签导航：手机端滚动阅读长报告时始终固定在顶部，切页零来回滑动 */}
      <nav
        className="sticky top-0 z-20 grid grid-cols-4 gap-1 rounded-xl border border-line/85 bg-white/95 p-1.5 shadow-(--shadow-card) backdrop-blur-sm sm:flex sm:gap-1.5 sm:px-3"
        aria-label="单场分析页签"
      >
        {(
          [
            ['prediction', '概率模型'],
            ['market', '市场因子'],
            ['info', '阵容伤停'],
            ['ai', 'AI 情报'],
          ] as const
        ).map(([k, label]) => {
          const isActive = tab === k
          return (
            <button
              key={k}
              type="button"
              onClick={() => setTab(k)}
              className={cx(
                'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-1.5 text-xs font-medium transition-colors sm:px-3.5',
                isActive
                  ? 'bg-ink text-white'
                  : 'text-ink-2 hover:bg-canvas hover:text-ink',
              )}
            >
              <span>{label}</span>
              {k === 'ai' && aiBadge === 'fresh' && (
                <>
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 sm:hidden" />
                  <span
                    className={cx(
                      'hidden rounded px-1.5 py-px text-[10px] font-semibold sm:inline',
                      isActive ? 'bg-emerald-400/25 text-emerald-200' : 'bg-emerald-50 text-emerald-700',
                    )}
                  >
                    已缓存
                  </span>
                </>
              )}
            </button>
          )
        })}
      </nav>

      {tab === 'prediction' ? (
        <PredictionTab match={m} onOpenAi={() => setTab('ai')} />
      ) : tab === 'market' ? (
        <MarketTab match={m} />
      ) : tab === 'info' ? (
        <InfoTab match={m} />
      ) : (
        <AiTab key={`${m.date}-${m.home}-${m.away}`} match={m} />
      )}
    </div>
  )
}

function TeamSide({
  name,
  cn,
  side,
  align,
  tone,
}: {
  name: string
  cn: string
  side: string
  align: 'left' | 'right'
  tone: 'home' | 'away'
}) {
  return (
    <div
      className={cx(
        'flex min-w-0 flex-col items-center gap-1.5 text-center sm:gap-2.5',
        align === 'right' ? 'sm:flex-row-reverse sm:text-right' : 'sm:flex-row sm:text-left',
      )}
    >
      <TeamAvatar name={name} cn={cn} size="md" tone={tone} />
      <div className="min-w-0 w-full sm:flex-1">
        <Link
          to={`/team/${encodeURIComponent(name)}`}
          className="block truncate text-[13px] font-bold tracking-tight text-ink hover:text-accent sm:text-[15px]"
        >
          {cn}
        </Link>
        <div className="truncate text-[10px] text-ink-3 sm:text-[11px]">
          {side}
          <span className="hidden sm:inline"> · {name}</span>
        </div>
      </div>
    </div>
  )
}
