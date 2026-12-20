import type { Lean, Probs } from '../api/types'
import { pct } from '../lib/format'
import { cx } from './ui'

type Key = keyof Probs

const ROWS: { key: Key; lean: Lean; label: string; solid: string; text: string }[] = [
  { key: 'h', lean: 'H', label: '主胜', solid: 'bg-home', text: 'text-home' },
  { key: 'd', lean: 'D', label: '平局', solid: 'bg-draw', text: 'text-draw' },
  { key: 'a', lean: 'A', label: '客胜', solid: 'bg-away', text: 'text-away' },
]

export interface ProbBarsProps {
  model: Probs
  labels?: Partial<Record<Key, string>>
  outcome?: Lean | null
  className?: string
}

/**
 * 单一最高命中率胜平负分布条（清爽单轨视图，无冗余多模型叠条）。
 */
export function ProbBars({ model, labels, outcome, className }: ProbBarsProps) {
  const bestKey =
    model.h >= model.d && model.h >= model.a ? 'h' : model.a >= model.d ? 'a' : 'd'

  return (
    <div className={cx('space-y-3', className)}>
      {/* 顶部三项比例全景条 */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-[11px] text-ink-3 tabular">
          <span>三项胜率总览</span>
          <span>
            主 {pct(model.h, 0)} · 平 {pct(model.d, 0)} · 客 {pct(model.a, 0)}
          </span>
        </div>
        <div className="flex h-2 w-full gap-0.5 overflow-hidden rounded-full bg-line-soft">
          <div
            className="h-full bg-home transition-all duration-300"
            style={{ width: `${Math.max(0, model.h * 100)}%` }}
            title={`主胜 ${pct(model.h)}`}
          />
          <div
            className="h-full bg-draw transition-all duration-300"
            style={{ width: `${Math.max(0, model.d * 100)}%` }}
            title={`平局 ${pct(model.d)}`}
          />
          <div
            className="h-full bg-away transition-all duration-300"
            style={{ width: `${Math.max(0, model.a * 100)}%` }}
            title={`客胜 ${pct(model.a)}`}
          />
        </div>
      </div>

      {ROWS.map((r) => {
        const val = model[r.key]
        const isActual = outcome === r.lean
        const isLead = r.key === bestKey
        return (
          <div
            key={r.key}
            className={cx(
              'flex items-center gap-3',
              isActual && 'rounded-lg bg-emerald-50/75 px-2 py-1 -mx-2 ring-1 ring-emerald-200/80',
            )}
          >
            <div
              className="flex w-24 shrink-0 items-center gap-1 truncate text-xs font-medium text-ink-2"
              title={labels?.[r.key] ?? r.label}
            >
              {isActual && (
                <span className="shrink-0 font-bold text-emerald-600" title="实际赛果">
                  ✓
                </span>
              )}
              <span className={cx('truncate', isLead && 'font-semibold text-ink')}>
                {labels?.[r.key] ?? r.label}
              </span>
            </div>

            <div className="flex-1">
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-line-soft">
                <div
                  className={cx(
                    'h-full rounded-full transition-[width] duration-300',
                    isLead ? r.solid : 'bg-ink-3/40',
                  )}
                  style={{ width: `${Math.max(0, Math.min(100, val * 100))}%` }}
                />
              </div>
            </div>

            <span
              className={cx(
                'w-13 shrink-0 text-right text-xs tabular',
                isLead ? `font-bold ${r.text}` : 'font-medium text-ink-2',
              )}
            >
              {pct(val)}
            </span>
          </div>
        )
      })}
    </div>
  )
}
