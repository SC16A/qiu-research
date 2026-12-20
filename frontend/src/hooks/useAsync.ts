import { useCallback, useEffect, useRef, useState } from 'react'
import { DATA_EVENT } from '../api/client'

export type AsyncState<T> =
  | { status: 'idle'; data: null; error: null; retry: () => void }
  | { status: 'loading'; data: null; error: null; retry: () => void }
  | { status: 'success'; data: T; error: null; retry: () => void }
  | { status: 'error'; data: null; error: Error; retry: () => void }

type BaseState<T> =
  | { status: 'idle'; data: null; error: null }
  | { status: 'loading'; data: null; error: null }
  | { status: 'success'; data: T; error: null }
  | { status: 'error'; data: null; error: Error }

export interface UseAsyncOptions {
  /** 后台任务更新数据后是否自动静默刷新（默认 true） */
  autoRefresh?: boolean
  /** 重新请求或瞬态失败时是否保留上一次成功的数据（避免界面闪烁或报错） */
  keepPreviousData?: boolean
}

/** 依赖变化时重新请求；组件卸载或依赖变化后丢弃过期响应。fn 返回 null 表示不请求。 */
export function useAsync<T>(
  fn: () => Promise<T> | null,
  deps: unknown[],
  opts: UseAsyncOptions = {},
): AsyncState<T> {
  const autoRefresh = opts.autoRefresh ?? true
  const keepPreviousData = opts.keepPreviousData ?? false
  const [nonce, setNonce] = useState(0)
  const [state, setState] = useState<BaseState<T>>({ status: 'idle', data: null, error: null })
  const retry = useCallback(() => setNonce((n) => n + 1), [])

  const fnRef = useRef(fn)
  fnRef.current = fn
  const reqIdRef = useRef(0)
  const latestDataRef = useRef<T | null>(null)

  useEffect(() => {
    const id = ++reqIdRef.current
    const p = fn()
    if (!p) {
      latestDataRef.current = null
      setState({ status: 'idle', data: null, error: null })
      return
    }
    let alive = true
    if (!keepPreviousData || latestDataRef.current === null) {
      setState({ status: 'loading', data: null, error: null })
    }
    p.then(
      (data) => {
        if (!alive || id !== reqIdRef.current) return
        latestDataRef.current = data
        setState({ status: 'success', data, error: null })
      },
      (error: unknown) => {
        if (!alive || id !== reqIdRef.current) return
        if (keepPreviousData && latestDataRef.current !== null) {
          setState({ status: 'success', data: latestDataRef.current, error: null })
          return
        }
        setState({
          status: 'error',
          data: null,
          error: error instanceof Error ? error : new Error(String(error)),
        })
      },
    )
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce])

  useEffect(() => {
    if (!autoRefresh || typeof window === 'undefined') return
    let alive = true
    const onRefresh = () => {
      const id = ++reqIdRef.current
      const p = fnRef.current()
      if (!p) return
      p.then(
        (data) => {
          if (alive && id === reqIdRef.current) {
            latestDataRef.current = data
            setState({ status: 'success', data, error: null })
          }
        },
        () => {
          // 后台静默刷新失败时保留当前界面数据
        },
      )
    }
    window.addEventListener(DATA_EVENT, onRefresh)
    return () => {
      alive = false
      window.removeEventListener(DATA_EVENT, onRefresh)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRefresh, ...deps])

  return { ...state, retry }
}
