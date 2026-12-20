import { useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  Crosshair,
  Flame,
  Scale,
  Shield,
  Star,
  X,
  Zap,
} from 'lucide-react'
import { api } from '../../api/client'
import type { Lean, MatchItem, Prediction, ScoreProb } from '../../api/types'
import { useAsync } from '../../hooks/useAsync'
import { LEAN_LABEL, matchCorrect, matchOutcome, pct } from '../../lib/format'
import { ProbBars } from '../ProbBars'
import { Card, cx, DetailSkeleton, ErrorState, Tag } from '../ui'
import { dualVerifyIcon, SignalPill, stripLeadingEmoji } from '../SignalBadge'
import { TermBadge, TermHint } from '../TermHelp'
import { LineupShockCard, ScheduleFatigueCard } from './ContextCards'

export function PredictionTab({ match, onOpenAi }: { match: MatchItem; onOpenAi?: () => void }) {
  const state = useAsync(
    () => api.prediction(match.date, match.home, match.away),
    [match.date, match.home, match.away],
  )

  if (state.status === 'loading' || state.status === 'idle') return <DetailSkeleton />
  if (state.status === 'error') return <ErrorState error={state.error} onRetry={state.retry} />
  return <PredictionView p={state.data} onOpenAi={onOpenAi} />
}

