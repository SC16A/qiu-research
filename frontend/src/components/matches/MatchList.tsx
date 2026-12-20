import { useState } from 'react'
import { Link } from 'react-router'
import { BookOpen, Check, ChevronDown, ChevronUp, X, type LucideIcon } from 'lucide-react'
import type { JingcaiSaleMatch, LeagueGroup, MatchItem, Probs } from '../../api/types'
import { formatAhLine, LEAN_LABEL, matchCorrect, pct } from '../../lib/format'
import { cx, LEAGUE_META, LeagueBadge, TeamAvatar } from '../ui'
import {
  Crosshair,
  dualVerifyIcon,
  dualVerifyTone,
  Flame,
  Gift,
  Lock,
  RefreshCw,
  RotateCcw,
  Shield,
  SignalPill,
  Star,
  stripLeadingEmoji,
  TrendingDown,
  TrendingUp,
  Trophy,
  Zap,
  type SignalTone,
} from '../SignalBadge'

const COLS =
  'hidden md:grid grid-cols-[4.25rem_minmax(0,1fr)_3.1rem_3.1rem_3.1rem_3.1rem_4.75rem] items-center gap-x-2'

export type MatchAiBadge = 'fresh' | 'stale' | 'running'

export function MatchList({
  groups,
  selected,
  onSelect,
  jingcaiMap,
  aiMap,
}: {
  groups: { group: LeagueGroup; matches: MatchItem[] }[]
  selected: MatchItem | null
  onSelect: (m: MatchItem) => void
  jingcaiMap?: Map<string, JingcaiSaleMatch> | null
  aiMap?: Map<string, MatchAiBadge> | null
}) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})

  const toggleGroup = (code: string) => {
    setCollapsed((prev) => ({ ...prev, [code]: !prev[code] }))
  }

  return (
    <div className="space-y-3">
      {groups.map(({ group, matches }) => {
        const isCollapsed = Boolean(collapsed[group.code])
        const meta = LEAGUE_META[group.code]
        return (
          <section
            key={group.code}
            className={cx(
              'overflow-hidden rounded-xl border border-line/90 bg-white shadow-(--shadow-card) border-l-3',
              meta ? meta.accent : 'border-l-accent',
            )}
          >
            <GroupHeader
              group={group}
              shown={matches.length}
              collapsed={isCollapsed}
              onToggle={() => toggleGroup(group.code)}
            />
            {!isCollapsed && (
              <>
                <div
                  className={cx(
                    COLS,
                    'border-b border-line-soft bg-canvas/45 px-3 py-1.5 text-[11px] font-medium text-ink-3',
                  )}
                >
                  <span>时间</span>
                  <span>对阵 / 置信度 · 偏离 · 让球指数</span>
                  <span className="text-right">主胜</span>
                  <span className="text-right">平</span>
                  <span className="text-right">客胜</span>
                  <span className="text-center">倾向</span>
                  <span className="text-center" title="已完赛显示赛果；未开赛显示模型首选比分">
                    比分/状态
                  </span>
                </div>
                <ul>
                  {matches.map((m) => (
                    <MatchRow
                      key={`${m.home}-${m.away}`}
                      match={m}
                      active={selected?.home === m.home && selected?.away === m.away}
                      jingcai={jingcaiMap?.get(`${m.home}::${m.away}`) ?? null}
                      aiBadge={aiMap?.get(`${m.home}::${m.away}`) ?? null}
                      onClick={() => onSelect(m)}
                    />
                  ))}
                </ul>
              </>
            )}
          </section>
        )
      })}
      <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-ink-3">
        <span>概率引擎：基于低溢价公开市场基准 Shin 申氏去溢价与逆溢价加权模型；远期无基准场次回退多维历史特征模型。</span>
        <Link to="/guide" className="inline-flex shrink-0 items-center gap-1 font-medium text-accent hover:underline">
          <BookOpen className="h-3.5 w-3.5" />
          <span>术语大白话说明 →</span>
        </Link>
      </div>
    </div>
  )
}

