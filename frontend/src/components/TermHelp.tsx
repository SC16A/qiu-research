import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { GLOSSARY_MAP, type GlossaryTerm, type TermId, type TermTone } from '../lib/glossary'
import { cx } from './ui'

interface OpenTermPayload {
  term: GlossaryTerm
  /** 可选：当前这场比赛的具体数值或实时说明 */
  detail?: string | null
  /** 可选：自定义展示的标签文案（如 "🔄 主大幅轮换"） */
  badgeLabel?: string
}

interface TermHelpContextValue {
  openTerm: (id: TermId, opts?: { detail?: string | null; badgeLabel?: string }) => void
}

const TermHelpContext = createContext<TermHelpContextValue>({
  openTerm: () => {},
})

export function useTermHelp() {
  return useContext(TermHelpContext)
}

const TONE_BADGE: Record<TermTone, string> = {
  neutral: 'bg-line-soft/90 text-ink-2 border-line',
  accent: 'bg-accent-soft text-accent border-accent/25',
  emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200/90',
  amber: 'bg-amber-50 text-amber-800 border-amber-200/90',
  red: 'bg-red-50 text-red-700 border-red-200/90',
  sky: 'bg-sky-50 text-sky-800 border-sky-200/90',
  teal: 'bg-teal-50 text-teal-800 border-teal-200/90',
}

/**
 * 全局术语解释弹窗容器：
 * - 移动端（< sm）：底部抽屉式卡片，单手好点好关；
 * - 桌面端（>= sm）：居中轻量浮层，支持 Esc / 点击遮罩关闭。
 */
export function TermHelpProvider({ children }: { children: ReactNode }) {
  const [active, setActive] = useState<OpenTermPayload | null>(null)

  const openTerm = useCallback(
    (id: TermId, opts?: { detail?: string | null; badgeLabel?: string }) => {
      const term = GLOSSARY_MAP[id]
      if (!term) return
      setActive({ term, detail: opts?.detail ?? null, badgeLabel: opts?.badgeLabel })
    },
    [],
  )

  useEffect(() => {
    if (!active) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setActive(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [active])

  return (
    <TermHelpContext.Provider value={{ openTerm }}>
      {children}
      {active && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`术语说明：${active.term.title}`}
          className="fixed inset-0 z-50 flex items-end justify-center bg-brand-1/45 backdrop-blur-[1px] sm:items-center sm:p-4"
          onClick={() => setActive(null)}
        >
          <div
            className="w-full max-w-md rounded-t-2xl border border-line bg-white p-4 shadow-(--shadow-pop) animate-(--animate-fade-in) sm:rounded-2xl sm:p-5"
            onClick={(e) => e.stopPropagation()}
          >
            {/* 移动端顶部小拖条提示 */}
            <div className="mx-auto mb-3 h-1 w-9 rounded-full bg-line sm:hidden" />

            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0 space-y-1">
                <span
                  className={cx(
                    'inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold',
                    TONE_BADGE[active.term.tone],
                  )}
                >
                  {active.badgeLabel || active.term.badge}
                </span>
                <h3 className="text-sm font-bold text-ink sm:text-[15px]">{active.term.title}</h3>
              </div>
              <button
                type="button"
                onClick={() => setActive(null)}
                aria-label="关闭说明"
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-canvas text-sm text-ink-3 hover:bg-line-soft hover:text-ink"
              >
                ×
              </button>
            </div>

            {active.detail && (
              <div className="mt-3 rounded-lg border border-accent/25 bg-accent-soft/45 px-3 py-2 text-xs leading-relaxed text-ink">
                <span className="mr-1 font-semibold text-accent">本场明细：</span>
                <span>{active.detail}</span>
              </div>
            )}

            <div className="mt-3 space-y-2.5 text-xs leading-relaxed text-ink-2">
              <div>
                <div className="text-[11px] font-semibold text-ink">一句话看懂</div>
                <p className="mt-0.5">{active.term.plain}</p>
              </div>
              <div className="rounded-lg bg-canvas/70 px-3 py-2">
                <div className="text-[11px] font-semibold text-ink">判定标准</div>
                <p className="mt-0.5 text-[11px] text-ink-2">{active.term.rule}</p>
              </div>
              <div>
                <div className="text-[11px] font-semibold text-ink">怎么理解</div>
                <p className="mt-0.5 text-[11px] text-ink-3">{active.term.tip}</p>
              </div>
            </div>

            <div className="mt-4 flex items-center justify-between gap-2 border-t border-line-soft pt-3">
              <Link
                to={`/guide#${active.term.id}`}
                onClick={() => setActive(null)}
                className="text-xs font-medium text-accent hover:underline"
              >
                📖 查看全部术语与常见问题 →
              </Link>
              <button
                type="button"
                onClick={() => setActive(null)}
                className="rounded-lg bg-brand-1 px-3 py-1.5 text-xs font-medium text-white hover:bg-brand-2"
              >
                知道了
              </button>
            </div>
          </div>
        </div>
      )}
    </TermHelpContext.Provider>
  )
}

/**
 * 可点击的术语徽章（替代纯静态 Tag）：
 * 桌面端悬停显示原生简述，手机端与桌面端点击均可打开通俗说明弹窗。
 * 注意：请勿嵌套在 <button> 内部（如列表整行按钮内请改用静态标签或独立说明入口）。
 */
export function TermBadge({
  term,
  tone,
  detail,
  children,
  className,
}: {
  term: TermId
  tone?: TermTone
  detail?: string | null
  children?: ReactNode
  className?: string
}) {
  const { openTerm } = useTermHelp()
  const def = GLOSSARY_MAP[term]
  const resolvedTone = tone ?? def.tone
  const labelText = typeof children === 'string' ? children : undefined

  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation()
        openTerm(term, { detail, badgeLabel: labelText })
      }}
      title={`${detail ? `${detail} · ` : ''}点击查看「${def.title}」说明`}
      className={cx(
        'inline-flex cursor-pointer items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-px text-[11px] font-medium leading-4 transition-opacity hover:opacity-85 active:scale-[0.98]',
        TONE_BADGE[resolvedTone],
        className,
      )}
    >
      <span>{children ?? def.badge}</span>
      <span
        aria-hidden
        className="inline-flex h-3 w-3 items-center justify-center rounded-full bg-current/12 text-[9px] font-bold leading-none opacity-75"
      >
        ?
      </span>
    </button>
  )
}

/**
 * 行内小问号图标按钮：适合放在标题或指标名称旁边（如「Power 去溢价 ?」「溢价率 ?」）。
 */
export function TermHint({
  term,
  detail,
  label,
  className,
}: {
  term: TermId
  detail?: string | null
  label?: string
  className?: string
}) {
  const { openTerm } = useTermHelp()
  const def = GLOSSARY_MAP[term]

  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation()
        openTerm(term, { detail })
      }}
      aria-label={`查看「${def.title}」说明`}
      title={`点击查看「${def.title}」大白话说明`}
      className={cx(
        'inline-flex cursor-pointer items-center gap-1 rounded px-1 py-0.5 text-[11px] text-ink-3 transition-colors hover:bg-accent-soft/70 hover:text-accent',
        className,
      )}
    >
      {label && <span>{label}</span>}
      <span className="inline-flex h-3.5 w-3.5 items-center justify-center rounded-full border border-current/35 text-[9px] font-bold leading-none">
        ?
      </span>
    </button>
  )
}