function PredictionView({ p, onOpenAi }: { p: Prediction; onOpenAi?: () => void }) {
  const xgHome = p.expected_goals.home
  const xgAway = p.expected_goals.away
  const xgTotal = Math.max(0.01, xgHome + xgAway)
  const xgHomeShare = Math.round((xgHome / xgTotal) * 100)
  const outcome = p.outcome ?? matchOutcome(p.result)
  const correct = matchCorrect(p)
  const isMarketEngine = p.source !== 'stat_model'

  return (
    <div className="space-y-3 animate-(--animate-fade-in)">
      {/* 1. 胜平负概率模型卡片 */}
      <Card
        title="胜平负概率分布"
        extra={
          <div className="flex flex-wrap items-center gap-1.5">
            {p.conviction === 'high' && (
              <TermBadge term="high_conviction">
                <span className="inline-flex items-center gap-1">
                  <Star className="h-3 w-3" />
                  高置信样本
                </span>
              </TermBadge>
            )}
            {p.conviction === 'tight' && (
              <TermBadge term="tight">
                <span className="inline-flex items-center gap-1">
                  <Scale className="h-3 w-3" />
                  三项接近·平局高发
                </span>
              </TermBadge>
            )}
            {correct === true && (
              <Tag tone="neutral">
                <Check className="h-3 w-3 text-emerald-600" strokeWidth={2.5} />
                模型吻合
              </Tag>
            )}
            {correct === false && (
              <Tag tone="neutral">
                <X className="h-3 w-3 text-rose-500" strokeWidth={2.5} />
                模型未中
              </Tag>
            )}
            {p.score_correct && <Tag tone="indigo">精确比分吻合</Tag>}
          </div>
        }
      >
        <ProbBars
          model={p.probs}
          outcome={outcome}
          labels={{ h: `主胜 ${p.home_cn}`, a: `客胜 ${p.away_cn}` }}
        />

        <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-line-soft pt-3 text-xs">
          <span className="text-ink-3">模型倾向</span>
          <span className="font-bold text-ink">{LEAN_LABEL[p.lean]}</span>
          <Tag tone="accent" title="最高项模型概率">
            置信度 {p.confidence_label} · {pct(p.confidence)}
          </Tag>
          {outcome && (
            <span className="text-[11px] text-ink-2 tabular">
              · 实际赛果：<b className="font-semibold text-ink">{LEAN_LABEL[outcome]}</b>
            </span>
          )}
          <span className="ml-auto inline-flex items-center gap-1 text-[11px] text-ink-3">
            <span>{isMarketEngine ? '引擎：低溢价市场基准 Shin 去溢价' : '引擎：多维双尺度特征模型'}</span>
            {isMarketEngine && <TermHint term="power_devig" />}
          </span>
        </div>

        {p.pnl && p.pnl.note && (
          <div
            className={cx(
              'mt-2.5 flex flex-wrap items-start gap-2 rounded-lg border px-3 py-2 text-[11px] leading-relaxed',
              p.pnl.signal === 'retail_trap'
                ? 'border-amber-200 bg-amber-50/75 text-amber-900'
                : p.pnl.signal === 'popular_bias'
                  ? 'border-slate-200 bg-slate-50/80 text-ink-2'
                  : p.pnl.signal === 'sharp_shield'
                    ? 'border-sky-200 bg-sky-50/75 text-sky-900'
                    : 'border-line-soft bg-canvas/45 text-ink-2',
            )}
          >
            {p.pnl.signal === 'retail_trap' ? (
              <TermBadge term="retail_trap" detail={p.pnl.note}>
                <span className="inline-flex items-center gap-1">
                  <Zap className="h-3 w-3" />
                  方向分歧警示
                </span>
              </TermBadge>
            ) : p.pnl.signal === 'popular_bias' ? (
              <TermBadge term="popular_bias" detail={p.pnl.note}>
                <span className="inline-flex items-center gap-1">
                  <Flame className="h-3 w-3" />
                  热门偏向
                </span>
              </TermBadge>
            ) : p.pnl.signal === 'sharp_shield' ? (
              <TermBadge term="sharp_shield" detail={p.pnl.note}>
                <span className="inline-flex items-center gap-1">
                  <Shield className="h-3 w-3" />
                  基准一致强化
                </span>
              </TermBadge>
            ) : (
              <span className="inline-flex shrink-0 items-center gap-1 font-semibold">
                <Check className="h-3 w-3 text-emerald-600" />
                多源基准一致
              </span>
            )}
            <span className="min-w-0 flex-1">{p.pnl.note}</span>
          </div>
        )}
      </Card>

      {/* 1.5 模型 + 双轨 AI 三重交叉验证卡片（未到点核验时明确提示「等待三重验证」） */}
      <TripleVerifyCard p={p} outcome={outcome} onOpenAi={onOpenAi} />

      {/* 2. 官方首发轮换评估与双线体能对照（赛前官方首发公布或存在欧冠双线/显著休整差时展示） */}
      {p.lineup_shock && (
        <LineupShockCard shock={p.lineup_shock} homeCn={p.home_cn} awayCn={p.away_cn} />
      )}
      {p.schedule && (
        <ScheduleFatigueCard
          schedule={p.schedule}
          homeCn={p.home_cn}
          awayCn={p.away_cn}
          onlyNotable
        />
      )}

      {/* 3. 预期进球、大小球与最可能比分合一卡片 */}
      <Card
        title="进球预期与最可能比分"
        extra={
          <span className="inline-flex items-center gap-1 tabular">
            <span>
              总预期 <b className="font-semibold text-ink">{p.expected_goals.total.toFixed(2)}</b> 球
            </span>
            <TermHint term="dixon_coles" />
          </span>
        }
      >
        <div className="mb-3 rounded-lg border border-line-soft bg-canvas/50 p-2.5">
          <div className="flex items-center justify-between gap-2 text-[11px] tabular sm:text-xs">
            <span className="truncate font-semibold text-home">
              {p.home_cn} {xgHome.toFixed(2)} 球
            </span>
            <span className="hidden shrink-0 text-[11px] text-ink-3 sm:inline">预期进球分配</span>
            <span className="truncate font-semibold text-away">
              {xgAway.toFixed(2)} 球 {p.away_cn}
            </span>
          </div>
          <div className="mt-1.5 flex h-2 w-full gap-0.5 overflow-hidden rounded-full bg-line-soft">
            <div className="h-full bg-home transition-all" style={{ width: `${xgHomeShare}%` }} />
            <div className="h-full bg-away transition-all" style={{ width: `${100 - xgHomeShare}%` }} />
          </div>
        </div>

        <div className="grid grid-cols-3 gap-1.5 sm:gap-2.5">
          <Stat
            label="合计预期进球"
            value={p.expected_goals.total.toFixed(2)}
            sub={`主 ${xgHome.toFixed(2)} · 客 ${xgAway.toFixed(2)}`}
            pctBar={Math.min(1, p.expected_goals.total / 4)}
          />
          <Stat
            label="大 2.5 球"
            value={pct(p.over25)}
            sub={`小 2.5 球 ${pct(1 - p.over25)}`}
            pctBar={p.over25}
          />
          <Stat
            label="双方进球 (BTTS)"
            value={pct(p.btts)}
            sub={`一方零封 ${pct(1 - p.btts)}`}
            pctBar={p.btts}
          />
        </div>

        {p.score_top.length > 0 && (
          <div className="mt-3 border-t border-line-soft pt-3">
            <ScoreSection p={p} />
          </div>
        )}
      </Card>
    </div>
  )
}

