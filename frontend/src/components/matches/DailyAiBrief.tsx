import { useCallback, useEffect, useState } from 'react'
import { api, DATA_EVENT } from '../../api/client'
import type { AiDailyBatchStatusResponse, AiDailyBrief, AiStatus } from '../../api/types'
import { useLicense } from '../../lib/license'
import { AiDisabledNotice } from '../ai/AiControls'
import { AiMarkdown, AiReasoningBlock, AiSourcesList } from '../ai/AiMarkdown'
import { Tag } from '../ui'

function shortTime(ts?: string | null): string {
  if (!ts) return ''
  return ts.length >= 16 ? ts.slice(5, 16) : ts
}

/** 每日 AI 焦点简报：只读展示每天 18:10 自动生成并缓存的焦点简报与当日单场覆盖进度 */
export function DailyAiBrief({
  date,
  total,
  alerts,
  jingcaiCount,
  batchStatus,
  locked = false,
}: {
  date: string
  total: number
  alerts: number
  jingcaiCount: number
  batchStatus?: AiDailyBatchStatusResponse | null
  locked?: boolean
}) {
  const { openModal: openLicenseModal } = useLicense()
  const [expanded, setExpanded] = useState(false)
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null)
  const [brief, setBrief] = useState<AiDailyBrief | null>(null)
  const [stale, setStale] = useState(false)

  const loadCache = useCallback(async (force = false) => {
    if (locked) {
      setBrief(null)
      setStale(false)
      return
    }
    try {
      const [st, res] = await Promise.all([api.aiStatus(), api.dailyAiCache(date, force)])
      setAiStatus(st)
      setBrief(res.locked ? null : res.brief)
      setStale(res.stale)
    } catch {
      // 每日简报为增强卡片，静默容错不干扰主比赛列表
    }
  }, [date, locked])

  useEffect(() => {
    setExpanded(false)
    void loadCache(false)
  }, [loadCache])

  useEffect(() => {
    const onData = () => {
      void loadCache(true)
    }
    window.addEventListener(DATA_EVENT, onData)
    return () => {
      window.removeEventListener(DATA_EVENT, onData)
    }
  }, [loadCache])

  const configured = Boolean(aiStatus?.configured)
  const batch = batchStatus?.batch ?? null
  const batchRunning =
    batch?.status === 'preparing' ||
    batch?.status === 'running' ||
    batch?.status === 'stopping'
  const cachedFresh = batchStatus?.cached_count ?? 0
  const batchDoneTotal = batch ? batch.completed + batch.skipped : 0
  const batchDenominator = batch && batch.total > 0 ? batch.total : total
  const batchPct =
    batchDenominator > 0
      ? Math.min(100, Math.round((batchDoneTotal / batchDenominator) * 100))
      : 0

  const metaParts = [
    `${total} 场`,
    alerts > 0 ? `偏离预警 ${alerts} 场` : null,
    jingcaiCount > 0 ? `重点收录 ${jingcaiCount} 场` : null,
  ]
    .filter(Boolean)
    .join(' · ')

  if (locked) {
    return (
      <section className="overflow-hidden rounded-xl border border-amber-200/80 bg-linear-to-r from-amber-50/80 via-white to-white shadow-(--shadow-card)">
        <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-amber-500 text-[10px] font-bold text-white shadow-2xs">
              🔒
            </span>
            <span className="text-xs font-semibold tracking-tight text-ink">
              {date} 焦点简报与今日总览
            </span>
            <span className="hidden text-[11px] text-ink-3 sm:inline">
              共 {total} 场 · 输入激活码解锁完整焦点汇总
            </span>
          </div>
          <button
            type="button"
            onClick={() => openLicenseModal('输入有效激活码即可解锁今日焦点简报、今日总览与全部比赛完整分析')}
            className="h-6 rounded-lg bg-amber-500 px-2.5 text-[11px] font-semibold text-white transition-opacity hover:opacity-90"
          >
            输入激活码解锁
          </button>
        </div>
      </section>
    )
  }

  return (
    <section className="overflow-hidden rounded-xl border border-accent/25 bg-linear-to-r from-accent-soft/60 via-white to-white shadow-(--shadow-card)">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex min-w-0 items-center gap-2 text-left"
        >
          <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-accent text-[10px] font-bold text-white shadow-2xs">
            AI
          </span>
          <span className="text-xs font-semibold tracking-tight text-ink">
            {date} 焦点简报
          </span>
          <span className="hidden text-[11px] text-ink-3 tabular sm:inline">{metaParts}</span>
          {brief && !stale && <Tag tone="accent">已生成</Tag>}
          {brief && stale && <Tag tone="amber">有更新</Tag>}
          {total > 0 && cachedFresh > 0 && !batchRunning && (
            <Tag tone={cachedFresh >= total ? 'emerald' : 'neutral'}>
              单场已缓存 {cachedFresh}/{total}
            </Tag>
          )}
          {batchRunning && (
            <span className="inline-flex items-center gap-1 rounded-md bg-accent-soft px-2 py-0.5 text-[10px] font-semibold text-accent tabular">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
              {batch?.status === 'preparing'
                ? '18:10 自动分析准备中…'
                : `自动分析 ${batch?.completed ?? 0}/${batch?.target_count ?? total}`}
            </span>
          )}
        </button>

        <div className="flex items-center gap-2">
          {!brief && !batchRunning && (
            <span className="hidden text-[11px] text-ink-3 sm:inline">每天 18:10 自动分析缓存</span>
          )}
          {brief && !expanded && (
            <span className="hidden text-[11px] text-ink-3 tabular md:inline">
              {shortTime(brief.generated_at)}
            </span>
          )}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="h-6 rounded-lg border border-line bg-white px-2.5 text-[11px] font-medium text-ink-2 transition-colors hover:border-accent/40 hover:text-accent"
          >
            {expanded ? '收起' : brief ? '展开查看' : '展开'}
          </button>
        </div>
      </div>

      {batch && batchRunning && (
        <div className="space-y-1.5 border-t border-line-soft bg-canvas/50 px-3.5 py-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <span className="flex items-center gap-1.5 font-medium text-ink">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
              {batch.status === 'preparing'
                ? `正在准备 ${date} 全部比赛自动分析…`
                : `定时自动分析进行中：${batch.completed}/${batch.target_count} 场（成功 ${batch.succeeded}${batch.skipped > 0 ? ` · 复用缓存 ${batch.skipped}` : ''}${batch.failed > 0 ? ` · 失败 ${batch.failed}` : ''}）`}
            </span>
            <span className="text-ink-3 tabular">{batchPct}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-line-soft">
            <div
              className="h-full rounded-full bg-accent transition-all duration-300"
              style={{ width: `${batch.status === 'preparing' ? 8 : Math.max(4, batchPct)}%` }}
            />
          </div>
          {batch.active_matches.length > 0 && (
            <div className="truncate text-[11px] text-ink-3">
              正在分析：{batch.active_matches.map((m) => `${m.home_cn} vs ${m.away_cn}`).join('、')}
            </div>
          )}
        </div>
      )}

      {expanded && (
        <div className="border-t border-line-soft bg-white px-4 py-3">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-[11px] text-ink-3 tabular">
              {brief
                ? `生成于 ${shortTime(brief.generated_at)} · ${brief.web_used ? '含联网检索' : '纯本地数据'}`
                : '每天 18:10 后台自动分析全部比赛并生成当日焦点简报'}
            </span>
            <Tag tone="accent">DeepSeek V4.1 Flash</Tag>
          </div>

          {!configured && aiStatus && (
            <div className="mb-2.5">
              <AiDisabledNotice />
            </div>
          )}

          {stale && brief && (
            <div className="mb-2.5 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-1.5 text-[11px] text-amber-800">
              当日赛程、赛果或公开基准数据已有更新，将在下次 18:10 自动任务刷新。
            </div>
          )}

          {brief ? (
            <div>
              {brief.reasoning && <AiReasoningBlock reasoning={brief.reasoning} />}
              <AiMarkdown content={brief.content} />
              <AiSourcesList sources={brief.sources} />
            </div>
          ) : (
            configured && (
              <p className="py-2 text-xs leading-relaxed text-ink-3">
                暂未生成 {date} 焦点简报。每天 18:10 系统会自动一键分析当日全部 {total} 场比赛并汇总焦点简报缓存展示；点开任意场次可直接在「单场追问」提问模型。
              </p>
            )
          )}
        </div>
      )}
    </section>
  )
}
