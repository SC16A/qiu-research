import { useState, type ReactNode } from 'react'
import { getTeamCrest } from '../lib/crests'
import type { FormResult } from '../lib/format'
import { parseForm } from '../lib/format'

export function cx(...xs: (string | false | null | undefined)[]): string {
  return xs.filter(Boolean).join(' ')
}

export const LEAGUE_META: Record<
  string,
  { name: string; dot: string; badge: string; accent: string }
> = {
  E0: {
    name: '英超',
    dot: 'bg-indigo-500',
    badge: 'bg-indigo-50 text-indigo-700 border-indigo-200/80',
    accent: 'border-l-indigo-500',
  },
  D1: {
    name: '德甲',
    dot: 'bg-rose-500',
    badge: 'bg-rose-50 text-rose-700 border-rose-200/80',
    accent: 'border-l-rose-500',
  },
  SP1: {
    name: '西甲',
    dot: 'bg-amber-500',
    badge: 'bg-amber-50 text-amber-800 border-amber-200/80',
    accent: 'border-l-amber-500',
  },
  I1: {
    name: '意甲',
    dot: 'bg-sky-500',
    badge: 'bg-sky-50 text-sky-700 border-sky-200/80',
    accent: 'border-l-sky-500',
  },
  F1: {
    name: '法甲',
    dot: 'bg-teal-500',
    badge: 'bg-teal-50 text-teal-700 border-teal-200/80',
    accent: 'border-l-teal-500',
  },
}

export function LeagueBadge({
  code,
  name,
  className,
}: {
  code: string
  name?: string
  className?: string
}) {
  const meta = LEAGUE_META[code]
  const label = name || meta?.name || code
  return (
    <span
      className={cx(
        'inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-semibold tracking-tight',
        meta ? meta.badge : 'border-line bg-canvas text-ink-2',
        className,
      )}
    >
      <span className={cx('h-1.5 w-1.5 rounded-full', meta ? meta.dot : 'bg-ink-3')} />
      {label}
    </span>
  )
}

/** 球队首字徽章：根据队名哈希出稳定柔和底色，区分主客与不同球队 */
const AVATAR_PALETTES = [
  'bg-indigo-50 text-indigo-700 border-indigo-200/80',
  'bg-sky-50 text-sky-700 border-sky-200/80',
  'bg-teal-50 text-teal-700 border-teal-200/80',
  'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  'bg-amber-50 text-amber-800 border-amber-200/80',
  'bg-rose-50 text-rose-700 border-rose-200/80',
  'bg-violet-50 text-violet-700 border-violet-200/80',
]

function hashName(s: string): number {
  let h = 0
  for (let i = 0; i < s.length; i++) {
    h = (h * 31 + s.charCodeAt(i)) | 0
  }
  return Math.abs(h)
}

