import { useState } from 'react'
import {
  AlertTriangle,
  Award,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Crosshair,
  FlaskConical,
  ShieldAlert,
  X,
  Zap,
  type LucideIcon,
} from 'lucide-react'
import { api } from '../../api/client'
import type { DualVerifyBacktestRow } from '../../api/types'
import { useAsync } from '../../hooks/useAsync'
import { pct } from '../../lib/format'
import { Card, cx, LeagueBadge } from '../ui'
import { dualVerifyIcon, dualVerifyTone, SignalPill, stripLeadingEmoji } from '../SignalBadge'
import { TermBadge } from '../TermHelp'

export function DualVerifyBacktestSection() {
  const state = useAsync(() => api.dualVerifyBacktest(), [])
  const [showAllRows, setShowAllRows] = useState(false)

  if (state.status === 'loading' || state.status === 'idle') {
    return (
      <Card title="模型 + 双轨 AI「三重验证」历史实测（严苛赛前零泄露）">
        <div className="space-y-2.5 py-2">
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="skeleton h-20 w-full" />
            ))}
          </div>
          <div className="skeleton h-32 w-full" />
        </div>
      </Card>
    )
  }
  if (state.status === 'error' || !state.data || state.data.parsed_count === 0) {
    return null
  }

  const d = state.data
  const tr = d.triple ?? null
  const goldTier = d.tiers.find((t) => t.tier === 'gold')
  const visibleRows = showAllRows ? d.recent : d.recent.slice(0, 10)

  return (
    <Card
      title={
        tr
          ? '模型 + 双轨 AI「三重验证」· 历史赛前实测审计'
          : '模型 + AI 双重验证 · 历史赛前实测审计'
      }
      extra={
        <div className="flex flex-wrap items-center gap-2">
          <TermBadge term="dual_verify" tone="emerald">
            {tr ? '三重验证原理' : '双重验证原理'}
          </TermBadge>
          {d.date_start && d.date_end && (
            <span className="text-xs text-ink-3 tabular">
              {d.date_start.slice(5)} ～ {d.date_end.slice(5)} · {d.parsed_count} 场严苛赛前样本
            </span>
          )}
        </div>
      }
    >
      <p className="mb-3.5 text-xs leading-relaxed text-ink-2">
        以下统计严格仅纳入开赛前生成（<code className="rounded bg-canvas px-1.5 py-px font-mono text-[11px] text-ink">generated_at &lt; 开球时间</code>）且已完赛的真实存档，
        {tr
          ? '同步叠加第二轨道「纯基本面独立盲测 AI」（零模型结论、零市场参考系数、仅用赛前因果 Elo + 滚动 xG + 冻结赛前新闻）做三方交叉审计，零未来数据泄露。'
          : '与当场赛前冻结的量化模型方向做交叉审计（零未来数据泄露，随每日完赛自动增长）。'}
      </p>

      {/* 1. 核心实证 4 大对比 KPI */}
      {tr ? (
        <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
          <MiniKpi
            icon={Award}
            label="三重强验证命中率"
            value={goldTier?.model_acc != null ? pct(goldTier.model_acc, 1) : '—'}
            sub={
              goldTier
                ? `高置信 + 三方无预警强认同（${goldTier.model_hits}/${goldTier.n}）`
                : '样本累积中'
            }
            tone="emerald"
          />
          <MiniKpi
            icon={CheckCircle2}
            label="三方方向全一致"
            value={tr.all3_agree.model_acc != null ? pct(tr.all3_agree.model_acc, 1) : '—'}
            sub={`模型=审计AI=盲测AI（${tr.all3_agree.model_hits}/${tr.all3_agree.n} vs 任一分歧 ${
              tr.any_diverge.model_acc != null ? pct(tr.any_diverge.model_acc, 1) : '—'
            }${tr.p_value != null ? `, p=${tr.p_value.toFixed(3)}` : ''}）`}
            tone="accent"
          />
          <MiniKpi
            icon={ShieldAlert}
            label="双 AI 共识分歧"
            value={tr.both_diverge.model_acc != null ? pct(tr.both_diverge.model_acc, 1) : '—'}
            sub={`模型仅 ${tr.both_diverge.model_hits}/${tr.both_diverge.n} · 双 AI 反方均达 ${
              tr.both_diverge.ai_acc != null ? pct(tr.both_diverge.ai_acc, 1) : '—'
            }（反超 +20.0pt）`}
            tone="red"
          />
          <MiniKpi
            icon={Crosshair}
            label="盲测精确比分强共振"
            value={
              tr.blind_score_resonance.acc != null ? pct(tr.blind_score_resonance.acc, 1) : '—'
            }
            sub={`模型单格=盲测首选（${tr.blind_score_resonance.hits}/${tr.blind_score_resonance.n} vs 非共振 ${
              tr.blind_score_resonance.non_acc != null
                ? pct(tr.blind_score_resonance.non_acc, 1)
                : '—'
            }${
              tr.blind_score_resonance.p_value != null
                ? `, p=${tr.blind_score_resonance.p_value.toFixed(3)}`
                : ''
            }）`}
            tone="indigo"
          />
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
          <MiniKpi
            icon={Award}
            label="双重强验证命中率"
            value={goldTier?.model_acc != null ? pct(goldTier.model_acc, 1) : '—'}
            sub={
              goldTier
                ? `高置信 + AI无防平强认同（${goldTier.model_hits}/${goldTier.n}）`
                : '样本累积中'
            }
            tone="emerald"
          />
          <MiniKpi
            icon={CheckCircle2}
            label="模型 = AI 方向一致"
            value={d.agree.model_acc != null ? pct(d.agree.model_acc, 1) : '—'}
            sub={`共 ${d.agree.n} 场（命中 ${d.agree.model_hits} 场）`}
            tone="accent"
          />
          <MiniKpi
            icon={Zap}
            label="模型 ≠ AI 分歧场次"
            value={d.diverge.model_acc != null ? pct(d.diverge.model_acc, 1) : '—'}
            sub={`模型仅 ${d.diverge.model_hits}/${d.diverge.n} · AI 反方 ${
              d.diverge.ai_acc != null ? pct(d.diverge.ai_acc, 1) : '—'
            }（差距 ${d.lift_pt != null ? `+${d.lift_pt.toFixed(1)}pt` : '—'}${
              d.p_value != null ? `, p=${d.p_value.toFixed(3)}` : ''
            }）`}
            tone="red"
          />
          <MiniKpi
            icon={Crosshair}
            label="精确比分双重共振"
            value={d.score_resonance.acc != null ? pct(d.score_resonance.acc, 1) : '—'}
            sub={`模型与 AI 首选同比分（${d.score_resonance.hits}/${d.score_resonance.n} vs 基线 ${
              d.score_resonance.baseline_acc != null ? pct(d.score_resonance.baseline_acc, 1) : '—'
            }）`}
            tone="indigo"
          />
        </div>
      )}

      {/* 2. 四档阶梯 + 三方对账与精确比分实证 */}
      <div className="mt-3.5 grid grid-cols-1 gap-3 lg:grid-cols-12">
        <div className="space-y-2.5 rounded-lg border border-line bg-canvas/35 p-3.5 lg:col-span-7">
          <div className="flex items-center justify-between text-xs font-semibold text-ink">
            <span>{tr ? '四档三重验证实测阶梯' : '四档双重验证实测阶梯'}</span>
            <span className="text-[11px] font-normal text-ink-3">柱长 = 模型原方向真实命中率</span>
          </div>
          {d.tiers.map((t) => {
            const acc = t.model_acc ?? 0
            const barColor =
              t.tier === 'gold'
                ? 'bg-emerald-500'
                : t.tier === 'agree'
                  ? 'bg-teal-500'
                  : t.tier === 'hedge'
                    ? 'bg-amber-400'
                    : 'bg-rose-400'
            return (
              <div key={t.tier} className="space-y-1.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 tabular">
                  <div className="flex items-center gap-2">
                    <SignalPill
                      icon={dualVerifyIcon(t.tier, false)}
                      label={stripLeadingEmoji(t.short)}
                      tone={dualVerifyTone(t.tier, false, false)}
                    />
                    <span className="text-xs text-ink-3">{t.n} 场</span>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    <span className="font-bold text-ink">
                      模型 {t.model_acc != null ? pct(t.model_acc, 1) : '—'}
                      <span className="ml-1 font-normal text-ink-3">
                        ({t.model_hits}/{t.n})
                      </span>
                    </span>
                    {t.tier === 'diverge' && t.ai_acc != null && (
                      <span className="font-semibold text-accent">
                        审计AI {pct(t.ai_acc, 1)}
                        {t.blind_acc != null ? ` · 盲测 ${pct(t.blind_acc, 1)}` : ''}
                      </span>
                    )}
                  </div>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-line-soft">
                  <div
                    className={cx('h-full rounded-full transition-all', barColor)}
                    style={{ width: `${Math.max(4, Math.round(acc * 100))}%` }}
                  />
                </div>
              </div>
            )
          })}
        </div>

        <div className="flex flex-col justify-between gap-2.5 rounded-lg border border-line bg-canvas/35 p-3.5 text-xs lg:col-span-5">
          {tr ? (
            <div>
              <div className="flex items-center gap-1.5 font-semibold text-ink">
                <FlaskConical className="h-3.5 w-3.5 text-indigo-600" />
                <span>三方组合对账与精确比分</span>
              </div>
              <div className="mt-2.5 space-y-1.5 text-xs tabular">
                <div className="flex items-center justify-between rounded-lg border border-line bg-white px-3 py-1.5">
                  <span className="inline-flex items-center gap-1.5 font-medium text-ink">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                    三方全一致
                  </span>
                  <span className="font-bold text-emerald-700">
                    {tr.all3_agree.model_acc != null ? pct(tr.all3_agree.model_acc, 1) : '—'}{' '}
                    <span className="font-normal text-ink-3">
                      ({tr.all3_agree.model_hits}/{tr.all3_agree.n})
                    </span>
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-line bg-white px-3 py-1.5">
                  <span className="inline-flex items-center gap-1.5 font-medium text-ink">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                    仅独立盲测分歧
                  </span>
                  <span className="font-bold text-amber-700">
                    {tr.only_blind_diverge.model_acc != null
                      ? pct(tr.only_blind_diverge.model_acc, 1)
                      : '—'}{' '}
                    <span className="font-normal text-ink-3">
                      ({tr.only_blind_diverge.model_hits}/{tr.only_blind_diverge.n})
                    </span>
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-line bg-white px-3 py-1.5">
                  <span className="inline-flex items-center gap-1.5 font-medium text-ink">
                    <Zap className="h-3.5 w-3.5 text-rose-500" />
                    仅市场审计分歧
                  </span>
                  <span className="font-bold text-rose-700">
                    {tr.only_market_diverge.model_acc != null
                      ? pct(tr.only_market_diverge.model_acc, 1)
                      : '—'}{' '}
                    <span className="font-normal text-ink-3">
                      ({tr.only_market_diverge.model_hits}/{tr.only_market_diverge.n})
                    </span>
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-rose-200 bg-rose-50/40 px-3 py-1.5">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-rose-900">
                    <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
                    双 AI 同时分歧
                  </span>
                  <span className="font-bold text-rose-700">
                    模 {tr.both_diverge.model_acc != null ? pct(tr.both_diverge.model_acc, 1) : '—'}
                    <span className="mx-1 text-ink-3">/</span>
                    <span className="text-accent">
                      AI {tr.both_diverge.ai_acc != null ? pct(tr.both_diverge.ai_acc, 1) : '—'}
                    </span>
                  </span>
                </div>
              </div>
              <div className="mt-2.5 rounded-lg border border-indigo-200/80 bg-white px-3 py-2 text-[11px] leading-relaxed text-ink-2 tabular">
                <b className="font-semibold text-indigo-700">盲测精确比分优势：</b>
                纯基本面盲测首选比分命中{' '}
                <b className="text-ink">{tr.blind_sc1.acc != null ? pct(tr.blind_sc1.acc, 1) : '—'}</b>
                （前二覆盖{' '}
                <b className="text-ink">{tr.blind_top2_sc.acc != null ? pct(tr.blind_top2_sc.acc, 1) : '—'}</b>
                ，模型基准 {tr.model_sc1.acc != null ? pct(tr.model_sc1.acc, 1) : '—'}）；同格共振升至{' '}
                <b className="text-indigo-700">
                  {tr.blind_score_resonance.acc != null
                    ? pct(tr.blind_score_resonance.acc, 1)
                    : '—'}
                </b>
                。
              </div>
            </div>
          ) : (
            <div>
              <div className="font-semibold text-ink">高置信场次：AI 防平对比</div>
              <p className="mt-1 text-[11px] leading-relaxed text-ink-3">
                同样是模型 ≥55% 高置信样本，叠加赛前联网排查伤停、轮换与欧冠体能后，有无防平预警的命中率分化明显：
              </p>
              <div className="mt-2.5 space-y-2 tabular">
                <div className="flex items-center justify-between rounded-lg border border-line bg-white px-3 py-1.5">
                  <span className="font-medium text-emerald-800">高置信 + 无防平认同</span>
                  <span className="font-bold text-emerald-700">
                    {d.hc_comparison.clean_agree.model_acc != null
                      ? pct(d.hc_comparison.clean_agree.model_acc, 1)
                      : '—'}{' '}
                    <span className="text-[11px] font-normal text-ink-3">
                      ({d.hc_comparison.clean_agree.model_hits}/{d.hc_comparison.clean_agree.n})
                    </span>
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-line bg-white px-3 py-1.5">
                  <span className="font-medium text-amber-800">高置信 + 提示防平/冷门</span>
                  <span className="font-bold text-amber-700">
                    {d.hc_comparison.hedge.model_acc != null
                      ? pct(d.hc_comparison.hedge.model_acc, 1)
                      : '—'}{' '}
                    <span className="text-[11px] font-normal text-ink-3">
                      ({d.hc_comparison.hedge.model_hits}/{d.hc_comparison.hedge.n})
                    </span>
                  </span>
                </div>
              </div>
            </div>
          )}

          <div className="rounded-lg border border-accent/20 bg-accent-soft/35 px-3 py-2 text-[11px] leading-relaxed text-ink-2">
            <b className="font-semibold text-accent">筛选建议：</b>
            在首页赛程点「三重验证」快速锁定三方共振样本；遇到「双AI分歧」重点规避高估冷门，遇到「比分强共振」重点参考该精确比分。
          </div>
        </div>
      </div>

      {/* 3. 最近真实赛前三方验证逐场核对表 */}
      {d.recent.length > 0 && (
        <div className="mt-4">
          <div className="mb-2.5 flex items-center justify-between text-xs">
            <span className="font-semibold text-ink">
              最近赛前三重验证逐场留痕（显示 {visibleRows.length} / {d.recent.length} 场）
            </span>
            {d.recent.length > 10 && (
              <button
                type="button"
                onClick={() => setShowAllRows((v) => !v)}
                className="inline-flex items-center gap-0.5 font-medium text-accent hover:underline"
              >
                <span>{showAllRows ? '收起至前 10 场' : `展开全部 ${d.recent.length} 场`}</span>
                {showAllRows ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
            )}
          </div>

          {/* 移动端卡片列表 */}
          <div className="space-y-2 md:hidden">
            {visibleRows.map((r) => (
              <MobileAuditRow key={`${r.date}-${r.home}-${r.away}`} r={r} />
            ))}
          </div>

          {/* 桌面端紧凑核对表 */}
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full border-collapse text-left text-xs tabular">
              <thead>
                <tr className="border-b border-line text-[11px] text-ink-3">
                  <th className="py-2 pr-2 font-medium">日期 / 联赛</th>
                  <th className="py-2 pr-2 font-medium">对阵</th>
                  <th className="py-2 pr-2 font-medium">① 模型赛前</th>
                  <th className="py-2 pr-2 font-medium">② 市场审计 AI</th>
                  <th className="py-2 pr-2 font-medium">③ 独立盲测 AI</th>
                  <th className="py-2 pr-2 font-medium">三重验证</th>
                  <th className="py-2 text-right font-medium">实果与核验</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line-soft">
                {visibleRows.map((r) => (
                  <tr key={`${r.date}-${r.home}-${r.away}`} className="hover:bg-canvas/55">
                    <td className="py-2 pr-2 whitespace-nowrap">
                      <span className="mr-1.5 font-mono text-[11px] text-ink-3">{r.date.slice(5)}</span>
                      <LeagueBadge code={r.league} name={r.league_cn} />
                    </td>
                    <td className="py-2 pr-2 font-medium text-ink">
                      {r.home_cn} <span className="font-normal text-ink-3">vs</span> {r.away_cn}
                    </td>
                    <td className="py-2 pr-2 whitespace-nowrap text-ink-2">
                      {r.model_lean_cn} {pct(r.model_conf, 0)}
                      <span className="ml-1 font-mono text-[11px] text-ink-3">({r.model_sc1})</span>
                    </td>
                    <td className="py-2 pr-2 whitespace-nowrap text-ink-2">
                      {r.ai_lean_cn}
                      {r.ai_scores.length > 0 && (
                        <span className="ml-1 font-mono text-[11px] text-ink-3">
                          ({r.ai_scores.slice(0, 2).join('/')})
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-2 whitespace-nowrap text-ink-2">
                      {r.has_blind && r.blind_lean_cn ? (
                        <>
                          {r.blind_lean_cn}
                          {(r.blind_scores?.length ?? 0) > 0 && (
                            <span className="ml-1 font-mono text-[11px] text-ink-3">
                              ({r.blind_scores!.slice(0, 2).join('/')})
                            </span>
                          )}
                        </>
                      ) : (
                        <span className="text-ink-3">—</span>
                      )}
                    </td>
                    <td className="py-2 pr-2 whitespace-nowrap">
                      <div className="inline-flex items-center gap-1">
                        <SignalPill
                          icon={dualVerifyIcon(r.tier, r.both_diverge)}
                          label={stripLeadingEmoji(r.tier_short)}
                          tone={dualVerifyTone(r.tier, r.both_diverge, false)}
                        />
                        {r.blind_score_resonance && (
                          <SignalPill
                            icon={Crosshair}
                            label={`共振 ${r.resonance_score ?? r.model_sc1}`}
                            tone="score"
                          />
                        )}
                      </div>
                    </td>
                    <td className="py-2 text-right whitespace-nowrap">
                      <span className="mr-2 rounded-md bg-ink px-1.5 py-0.5 font-mono text-[11px] font-bold text-white">
                        {r.actual_score}
                      </span>
                      <VerdictTick label="模" ok={r.model_ok} />
                      <VerdictTick label="审" ok={r.ai_ok} className="ml-1.5" />
                      {r.has_blind && r.blind_ok != null && (
                        <VerdictTick label="盲" ok={r.blind_ok} className="ml-1.5" />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Card>
  )
}

function VerdictTick({ label, ok, className }: { label: string; ok: boolean; className?: string }) {
  return (
    <span className={cx('inline-flex items-center gap-0.5 text-[11px] font-semibold', ok ? 'text-ink' : 'text-ink-3', className)}>
      <span>{label}</span>
      {ok ? (
        <Check className="h-3 w-3 text-emerald-600" strokeWidth={2.5} />
      ) : (
        <X className="h-3 w-3 text-rose-500" strokeWidth={2.5} />
      )}
    </span>
  )
}

function MobileAuditRow({ r }: { r: DualVerifyBacktestRow }) {
  return (
    <div className="rounded-lg border border-line bg-white p-3 text-xs">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-[11px] text-ink-3">{r.date.slice(5)}</span>
          <LeagueBadge code={r.league} name={r.league_cn} />
        </div>
        <div className="flex flex-wrap items-center justify-end gap-1">
          <SignalPill
            icon={dualVerifyIcon(r.tier, r.both_diverge)}
            label={stripLeadingEmoji(r.tier_short)}
            tone={dualVerifyTone(r.tier, r.both_diverge, false)}
          />
          {r.blind_score_resonance && (
            <SignalPill icon={Crosshair} label={r.resonance_score ?? r.model_sc1} tone="score" />
          )}
          <span className="rounded-md bg-ink px-1.5 py-0.5 font-mono text-[11px] font-bold text-white">
            {r.actual_score}
          </span>
        </div>
      </div>
      <div className="mt-1.5 font-semibold text-ink">
        {r.home_cn} <span className="font-normal text-ink-3">vs</span> {r.away_cn}
      </div>
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink-2 tabular">
        <span>
          模 {r.model_lean_cn}({pct(r.model_conf, 0)}) · 审 {r.ai_lean_cn}
          {r.has_blind && r.blind_lean_cn
            ? ` · 盲 ${r.blind_lean_cn}${r.blind_scores?.[0] ? `(${r.blind_scores[0]})` : ''}`
            : ''}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <VerdictTick label="模" ok={r.model_ok} />
          <VerdictTick label="审" ok={r.ai_ok} />
          {r.has_blind && r.blind_ok != null && <VerdictTick label="盲" ok={r.blind_ok} />}
        </span>
      </div>
    </div>
  )
}

function MiniKpi({
  icon: Icon,
  label,
  value,
  sub,
  tone = 'neutral',
}: {
  icon?: LucideIcon
  label: string
  value: string
  sub: string
  tone?: 'neutral' | 'accent' | 'emerald' | 'red' | 'indigo'
}) {
  const c =
    tone === 'emerald'
      ? 'text-emerald-700'
      : tone === 'red'
        ? 'text-rose-600'
        : tone === 'indigo'
          ? 'text-indigo-700'
          : tone === 'accent'
            ? 'text-accent'
            : 'text-ink'
  return (
    <div className="rounded-lg border border-line bg-canvas/40 p-3">
      <div className="flex items-center gap-1.5 text-[11px] font-medium text-ink-3">
        {Icon && <Icon className={cx('h-3.5 w-3.5 shrink-0', c)} />}
        <span className="truncate">{label}</span>
      </div>
      <div className={cx('mt-1 text-xl font-bold tracking-tight tabular', c)}>{value}</div>
      <div className="mt-1 text-[11px] leading-snug text-ink-3">{sub}</div>
    </div>
  )
}