function Stat({
  label,
  value,
  sub,
  pctBar,
}: {
  label: string
  value: string
  sub?: string
  pctBar?: number
}) {
  return (
    <div className="rounded-lg border border-line-soft bg-canvas/40 px-2 py-1.5 sm:px-2.5 sm:py-2">
      <div className="truncate text-[10px] text-ink-3 sm:text-[11px]">{label}</div>
      <div className="mt-0.5 text-sm font-bold text-ink tabular sm:text-base">{value}</div>
      {pctBar != null && (
        <div className="my-1.5 h-1 w-full overflow-hidden rounded-full bg-line-soft">
          <div
            className="h-full rounded-full bg-accent/75"
            style={{ width: `${Math.max(4, Math.min(100, Math.round(pctBar * 100)))}%` }}
          />
        </div>
      )}
      {sub && <div className="truncate text-[10px] text-ink-3 tabular">{sub}</div>}
    </div>
  )
}

function scoreOutcome(score: string): Lean | null {
  const parts = score.split('-')
  if (parts.length !== 2) return null
  const h = Number(parts[0])
  const a = Number(parts[1])
  if (!Number.isFinite(h) || !Number.isFinite(a)) return null
  return h > a ? 'H' : h < a ? 'A' : 'D'
}

function ScoreSection({ p }: { p: Prediction }) {
  const items = p.score_top.slice(0, 6)
  const rawTop = items[0] ?? null
  const leanPick: ScoreProb | null =
    p.lean_score ?? items.find(([sc]) => scoreOutcome(sc) === p.lean) ?? rawTop
  const hasHedgeDraw = Boolean(
    rawTop && leanPick && rawTop[0] !== leanPick[0] && scoreOutcome(rawTop[0]) === 'D',
  )
  const hasOtherMode = Boolean(
    rawTop && leanPick && rawTop[0] !== leanPick[0] && !hasHedgeDraw,
  )
  const mat = p.matrix_1x2 ?? p.probs

  // 若主推首选比分因尾差极小未进入前 6，将其补入展示
  const displayItems =
    leanPick && !items.some(([sc]) => sc === leanPick[0])
      ? [leanPick, ...items.slice(0, 5)]
      : items

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
        <div className="flex flex-wrap items-center gap-1.5">
          {leanPick && (
            <span className="inline-flex items-center gap-1 rounded-md border border-accent/30 bg-accent-soft/60 px-2 py-0.5 font-semibold text-accent tabular">
              <span>{LEAN_LABEL[p.lean]}方向首选</span>
              <span className="font-mono">{leanPick[0]}</span>
              <span className="font-normal">({pct(leanPick[1])})</span>
            </span>
          )}
          {hasHedgeDraw && rawTop && (
            <span
              className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 font-medium text-amber-800 tabular"
              title="平局概率高度集中在 1-1 单格，而胜方总概率分散在十余个比分中，因此单格最高可能为平局比分"
            >
              <span>平局高发格</span>
              <span className="font-mono font-semibold">{rawTop[0]}</span>
              <span>({pct(rawTop[1])})</span>
            </span>
          )}
          {hasOtherMode && rawTop && (
            <span className="inline-flex items-center gap-1 rounded-md border border-line bg-canvas px-2 py-0.5 text-ink-2 tabular">
              <span>单格最高</span>
              <span className="font-mono font-semibold">{rawTop[0]}</span>
              <span>({pct(rawTop[1])})</span>
            </span>
          )}
        </div>
        <span className="text-[10px] text-ink-3 tabular" title="比分矩阵所有主胜/平局/客胜比分概率相加总和">
          矩阵合计：主 {pct(mat.h, 1)} · 平 {pct(mat.d, 1)} · 客 {pct(mat.a, 1)}
        </span>
      </div>

      <ScoreTop
        items={displayItems}
        leanScore={leanPick?.[0] ?? null}
        hedgeScore={hasHedgeDraw && rawTop ? rawTop[0] : null}
      />

      {hasHedgeDraw && rawTop && leanPick && (
        <p className="mt-2 text-[10px] leading-relaxed text-ink-3">
          说明：矩阵内所有{LEAN_LABEL[p.lean]}比分合计为{' '}
          <b className="text-ink-2">{pct(p.lean === 'H' ? mat.h : mat.a, 1)}</b>（与核心胜平负完全一致），因胜局分散在{' '}
          {leanPick[0]} 等多个比分而平局集中在 {rawTop[0]} 单格，故单格概率 {rawTop[0]} 略高，已单独标出供防平参考。
        </p>
      )}
    </div>
  )
}