export function TeamAvatar({
  name,
  cn,
  size = 'md',
  tone,
  className,
}: {
  name: string
  cn?: string
  size?: 'xs' | 'sm' | 'md' | 'lg'
  tone?: 'home' | 'away'
  className?: string
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const raw = (cn || name || '?').trim()
  const glyph = raw.slice(0, 1).toUpperCase()
  const crestSrc = getTeamCrest(name)
  const showCrest = Boolean(crestSrc && failedSrc !== crestSrc)

  const palette =
    tone === 'home'
      ? 'bg-accent-soft text-accent border-accent/25'
      : tone === 'away'
        ? 'bg-teal-50 text-teal-700 border-teal-200/80'
        : AVATAR_PALETTES[hashName(name || raw) % AVATAR_PALETTES.length]

  const dim =
    size === 'xs'
      ? 'h-4.5 w-4.5 text-[10px] rounded'
      : size === 'sm'
        ? 'h-6 w-6 text-[11px] rounded-md'
        : size === 'lg'
          ? 'h-12 w-12 text-base rounded-xl'
          : 'h-8 w-8 text-xs rounded-lg'

  if (showCrest && crestSrc) {
    const pad = size === 'xs' ? 'p-0' : size === 'sm' ? 'p-0.5' : size === 'lg' ? 'p-1.5' : 'p-1'
    const frame =
      size === 'xs'
        ? 'border-transparent bg-transparent'
        : 'border-line-soft/85 bg-white shadow-2xs'
    return (
      <span
        title={cn ? `${cn} (${name})` : name}
        className={cx(
          'inline-flex shrink-0 items-center justify-center overflow-hidden border select-none',
          dim,
          pad,
          frame,
          className,
        )}
      >
        <img
          src={crestSrc}
          alt={cn || name}
          loading="lazy"
          decoding="async"
          onError={() => setFailedSrc(crestSrc)}
          className="h-full w-full object-contain"
        />
      </span>
    )
  }

  return (
    <span
      title={cn ? `${cn} (${name})` : name}
      className={cx(
        'inline-flex shrink-0 items-center justify-center border font-semibold select-none',
        dim,
        palette,
        className,
      )}
    >
      {glyph}
    </span>
  )
}

export function Card({
  title,
  extra,
  children,
  className,
  bodyClassName,
}: {
  title?: ReactNode
  extra?: ReactNode
  children: ReactNode
  className?: string
  bodyClassName?: string
}) {
  return (
    <section
      className={cx(
        'rounded-xl border border-line/90 bg-white shadow-(--shadow-card)',
        className,
      )}
    >
      {(title || extra) && (
        <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 border-b border-line-soft px-3.5 py-2.5 sm:px-4">
          <h3 className="flex min-w-0 items-center gap-2 text-[13px] font-semibold tracking-tight text-ink">
            <span className="h-3.5 w-1 shrink-0 rounded-full bg-accent/85" />
            <span className="truncate">{title}</span>
          </h3>
          {extra && <div className="min-w-0 text-xs text-ink-3">{extra}</div>}
        </header>
      )}
      <div className={cx('px-3.5 py-3 sm:px-4 sm:py-3.5', bodyClassName)}>{children}</div>
    </section>
  )
}

type TagTone = 'neutral' | 'accent' | 'pos' | 'neg' | 'amber' | 'red' | 'emerald' | 'indigo'

const TAG_TONES: Record<TagTone, string> = {
  neutral: 'bg-canvas text-ink-2 border-line',
  accent: 'bg-accent-soft text-accent border-accent/25',
  indigo: 'bg-indigo-50 text-indigo-700 border-indigo-200/90',
  pos: 'bg-pos-soft text-pos border-pos/25',
  neg: 'bg-neg-soft text-neg border-neg/25',
  amber: 'bg-amber-50 text-amber-800 border-amber-200/90',
  red: 'bg-rose-50 text-rose-700 border-rose-200/90',
  emerald: 'bg-emerald-50 text-emerald-700 border-emerald-200/90',
}

export function Tag({
  tone = 'neutral',
  children,
  title,
  className,
}: {
  tone?: TagTone
  children: ReactNode
  title?: string
  className?: string
}) {
  return (
    <span
      title={title}
      className={cx(
        'inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[11px] font-medium leading-tight',
        TAG_TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  )
}

const FORM_STYLE: Record<FormResult, string> = {
  W: 'bg-emerald-500 text-white shadow-2xs',
  D: 'bg-slate-200 text-slate-700',
  L: 'bg-rose-500/90 text-white shadow-2xs',
}
const FORM_TEXT: Record<FormResult, string> = { W: '胜', D: '平', L: '负' }

/** W/D/L 小方块。接受 "WWLWW" / "W W D" / "负 胜 平" */
export function FormSquares({ form, size = 'md' }: { form: string; size?: 'sm' | 'md' }) {
  const items = parseForm(form)
  if (!items.length) return null
  const dim = size === 'sm' ? 'h-4.5 w-4.5 text-[10px]' : 'h-5 w-5 text-[11px]'
  return (
    <span className="inline-flex flex-wrap gap-1">
      {items.map((r, i) => (
        <span
          key={i}
          title={FORM_TEXT[r]}
          className={cx(
            'inline-flex items-center justify-center rounded-[4px] font-semibold',
            dim,
            FORM_STYLE[r],
          )}
        >
          {r}
        </span>
      ))}
    </span>
  )
}

export function Spinner({ label = '加载中…' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2.5 rounded-xl border border-line/70 bg-white/85 py-10 text-xs text-ink-3 shadow-(--shadow-card)">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-accent" />
      <span>{label}</span>
    </div>
  )
}

/** 详情页卡片骨架屏：切场次/切页签时平滑占位，消除闪烁 */
export function DetailSkeleton() {
  return (
    <div className="space-y-3" aria-label="加载详情中">
      <div className="rounded-xl border border-line/85 bg-white p-4 shadow-(--shadow-card)">
        <div className="flex items-center justify-between">
          <div className="skeleton h-4 w-28" />
          <div className="skeleton h-5 w-20" />
        </div>
        <div className="mt-4 space-y-2.5">
          <div className="skeleton h-6 w-full" />
          <div className="skeleton h-6 w-11/12" />
          <div className="skeleton h-6 w-4/5" />
        </div>
      </div>
      <div className="rounded-xl border border-line/85 bg-white p-4 shadow-(--shadow-card)">
        <div className="skeleton h-4 w-24" />
        <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          <div className="skeleton h-20 w-full" />
          <div className="skeleton h-20 w-full" />
          <div className="skeleton h-20 w-full" />
        </div>
      </div>
    </div>
  )
}

/** 列表骨架屏：切换比赛日时平滑占位 */
export function MatchListSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-label="加载赛程中">
      {[0, 1].map((g) => (
        <div key={g} className="overflow-hidden rounded-xl border border-line/85 bg-white shadow-(--shadow-card)">
          <div className="flex items-center justify-between border-b border-line-soft bg-canvas/60 px-3.5 py-2.5">
            <div className="skeleton h-4 w-20" />
            <div className="skeleton h-3.5 w-28" />
          </div>
          <div className="divide-y divide-line-soft">
            {Array.from({ length: Math.max(2, Math.floor(rows / 2)) }).map((_, i) => (
              <div key={i} className="flex items-center justify-between gap-3 px-3.5 py-3">
                <div className="skeleton h-4 w-12" />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="skeleton h-4 w-44 max-w-full" />
                  <div className="flex gap-1.5">
                    <div className="skeleton h-4 w-16" />
                    <div className="skeleton h-4 w-14" />
                  </div>
                </div>
                <div className="skeleton hidden h-4 w-24 sm:block" />
                <div className="skeleton h-5 w-12" />
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <div className="py-12 text-center text-xs text-ink-3">{children}</div>
}

export function ErrorState({ error, onRetry }: { error: Error; onRetry?: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50/90 px-3.5 py-3 text-xs text-red-700 shadow-2xs sm:px-4">
      <div className="flex min-w-0 items-center gap-2">
        <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-red-100 text-[10px] font-bold text-red-700">
          !
        </span>
        <span className="break-words">{error.message}</span>
      </div>
      {onRetry && (
        <button
          onClick={onRetry}
          className="shrink-0 rounded-md border border-red-200 bg-white px-2.5 py-1 text-[11px] font-medium text-red-700 transition-colors hover:bg-red-100/60"
        >
          重试
        </button>
      )}
    </div>
  )
}
