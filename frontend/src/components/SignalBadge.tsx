import {
  AlertTriangle,
  Award,
  CheckCircle2,
  Clock,
  Crosshair,
  Flame,
  Gift,
  Lock,
  RefreshCw,
  RotateCcw,
  Shield,
  ShieldAlert,
  Star,
  TrendingDown,
  TrendingUp,
  Trophy,
  Zap,
  type LucideIcon,
} from 'lucide-react'
import type { DualVerifyTier } from '../api/types'
import { cx } from './ui'

export type SignalTone = 'positive' | 'positive-solid' | 'score' | 'caution' | 'risk' | 'risk-solid' | 'neutral'

const TONE_CLASS: Record<SignalTone, string> = {
  'positive-solid': 'bg-emerald-600 text-white border-emerald-600',
  positive: 'bg-emerald-50 text-emerald-800 border-emerald-200/90',
  score: 'bg-indigo-50 text-indigo-700 border-indigo-200/90',
  caution: 'bg-amber-50 text-amber-800 border-amber-200/90',
  risk: 'bg-rose-50 text-rose-700 border-rose-200/90',
  'risk-solid': 'bg-rose-600 text-white border-rose-600',
  neutral: 'bg-canvas text-ink-2 border-line',
}

/** 去除后端返回的旧版前缀 emoji，统一用线性矢量图标呈现 */
export function stripLeadingEmoji(raw: string): string {
  return raw.replace(/^[\p{Extended_Pictographic}\uFE0F\u200D\s✓✗✕✔]+/u, '').trim()
}

export function dualVerifyIcon(tier: DualVerifyTier, bothDiverge?: boolean): LucideIcon {
  if (tier === 'gold') return Award
  if (tier === 'agree') return CheckCircle2
  if (tier === 'hedge') return AlertTriangle
  return bothDiverge ? ShieldAlert : Zap
}

export function dualVerifyTone(tier: DualVerifyTier, bothDiverge?: boolean, allowSolid = true): SignalTone {
  if (tier === 'gold') return allowSolid ? 'positive-solid' : 'positive'
  if (tier === 'agree') return 'positive'
  if (tier === 'hedge') return 'caution'
  return bothDiverge && allowSolid ? 'risk-solid' : 'risk'
}

export function SignalPill({
  icon: Icon,
  label,
  tone = 'neutral',
  title,
  className,
}: {
  icon?: LucideIcon
  label: string
  tone?: SignalTone
  title?: string
  className?: string
}) {
  return (
    <span
      title={title}
      className={cx(
        'inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[11px] font-medium leading-tight',
        TONE_CLASS[tone],
        className,
      )}
    >
      {Icon && <Icon className="h-3 w-3 shrink-0" strokeWidth={2.2} />}
      <span>{label}</span>
    </span>
  )
}

export {
  AlertTriangle,
  Award,
  CheckCircle2,
  Clock,
  Crosshair,
  Flame,
  Gift,
  Lock,
  RefreshCw,
  RotateCcw,
  Shield,
  ShieldAlert,
  Star,
  TrendingDown,
  TrendingUp,
  Trophy,
  Zap,
}
