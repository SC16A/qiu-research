import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation } from 'react-router'
import {
  GLOSSARY_FAQS,
  GLOSSARY_TERMS,
  TERM_CATEGORIES,
  type TermCategory,
  type TermTone,
} from '../lib/glossary'
import { Card, cx } from '../components/ui'

const TONE_BADGE: Record<TermTone, string> = {
  neutral: 'bg-line-soft/90 text-ink-2 border-line',
  accent: 'bg-accent-soft text-accent border-accent/25',
  emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200/90',
  amber: 'bg-amber-50 text-amber-800 border-amber-200/90',
  red: 'bg-red-50 text-red-700 border-red-200/90',
  sky: 'bg-sky-50 text-sky-800 border-sky-200/90',
  teal: 'bg-teal-50 text-teal-800 border-teal-200/90',
}

const CAT_LABEL: Record<TermCategory, string> = {
  model: '概率模型',
  market: '市场信号',
  context: '阵容与赛程',
  lab: '回测与实验',
}

export function GuidePage() {
  const { hash } = useLocation()
  const [cat, setCat] = useState<'all' | TermCategory>('all')
  const [query, setQuery] = useState('')
  const activeHash = hash.replace(/^#/, '')

  useEffect(() => {
    if (!activeHash) return
    const timer = window.setTimeout(() => {
      const el = document.getElementById(activeHash)
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }
    }, 80)
    return () => window.clearTimeout(timer)
  }, [activeHash])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return GLOSSARY_TERMS.filter((t) => {
      if (cat !== 'all' && t.category !== cat) return false
      if (!q) return true
      const hay = [t.badge, t.title, t.plain, t.rule, t.tip, ...t.keywords].join(' ').toLowerCase()
      return hay.includes(q)
    })
  }, [cat, query])

  return (
    <div className="mx-auto max-w-5xl space-y-4 animate-(--animate-fade-in)">
      {/* 顶部介绍与搜索栏 */}
      <section className="rounded-xl border border-line/90 bg-white p-3.5 shadow-(--shadow-card) sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h1 className="text-base font-bold tracking-tight text-ink sm:text-lg">
              📖 全站指标与术语大白话说明
            </h1>
            <p className="mt-1 text-xs leading-relaxed text-ink-3">
              把页面里的所有徽章、模型概率与赛前预警翻译成通俗易懂的说明，方便快速读懂每场比赛的重点信号。
              在比赛详情页里，也可以直接点击带 <span className="font-semibold text-ink-2">?</span> 的徽章随时弹出解释。
            </p>
          </div>
          <Link
            to="/"
            className="inline-flex shrink-0 items-center rounded-lg border border-line bg-canvas/70 px-2.5 py-1.5 text-xs font-medium text-ink-2 hover:border-accent/40 hover:text-accent"
          >
            ← 返回赛事数据
          </Link>
        </div>

        {/* 分类切换 + 关键词搜索 */}
        <div className="mt-3.5 flex flex-col gap-2.5 border-t border-line-soft pt-3 sm:flex-row sm:items-center sm:justify-between">
          <nav className="flex flex-wrap items-center gap-1.5" aria-label="术语分类">
            {TERM_CATEGORIES.map((c) => {
              const active = cat === c.key
              return (
                <button
                  key={c.key}
                  type="button"
                  onClick={() => setCat(c.key)}
                  className={cx(
                    'rounded-lg border px-2.5 py-1 text-xs transition-colors',
                    active
                      ? 'border-accent/35 bg-accent-soft font-semibold text-accent shadow-2xs'
                      : 'border-transparent bg-canvas/70 text-ink-2 hover:bg-canvas hover:text-ink',
                  )}
                >
                  {c.label}
                </button>
              )
            })}
          </nav>

          <div className="relative w-full sm:w-56">
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索术语（如 轮换、基准、让球）…"
              className="h-8 w-full rounded-lg border border-line bg-white px-2.5 pr-7 text-[14px] text-ink outline-none transition-colors placeholder:text-ink-3 focus:border-accent sm:h-7 sm:text-xs"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                aria-label="清空搜索"
                className="absolute right-2 top-1/2 -translate-y-1/2 text-xs text-ink-3 hover:text-ink"
              >
                ×
              </button>
            )}
          </div>
        </div>
      </section>

      {/* 信号红绿灯速览条 */}
      <section className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
        <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/55 px-3.5 py-2.5">
          <div className="text-xs font-semibold text-emerald-800">🟢 偏正向 / 共识增强信号</div>
          <p className="mt-1 text-[11px] leading-relaxed text-emerald-900/80">
            ⭐ 高置信 · 🛡 基准一致强化 · 📈 临场正向强化：表示优势较明显、多方定价趋于一致。
          </p>
        </div>
        <div className="rounded-xl border border-amber-200/80 bg-amber-50/55 px-3.5 py-2.5">
          <div className="text-xs font-semibold text-amber-800">🟡 中性提示 / 需结合核验</div>
          <p className="mt-1 text-[11px] leading-relaxed text-amber-900/80">
            🔥 热门偏向 · ↩ 让球回退 · 🏆 欧冠双线 · ⚖ 三项接近：提示存在体能、热度或胶着变量。
          </p>
        </div>
        <div className="rounded-xl border border-red-200/80 bg-red-50/55 px-3.5 py-2.5">
          <div className="text-xs font-semibold text-red-800">🔴 四类红线预警（自动撤回高置信）</div>
          <p className="mt-1 text-[11px] leading-relaxed text-red-900/80">
            ⚡ 方向分歧警示 · 🚫 极端过热加深 · 📉 临场系数异动 · 🔄 主推方大幅轮换。
          </p>
        </div>
      </section>

      {/* 术语卡片列表 */}
      {filtered.length === 0 ? (
        <div className="rounded-xl border border-line bg-white py-10 text-center text-xs text-ink-3 shadow-(--shadow-card)">
          没有找到与「{query}」匹配的术语，请换个关键词试试。
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {filtered.map((t) => {
            const isHighlighted = activeHash === t.id
            return (
              <article
                key={t.id}
                id={t.id}
                className={cx(
                  'scroll-mt-24 rounded-xl border bg-white p-3.5 shadow-(--shadow-card) transition-all sm:p-4',
                  isHighlighted ? 'border-accent ring-2 ring-accent/25' : 'border-line/90',
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span
                    className={cx(
                      'inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold',
                      TONE_BADGE[t.tone],
                    )}
                  >
                    {t.badge}
                  </span>
                  <span className="text-[10px] font-medium text-ink-3">{CAT_LABEL[t.category]}</span>
                </div>

                <h2 className="mt-2 text-sm font-bold text-ink">{t.title}</h2>
                <p className="mt-1 text-xs leading-relaxed text-ink-2">{t.plain}</p>

                <div className="mt-2.5 rounded-lg bg-canvas/70 px-2.5 py-2 text-[11px] leading-relaxed text-ink-2">
                  <span className="font-semibold text-ink">判定标准：</span>
                  {t.rule}
                </div>

                <p className="mt-2 text-[11px] leading-relaxed text-ink-3">
                  <span className="font-medium text-ink-2">怎么看：</span>
                  {t.tip}
                </p>
              </article>
            )
          })}
        </div>
      )}

      {/* 常见疑问快速解答 */}
      <Card title="常见疑问快速解答" extra="看完这 5 条，90% 的疑惑都能解开">
        <div className="divide-y divide-line-soft">
          {GLOSSARY_FAQS.map((item, idx) => (
            <div key={idx} className="py-3 first:pt-0 last:pb-0">
              <h3 className="text-xs font-bold text-ink sm:text-[13px]">
                Q{idx + 1}. {item.q}
              </h3>
              <p className="mt-1 text-xs leading-relaxed text-ink-2">{item.a}</p>
            </div>
          ))}
        </div>
      </Card>
    </div>
  )
}
