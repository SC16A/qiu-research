import { lazy, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router'
import './index.css'
import { AppLayout } from './components/AppLayout'
import { MatchesPage } from './pages/MatchesPage'
import { EmptyState, Spinner } from './components/ui'
import { TermHelpProvider } from './components/TermHelp'
import { LicenseProvider } from './lib/license'

const ArenaPage = lazy(() => import('./pages/ArenaPage').then((m) => ({ default: m.ArenaPage })))
const StandingsPage = lazy(() => import('./pages/StandingsPage').then((m) => ({ default: m.StandingsPage })))
const BacktestPage = lazy(() => import('./pages/BacktestPage').then((m) => ({ default: m.BacktestPage })))
const TeamPage = lazy(() => import('./pages/TeamPage').then((m) => ({ default: m.TeamPage })))
const GuidePage = lazy(() => import('./pages/GuidePage').then((m) => ({ default: m.GuidePage })))

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LicenseProvider>
      <BrowserRouter>
        <TermHelpProvider>
          <Routes>
          <Route element={<AppLayout />}>
            <Route index element={<MatchesPage />} />
            <Route
              path="arena"
              element={
                <Suspense fallback={<Spinner label="加载 AI 策略研究…" />}>
                  <ArenaPage />
                </Suspense>
              }
            />
            <Route
              path="standings"
              element={
                <Suspense fallback={<Spinner label="加载积分榜…" />}>
                  <StandingsPage />
                </Suspense>
              }
            />
            <Route
              path="backtest"
              element={
                <Suspense fallback={<Spinner label="加载回测验证…" />}>
                  <BacktestPage />
                </Suspense>
              }
            />
            <Route
              path="team/:name"
              element={
                <Suspense fallback={<Spinner label="加载球队档案…" />}>
                  <TeamPage />
                </Suspense>
              }
            />
            <Route
              path="guide"
              element={
                <Suspense fallback={<Spinner label="加载术语说明…" />}>
                  <GuidePage />
                </Suspense>
              }
            />
            <Route path="*" element={<EmptyState>页面不存在</EmptyState>} />
          </Route>
        </Routes>
        </TermHelpProvider>
      </BrowserRouter>
    </LicenseProvider>
  </StrictMode>,
)
