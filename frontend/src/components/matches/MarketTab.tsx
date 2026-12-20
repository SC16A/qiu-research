import { api } from '../../api/client'
import type {
  AsianHandicap,
  BookmakerPnl,
  BookOdds,
  JingcaiMatchOdds,
  MarketMove,
  MatchInfo,
  MatchItem,
  Odds,
  OddsMovementQuote,
} from '../../api/types'
import { useAsync } from '../../hooks/useAsync'
import { formatAhLine, pct } from '../../lib/format'
import { Card, cx, ErrorState, Spinner, Tag } from '../ui'
import { TermBadge, TermHint } from '../TermHelp'
import type { TermId } from '../../lib/glossary'
import { OddsCurveCard } from './OddsCurveCard'

export function MarketTab({ match }: { match: MatchItem }) {
  // 市场因子仅读取本地/已同步参考系数、让球指数与走势，不主动触发技术统计与首发外部请求
  const state = useAsync(
    () =>
      api.info(match.date, match.home, match.away, {
        stats: false,
        lineups: false,
      }),
    [match.date, match.home, match.away],
    { autoRefresh: false },
  )

  if (state.status === 'loading' || state.status === 'idle') {
    return <Spinner label="加载市场因子数据…" />
  }
  if (state.status === 'error') {
    return <ErrorState error={state.error} onRetry={state.retry} />
  }

  return <MarketView match={match} info={state.data} />
}