function ScoreTop({
  items,
  leanScore,
  hedgeScore,
}: {
  items: [string, number][]
  leanScore: string | null
  hedgeScore: string | null
}) {
  const max = Math.max(...items.map(([, v]) => v), 0.01)
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {items.map(([score, v]) => {
        const isLeanPick = score === leanScore
        const isHedge = !isLeanPick && score === hedgeScore
        return (
          <div
            key={score}
            className={cx(
              'rounded-lg border px-2.5 py-2 tabular',
              isLeanPick
                ? 'border-accent/40 bg-accent-soft/50'
                : isHedge
                  ? 'border-amber-200 bg-amber-50/55'
                  : 'border-line-soft bg-canvas/45',
            )}
          >
            <div className="flex items-baseline justify-between gap-1">
              <div className="flex items-center gap-1">
                <span
                  className={cx(
                    'font-mono text-sm font-bold',
                    isLeanPick ? 'text-accent' : isHedge ? 'text-amber-800' : 'text-ink',
                  )}
                >
                  {score}
                </span>
                {isLeanPick && (
                  <span className="rounded bg-accent/15 px-1 py-px text-[9px] font-semibold text-accent">
                    倾向首选
                  </span>
                )}
                {isHedge && (
                  <span className="rounded bg-amber-100 px-1 py-px text-[9px] font-semibold text-amber-800">
                    平局高发
                  </span>
                )}
              </div>
              <span
                className={cx(
                  'text-xs font-semibold',
                  isLeanPick ? 'text-accent' : isHedge ? 'text-amber-800' : 'text-ink-2',
                )}
              >
                {pct(v)}
              </span>
            </div>
            <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-line-soft">
              <div
                className={cx(
                  'h-full rounded-full',
                  isLeanPick ? 'bg-accent' : isHedge ? 'bg-amber-500/80' : 'bg-ink-3/55',
                )}
                style={{ width: `${(v / max) * 100}%` }}
              />
            </div>
          </div>
        )
      })}
    </div>
  )
}

