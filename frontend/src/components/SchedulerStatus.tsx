import { useCallback, useEffect, useRef, useState } from 'react'
import { api, DATA_EVENT, invalidateDataCache, USAGE_EVENT, USE_MOCK } from '../api/client'
import type { JobStatus, JobsResponse } from '../api/types'
import { cx } from './ui'

const DEFAULT_POLL_MS = 30_000
const MIN_POLL_MS = 5_000

function isNoopResult(result: string | null): boolean {
  if (!result) return true
  return /^(新增 0 场|无待抓比赛|无待赛赔率|今日无比赛|抓到 0 场|0 条 \/ |0 场，统计 0|今日无在售竞彩|.*（已匹配 0）|.*，无变化|.*复用缓存|下载失败|失败|跳过)/.test(
    result,
  )
}

function hasDataUpdate(prev: JobStatus[] | null, next: JobStatus[]): boolean {
  if (!prev) return false
  const prevMap = new Map(prev.map((j) => [j.name, j]))
  return next.some((j) => {
    const old = prevMap.get(j.name)
    const changed = !old || old.last_run !== j.last_run || old.last_result !== j.last_result
    return changed && !isNoopResult(j.last_result)
  })
}

function formatShortTime(ts: string): string {
  return ts.length >= 16 ? ts.slice(5) : ts
}

function formatNextRun(nextRun: string | null, inSeconds: number | null): string {
  if (!nextRun) return '—'
  if (inSeconds != null && inSeconds <= 0) return '即将执行'
  if (inSeconds != null && inSeconds < 3600) {
    const mins = Math.max(1, Math.ceil(inSeconds / 60))
    const hhmm = nextRun.length >= 16 ? nextRun.slice(11, 16) : nextRun
    return `${mins} 分钟后 (${hhmm})`
  }
  return nextRun.length >= 16 ? nextRun.slice(5, 16) : nextRun
}

function nextPollDelay(res: JobsResponse | null): number {
  if (!res || !res.enabled) return DEFAULT_POLL_MS
  const soonest = res.jobs
    .map((j) => j.in_seconds)
    .filter((s): s is number => s != null)
    .sort((a, b) => a - b)[0]
  if (soonest == null || soonest > 27) return DEFAULT_POLL_MS
  if (soonest <= 0) return MIN_POLL_MS
  return Math.min(DEFAULT_POLL_MS, Math.max(MIN_POLL_MS, (soonest + 3) * 1000))
}

export function SchedulerStatus() {
  const [data, setData] = useState<JobsResponse | null>(null)
  const prevJobsRef = useRef<JobStatus[] | null>(null)
  const wasOfflineRef = useRef(false)
  const lastFetchRef = useRef(0)

  const checkJobs = useCallback(async () => {
    lastFetchRef.current = Date.now()
    const res = await api.jobs()
    const reconnected = wasOfflineRef.current
    wasOfflineRef.current = false
    if (reconnected || hasDataUpdate(prevJobsRef.current, res.jobs)) {
      invalidateDataCache()
      window.dispatchEvent(new Event(DATA_EVENT))
      window.dispatchEvent(new Event(USAGE_EVENT))
    }
    prevJobsRef.current = res.jobs
    setData(res)
    return res
  }, [])

  useEffect(() => {
    let alive = true
    let timer: number | undefined
    let offlineRetryMs = MIN_POLL_MS

    const run = async () => {
      try {
        const res = await checkJobs()
        offlineRetryMs = MIN_POLL_MS
        if (!alive || USE_MOCK) return
        timer = window.setTimeout(run, nextPollDelay(res))
      } catch {
        wasOfflineRef.current = true
        if (!alive || USE_MOCK) return
        const delay = offlineRetryMs
        offlineRetryMs = Math.min(DEFAULT_POLL_MS, offlineRetryMs * 2)
        timer = window.setTimeout(run, delay)
      }
    }

    run()

    if (USE_MOCK) {
      return () => {
        alive = false
      }
    }

    const onVisible = () => {
      if (document.visibilityState === 'visible' && Date.now() - lastFetchRef.current >= MIN_POLL_MS) {
        if (timer !== undefined) window.clearTimeout(timer)
        run()
      }
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      if (timer !== undefined) window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [checkJobs])

  if (!data) return null

  return (
    <div className="group relative">
      <button
        type="button"
        onClick={() => !USE_MOCK && void checkJobs().catch(() => {})}
        className="inline-flex h-7 items-center gap-1.5 rounded-full border border-white/15 bg-white/10 px-2.5 text-[11px] font-medium text-white/90 backdrop-blur-xs transition-colors hover:border-white/30 hover:bg-white/15 focus:outline-none"
        aria-label="后台定时任务状态"
      >
        <span
          className={cx(
            'h-1.5 w-1.5 shrink-0 rounded-full',
            data.enabled ? 'bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.8)]' : 'bg-slate-400',
          )}
        />
        <span>{data.enabled ? '调度运行中' : '调度未开启'}</span>
      </button>

      {/* 悬停 / 聚焦弹出详情卡片 */}
      <div
        role="tooltip"
        className="pointer-events-none invisible absolute right-0 top-full z-30 w-80 pt-2 opacity-0 transition-opacity duration-150 group-hover:pointer-events-auto group-hover:visible group-hover:opacity-100 group-focus-within:pointer-events-auto group-focus-within:visible group-focus-within:opacity-100"
      >
        <div className="max-h-[75vh] overflow-y-auto rounded-xl border border-line bg-white p-3.5 text-ink shadow-(--shadow-pop)">
          <div className="flex items-center justify-between border-b border-line-soft pb-2.5">
            <div className="flex items-center gap-1.5">
              <span
                className={cx(
                  'h-2 w-2 rounded-full',
                  data.enabled ? 'bg-emerald-500' : 'bg-slate-300',
                )}
              />
              <span className="text-xs font-semibold text-ink">后台定时任务（{data.jobs.length}）</span>
            </div>
            <span className="text-[11px] text-ink-3 tabular">
              {data.started_at ? `启动于 ${formatShortTime(data.started_at)}` : '未启动'}
            </span>
          </div>

          <ul className="divide-y divide-line-soft">
            {data.jobs.map((j) => {
              const failed = Boolean(j.last_result?.startsWith('失败'))
              return (
                <li key={j.name} className="py-2 first:pt-2.5 last:pb-1">
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-medium text-ink">{j.label}</span>
                    <span className="rounded bg-canvas px-1.5 py-0.5 text-[10px] text-ink-3">
                      {j.schedule}
                    </span>
                  </div>
                  <div className="mt-1 flex items-center justify-between gap-2 text-[11px] tabular">
                    <span className="shrink-0 text-ink-3">
                      上次 {j.last_run ? formatShortTime(j.last_run) : '尚未运行'}
                    </span>
                    <span
                      className={cx(
                        'text-right break-all',
                        failed ? 'font-medium text-amber-700' : j.last_result ? 'text-ink-2' : 'text-ink-3',
                      )}
                    >
                      {j.last_result ?? (j.last_run ? '执行中…' : '等待执行')}
                    </span>
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink-3 tabular">
                    下次 {formatNextRun(j.next_run, j.in_seconds)}
                  </div>
                </li>
              )
            })}
          </ul>

          <div className="mt-2 border-t border-line-soft pt-2 text-[11px] text-ink-3">
            数据更新后页面将自动同步新数据，无需手动刷新
          </div>
        </div>
      </div>
    </div>
  )
}
