import type { Lean, Score } from '../api/types'

/** 0.3761 → "37.6%" */
export function pct(p: number, digits = 1): string {
  return `${(p * 100).toFixed(digits)}%`
}

/** 实际胜平负方向（H/D/A） */
export function matchOutcome(result: Score | null | undefined): Lean | null {
  if (!result) return null
  if (result.h > result.a) return 'H'
  if (result.h < result.a) return 'A'
  return 'D'
}

/** 模型主倾向是否命中：优先使用后端直出的 correct 字段，缺失时由 result + lean 现算 */
export function matchCorrect(m: {
  result?: Score | null
  lean?: Lean | null
  correct?: boolean | null
}): boolean | null {
  if (m.correct === true || m.correct === false) return m.correct
  const out = matchOutcome(m.result)
  if (!out || !m.lean) return null
  return m.lean === out
}

/** 百分点：7.29 → "7.3pt"；signed=true 时带正负号 */
export function pt(v: number, opts: { signed?: boolean; digits?: number } = {}): string {
  const { signed = false, digits = 1 } = opts
  const s = v.toFixed(digits)
  return `${signed && v > 0 ? '+' : ''}${s}pt`
}

export const LEAN_LABEL: Record<Lean, string> = { H: '主胜', D: '平局', A: '客胜' }

export type FormResult = 'W' | 'D' | 'L'

const FORM_MAP: Record<string, FormResult> = {
  W: 'W', D: 'D', L: 'L',
  胜: 'W', 平: 'D', 负: 'L',
}

/**
 * 解析近况字符串。兼容：
 *   "WWLWW"（积分榜）、"W W D L W"（API.md）、"负 胜 平 平 胜"（prediction 样例）
 */
export function parseForm(s: string | null | undefined): FormResult[] {
  if (!s) return []
  return Array.from(s.replace(/\s+/g, ''))
    .map((ch) => FORM_MAP[ch.toUpperCase()] ?? FORM_MAP[ch])
    .filter((x): x is FormResult => Boolean(x))
}

/* ---------------------------- 日期 ---------------------------- */

export function toISODate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

export function todayISO(): string {
  return toISODate(new Date())
}

export function shiftDate(iso: string, days: number): string {
  const [y, m, d] = iso.split('-').map(Number)
  return toISODate(new Date(y, m - 1, d + days))
}

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

export function weekday(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return WEEKDAYS[new Date(y, m - 1, d).getDay()]
}

export function isValidISODate(s: string | null): s is string {
  return !!s && /^\d{4}-\d{2}-\d{2}$/.test(s)
}

/* ---------------------------- 数值与赛季 ---------------------------- */

/** 欧元身价格式化：648000000 → "€6.48亿"，18000000 → "€1800万" */
export function formatEuro(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return '€0'
  if (value >= 1e8) return `€${(value / 1e8).toFixed(2)}亿`
  if (value >= 1e4) return `€${Math.round(value / 1e4)}万`
  return `€${Math.round(value).toLocaleString()}`
}

/** 亚盘让球线格式化：-0.75 → "-0.75"，0 → "0"，0.5 → "+0.5" */
export function formatAhLine(line: number): string {
  if (line === 0) return '0'
  return line > 0 ? `+${line}` : String(line)
}

/** 赛季编码：2627 → "2026/27" */
export function formatSeason(code: string): string {
  if (/^\d{4}$/.test(code)) {
    return `20${code.slice(0, 2)}/${code.slice(2)}`
  }
  return code
}