function MarketView({ match, info }: { match: MatchItem; info: MatchInfo }) {
  const hasAny = Boolean(info.odds || info.ah || info.jingcai)

  if (!hasAny) {
    return (
      <Card title="市场定价因子">
        <div className="py-6 text-center text-xs text-ink-3">本场暂无多源基准系数或让球指数数据</div>
      </Card>
    )
  }

  return (
    <div className="space-y-3 animate-(--animate-fade-in)">
      {info.market_move?.has_anomaly && <MarketMoveCard move={info.market_move} />}

      {info.odds?.pnl && <PnlRiskCard pnl={info.odds.pnl} />}

      {info.ah && <AhCard ah={info.ah} />}

      <OddsCurveCard match={match} odds={info.odds} />

      {info.odds && <OddsCard odds={info.odds} />}

      {info.jingcai && <JingcaiCard jingcai={info.jingcai} />}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 临场系数与让球异动诊断卡片（基于 9,455 场历史实证规则）                 */
/* ------------------------------------------------------------------ */

const MOVE_META: Record<
  string,
  { label: string; tone: 'red' | 'amber' | 'emerald' | 'accent' | 'neutral'; box: string; term: TermId }
> = {
  ah_deepen_hot: {
    label: '🚫 让球深升过热',
    tone: 'red',
    box: 'border-red-200 bg-red-50/70 text-red-800',
    term: 'hot_favorite',
  },
  drift: {
    label: '📉 临场反向异动',
    tone: 'amber',
    box: 'border-orange-200 bg-orange-50/75 text-orange-900',
    term: 'live_drift',
  },
  steam: {
    label: '📈 临场正向强化',
    tone: 'emerald',
    box: 'border-emerald-200 bg-emerald-50/70 text-emerald-900',
    term: 'steam',
  },
  ah_retreat: {
    label: '↩ 让球指数回退',
    tone: 'accent',
    box: 'border-sky-200 bg-sky-50/70 text-sky-900',
    term: 'ah_retreat',
  },
  ah_deepen_shallow: {
    label: '⚠ 让球指数加深',
    tone: 'amber',
    box: 'border-amber-200 bg-amber-50/70 text-amber-900',
    term: 'ah_line',
  },
  water_shift: {
    label: '↔ 同线系数单边偏移',
    tone: 'neutral',
    box: 'border-line bg-canvas/60 text-ink-2',
    term: 'ah_line',
  },
}

function MarketMoveCard({ move }: { move: MarketMove }) {
  const meta = MOVE_META[move.signal] ?? MOVE_META.water_shift
  const x12 = move.x12
  const ah = move.ah

  const fmtPt = (v: number | null | undefined) => {
    if (v == null) return '—'
    return `${v > 0 ? '+' : ''}${v.toFixed(1)}pt`
  }

  return (
    <Card
      title="临场系数与让球异动诊断"
      extra={
        <TermBadge term={meta.term} tone={meta.tone} detail={move.note}>
          {meta.label}
        </TermBadge>
      }
    >
      <div className="space-y-2.5">
        {move.note && (
          <div className={cx('rounded-lg border px-3 py-2 text-xs leading-relaxed', meta.box)}>
            {move.note}
          </div>
        )}

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {x12 && (
            <div className="rounded-lg border border-line-soft bg-canvas/45 px-2.5 py-2 text-[11px] tabular">
              <div className="flex items-center justify-between text-ink-3">
                <span>1X2 隐含概率位移</span>
                <span className="font-medium text-ink-2">
                  领先方 {fmtPt(x12.fav_delta_pt)}
                </span>
              </div>
              <div className="mt-1.5 flex items-center justify-between text-ink-2">
                <span>主 {fmtPt(x12.delta_pt.h)}</span>
                <span>平 {fmtPt(x12.delta_pt.d)}</span>
                <span>客 {fmtPt(x12.delta_pt.a)}</span>
              </div>
            </div>
          )}

          {ah && (
            <div className="rounded-lg border border-line-soft bg-canvas/45 px-2.5 py-2 text-[11px] tabular">
              <div className="flex items-center justify-between text-ink-3">
                <span>让球指数变动</span>
                <span className="font-mono font-semibold text-ink">
                  {formatAhLine(ah.open_line)} → {formatAhLine(ah.now_line)}
                </span>
              </div>
              <div className="mt-1.5 flex items-center justify-between text-ink-2">
                <span>
                  门槛变动 {ah.fav_line_shift > 0 ? `+${ah.fav_line_shift}` : ah.fav_line_shift}
                </span>
                {ah.water_swing != null && (
                  <span>
                    主客系数净摆幅 {ah.water_swing > 0 ? `+${ah.water_swing.toFixed(2)}` : ah.water_swing.toFixed(2)}
                  </span>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ */
/* 让球指数：初始基准 → 赛前终值 + 指数变化 + 强热门警告                              */
/* ------------------------------------------------------------------ */

function AhCard({ ah }: { ah: AsianHandicap }) {
  const { open, close, movement, model, hot_favorite, is_live, updated_at, series } = ah
  const lineMoved = movement != null && movement.line_change !== 0
  const homeDelta = movement?.home_change ?? null
  const awayDelta = movement?.away_change ?? null
  const oddsMoved =
    !lineMoved &&
    ((homeDelta != null && Math.abs(homeDelta) >= 0.04) ||
      (awayDelta != null && Math.abs(awayDelta) >= 0.04))
  const favorHome =
    movement != null &&
    (movement.bias === 'home' || (movement.bias !== 'away' && movement.line_change < 0))
  const deltaStr = movement
    ? movement.line_change > 0
      ? `+${movement.line_change}`
      : String(movement.line_change)
    : ''
  const shortUpdated = updated_at && updated_at.length >= 16 ? updated_at.slice(5, 16) : updated_at

  const fairParts = model
    ? [
        model.home_fair != null ? `主 ${model.home_fair.toFixed(2)}` : null,
        model.away_fair != null ? `客 ${model.away_fair.toFixed(2)}` : null,
      ].filter(Boolean)
    : []

  const badge = lineMoved ? (
    <Tag tone={favorHome ? 'pos' : 'neg'} className="tabular">
      {favorHome ? '↗ 更倾向主队' : '↘ 更倾向客队'}（{deltaStr}）
    </Tag>
  ) : oddsMoved ? (
    <Tag tone={favorHome ? 'pos' : 'neg'} className="tabular">
      {favorHome
        ? `主系数下调 ${homeDelta != null ? homeDelta.toFixed(2) : ''}`
        : `客系数下调 ${awayDelta != null ? awayDelta.toFixed(2) : ''}`}
    </Tag>
  ) : movement != null ? (
    <span className="text-[11px] text-ink-3">指数稳定</span>
  ) : null

  return (
    <Card
      title="让球指数实时追踪"
      extra={
        <div className="flex flex-wrap items-center gap-1.5">
          {is_live && shortUpdated && (
            <span className="text-[11px] text-emerald-700 tabular">实时 · {shortUpdated}</span>
          )}
          {badge}
        </div>
      }
    >
      {hot_favorite && (
        <div className="mb-3 flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          <span>🚫</span>
          <span>极端过热加深提示：市场定价持续向强队倾斜，历史统计显示该类样本存在明显回撤偏差。</span>
        </div>
      )}

      {close ? (
        <div className="grid grid-cols-1 items-stretch gap-2 sm:grid-cols-[1fr_auto_1fr] sm:items-center sm:gap-3">
          <AhBox title="初始基准" line={open.line} home={open.home} away={open.away} />
          <span className="text-center text-xs leading-none text-ink-3 sm:hidden">↓</span>
          <span className="hidden text-sm text-ink-3 sm:inline">→</span>
          <AhBox
            title={is_live ? '实时最新基准' : '赛前终值'}
            line={close.line}
            home={close.home}
            away={close.away}
            homeDelta={homeDelta}
            awayDelta={awayDelta}
            highlight={lineMoved || oddsMoved}
          />
        </div>
      ) : (
        <AhBox title="初始基准" line={open.line} home={open.home} away={open.away} />
      )}

      {series && series.length >= 2 && (
        <div className="mt-2.5 rounded-lg border border-line-soft bg-canvas/55 px-2.5 py-2">
          <div className="mb-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[10px] text-ink-3">
            <span className="font-medium text-ink-2">赛前实时变动节点（每 30–60 分钟同步）</span>
            <span className="tabular">共 {series.length} 个观察点</span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] tabular">
            {series.slice(-6).map((pt, idx, arr) => (
              <span key={`${pt.t}-${idx}`} className="inline-flex items-center gap-1">
                <span className="rounded border border-line-soft bg-white px-1.5 py-0.5">
                  <span className="text-[10px] text-ink-3">{pt.t.slice(5, 16)}</span>{' '}
                  <span className="font-mono font-semibold text-ink">{formatAhLine(pt.line)}</span>
                  {pt.h != null && pt.a != null && (
                    <span className="ml-1 text-[10px] text-ink-2">
                      ({pt.h.toFixed(2)}/{pt.a.toFixed(2)})
                    </span>
                  )}
                </span>
                {idx < arr.length - 1 && <span className="text-ink-3">→</span>}
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-2 text-[11px] text-ink-3 tabular">
        {fairParts.length > 0 && <span>模型理论公平系数：{fairParts.join(' · ')}</span>}
        <span className="inline-flex items-center gap-1">
          <span>正负号按主队让球计（负=主让，正=客让）</span>
          <TermHint term="ah_line" />
        </span>
      </div>
    </Card>
  )
}

function AhBox({
  title,
  line,
  home,
  away,
  homeDelta,
  awayDelta,
  highlight,
}: {
  title: string
  line: number
  home: number | null
  away: number | null
  homeDelta?: number | null
  awayDelta?: number | null
  highlight?: boolean
}) {
  const renderDelta = (d?: number | null) => {
    if (d == null || Math.abs(d) < 0.02) return null
    const down = d < 0
    return (
      <span className={cx('ml-1 text-[10px] font-semibold', down ? 'text-emerald-700' : 'text-red-600')}>
        {down ? '↓' : '↑'}
        {Math.abs(d).toFixed(2)}
      </span>
    )
  }

  return (
    <div
      className={cx(
        'rounded-md border px-3 py-2',
        highlight ? 'border-accent/30 bg-accent-soft/40' : 'border-line-soft bg-canvas/50',
      )}
    >
      <div className="flex items-center justify-between text-[11px] text-ink-3">
        <span>{title}</span>
        <span className="font-mono font-semibold text-ink tabular">{formatAhLine(line)}</span>
      </div>
      {(home != null || away != null) && (
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs text-ink-2 tabular">
          {home != null && (
            <span>
              主系数 {home.toFixed(2)}
              {renderDelta(homeDelta)}
            </span>
          )}
          {away != null && (
            <span>
              客系数 {away.toFixed(2)}
              {renderDelta(awayDelta)}
            </span>
          )}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 各源参考系数表格（全部数据源名均已脱敏打码，前端额外兜底防原始外文名泄露）         */
/* ------------------------------------------------------------------ */

function safeBookLabel(b: BookOdds, idx: number): string {
  const raw = (b.book || '').trim()
  if (/^(交易所|核心机构|参考机构|市场)/.test(raw)) {
    return raw
  }
  if (b.sharp) return '核心机构***'
  const letter = String.fromCharCode(65 + (idx % 26))
  return `参考机构 ${letter}***`
}

function PnlRiskCard({ pnl }: { pnl: BookmakerPnl }) {
  if (!pnl.sharp && !pnl.kelly_std && !pnl.note) return null
  const badge =
    pnl.signal === 'retail_trap' ? (
      <TermBadge term="retail_trap" detail={pnl.note}>
        ⚡ 方向分歧警示
      </TermBadge>
    ) : pnl.signal === 'popular_bias' ? (
      <TermBadge term="popular_bias" detail={pnl.note}>
        🔥 热门偏向
      </TermBadge>
    ) : pnl.signal === 'sharp_shield' ? (
      <TermBadge term="sharp_shield" detail={pnl.note}>
        🛡 基准一致强化
      </TermBadge>
    ) : (
      <Tag tone="emerald">✓ 多源基准一致</Tag>
    )

  return (
    <Card title="多源市场定价偏离与分歧度诊断" extra={badge}>
      {pnl.note && <p className="mb-2.5 text-xs leading-relaxed text-ink-2">{pnl.note}</p>}

      {pnl.sharp && pnl.retail && (
        <div className="grid grid-cols-1 gap-2 rounded-lg border border-line-soft bg-canvas/55 p-2.5 text-xs tabular sm:grid-cols-2 sm:gap-2.5">
          <div className="flex flex-col gap-0.5 border-b border-line-soft pb-2 sm:border-r sm:border-b-0 sm:pr-2 sm:pb-0">
            <span className="text-[11px] text-ink-3" title="低溢价核心数据源 Power 去溢价隐含概率均值">
              低溢价核心基准均值
            </span>
            <span className="whitespace-nowrap font-semibold text-ink">
              {pct(pnl.sharp.h)} / {pct(pnl.sharp.d)} / {pct(pnl.sharp.a)}
            </span>
          </div>
          <div className="flex flex-col gap-0.5">
            <span className="text-[11px] text-ink-3" title="主流公开参考源受市场热度情绪影响的均值">
              主流参考基准均值
            </span>
            <span className="whitespace-nowrap font-medium text-ink-2">
              {pct(pnl.retail.h)} / {pct(pnl.retail.d)} / {pct(pnl.retail.a)}
            </span>
          </div>
        </div>
      )}

      {pnl.kelly_std && (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-3 tabular">
          <span>跨样本隐含概率离散度（越低代表各数据源预期越统一）</span>
          <span className="font-mono text-ink-2">
            主 {pnl.kelly_std.h.toFixed(3)} · 平 {pnl.kelly_std.d.toFixed(3)} · 客 {pnl.kelly_std.a.toFixed(3)}
          </span>
        </div>
      )}
    </Card>
  )
}

function OddsCard({ odds }: { odds: Odds }) {
  const extraParts = [
    odds.n_books != null && odds.n_books > 0 ? `${odds.n_books} 组数据源` : null,
    odds.overround != null ? `溢价率 ${pct(odds.overround)}` : null,
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <Card
      title="多源参考系数与去溢价概率"
      extra={
        <span className="inline-flex items-center gap-1 tabular">
          {extraParts && <span>{extraParts}</span>}
          <TermHint term="power_devig" />
        </span>
      }
    >
      <OddsOpenCloseStrip odds={odds} />
      {odds.books.length === 0 ? (
        <div className="py-2 text-center text-xs text-ink-3">暂无分源明细，仅展示初始/最新变化趋势</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[420px] border-collapse text-xs tabular">
            <thead>
              <tr className="border-b border-line-soft text-[11px] font-normal text-ink-3">
                <th className="py-1.5 text-left font-normal">数据源（匿名编号）</th>
                <th className="py-1.5 text-right font-normal">主</th>
                <th className="py-1.5 text-right font-normal">平</th>
                <th className="py-1.5 text-right font-normal">客</th>
                <th className="py-1.5 text-right font-normal">主胜%</th>
                <th className="py-1.5 text-right font-normal">平%</th>
                <th className="py-1.5 text-right font-normal">客胜%</th>
              </tr>
            </thead>
            <tbody>
              {odds.books.map((b, idx) => {
                const label = safeBookLabel(b, idx)
                return (
                  <tr key={`${label}-${idx}`} className="border-b border-line-soft last:border-b-0 hover:bg-canvas/60">
                    <td className="py-1.5 font-medium text-ink-2" title={b.desc ?? '公开市场匿名统计样本'}>
                      <span>{label}</span>
                      {b.sharp && (
                        <span className="ml-1 rounded bg-accent-soft px-1 py-px text-[9px] font-semibold text-accent">
                          低溢价
                        </span>
                      )}
                    </td>
                    <td className="py-1.5 text-right text-ink-2">{b.h.toFixed(2)}</td>
                    <td className="py-1.5 text-right text-ink-2">{b.d.toFixed(2)}</td>
                    <td className="py-1.5 text-right text-ink-2">{b.a.toFixed(2)}</td>
                    <td className="py-1.5 text-right text-ink">{pct(b.probs.h)}</td>
                    <td className="py-1.5 text-right text-ink-3">{pct(b.probs.d)}</td>
                    <td className="py-1.5 text-right text-ink">{pct(b.probs.a)}</td>
                  </tr>
                )
              })}
            </tbody>
            {odds.consensus && (
              <tfoot>
                <tr className="border-t border-line bg-canvas/60 font-medium text-ink">
                  <td className="py-1.5" colSpan={4}>
                    低溢价加权共识（Power 去溢价）
                  </td>
                  <td className="py-1.5 text-right text-home">{pct(odds.consensus.h)}</td>
                  <td className="py-1.5 text-right text-draw">{pct(odds.consensus.d)}</td>
                  <td className="py-1.5 text-right text-away">{pct(odds.consensus.a)}</td>
                </tr>
              </tfoot>
            )}
          </table>
        </div>
      )}
    </Card>
  )
}

function hasAnyQuote(q?: OddsMovementQuote | null): q is OddsMovementQuote {
  return Boolean(q && (q.h != null || q.d != null || q.a != null))
}

function fmtOdd(v: number | null | undefined): string {
  return v != null ? v.toFixed(2) : '—'
}

const QUOTE_LEGS: { key: keyof OddsMovementQuote; label: string }[] = [
  { key: 'h', label: '主胜' },
  { key: 'd', label: '平' },
  { key: 'a', label: '客胜' },
]

function OddsOpenCloseStrip({ odds }: { odds: Odds }) {
  const live = odds.live
  const isLive = Boolean(live && (hasAnyQuote(live.open) || hasAnyQuote(live.now)))
  const startQuote = isLive ? live?.open : odds.open
  const endQuote = isLive ? live?.now : odds.close
  const hasStart = hasAnyQuote(startQuote)
  const hasEnd = hasAnyQuote(endQuote)
  if (!hasStart && !hasEnd) return null

  const endLabel = isLive ? '当前' : '赛前终值'
  const startTitle = isLive ? '系统首次采集到的参考系数' : '初始基准系数'

  return (
    <div className="mb-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 rounded border border-line-soft bg-canvas px-2.5 py-1.5 text-xs tabular">
      {hasStart && (
        <span className="inline-flex items-center gap-1 text-ink-2" title={startTitle}>
          <span className="text-ink-3">初始</span>
          <span>
            {QUOTE_LEGS.map(({ key, label }, i) => (
              <span key={key} title={`初始${label}`}>
                {i > 0 && <span className="mx-1 text-ink-3">/</span>}
                {fmtOdd(startQuote[key])}
              </span>
            ))}
          </span>
        </span>
      )}

      {hasStart && hasEnd && (
        <span className="inline-flex items-center gap-0.5 text-ink-3">
          <span>→</span>
          {isLive && live!.moved && live!.points > 0 && (
            <span className="text-[11px] text-ink-2">（已记录 {live!.points} 次变动）</span>
          )}
        </span>
      )}

      {hasEnd && (
        <span className="inline-flex items-center gap-1 text-ink">
          <span className="text-ink-3">{endLabel}</span>
          <span>
            {QUOTE_LEGS.map(({ key, label }, i) => {
              const sVal = startQuote?.[key]
              const eVal = endQuote[key]
              const dropped = sVal != null && eVal != null && eVal < sVal
              return (
                <span
                  key={key}
                  className={dropped ? 'font-semibold text-emerald-700' : undefined}
                  title={dropped ? `${endLabel}${label}参考系数低于初始值（隐含概率上升）` : `${endLabel}${label}`}
                >
                  {i > 0 && <span className="mx-1 font-normal text-ink-3">/</span>}
                  {fmtOdd(eVal)}
                  {dropped && <span aria-label="下降">↓</span>}
                </span>
              )
            })}
          </span>
        </span>
      )}

      {isLive && live!.observed_at && (
        <span className="ml-auto text-[11px] text-ink-3" title={`最近记录时间：${live!.observed_at}`}>
          更新 {live!.observed_at.length >= 16 ? live!.observed_at.slice(5, 16) : live!.observed_at}
        </span>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* 公开赛程参考系数                                                      */
/* ------------------------------------------------------------------ */

function JingcaiCard({ jingcai }: { jingcai: JingcaiMatchOdds }) {
  const hasSpf = jingcai.h != null || jingcai.d != null || jingcai.a != null
  const hasRq = jingcai.goal_line != null && (jingcai.hh != null || jingcai.hd != null || jingcai.ha != null)
  if (!hasSpf && !hasRq) return null

  const meta = [jingcai.match_num, jingcai.date].filter(Boolean).join(' · ')

  return (
    <Card title="公开赛程参考系数" extra={meta ? <span className="tabular">{meta}</span> : undefined}>
      <div className="space-y-2 text-xs">
        {hasSpf && (
          <JingcaiQuoteRow
            label="胜平负"
            items={[
              { tag: '胜', val: jingcai.h },
              { tag: '平', val: jingcai.d },
              { tag: '负', val: jingcai.a },
            ]}
          />
        )}
        {hasRq && (
          <JingcaiQuoteRow
            label={`让球 ${jingcai.goal_line}`}
            items={[
              { tag: '让胜', val: jingcai.hh },
              { tag: '让平', val: jingcai.hd },
              { tag: '让负', val: jingcai.ha },
            ]}
          />
        )}
      </div>
    </Card>
  )
}

function JingcaiQuoteRow({
  label,
  items,
}: {
  label: string
  items: { tag: string; val: number | null | undefined }[]
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="w-20 shrink-0 text-ink-3 tabular">{label}</span>
      <div className="grid flex-1 grid-cols-3 gap-1.5 tabular">
        {items.map((item) => (
          <div
            key={item.tag}
            className="flex items-center justify-between rounded border border-line-soft bg-canvas px-2 py-1"
          >
            <span className="text-[11px] text-ink-3">{item.tag}</span>
            <span className="font-medium text-ink">{fmtOdd(item.val)}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