function TripleVerifyCard({
  p,
  outcome,
  onOpenAi,
}: {
  p: Prediction
  outcome: Lean | null
  onOpenAi?: () => void
}) {
  const [noteOpen, setNoteOpen] = useState(false)
  const dv = p.dual_verify ?? null
  const modeScore = p.score_top[0]?.[0] ?? null
  const isFinished = outcome !== null

  // 2026-11-29 之前的历史赛季无赛前 AI 留痕，直接隐藏避免干扰旧赛季复盘
  if (!dv && isFinished && p.date < '2026-11-29') {
    return null
  }

  // 场景 A：尚未到点完成赛前双轨 AI 核验（未开赛场次）
  if (!dv && !isFinished) {
    return (
      <Card
        title="三重交叉验证"
        extra={
          <div className="flex flex-wrap items-center gap-1.5">
            <SignalPill icon={Clock} label="等待三重验证" tone="neutral" />
            <TermBadge term="dual_verify" tone="neutral">
              原理
            </TermBadge>
          </div>
        }
      >
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-dashed border-line bg-canvas/55 px-3 py-2 text-xs leading-relaxed text-ink-2">
          <div className="flex items-start gap-2">
            <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-3" />
            <span>
              <b className="font-semibold text-ink">等待赛前核验</b> · 每日 <b className="font-mono font-semibold text-ink">18:10</b> 统一完成「市场审计 + 独立盲测」双轨验证。
            </span>
          </div>
          {onOpenAi && (
            <button
              type="button"
              onClick={onOpenAi}
              className="inline-flex shrink-0 items-center gap-1 rounded-md border border-accent/30 bg-white px-2.5 py-1 text-[11px] font-semibold text-accent transition-colors hover:bg-accent-soft"
            >
              <span>前往 AI 情报</span>
              <ArrowRight className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-[minmax(0,0.85fr)_minmax(0,1fr)_minmax(0,1fr)]">
          <div className="rounded-lg border border-line border-l-2 border-l-accent bg-white px-3 py-2.5">
            <div className="flex items-center justify-between text-[11px] text-ink-3">
              <span>① 量化模型</span>
              <span className="inline-flex items-center gap-0.5 font-semibold text-emerald-700">
                <Check className="h-3 w-3" strokeWidth={2.5} />
                已就绪
              </span>
            </div>
            <div className="mt-1.5 flex items-baseline justify-between gap-1 text-[13px] font-bold text-ink tabular">
              <span>
                {LEAN_LABEL[p.lean]} {pct(p.confidence, 0)}
              </span>
              {modeScore && <span className="font-mono text-[11px] font-medium text-ink-3">{modeScore}</span>}
            </div>
            <div className="mt-1 text-[11px] text-ink-3">
              {p.conviction === 'high' ? '高置信样本' : p.conviction === 'tight' ? '三项接近·平局高发' : '常规置信'}
            </div>
          </div>

          <button
            type="button"
            disabled={!onOpenAi}
            onClick={onOpenAi}
            className="rounded-lg border border-dashed border-line bg-canvas/40 px-3 py-2.5 text-left transition-colors hover:border-accent/45 hover:bg-white disabled:cursor-default"
          >
            <div className="flex items-center justify-between text-[11px] text-ink-3">
              <span>② 市场与资讯审计 AI</span>
              <span className="inline-flex items-center gap-0.5 font-medium text-amber-700">
                <Clock className="h-3 w-3" />
                待核验
              </span>
            </div>
            <div className="mt-1.5 text-xs font-semibold text-ink-2">等待 18:10 赛前验证</div>
            <div className="mt-1 text-[11px] leading-relaxed text-ink-3">
              去锚定联网核查伤停、轮换、让球阈值与市场异动
            </div>
          </button>

          <button
            type="button"
            disabled={!onOpenAi}
            onClick={onOpenAi}
            className="rounded-lg border border-dashed border-line bg-canvas/40 px-3 py-2.5 text-left transition-colors hover:border-accent/45 hover:bg-white disabled:cursor-default"
          >
            <div className="flex items-center justify-between text-[11px] text-ink-3">
              <span>③ 独立盲测 AI</span>
              <span className="inline-flex items-center gap-0.5 font-medium text-amber-700">
                <Clock className="h-3 w-3" />
                待核验
              </span>
            </div>
            <div className="mt-1.5 text-xs font-semibold text-ink-2">等待 18:10 赛前验证</div>
            <div className="mt-1 text-[11px] leading-relaxed text-ink-3">
              零模型零系数，纯因果 Elo 与滚动 xG 回归独立判断
            </div>
          </button>
        </div>
      </Card>
    )
  }

  // 场景 B：近期已完赛但赛前无 AI 存档
  if (!dv && isFinished) {
    return (
      <Card
        title="三重交叉验证"
        extra={
          <TermBadge term="dual_verify" tone="neutral">
            原理
          </TermBadge>
        }
      >
        <div className="rounded-lg border border-line-soft bg-canvas/45 px-3 py-2 text-xs text-ink-3">
          本场完赛前未生成赛前双轨 AI 档案，未纳入严苛赛前三方验证留痕。
        </div>
      </Card>
    )
  }

  // 场景 C：已完成赛前三方/双轨验证
  const d = dv!
  const modelOk = isFinished ? p.lean === outcome : null
  const aiOk = isFinished ? d.ai_lean === outcome : null
  const blindOk = isFinished && d.blind_lean ? d.blind_lean === outcome : null
  const resScore = d.resonance_score ?? d.blind_scores?.[0] ?? d.ai_scores[0]
  const dvLabel = stripLeadingEmoji(d.short)
  const DvIcon = dualVerifyIcon(d.tier, d.both_diverge)

  // 一句式简短标题（默认收起长说明，点击「展开说明」再看完整规则解释）
  const shortHeadline = d.both_diverge
    ? `双 AI 共识反指（偏${d.ai_lean_cn}/${d.blind_lean_cn ?? ''}），建议规避模型原方向`
    : d.tier === 'gold'
      ? `三方同向强认同「${LEAN_LABEL[p.lean]}」，未见防平或基本面隐患`
      : d.tier === 'agree'
        ? `三方方向一致倾向「${LEAN_LABEL[p.lean]}」`
        : d.tier === 'hedge'
          ? `主方向一致但提示防平/冷门风险`
          : `市场审计 AI 提示分歧（偏${d.ai_lean_cn}），建议重点核查`

  const barTint =
    d.tier === 'gold' || d.tier === 'agree'
      ? 'border-emerald-200/85 bg-emerald-50/55 text-emerald-950'
      : d.tier === 'hedge'
        ? 'border-amber-200/85 bg-amber-50/55 text-amber-950'
        : 'border-rose-200/85 bg-rose-50/55 text-rose-950'

  return (
    <Card
      title="三重交叉验证"
      extra={
        <div className="flex flex-wrap items-center gap-1.5">
          <TermBadge term="dual_verify" tone={d.tone === 'teal' ? 'emerald' : d.tone} detail={d.note}>
            <span className="inline-flex items-center gap-1">
              <DvIcon className="h-3 w-3" />
              <span>{dvLabel}</span>
            </span>
          </TermBadge>
          {d.score_resonance && resScore && (
            <SignalPill
              icon={Crosshair}
              label={`${d.blind_score_resonance ? '比分强共振' : '比分共振'} ${resScore}`}
              tone="score"
            />
          )}
          {onOpenAi && (
            <button
              type="button"
              onClick={onOpenAi}
              className="inline-flex items-center gap-1 rounded-md border border-line bg-white px-2 py-0.5 text-[11px] font-semibold text-accent transition-colors hover:border-accent/40 hover:bg-accent-soft/60"
            >
              <span>完整分析</span>
              <ArrowRight className="h-3 w-3" />
            </button>
          )}
        </div>
      }
    >
      {/* 精炼一句结论 + 可展开详述 */}
      <div className={cx('rounded-lg border px-3 py-2 text-xs leading-relaxed', barTint)}>
        <div className="flex items-center justify-between gap-2">
          <span className="font-semibold">{shortHeadline}</span>
          <button
            type="button"
            onClick={() => setNoteOpen((v) => !v)}
            className="inline-flex shrink-0 items-center gap-0.5 text-[11px] font-medium opacity-75 hover:opacity-100"
          >
            <span>{noteOpen ? '收起' : '说明'}</span>
            {noteOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
        </div>
        {noteOpen && <p className="mt-1.5 border-t border-black/10 pt-1.5 text-[11px] opacity-90">{d.note}</p>}
      </div>

      {/* 三列主次清晰：左侧较窄基准列 + 右侧双等宽验证卡，统一清爽白底 */}
      <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-[minmax(0,0.85fr)_minmax(0,1fr)_minmax(0,1fr)]">
        {/* ① 量化概率模型（左侧基准） */}
        <div className="flex flex-col rounded-lg border border-line border-l-2 border-l-accent bg-white px-3 py-2.5">
          <div className="flex items-center justify-between text-[11px] text-ink-3">
            <span className="font-medium">① 量化模型</span>
            {modelOk !== null ? (
              <span className="inline-flex items-center gap-0.5 font-semibold text-ink">
                {modelOk ? (
                  <Check className="h-3.5 w-3.5 text-emerald-600" strokeWidth={2.5} />
                ) : (
                  <X className="h-3.5 w-3.5 text-rose-500" strokeWidth={2.5} />
                )}
                <span>{modelOk ? '吻合' : '未中'}</span>
              </span>
            ) : (
              <span>基准</span>
            )}
          </div>
          <div className="mt-1.5 flex items-baseline justify-between gap-1 text-[13px] font-bold text-ink tabular">
            <span>
              {LEAN_LABEL[p.lean]} {pct(p.confidence, 0)}
            </span>
            {modeScore && <span className="font-mono text-xs font-semibold text-ink-2">{modeScore}</span>}
          </div>
          <div className="mt-1 text-[11px] leading-relaxed text-ink-3">
            {p.conviction === 'high' ? '高置信样本' : p.conviction === 'tight' ? '三项接近·平局高发' : '常规置信'}
          </div>
        </div>

        {/* ② 市场与资讯审计 AI */}
        <button
          type="button"
          disabled={!onOpenAi}
          onClick={onOpenAi}
          className={cx(
            'group flex flex-col rounded-lg border border-line border-t-2 bg-white px-3 py-2.5 text-left transition-all hover:border-accent/50 hover:shadow-xs disabled:cursor-default',
            d.agree ? 'border-t-emerald-500/80' : 'border-t-rose-500/80',
          )}
        >
          <div className="flex w-full items-center justify-between gap-1 text-[11px] text-ink-3">
            <span className="truncate font-medium">② 市场审计 AI</span>
            <span className="inline-flex shrink-0 items-center gap-1">
              <span
                className={cx(
                  'rounded px-1.5 py-px text-[10px] font-semibold',
                  d.agree ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700',
                )}
              >
                {d.agree ? '同向' : '分歧'}
              </span>
              {aiOk !== null &&
                (aiOk ? (
                  <Check className="h-3.5 w-3.5 text-emerald-600" strokeWidth={2.5} />
                ) : (
                  <X className="h-3.5 w-3.5 text-rose-500" strokeWidth={2.5} />
                ))}
            </span>
          </div>
          <div className="mt-1.5 flex w-full items-baseline justify-between gap-1 text-[13px] font-bold text-ink tabular">
            <span>{d.ai_lean_cn}</span>
            {d.ai_scores.length > 0 && (
              <span className="font-mono text-xs font-medium text-ink-3">
                {d.ai_scores.slice(0, 2).join(' / ')}
              </span>
            )}
          </div>
          <div className="mt-1.5 text-[11px] leading-relaxed text-ink-2">
            {d.ai_summary || (d.hedge_draw ? '提示平局/冷门防线，点开查看完整报告。' : '去锚定市场基准与联网伤停核验。')}
          </div>
          {onOpenAi && (
            <div className="mt-auto inline-flex items-center gap-1 pt-2 text-[11px] font-semibold text-accent group-hover:underline">
              <span>查看完整 AI 报告</span>
              <ArrowRight className="h-3 w-3" />
            </div>
          )}
        </button>

        {/* ③ 独立盲测 AI（统一清爽白底，仅比分强共振用行内徽章突出） */}
        {d.has_blind ? (
          <button
            type="button"
            disabled={!onOpenAi}
            onClick={onOpenAi}
            className={cx(
              'group flex flex-col rounded-lg border border-line border-t-2 bg-white px-3 py-2.5 text-left transition-all hover:border-accent/50 hover:shadow-xs disabled:cursor-default',
              d.blind_agree ? 'border-t-emerald-500/80' : 'border-t-rose-500/80',
            )}
          >
            <div className="flex w-full items-center justify-between gap-1 text-[11px] text-ink-3">
              <span className="truncate font-medium">③ 独立盲测 AI</span>
              <span className="inline-flex shrink-0 items-center gap-1">
                <span
                  className={cx(
                    'rounded px-1.5 py-px text-[10px] font-semibold',
                    d.blind_agree ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700',
                  )}
                >
                  {d.blind_agree ? '同向' : '分歧'}
                </span>
                {blindOk !== null &&
                  (blindOk ? (
                    <Check className="h-3.5 w-3.5 text-emerald-600" strokeWidth={2.5} />
                  ) : (
                    <X className="h-3.5 w-3.5 text-rose-500" strokeWidth={2.5} />
                  ))}
              </span>
            </div>
            <div className="mt-1.5 flex w-full items-baseline justify-between gap-1 text-[13px] font-bold text-ink tabular">
              <span>{d.blind_lean_cn ?? '—'}</span>
              {(d.blind_scores?.length ?? 0) > 0 && (
                <span className="font-mono text-xs font-medium text-ink-3">
                  {d.blind_scores!.slice(0, 2).join(' / ')}
                </span>
              )}
            </div>
            {d.blind_score_resonance && resScore && (
              <div className="mt-1.5">
                <SignalPill
                  icon={Crosshair}
                  label={`与模型同格共振 ${resScore}（实测 20.8%）`}
                  tone="score"
                />
              </div>
            )}
            {d.blind_summary && (
              <div className="mt-1.5 text-[11px] leading-relaxed text-ink-2">
                {d.blind_summary}
              </div>
            )}
            {onOpenAi && (
              <div className="mt-auto inline-flex items-center gap-1 pt-2 text-[11px] font-semibold text-accent group-hover:underline">
                <span>查看完整分析</span>
                <ArrowRight className="h-3 w-3" />
              </div>
            )}
          </button>
        ) : (
          <div className="rounded-lg border border-dashed border-line bg-canvas/35 px-3 py-2.5">
            <div className="flex items-center justify-between text-[11px] text-ink-3">
              <span>③ 独立盲测 AI</span>
              <span className="font-medium text-amber-700">{isFinished ? '未补录' : '待核验'}</span>
            </div>
            <div className="mt-1.5 text-xs font-semibold text-ink-3">
              {isFinished ? '历史存档仅含双轨核验' : '等待盲测轨道完成'}
            </div>
          </div>
        )}
      </div>
    </Card>
  )
}
