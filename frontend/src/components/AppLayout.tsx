import { useEffect, useRef } from 'react'
import { Link, NavLink, Outlet } from 'react-router'
import { api, DATA_EVENT, invalidateDataCache, USE_MOCK } from '../api/client'
import { cx } from './ui'

const NAV = [
  { to: '/', label: '赛事数据', shortLabel: '赛事数据', end: true },
  { to: '/arena', label: 'AI 量化实验', shortLabel: '量化实验', end: false },
  { to: '/standings', label: '联赛积分榜', shortLabel: '积分榜', end: false },
  { to: '/backtest', label: '历史回测', shortLabel: '历史回测', end: false },
]

/** 静默轮询后端数据版本号，有数据更新时自动刷新页面视图 */
function DataPulseSync() {
  const revRef = useRef<string | null>(null)

  useEffect(() => {
    if (USE_MOCK) return
    let alive = true
    let timer: number | undefined

    const check = async () => {
      try {
        const res = await api.pulse()
        if (!alive) return
        if (revRef.current !== null && res.rev !== revRef.current) {
          invalidateDataCache()
          window.dispatchEvent(new Event(DATA_EVENT))
        }
        revRef.current = res.rev
      } catch {
        // 静默忽略网络抖动
      } finally {
        if (alive) {
          timer = window.setTimeout(check, 45_000)
        }
      }
    }

    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        if (timer !== undefined) window.clearTimeout(timer)
        void check()
      }
    }

    timer = window.setTimeout(check, 15_000)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      if (timer !== undefined) window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [])

  return null
}

export function AppLayout() {
  return (
    <div className="min-h-screen pb-4 sm:pb-10">
      <DataPulseSync />
      <header className="sticky top-0 z-20 border-b border-white/10 bg-linear-to-r from-brand-1 via-brand-2 to-brand-1 text-white shadow-sm">
        <div className="mx-auto flex h-11 max-w-[1440px] items-center gap-2 px-3 sm:h-13 sm:gap-6 sm:px-5">
          <Link to="/" className="flex shrink-0 items-center gap-2 text-white hover:opacity-95 sm:gap-2.5">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-linear-to-br from-accent to-teal-500 text-xs font-bold text-white shadow-xs">
              Q
            </span>
            <div className="flex items-baseline gap-2">
              <span className="whitespace-nowrap text-sm font-semibold tracking-tight">绿茵数研</span>
              <span className="hidden rounded-full border border-white/15 bg-white/10 px-2 py-0.5 text-[10px] font-normal text-white/80 md:inline">
                五大联赛量化研究 · 开源核心版 · DeepSeek AI
              </span>
            </div>
          </Link>

          <nav className="hidden items-center gap-1 sm:flex" aria-label="主导航">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.end}
                className={({ isActive }) =>
                  cx(
                    'whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium',
                    isActive
                      ? 'bg-white font-semibold text-brand-1 shadow-2xs'
                      : 'text-white/75 hover:bg-white/10 hover:text-white',
                  )
                }
              >
                {n.label}
              </NavLink>
            ))}
          </nav>

          <div className="ml-auto flex shrink-0 items-center gap-1.5 sm:gap-2">
            {USE_MOCK && (
              <span className="hidden h-7 items-center rounded-full border border-amber-300/40 bg-amber-400/20 px-2.5 text-[11px] font-medium text-amber-200 sm:inline-flex">
                样例数据模式
              </span>
            )}
            <Link
              to="/guide"
              className="inline-flex h-7 items-center gap-1 whitespace-nowrap rounded-full border border-white/20 bg-white/10 px-2.5 text-[11px] font-medium text-white/90 transition-colors hover:bg-white/20 hover:text-white"
              title="查看全站指标与术语大白话说明"
            >
              <span>📖</span>
              <span className="hidden sm:inline">术语说明</span>
            </Link>
          </div>
        </div>

        <nav
          className="grid grid-cols-4 gap-1 border-t border-white/10 bg-black/15 px-2 py-1.5 sm:hidden"
          aria-label="移动端主导航"
        >
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) =>
                cx(
                  'whitespace-nowrap rounded-lg py-1.5 text-center text-xs font-medium',
                  isActive
                    ? 'bg-white font-semibold text-brand-1 shadow-2xs'
                    : 'text-white/80 active:bg-white/10',
                )
              }
            >
              {n.shortLabel}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="mx-auto max-w-[1440px] px-2.5 py-3 sm:px-5 sm:py-4">
        <Outlet />
      </main>

      <footer className="mt-4 border-t border-line/80 bg-white/90 px-3 py-2 text-center text-[11px] text-ink-3 backdrop-blur-xs sm:fixed sm:inset-x-0 sm:bottom-0 sm:z-10 sm:mt-0 sm:py-1.5">
        <span className="sm:hidden">足球赛事公开数据整理与量化研究工具 · AGPL-3.0 开源核心版</span>
        <span className="hidden sm:inline">
          绿茵数研（Open-Core · AGPL-3.0）· 五大联赛概率校准、免费 ESPN 首发追踪与双轨盲测 AI 验证研究平台 · 仅供学术与数据分析交流
        </span>
        <Link to="/guide" className="ml-2 font-medium text-accent hover:underline">
          术语说明
        </Link>
      </footer>
    </div>
  )
}