function GroupHeader({
  group,
  shown,
  collapsed,
  onToggle,
}: {
  group: LeagueGroup
  shown: number
  collapsed: boolean
  onToggle: () => void
}) {
  return (
    <header className="flex items-center gap-2.5 border-b border-line-soft bg-canvas/55 px-3 py-2">
      <button
        type="button"
        onClick={onToggle}
        className="flex items-center gap-2 text-left hover:opacity-85"
      >
        <LeagueBadge code={group.code} name={group.name} />
        <span className="text-xs font-medium text-ink-2 tabular">
          {shown !== group.count ? `${shown}/${group.count}` : group.count} 场
        </span>
      </button>

      <div className="ml-auto flex items-center gap-3 text-xs text-ink-3 tabular">
        {(group.steady_count ?? 0) > 0 && (
          <span className="inline-flex items-center gap-1 font-medium text-emerald-700">
            <Star className="h-3.5 w-3.5 fill-emerald-600/20 text-emerald-600" />
            <span>高置信</span>
            <b className="font-semibold">{group.steady_count}</b>
          </span>
        )}
        <span>
          平均置信{' '}
          <b className="font-semibold text-ink-2">
            {group.avg_confidence != null ? pct(group.avg_confidence, 0) : '—'}
          </b>
        </span>
        <button
          type="button"
          onClick={onToggle}
          aria-label={collapsed ? '展开联赛' : '折叠联赛'}
          className="inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 text-xs text-ink-3 hover:bg-white hover:text-ink"
        >
          <span>{collapsed ? '展开' : '收起'}</span>
          {collapsed ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronUp className="h-3.5 w-3.5" />}
        </button>
      </div>
    </header>
  )
}

