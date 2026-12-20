import type { ReactNode } from 'react'
import type { AiSource } from '../../api/types'

/**
 * 轻量安全的 Markdown 渲染器（零额外依赖）：
 * 支持二级/三级标题、加粗、行内代码、无序/有序列表、引用块、http(s) 链接与来源角标 [1]。
 */
export function AiMarkdown({
  content,
  streaming = false,
}: {
  content: string
  streaming?: boolean
}) {
  const lines = content.replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []

  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    if (!trimmed) {
      i++
      continue
    }

    // 多行围栏代码块 ```
    if (trimmed.startsWith('```')) {
      const codeLines: string[] = []
      i++
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i])
        i++
      }
      if (i < lines.length && lines[i].trim().startsWith('```')) {
        i++
      }
      if (codeLines.length > 0) {
        blocks.push(
          <pre
            key={blocks.length}
            className="my-2 overflow-x-auto rounded-md border border-line-soft bg-canvas px-2.5 py-2 font-mono text-[11px] leading-relaxed text-ink-2 tabular"
          >
            <code>{codeLines.join('\n')}</code>
          </pre>,
        )
      }
      continue
    }

    // 标题 ### / ## / #
    const heading = trimmed.match(/^(#{1,4})\s+(.+)$/)
    if (heading) {
      const level = heading[1].length
      blocks.push(
        <h4
          key={blocks.length}
          className={
            level <= 2
              ? 'mt-3.5 mb-1.5 text-[13px] font-semibold text-ink first:mt-0'
              : 'mt-3 mb-1 text-xs font-semibold text-ink first:mt-0'
          }
        >
          {renderInline(heading[2])}
        </h4>,
      )
      i++
      continue
    }

    // 分隔线
    if (/^[-*_]{3,}$/.test(trimmed)) {
      blocks.push(<hr key={blocks.length} className="my-2.5 border-line-soft" />)
      i++
      continue
    }

    // 引用块
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i++
      }
      blocks.push(
        <blockquote
          key={blocks.length}
          className="my-2 border-l-2 border-line pl-2.5 text-[11px] leading-relaxed text-ink-3"
        >
          {quoteLines.map((ql, idx) => (
            <p key={idx}>{renderInline(ql)}</p>
          ))}
        </blockquote>,
      )
      continue
    }

    // 无序列表
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•]\s+/, ''))
        i++
      }
      blocks.push(
        <ul key={blocks.length} className="my-1.5 space-y-1 pl-4 text-xs leading-relaxed text-ink-2 list-disc">
          {items.map((it, idx) => (
            <li key={idx}>{renderInline(it)}</li>
          ))}
        </ul>,
      )
      continue
    }

    // 有序列表
    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^\d+[.)]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+[.)]\s+/, ''))
        i++
      }
      blocks.push(
        <ol key={blocks.length} className="my-1.5 space-y-1 pl-4 text-xs leading-relaxed text-ink-2 list-decimal">
          {items.map((it, idx) => (
            <li key={idx}>{renderInline(it)}</li>
          ))}
        </ol>,
      )
      continue
    }

    // 普通段落（合并相邻非空普通行）
    const para: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(```|#{1,4}\s+|[-*•]\s+|\d+[.)]\s+|>|[-*_]{3,}$)/.test(lines[i].trim())
    ) {
      para.push(lines[i].trim())
      i++
    }
    blocks.push(
      <p key={blocks.length} className="my-1.5 text-xs leading-relaxed text-ink-2 first:mt-0 last:mb-0">
        {renderInline(para.join(' '))}
      </p>,
    )
  }

  return (
    <div className="break-words">
      {blocks}
      {streaming && (
        <span
          aria-hidden
          className="ml-0.5 inline-block h-3.5 w-1.5 translate-y-0.5 animate-pulse rounded-xs bg-accent/70"
        />
      )}
    </div>
  )
}

const INLINE_RE = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\)|\[\d+\])/g

function renderInline(text: string): ReactNode[] {
  const parts = text.split(INLINE_RE)
  return parts.map((part, idx) => {
    if (!part) return null
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-ink">
          {part.slice(2, -2)}
        </strong>
      )
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={idx} className="rounded bg-canvas px-1 py-0.5 font-mono text-[11px] text-ink tabular">
          {part.slice(1, -1)}
        </code>
      )
    }
    const link = part.match(/^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/)
    if (link) {
      return (
        <a
          key={idx}
          href={link[2]}
          target="_blank"
          rel="noopener noreferrer"
          className="text-accent underline-offset-2 hover:underline"
        >
          {link[1]}
        </a>
      )
    }
    if (/^\[\d+\]$/.test(part)) {
      return (
        <span
          key={idx}
          className="mx-0.5 inline-block rounded bg-accent-soft px-1 text-[10px] font-medium text-accent tabular"
        >
          {part}
        </span>
      )
    }
    return <span key={idx}>{part}</span>
  })
}

/** 模型深度思考过程折叠区 */
export function AiReasoningBlock({ reasoning, streaming = false }: { reasoning: string; streaming?: boolean }) {
  if (!reasoning.trim()) return null
  return (
    <details
      open={streaming}
      className="mb-2.5 rounded-md border border-line-soft bg-canvas/80 px-2.5 py-1.5 text-[11px] text-ink-3"
    >
      <summary className="cursor-pointer select-none font-medium text-ink-2">
        {streaming ? '深度思考中…' : '查看深度思考过程'}
      </summary>
      <div className="mt-1.5 max-h-48 overflow-y-auto whitespace-pre-wrap leading-relaxed text-ink-3">
        {reasoning}
      </div>
    </details>
  )
}

/** 联网检索参考来源列表 */
export function AiSourcesList({ sources, defaultOpen = false }: { sources: AiSource[]; defaultOpen?: boolean }) {
  if (!sources.length) return null
  return (
    <details
      open={defaultOpen}
      className="mt-3 rounded-md border border-line-soft bg-canvas/70 px-2.5 py-2 text-[11px]"
    >
      <summary className="cursor-pointer select-none font-medium text-ink-2">
        联网参考来源（{sources.length} 条）
      </summary>
      <ul className="mt-2 space-y-1.5">
        {sources.map((s, idx) => (
          <li key={`${s.url}-${idx}`} className="flex items-start gap-1.5 leading-snug">
            <span className="mt-0.5 shrink-0 rounded bg-accent-soft px-1 text-[10px] font-medium text-accent tabular">
              {idx + 1}
            </span>
            <div className="min-w-0 flex-1">
              <a
                href={s.url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-ink-2 hover:text-accent hover:underline"
              >
                {s.match && <span className="mr-1 text-ink-3">[{s.match}]</span>}
                {s.title}
              </a>
              {(s.source || s.published) && (
                <span className="ml-1.5 text-[10px] text-ink-3 tabular">
                  {[s.source, s.published].filter(Boolean).join(' · ')}
                </span>
              )}
            </div>
          </li>
        ))}
      </ul>
    </details>
  )
}