function MatchRow({
  match: m,
  active,
  jingcai,
  aiBadge,
  onClick,
}: {
  match: MatchItem
  active: boolean
  jingcai: JingcaiSaleMatch | null
  aiBadge: MatchAiBadge | null
  onClick: () => void
}) {
  const locked = Boolean(m.locked)
  const freePreview = Boolean(m.free_preview)
  const hot = m.alerts.includes('hot_favorite')
  const trap = m.alerts.includes('retail_trap') || m.pnl_signal === 'retail_trap'
  const drift = m.alerts.includes('live_drift')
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
  const steam = m.move_signal === 'steam' && !hot && !drift
  const ahRetreat = m.move_signal === 'ah_retreat'
  const shield = m.pnl_signal === 'sharp_shield'
  const steady = m.conviction === 'high'
  const hasUcl = Boolean(m.ucl_home || m.ucl_away)
  const uclText =
    m.ucl_home && m.ucl_away
      ? `主:${m.ucl_home} · 客:${m.ucl_away}`
      : m.ucl_home
        ? `主:${m.ucl_home}`
        : m.ucl_away
          ? `客:${m.ucl_away}`
          : null
  const ah = m.ah
  const ahMoved = ah != null && ah.line_close != null && ah.line_close !== ah.line
  const verdict = matchCorrect(m)

  // 严格按决策优先级收口：每行最多直接显示 2 个主信号徽章（且最多 1 个实心深底），其余折入 +N
  type SignalItem = {
    key: string
    icon: LucideIcon
    label: string
    tone: SignalTone
    title: string
  }
  const signals: SignalItem[] = []
  let hasSolid = false

  if (freePreview) {
    signals.push({
      key: 'free',
      icon: Gift,
      label: '免费体验',
      tone: 'positive',
      title: '未激活用户可免费体验当天开赛最早的一场比赛',
    })
  }
  if (locked) {
    signals.push({
      key: 'locked',
      icon: Lock,
      label: '激活解锁',
      tone: 'caution',
      title: '输入有效激活码即可解锁本场概率模型、市场因子与 AI 情报整理',
    })
  }

  // 1) 风险与红线优先（双AI分歧 / 极端过热 / 主推大幅轮换 / 方向分歧 / 临场异动）
  if (m.dual_verify?.both_diverge) {
    signals.push({
      key: 'both_div',
      icon: dualVerifyIcon('diverge', true),
      label: stripLeadingEmoji(m.dual_verify.short),
      tone: hasSolid ? 'risk' : 'risk-solid',
      title: m.dual_verify.note,
    })
    hasSolid = true
  }
  if (hot) {
    signals.push({
      key: 'hot',
      icon: Flame,
      label: '极端过热',
      tone: 'risk',
      title: '高热度强队且让球指数继续加深（历史统计偏离样本）',
    })
  }
  if (hasHeavyRot) {
    signals.push({
      key: 'rot',
      icon: RefreshCw,
      label: rotLabel,
      tone: rotFav ? 'risk' : 'caution',
      title:
        m.lineup_note ??
        (rotFav
          ? '官方首发显示主推方出现大幅轮换，已自动取消高置信标记'
          : '官方首发显示该队出现大幅轮换'),
    })
  }
  if (trap) {
    signals.push({
      key: 'trap',
      icon: Zap,
      label: '方向分歧',
      tone: 'caution',
      title: m.pnl_note ?? '低溢价核心基准与主流参考源看好方向相反，存在显著方向分歧',
    })
  }
  if (drift) {
    signals.push({
      key: 'drift',
      icon: TrendingDown,
      label: '临场异动',
      tone: 'caution',
      title: m.pnl_note ?? '赛前参考系数出现显著偏移',
    })
  }

  // 2) 三重交叉验证（未作为双AI分歧展示时）
  if (m.dual_verify && !m.dual_verify.both_diverge) {
    const dvTone = dualVerifyTone(m.dual_verify.tier, false, !hasSolid)
    if (dvTone === 'positive-solid' || dvTone === 'risk-solid') hasSolid = true
    signals.push({
      key: 'dv',
      icon: dualVerifyIcon(m.dual_verify.tier, false),
      label: stripLeadingEmoji(m.dual_verify.short),
      tone: dvTone,
      title: m.dual_verify.note,
    })
  }

  // 3) 精确比分共振（统一用柔和靛蓝底，不与主验证争抢实心视觉焦点）
  if (m.dual_verify?.score_resonance) {
    const resSc =
      m.dual_verify.resonance_score ?? m.dual_verify.blind_scores?.[0] ?? m.dual_verify.ai_scores[0] ?? ''
    signals.push({
      key: 'res',
      icon: Crosshair,
      label: `${m.dual_verify.blind_score_resonance ? '比分强共振' : '比分共振'} ${resSc}`.trim(),
      tone: 'score',
      title: m.dual_verify.blind_score_resonance
        ? `盲测精确比分强共振：模型单格最热比分与独立盲测 AI 首选比分同为 ${resSc}（历史实测 20.8% vs 基线 7.6%）`
        : `精确比分共振：模型单格最热比分与 DeepSeek 首选比分同为 ${resSc}`,
    })
  }

  // 4) 高置信（已展示「三重强验证」时不再重复堆叠「高置信」）
  if (steady && m.dual_verify?.tier !== 'gold') {
    signals.push({
      key: 'steady',
      icon: Star,
      label: '高置信',
      tone: 'positive',
      title: '高置信样本：模型最高概率 ≥55% 且无市场定价偏离风险',
    })
  }

  // 5) 次级上下文信号
  if (steam) {
    signals.push({
      key: 'steam',
      icon: TrendingUp,
      label: '正向强化',
      tone: 'positive',
      title: m.move_note ?? '临场领先方向隐含概率提升 ≥2pt，多源共识正向收拢',
    })
  }
  if (shield) {
    signals.push({
      key: 'shield',
      icon: Shield,
      label: '基准强化',
      tone: 'neutral',
      title: m.pnl_note ?? '低溢价基准比大众端参考更一致倾向该方向',
    })
  }
  if (ahRetreat) {
    signals.push({
      key: 'retreat',
      icon: RotateCcw,
      label: '让球回退',
      tone: 'neutral',
      title: m.move_note ?? '让球指数出现回退，建议结合首发与伤停交叉核验',
    })
  }
  if (hasUcl && uclText) {
    signals.push({
      key: 'ucl',
      icon: Trophy,
      label: uclText,
      tone: 'neutral',
      title: '4 天内涉及欧冠双线任务（已计入模型体能特征与详情提示）',
    })
  }

  const primarySignals = signals.slice(0, 2)
  const overflowSignals = signals.slice(2)

  const badges = (
    <>
      {primarySignals.map((sig) => (
        <SignalPill key={sig.key} icon={sig.icon} label={sig.label} tone={sig.tone} title={sig.title} />
      ))}
      {overflowSignals.length > 0 && (
        <span
          className="inline-flex items-center rounded-md border border-line bg-canvas px-1.5 py-0.5 text-[11px] font-medium leading-tight text-ink-3 tabular"
          title={`其余信号：${overflowSignals.map((s) => s.label).join(' · ')}`}
        >
          +{overflowSignals.length}
        </span>
      )}
      {ah && (
        <span
          className={cx(
            'inline-flex items-center rounded-md px-1.5 py-0.5 font-mono text-[11px] leading-tight tabular',
            ahMoved ? 'bg-pos-soft/80 font-medium text-pos' : 'text-ink-3',
          )}
          title={`让球指数（主队视角）：初始 ${formatAhLine(ah.line)}（主 ${ah.home.toFixed(2)} / 客 ${ah.away.toFixed(2)}）${ah.line_close != null ? ` → 最新 ${formatAhLine(ah.line_close)}` : ''}`}
        >
          让{formatAhLine(ah.line)}
          {ahMoved ? `→${formatAhLine(ah.line_close!)}` : ''}
        </span>
      )}
      {jingcai && !m.result && (
        <span
          className="shrink-0 text-[11px] font-medium text-ink-3 tabular"
          title={`官方公开赛程编号 · ${jingcai.match_num}${jingcai.h != null ? `（参考系数 ${jingcai.h.toFixed(2)} / ${jingcai.d?.toFixed(2)} / ${jingcai.a?.toFixed(2)}）` : ''}`}
        >
          {jingcai.match_num}
        </span>
      )}
      {aiBadge === 'running' && (
        <span
          className="inline-flex shrink-0 animate-pulse items-center gap-1 text-[11px] font-medium text-accent"
          title="正在生成 AI 分析…"
        >
          <span className="h-1.5 w-1.5 rounded-full bg-accent" />
          AI
        </span>
      )}
      {aiBadge === 'fresh' && (
        <span
          className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium text-emerald-700"
          title="已生成单场 AI 分析缓存"
        >
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
          AI
        </span>
      )}
      {aiBadge === 'stale' && (
        <span
          className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium text-amber-700"
          title="赛程或市场因子已更新，将于下次自动任务刷新"
        >
          <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
          AI
        </span>
      )}
    </>
  )

  const leanChip = m.lean ? (
    <span
      className={cx(
        'inline-flex items-center gap-0.5 rounded-md border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap',
        m.lean === 'H'
          ? 'border-home/20 bg-accent-soft text-home'
          : m.lean === 'A'
            ? 'border-away/25 bg-teal-50 text-away'
            : 'border-line bg-canvas text-ink-2',
      )}
    >
      {LEAN_LABEL[m.lean]}
    </span>
  ) : (
    <span className="text-ink-3">—</span>
  )

  const rowBg = active
    ? 'bg-accent-soft/45'
    : hot || rotFav
      ? 'bg-rose-50/35 hover:bg-rose-50/65'
      : trap || hasHeavyRot
        ? 'bg-amber-50/30 hover:bg-amber-50/60'
        : 'hover:bg-canvas/70'

  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        className={cx(
          'group relative block w-full border-b border-line-soft text-left text-xs transition-colors last:border-b-0',
          rowBg,
        )}
      >
        {active && <span className="absolute inset-y-0 left-0 w-1 bg-accent" />}

        {/* 移动端专属紧凑三段式卡片（<768px），彻底杜绝 7 列挤压队名 */}
        <div className="space-y-2 px-3 py-2.5 md:hidden">
          <div className="flex items-center justify-between gap-2 text-[11px] tabular">
            <div className="flex items-center gap-1.5">
              <span className={cx('font-semibold', active ? 'text-accent' : 'text-ink-2')}>
                {m.time_bj || m.time || '—'}
              </span>
              {m.confidence != null && (
                <span className="text-ink-3">把握 {pct(m.confidence, 0)}</span>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              {m.result ? (
                <>
                  <span className="rounded-md bg-ink px-1.5 py-0.5 font-mono text-[11px] font-bold text-white">
                    {m.result.h}-{m.result.a}
                  </span>
                  {verdict === true && (
                    <span className="inline-flex items-center gap-0.5 rounded-md border border-line bg-white px-1.5 py-0.5 text-[11px] font-semibold text-ink">
                      <Check className="h-3 w-3 text-emerald-600" strokeWidth={2.5} />
                      <span>命中{m.score_correct ? '·精确' : ''}</span>
                    </span>
                  )}
                  {verdict === false && (
                    <span className="inline-flex items-center gap-0.5 rounded-md border border-line bg-white px-1.5 py-0.5 text-[11px] font-medium text-ink-3">
                      <X className="h-3 w-3 text-rose-500" strokeWidth={2.5} />
                      <span>未中</span>
                    </span>
                  )}
                </>
              ) : m.score_top ? (
                <span className="rounded-md border border-line bg-canvas px-1.5 py-0.5 font-mono text-[11px] font-semibold text-ink-2">
                  预 {m.score_top}
                </span>
              ) : (
                <span className="text-[11px] text-ink-3">{m.stale ? '待回填' : '未开赛'}</span>
              )}
            </div>
          </div>

          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 flex-1 items-center gap-1.5 text-[13px] font-semibold text-ink">
              <TeamAvatar name={m.home} cn={m.home_cn} size="xs" tone="home" />
              <span className="truncate">{m.home_cn}</span>
              <span className="shrink-0 text-[11px] font-normal text-ink-3">vs</span>
              <span className="truncate">{m.away_cn}</span>
              <TeamAvatar name={m.away} cn={m.away_cn} size="xs" tone="away" />
            </div>
            <div className="shrink-0">
              {locked ? (
                <span className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                  <Lock className="h-3 w-3" />
                  <span>解锁</span>
                </span>
              ) : (
                leanChip
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1">{badges}</div>

          {!locked && m.probs && (
            <div className="space-y-1 pt-0.5 tabular">
              <div className="flex items-center justify-between text-[11px]">
                <span className={m.lean === 'H' ? 'font-bold text-home' : 'text-ink-2'}>
                  主 {pct(m.probs.h, 0)}
                </span>
                <span className={m.lean === 'D' ? 'font-bold text-draw' : 'text-ink-3'}>
                  平 {pct(m.probs.d, 0)}
                </span>
                <span className={m.lean === 'A' ? 'font-bold text-away' : 'text-ink-2'}>
                  客 {pct(m.probs.a, 0)}
                </span>
              </div>
              <div className="flex h-1.5 w-full gap-0.5 overflow-hidden rounded-full bg-line-soft">
                <div className="h-full bg-home" style={{ width: `${Math.round(m.probs.h * 100)}%` }} />
                <div className="h-full bg-draw/70" style={{ width: `${Math.round(m.probs.d * 100)}%` }} />
                <div className="h-full bg-away" style={{ width: `${Math.round(m.probs.a * 100)}%` }} />
              </div>
            </div>
          )}
        </div>

        {/* 桌面端清爽 7 列列表（≥768px） */}
        <div className={cx(COLS, 'px-3 py-2.5')}>
          {/* 开赛时间 */}
          <div className="flex flex-col leading-tight tabular">
            <span
              className={cx('font-medium whitespace-nowrap', active ? 'text-accent' : 'text-ink-2')}
              title={m.time && m.time_bj && m.time !== m.time_bj ? `英国时间 ${m.time}` : undefined}
            >
              {m.time_bj || m.time || '—'}
            </span>
            {m.confidence != null && (
              <span className="mt-0.5 text-[11px] text-ink-3" title="最高项胜率（把握度）">
                把握 {pct(m.confidence, 0)}
              </span>
            )}
          </div>

          {/* 对阵与精简标签 */}
          <div className="min-w-0 pr-1">
            <div className="flex min-w-0 items-center gap-1.5">
              <TeamAvatar name={m.home} cn={m.home_cn} size="xs" tone="home" />
              <span className="truncate font-semibold text-ink group-hover:text-accent">
                {m.home_cn}
              </span>
              <span className="shrink-0 text-[11px] text-ink-3">vs</span>
              <TeamAvatar name={m.away} cn={m.away_cn} size="xs" tone="away" />
              <span className="truncate font-semibold text-ink group-hover:text-accent">
                {m.away_cn}
              </span>
            </div>

            <div className="mt-1 flex flex-wrap items-center gap-1">{badges}</div>
          </div>

          {/* 主 / 平 / 客 单行清爽胜率 + 彩条（锁定场次折叠展示激活提示） */}
          {locked ? (
            <div className="col-span-5 flex items-center justify-end pr-1">
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50/80 px-2.5 py-1 text-xs font-medium text-amber-800 transition-colors group-hover:border-amber-300 group-hover:bg-amber-100/70">
                <Lock className="h-3.5 w-3.5 shrink-0" />
                <span>输入激活码解锁概率模型 · 市场因子 · AI 情报</span>
              </span>
            </div>
          ) : (
            <>
              <ProbCell k="h" probs={m.probs} lean={m.lean === 'H'} color="text-home" bar="bg-home" />
              <ProbCell k="d" probs={m.probs} lean={m.lean === 'D'} color="text-draw" bar="bg-draw" />
              <ProbCell k="a" probs={m.probs} lean={m.lean === 'A'} color="text-away" bar="bg-away" />

              {/* 主推方向 */}
              <span className="text-center">{leanChip}</span>

              {/* 赛果 / 首选比分 / 预测对错 */}
              <div className="flex flex-col items-center justify-center leading-tight tabular">
                {m.result ? (
                  <>
                    <span className="rounded-md bg-ink px-2 py-0.5 font-mono text-xs font-bold text-white">
                      {m.result.h}-{m.result.a}
                    </span>
                    {verdict === true ? (
                      <span className="mt-0.5 inline-flex items-center gap-0.5 text-[11px] font-semibold text-ink">
                        <Check className="h-3 w-3 text-emerald-600" strokeWidth={2.5} />
                        <span>{m.score_correct ? '精确' : '命中'}</span>
                      </span>
                    ) : verdict === false ? (
                      <span className="mt-0.5 inline-flex items-center gap-0.5 text-[11px] font-medium text-ink-3">
                        <X className="h-3 w-3 text-rose-500" strokeWidth={2.5} />
                        <span>未中</span>
                      </span>
                    ) : (
                      m.score_top && (
                        <span className="mt-0.5 font-mono text-[11px] text-ink-3" title="赛前首选比分">
                          预 {m.score_top}
                        </span>
                      )
                    )}
                  </>
                ) : m.stale ? (
                  <>
                    <span className="text-[11px] font-medium text-amber-700" title="已过开赛日，数据源尚未回填赛果">
                      待回填
                    </span>
                    {m.score_top && <span className="font-mono text-[11px] text-ink-3">预 {m.score_top}</span>}
                  </>
                ) : (
                  <>
                    {m.score_top ? (
                      <span
                        className="rounded-md border border-line bg-canvas px-1.5 py-0.5 font-mono text-[11px] font-semibold text-ink-2"
                        title="最可能比分"
                      >
                        {m.score_top}
                      </span>
                    ) : (
                      <span className="text-ink-3">—</span>
                    )}
                    <span className="mt-0.5 text-[11px] text-ink-3">未开赛</span>
                  </>
                )}
              </div>
            </>
          )}
        </div>
      </button>
    </li>
  )
}

function ProbCell({
  k,
  probs,
  lean,
  color,
  bar,
}: {
  k: keyof Probs
  probs: Probs | null
  lean: boolean
  color: string
  bar: string
}) {
  if (!probs) {
    return <span className="text-right text-xs text-ink-3 tabular">—</span>
  }
  const val = probs[k]
  return (
    <span className="flex flex-col items-end leading-tight tabular">
      <span className={cx('text-xs', lean ? `font-bold ${color}` : 'font-medium text-ink-2')}>
        {pct(val, 0)}
      </span>
      <span className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-line-soft">
        <span
          className={cx('block h-full rounded-full', lean ? bar : 'bg-ink-3/35')}
          style={{ width: `${Math.max(4, Math.min(100, Math.round(val * 100)))}%` }}
        />
      </span>
    </span>
  )
}
