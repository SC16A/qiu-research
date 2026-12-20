import type {
  AdminFeedbackResponse,
  AdminLicenseItem,
  AdminLicensesResponse,
  AdminMailConfig,
  AdminOverviewResponse,
  AdminSocialBundle,
  AdminSocialDefaultsResponse,
  AdminUserItem,
  AdminUsersResponse,
  AiBatchProgress,
  AiChatHistoryResponse,
  AiChatMessage,
  AiDailyBatchStatusResponse,
  AiDailyCacheResponse,
  AiMatchCacheResponse,
  AiStatus,
  AiStreamEvent,
  ArenaResponse,
  AuthSendCodeResponse,
  AuthSessionResponse,
  BacktestResponse,
  DaysResponse,
  DeepSeekBalanceInfo,
  DualVerifyBacktestResponse,
  FeedbackCategory,
  FeedbackItem,
  FeedbackStatus,
  JingcaiResponse,
  JobsResponse,
  LicenseStatus,
  LicenseSummary,
  MatchesResponse,
  MatchInfo,
  OddsCurveResponse,
  Prediction,
  PulseResponse,
  StandingsResponse,
  TeamResponse,
  UsageResponse,
} from './types'

/**
 * 开发时由 Vite 代理 /api → http://localhost:8000（见 vite.config.ts），
 * 部署时可用 VITE_API_BASE 指定后端地址。
 */
const API_BASE: string = import.meta.env.VITE_API_BASE ?? ''

/** VITE_USE_MOCK=1 时使用 src/mocks 下的样例数据，不请求后端 */
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === '1'

export const USAGE_EVENT = 'api:usage-updated'
export const DATA_EVENT = 'api:data-updated'
export const MATCH_AI_EVENT = 'api:match-ai-updated'
export const AUTH_TOKEN_STORAGE_KEY = 'qiu_auth_token'
export const LICENSE_STORAGE_KEY = 'qiu_license_key'

export function getStoredAuthToken(): string {
  if (typeof window === 'undefined') return ''
  try {
    return (window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY) ?? '').trim()
  } catch {
    return ''
  }
}

export function setStoredAuthToken(token: string | null): void {
  if (typeof window === 'undefined') return
  try {
    const clean = (token ?? '').trim()
    if (clean) window.localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, clean)
    else window.localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY)
    // 清理旧版未登录激活码缓存，全面切换为账号登录态
    window.localStorage.removeItem(LICENSE_STORAGE_KEY)
  } catch {
    // ignore storage quota errors
  }
}

export function getStoredLicenseKey(): string {
  return getStoredAuthToken()
}

export function setStoredLicenseKey(code: string | null): void {
  if (!code) setStoredAuthToken(null)
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

const STATUS_MESSAGES: Record<number, string> = {
  404: '该日期没有这场比赛',
  422: '该联赛历史样本不足，未生成预测',
  403: '无权限或管理员口令无效',
  429: '请求过于频繁，请稍后再试',
}

/** 列表 / 预测 / 积分榜等同一天内稳定的接口缓存有效期（1 小时） */
export const STALE_TIME_MS = 60 * 60 * 1000

interface CacheEntry {
  promise: Promise<unknown>
  fetchedAt: number
}

// 内存缓存：后端预测快照已将响应降到 ~10ms，1 小时内复用缓存避免重复请求
const cache = new Map<string, CacheEntry>()
// 最近一次成功拉取的额度统计，用于后端短暂重启时兜底展示与自动追平
let lastUsage: UsageResponse | null = null
let usageRetryTimer: number | undefined
let usageRetryAttempt = 0
const USAGE_RETRY_DELAYS = [3_000, 6_000, 12_000, 24_000]

/** 后台任务更新数据后清理内存缓存（保留含 stats/lineups 的缓存，避免重复消耗 API 额度） */
export function invalidateDataCache() {
  for (const key of cache.keys()) {
    if (key.includes('stats=1') || key.includes('lineups=1')) continue
    cache.delete(key)
  }
}

/** 单场/每日 AI 缓存更新时清理前端短缓存，保证立即读取到最新生成结果 */
export function invalidateAiCache() {
  for (const key of cache.keys()) {
    if (key.includes('/ai')) cache.delete(key)
  }
}

/** 激活码状态切换时清空全部前端接口缓存，确保权限状态即刻同步 */
export function invalidateAllCache() {
  cache.clear()
}

export function detectClientEnv(): { css: boolean; wd: boolean; vw: number; vh: number } {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return { css: false, wd: true, vw: 0, vh: 0 }
  }
  let css = false
  try {
    css = window.getComputedStyle(document.documentElement).getPropertyValue('--qiu-css').trim() === '1'
  } catch {
    css = false
  }
  const w = window as unknown as Record<string, unknown>
  const nav = navigator as unknown as Record<string, unknown>
  const wd = Boolean(
    nav.webdriver ||
      w.__playwright ||
      w.__pw_manual ||
      w._phantom ||
      w.callPhantom ||
      w.__nightmare ||
      (window.outerWidth === 0 && window.outerHeight === 0),
  )
  return {
    css,
    wd,
    vw: window.innerWidth || 0,
    vh: window.innerHeight || 0,
  }
}

async function fetchOnce(url: string, init?: RequestInit): Promise<Response> {
  const extraHeaders: Record<string, string> = {}
  const authToken = getStoredAuthToken()
  if (authToken) extraHeaders.Authorization = `Bearer ${authToken}`
  const env = detectClientEnv()
  extraHeaders['X-Qiu-Env'] = `css=${env.css ? 1 : 0};wd=${env.wd ? 1 : 0}`
  try {
    return await fetch(url, {
      ...init,
      headers: { Accept: 'application/json', ...extraHeaders, ...(init?.headers ?? {}) },
    })
  } catch {
    throw new ApiError(0, '无法连接后端（http://localhost:8000）')
  }
}

async function authPost<T>(path: string, body?: Record<string, unknown>): Promise<T> {
  const res = await fetchOnce(API_BASE + path, {
    method: 'POST',
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let msg = `请求失败（HTTP ${res.status}）`
    try {
      const d = (await res.json()) as { detail?: string }
      if (d.detail) msg = d.detail
    } catch {
      // ignore
    }
    throw new ApiError(res.status, msg)
  }
  return (await res.json()) as T
}

async function adminRequest<T>(
  path: string,
  token: string,
  method: 'GET' | 'POST' | 'DELETE' = 'GET',
  body?: Record<string, unknown>,
): Promise<T> {
  const headers: Record<string, string> = {}
  if (token.trim()) headers['X-Admin-Token'] = token.trim()
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetchOnce(API_BASE + path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let msg = STATUS_MESSAGES[res.status] ?? `请求失败（${res.status}）`
    try {
      const body = (await res.json()) as { detail?: string }
      if (body.detail) msg = body.detail
    } catch {
      // ignore
    }
    throw new ApiError(res.status, msg)
  }
  return (await res.json()) as T
}

async function request<T>(path: string, staleTime: number = STALE_TIME_MS): Promise<T> {
  const url = API_BASE + path
  if (staleTime > 0) {
    const hit = cache.get(url)
    if (hit && (staleTime === Infinity || Date.now() - hit.fetchedAt < staleTime)) {
      return hit.promise as Promise<T>
    }
  }

  const p = (async () => {
    let res = await fetchOnce(url)
    if (res.status >= 500) {
      // 无快照回退现算时若遇瞬态 500，短暂退避后自动重试一次
      await new Promise((r) => setTimeout(r, 300))
      res = await fetchOnce(url)
    }
    if (!res.ok) {
      throw new ApiError(res.status, STATUS_MESSAGES[res.status] ?? `请求失败（${res.status}）`)
    }
    return (await res.json()) as T
  })()

  if (staleTime > 0) {
    cache.set(url, { promise: p, fetchedAt: Date.now() })
    // 失败的请求不缓存，允许重试（只清理当前这一次的条目）
    p.catch(() => {
      if (cache.get(url)?.promise === p) cache.delete(url)
    })
  }
  return p
}

const enc = encodeURIComponent

function matchPath(date: string, home: string, away: string) {
  return `/api/matches/${enc(date)}/${enc(home)}/${enc(away)}`
}

/* ---------------------------- mock ---------------------------- */

export const MOCK_DATE = '2026-11-08'

async function mock<T>(loader: () => Promise<{ default: unknown }>, delay = 250): Promise<T> {
  const [mod] = await Promise.all([loader(), new Promise((r) => setTimeout(r, delay))])
  // JSON 导入会把字面量类型放宽成 string，这里显式断言为契约类型
  return structuredClone(mod.default) as T
}

/* ---------------------------- api ----------------------------- */

/** ◀ ▶ 跳转用的日期列表长度（约覆盖一个半赛季） */
export const DAYS_LIMIT = 365

export const api = {
  days(limit = DAYS_LIMIT): Promise<DaysResponse> {
    if (USE_MOCK) return mock(() => import('../mocks/sample_days.json'), 0)
    return request(`/api/days?limit=${limit}`)
  },

  matches(date: string): Promise<MatchesResponse> {
    if (USE_MOCK) {
      if (date !== MOCK_DATE) {
        return Promise.resolve({ date, leagues: [], total: 0, alerts: 0 })
      }
      return mock(() => import('../mocks/sample_matches.json'))
    }
    return request(`/api/matches?date=${enc(date)}`)
  },

  prediction(date: string, home: string, away: string): Promise<Prediction> {
    if (USE_MOCK) {
      if (home !== 'Rennes' || away !== 'Lille') {
        return Promise.reject(new ApiError(404, '样例模式下只有「雷恩 vs 里尔」有预测数据'))
      }
      return mock(() => import('../mocks/sample_prediction.json'), 400)
    }
    return request(`${matchPath(date, home, away)}/prediction`)
  },

  /**
   * 对阵信息。stats / lineups 会消耗 API 额度，只在用户打开「对阵信息」Tab 时按需请求，
   * 不要在列表页预取。同一 URL 在本次会话内走内存缓存，不会重复消耗。
   */
  info(date: string, home: string, away: string, opts: { stats?: boolean; lineups?: boolean } = {}): Promise<MatchInfo> {
    if (USE_MOCK) {
      if (home !== 'Rennes' || away !== 'Lille') {
        return Promise.reject(new ApiError(404, '样例模式下只有「雷恩 vs 里尔」有对阵数据'))
      }
      // 样例模式：stats/lineups 借用 sample_info_full（切尔西 vs 曼联）的结构演示
      return Promise.all([
        mock<MatchInfo>(() => import('../mocks/sample_info.json')),
        opts.stats || opts.lineups ? mock<MatchInfo>(() => import('../mocks/sample_info_full.json')) : null,
      ]).then(([base, full]) => ({
        ...base,
        stats: opts.stats && full ? full.stats : base.stats,
        lineups: opts.lineups && full ? full.lineups : base.lineups,
      }))
    }
    const q = new URLSearchParams()
    if (opts.stats) q.set('stats', '1')
    if (opts.lineups) q.set('lineups', '1')
    const qs = q.toString()
    const path = `${matchPath(date, home, away)}/info${qs ? `?${qs}` : ''}`
    const consumesQuota = Boolean(opts.stats || opts.lineups)
    const willConsume = consumesQuota && !cache.has(API_BASE + path)
    // 含 stats/lineups 的请求整次会话永久缓存，避免超过 staleTime 后重复消耗 API 额度
    const p = request<MatchInfo>(path, consumesQuota ? Infinity : STALE_TIME_MS)
    if (willConsume && typeof window !== 'undefined') {
      p.then(
        () => window.dispatchEvent(new Event(USAGE_EVENT)),
        () => {},
      )
    }
    return p
  },

  standings(league: string, opts: { date?: string; season?: string } = {}): Promise<StandingsResponse> {
    if (USE_MOCK) return mock(() => import('../mocks/sample_standings.json'))
    const q = new URLSearchParams({ league })
    if (opts.date) q.set('date', opts.date)
    if (opts.season) q.set('season', opts.season)
    return request(`/api/standings?${q}`)
  },

  team(name: string, date?: string): Promise<TeamResponse> {
    if (USE_MOCK) return mock(() => import('../mocks/sample_team.json'))
    return request(`/api/team/${enc(name)}${date ? `?date=${enc(date)}` : ''}`)
  },

  /** 样本外历史回测与准确率验证汇总（支持按联赛、赛季筛选） */
  backtest(opts: { league?: string; season?: string } = {}): Promise<BacktestResponse> {
    const q = new URLSearchParams()
    if (opts.league) q.set('league', opts.league)
    if (opts.season) q.set('season', opts.season)
    const qs = q.toString()
    return request(`/api/backtest${qs ? `?${qs}` : ''}`)
  },

  /** 模型 + AI 双重验证严格赛前历史实测审计 */
  dualVerifyBacktest(): Promise<DualVerifyBacktestResponse> {
    return request('/api/dual-verify/backtest')
  },

  /** AI 竞彩实战演练（每日 ¥100 模拟串关账本，今日方案仅限 VIP 查看） */
  arena(force = false): Promise<ArenaResponse> {
    return request('/api/arena', force ? 0 : 30 * 1000)
  },

  /** 后台手动生成（或重跑）今日 AI 实战演练串关 */
  adminRunArena(
    token: string,
    refresh = false,
  ): Promise<{ ok: boolean; result: string }> {
    return adminRequest(`/api/admin/arena/run?refresh=${refresh ? 'true' : 'false'}`, token, 'POST')
  },

  /** 本地额度统计（零外部请求；后端短暂重启失败时保留上次值，并按退避节奏自动重拉） */
  async usage(): Promise<UsageResponse> {
    if (USE_MOCK) return { services: [], breakdown: [] }
    try {
      const res = await request<UsageResponse>('/api/usage', 0)
      lastUsage = res
      usageRetryAttempt = 0
      if (usageRetryTimer !== undefined && typeof window !== 'undefined') {
        window.clearTimeout(usageRetryTimer)
        usageRetryTimer = undefined
      }
      return res
    } catch (err) {
      if (lastUsage) {
        if (
          typeof window !== 'undefined' &&
          usageRetryTimer === undefined &&
          usageRetryAttempt < USAGE_RETRY_DELAYS.length
        ) {
          const delay = USAGE_RETRY_DELAYS[usageRetryAttempt++]
          usageRetryTimer = window.setTimeout(() => {
            usageRetryTimer = undefined
            window.dispatchEvent(new Event(USAGE_EVENT))
          }, delay)
        }
        return lastUsage
      }
      throw err
    }
  },

  /** 后台定时调度任务状态（实时轮询，不走缓存） */
  jobs(): Promise<JobsResponse> {
    if (USE_MOCK) return mock(() => import('../mocks/sample_jobs.json'), 0)
    return request('/api/jobs', 0)
  },

  /** 轻量数据版本号（用于前台页面无感同步更新，不暴露内部指标） */
  pulse(): Promise<PulseResponse> {
    if (USE_MOCK) return Promise.resolve({ rev: 'mock' })
    return request('/api/pulse', 0)
  },

  /** 无感真人访问信标（仅在真实 CSS 渲染且非自动化环境中发生交互/停留后触发） */
  async reportVisit(reason: string): Promise<void> {
    if (USE_MOCK) return
    const env = detectClientEnv()
    if (!env.css || env.wd || env.vw <= 0 || env.vh <= 0) return
    try {
      await fetchOnce(API_BASE + '/api/visit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ css: env.css, wd: env.wd, reason, vw: env.vw, vh: env.vh }),
      })
    } catch {
      // 静默忽略网络抖动
    }
  },

  /** 管理后台聚合概览（需管理员口令或本机访问） */
  adminOverview(token: string, days = 30): Promise<AdminOverviewResponse> {
    if (USE_MOCK) return Promise.reject(new ApiError(403, '样例数据模式不支持后台监控'))
    return adminRequest(`/api/admin/overview?days=${days}`, token, 'GET')
  },

  /** 手动立即执行单个后台定时任务 */
  adminRunJob(token: string, name: string): Promise<{ ok: boolean; job: string; result: string }> {
    return adminRequest(`/api/admin/jobs/${enc(name)}/run`, token, 'POST')
  },

  /** 手动触发全量数据更新 */
  adminRefreshAll(token: string): Promise<{ ok: boolean; result: string }> {
    return adminRequest('/api/admin/refresh', token, 'POST')
  },

  /** 手动触发回测审计表增量刷新（full=false，约 2 秒）或历史全量重算（full=true，约 60 秒） */
  adminRebuildBacktest(
    token: string,
    full = false,
  ): Promise<{
    ok: boolean
    mode: 'full' | 'incremental'
    result: string
    backtest: NonNullable<AdminOverviewResponse['system']['backtest']>
  }> {
    return adminRequest(`/api/admin/backtest/rebuild?full=${full ? 'true' : 'false'}`, token, 'POST')
  },

  /** 手动强制刷新 DeepSeek 实时账户余额 */
  adminRefreshDeepseekBalance(
    token: string,
  ): Promise<{ ok: boolean; balance: DeepSeekBalanceInfo }> {
    return adminRequest('/api/admin/deepseek/balance', token, 'POST')
  },

  /** 后台触发今日 AI 单场分析与焦点简报生成（refresh=false 仅补跑缺失/过期，refresh=true 强制重跑） */
  adminRunTodayAi(
    token: string,
    refresh = false,
  ): Promise<{ ok: boolean; batch: AiBatchProgress; result: string }> {
    return adminRequest(`/api/admin/ai/run-today?refresh=${refresh ? 'true' : 'false'}`, token, 'POST')
  },

  /** 查询当前登录账号、研究版状态与今日剩余 AI 追问额度 */
  licenseStatus(): Promise<LicenseStatus> {
    if (USE_MOCK) {
      return Promise.resolve({
        logged_in: true,
        user: { id: 1, email: 'demo@example.com', created_at: null, active_sessions: 1 },
        active: true,
        status: 'active',
        code_masked: 'QIU-MOCK-****-0000',
        duration_days: 30,
        activated_at: null,
        expires_at: null,
        days_left: 30,
        daily_chat_limit: 10,
        chat_used_today: 0,
        chat_remaining_today: 10,
        redemptions: [],
        mail_configured: true,
      })
    }
    return request('/api/auth/me', 0)
  },

  /** 发送 6 位邮箱验证码 */
  authSendCode(email: string, purpose: 'login' | 'register' | 'reset' = 'login'): Promise<AuthSendCodeResponse> {
    return authPost('/api/auth/send-code', { email, purpose })
  },

  /** 邮箱验证码注册（设置密码） */
  authRegister(email: string, code: string, password: string): Promise<AuthSessionResponse> {
    return authPost('/api/auth/register', { email, code, password })
  },

  /** 邮箱验证码一键登录（未注册自动建号） */
  authLoginCode(email: string, code: string, password?: string): Promise<AuthSessionResponse> {
    return authPost('/api/auth/login-code', { email, code, ...(password ? { password } : {}) })
  },

  /** 邮箱 + 密码登录 */
  authLogin(email: string, password: string): Promise<AuthSessionResponse> {
    return authPost('/api/auth/login', { email, password })
  },

  /** 邮箱验证码重置密码 */
  authResetPassword(email: string, code: string, newPassword: string): Promise<AuthSessionResponse> {
    return authPost('/api/auth/reset-password', { email, code, new_password: newPassword })
  },

  /** 退出当前设备登录态 */
  authLogout(): Promise<{ ok: boolean }> {
    return authPost('/api/auth/logout')
  },

  /** 已登录账号兑换一次性激活码 */
  activateLicense(code: string): Promise<LicenseStatus> {
    return authPost('/api/auth/redeem', { code })
  },

  /** 后台：查询全部注册用户与汇总 */
  adminUsers(token: string): Promise<AdminUsersResponse> {
    return adminRequest('/api/admin/users', token, 'GET')
  },

  /** 后台：为用户手动增加研究版天数 */
  adminExtendUser(
    token: string,
    userId: number,
    days = 30,
    dailyChatLimit?: number,
  ): Promise<{ ok: boolean; item: AdminUserItem }> {
    return adminRequest(`/api/admin/users/${userId}/extend`, token, 'POST', {
      days,
      ...(dailyChatLimit !== undefined ? { daily_chat_limit: dailyChatLimit } : {}),
    })
  },

  /** 后台：封禁 / 解封用户 */
  adminBanUser(token: string, userId: number, banned: boolean): Promise<{ ok: boolean; item: AdminUserItem }> {
    return adminRequest(`/api/admin/users/${userId}/ban`, token, 'POST', { banned })
  },

  /** 后台：强制该用户全部设备下线 */
  adminLogoutAllUser(token: string, userId: number): Promise<{ ok: boolean; revoked_sessions: number }> {
    return adminRequest(`/api/admin/users/${userId}/logout-all`, token, 'POST')
  },

  /** 后台：设置用户备注 */
  adminSetUserNote(token: string, userId: number, note: string): Promise<{ ok: boolean; item: AdminUserItem }> {
    return adminRequest(`/api/admin/users/${userId}/note`, token, 'POST', { note })
  },

  /** 后台：获取发信服务配置（密钥已脱敏） */
  adminMailConfig(token: string): Promise<AdminMailConfig> {
    return adminRequest('/api/admin/mail/config', token, 'GET')
  },

  /** 后台：保存发信服务配置 */
  adminSaveMailConfig(
    token: string,
    payload: {
      provider: 'smtp' | 'resend'
      smtp_host: string
      smtp_port: number
      smtp_user: string
      smtp_pass?: string
      smtp_tls: 'ssl' | 'starttls' | 'none'
      resend_api_key?: string
      from_email: string
      from_name: string
    },
  ): Promise<{ ok: boolean; config: AdminMailConfig }> {
    return adminRequest('/api/admin/mail/config', token, 'POST', payload)
  },

  /** 后台：发送测试验证码邮件 */
  adminTestMail(token: string, toEmail: string): Promise<{ ok: boolean; result: string }> {
    return adminRequest('/api/admin/mail/test', token, 'POST', { to_email: toEmail })
  },

  /** 提交用户意见反馈（已登录自动绑定账号，访客也可直接提交） */
  submitFeedback(payload: {
    category: FeedbackCategory
    content: string
    contact?: string
    page_path?: string
  }): Promise<{ ok: boolean; item: FeedbackItem }> {
    return authPost('/api/feedback', {
      category: payload.category,
      content: payload.content,
      contact: payload.contact ?? '',
      page_path: payload.page_path ?? '',
    })
  },

  /** 获取当前登录用户的历史反馈与管理员回复 */
  myFeedback(): Promise<{ items: FeedbackItem[] }> {
    if (USE_MOCK) return Promise.resolve({ items: [] })
    return request('/api/feedback/mine', 0)
  },

  /** 后台：查询全部用户反馈 */
  adminFeedback(token: string): Promise<AdminFeedbackResponse> {
    return adminRequest('/api/admin/feedback', token, 'GET')
  },

  /** 后台：回复或更新反馈状态 */
  adminReplyFeedback(
    token: string,
    fid: number,
    payload: { reply?: string; status?: FeedbackStatus },
  ): Promise<{ ok: boolean; item: FeedbackItem }> {
    return adminRequest(`/api/admin/feedback/${fid}/reply`, token, 'POST', payload)
  },

  /** 后台：删除反馈记录 */
  adminDeleteFeedback(token: string, fid: number): Promise<{ ok: boolean }> {
    return adminRequest(`/api/admin/feedback/${fid}`, token, 'DELETE')
  },

  /** 后台：查询全部激活码与汇总统计 */
  adminLicenses(token: string): Promise<AdminLicensesResponse> {
    return adminRequest('/api/admin/licenses', token, 'GET')
  },

  /** 后台：批量生成激活码（默认 30 天、日追问限额 10 次） */
  adminGenerateLicenses(
    token: string,
    opts: { count?: number; days?: number; daily_chat_limit?: number; note?: string },
  ): Promise<{ ok: boolean; created: AdminLicenseItem[]; summary: LicenseSummary }> {
    return adminRequest('/api/admin/licenses/generate', token, 'POST', {
      count: opts.count ?? 1,
      days: opts.days ?? 30,
      daily_chat_limit: opts.daily_chat_limit ?? 10,
      note: opts.note ?? '',
    })
  },

  /** 后台：吊销激活码 */
  adminRevokeLicense(token: string, code: string): Promise<{ ok: boolean; item: AdminLicenseItem }> {
    return adminRequest(`/api/admin/licenses/${enc(code)}/revoke`, token, 'POST')
  },

  /** 后台：恢复已吊销激活码 */
  adminRestoreLicense(token: string, code: string): Promise<{ ok: boolean; item: AdminLicenseItem }> {
    return adminRequest(`/api/admin/licenses/${enc(code)}/restore`, token, 'POST')
  },

  /** 后台：为激活码续期（默认 +30 天） */
  adminExtendLicense(
    token: string,
    code: string,
    days = 30,
  ): Promise<{ ok: boolean; item: AdminLicenseItem }> {
    return adminRequest(`/api/admin/licenses/${enc(code)}/extend`, token, 'POST', { days })
  },

  /** 后台：删除激活码 */
  adminDeleteLicense(token: string, code: string): Promise<{ ok: boolean }> {
    return adminRequest(`/api/admin/licenses/${enc(code)}`, token, 'DELETE')
  },

  /** 后台：获取每日复盘图文生成器默认日期与历史记录 */
  adminSocialDefaults(token: string): Promise<AdminSocialDefaultsResponse> {
    return adminRequest('/api/admin/social/defaults', token, 'GET')
  },

  /** 后台：一键生成 5 张 3:4 高清小红书复盘图文卡片与防限流文案 */
  adminSocialGenerate(
    token: string,
    opts: { review_date?: string; preview_date?: string | null; day_num?: number },
  ): Promise<{ ok: boolean; bundle: AdminSocialBundle; result: string }> {
    return adminRequest('/api/admin/social/generate', token, 'POST', {
      review_date: opts.review_date || null,
      preview_date: opts.preview_date === null ? 'NONE' : opts.preview_date || null,
      day_num: opts.day_num ?? null,
    })
  },

  /** 后台：拉取单张复盘卡片 PNG Blob（使用请求头鉴权，不把口令暴露在 URL） */
  async adminSocialCardBlob(token: string, bundleId: string, filename: string): Promise<Blob> {
    const res = await fetch(`${API_BASE}/api/admin/social/card/${enc(bundleId)}/${enc(filename)}`, {
      headers: token ? { 'X-Admin-Token': token } : undefined,
    })
    if (!res.ok) throw new ApiError(res.status, `加载图片失败（HTTP ${res.status}）`)
    return res.blob()
  },

  /** 后台：打包下载 5 张复盘图 + 发布文案 ZIP */
  async adminSocialZipBlob(token: string, bundleId: string): Promise<Blob> {
    const res = await fetch(`${API_BASE}/api/admin/social/zip/${enc(bundleId)}`, {
      headers: token ? { 'X-Admin-Token': token } : undefined,
    })
    if (!res.ok) throw new ApiError(res.status, `打包下载失败（HTTP ${res.status}）`)
    return res.blob()
  },

  /** 当天竞彩在售对阵与赔率（本地数据，约 10 分钟或每小时刷新；缓存 10 分钟） */
  jingcai(): Promise<JingcaiResponse> {
    if (USE_MOCK) return mock(() => import('../mocks/sample_jingcai.json'), 0)
    return request('/api/jingcai', 10 * 60 * 1000)
  },

  /** 单场赔率走势（?fmt=json 返回序列点；无历史赔率时返回 404） */
  oddsCurve(date: string, home: string, away: string): Promise<OddsCurveResponse> {
    if (USE_MOCK) return mock(() => import('../mocks/sample_odds_curve.json'), 200)
    return request(`${matchPath(date, home, away)}/odds_curve.svg?fmt=json`)
  },

  /** 后端内置 DeepSeek AI 状态（不暴露任何密钥信息；5 分钟内存缓存避免重复请求） */
  aiStatus(): Promise<AiStatus> {
    if (USE_MOCK) {
      return Promise.resolve({
        configured: false,
        model: 'deepseek-flash',
        available_models: [{ id: 'deepseek-flash', label: 'DeepSeek V4.1 Flash' }],
      })
    }
    return request('/api/ai/status', 5 * 60 * 1000)
  },

  /** 查询单场 AI 分析本地缓存（零 token 消耗；30 秒内存缓存让切 Tab 零等待） */
  matchAiCache(date: string, home: string, away: string, force = false): Promise<AiMatchCacheResponse> {
    if (USE_MOCK) {
      return Promise.resolve({
        configured: false,
        model: 'deepseek-flash',
        mode: 'prematch',
        exists: false,
        stale: false,
        analysis: null,
      })
    }
    return request(`${matchPath(date, home, away)}/ai`, force ? 0 : 30 * 1000)
  },

  /** 读取当前登录用户在该场次下保存的历史追问问答（不走客户端缓存，刷新即得最新） */
  matchAiChatHistory(date: string, home: string, away: string): Promise<AiChatHistoryResponse> {
    if (USE_MOCK) return Promise.resolve({ logged_in: false, messages: [] })
    return request(`${matchPath(date, home, away)}/ai/chat`, 0)
  },

  /** 清空当前登录用户在该场次下的追问历史 */
  async clearMatchAiChat(date: string, home: string, away: string): Promise<{ ok: boolean; deleted: number }> {
    if (USE_MOCK) return { ok: true, deleted: 0 }
    const res = await fetchOnce(`${API_BASE}${matchPath(date, home, away)}/ai/chat`, { method: 'DELETE' })
    if (!res.ok) {
      let msg = `清空对话失败（HTTP ${res.status}）`
      try {
        const d = (await res.json()) as { detail?: string }
        if (d.detail) msg = d.detail
      } catch {
        // ignore
      }
      throw new ApiError(res.status, msg)
    }
    return (await res.json()) as { ok: boolean; deleted: number }
  },

  /** 单场 AI 多轮追问（SSE，默认强制补充联网公开资讯，回答自动按用户落库保存） */
  streamMatchAiChat(
    date: string,
    home: string,
    away: string,
    opts: { question: string; history: AiChatMessage[]; model?: string },
    onEvent: (evt: AiStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const body = {
      question: opts.question,
      history: opts.history.map((m) => ({ role: m.role, content: m.content })),
      web_search: true,
      model: opts.model,
    }
    return readAiSse(`${matchPath(date, home, away)}/ai/chat`, body, onEvent, signal)
  },

  /** 查询当日 AI 焦点简报本地缓存（零 token 消耗；30 秒内存缓存） */
  dailyAiCache(date: string, force = false): Promise<AiDailyCacheResponse> {
    if (USE_MOCK) {
      return Promise.resolve({
        configured: false,
        model: 'deepseek-flash',
        exists: false,
        stale: false,
        brief: null,
      })
    }
    return request(`/api/daily/${enc(date)}/ai`, force ? 0 : 30 * 1000)
  },

  /** 查询当日全部比赛 AI 缓存概览与后台自动分析进度 */
  dailyAiBatchStatus(date: string): Promise<AiDailyBatchStatusResponse> {
    if (USE_MOCK) {
      return Promise.resolve({
        configured: false,
        model: 'deepseek-flash',
        date,
        total: 0,
        cached_count: 0,
        stale_count: 0,
        items: [],
        batch: null,
      })
    }
    return request(`/api/daily/${enc(date)}/ai/batch`, 0)
  },
}

async function readAiSse(
  path: string,
  body: Record<string, unknown>,
  onEvent: (evt: AiStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (USE_MOCK) {
    onEvent({ type: 'error', message: '样例数据模式下未连接后端 AI 服务' })
    return
  }
  let res: Response
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  }
  const authToken = getStoredAuthToken()
  if (authToken) headers.Authorization = `Bearer ${authToken}`
  try {
    res = await fetch(API_BASE + path, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      signal,
    })
  } catch (err) {
    if (signal?.aborted) return
    onEvent({
      type: 'error',
      message: err instanceof Error ? `无法连接后端 AI 服务：${err.message}` : '无法连接后端 AI 服务',
    })
    return
  }

  if (!res.ok) {
    let msg = `请求失败（HTTP ${res.status}）`
    try {
      const d = (await res.json()) as { detail?: string }
      if (d.detail) msg = d.detail
    } catch {
      // ignore
    }
    onEvent({ type: 'error', message: msg })
    return
  }

  if (!res.body) {
    onEvent({ type: 'error', message: '浏览器不支持流式响应读取' })
    return
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buf = ''

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
      let sep = buf.indexOf('\n\n')
      while (sep !== -1) {
        const frame = buf.slice(0, sep)
        buf = buf.slice(sep + 2)
        for (const rawLine of frame.split('\n')) {
          const line = rawLine.trim()
          if (!line.startsWith('data:')) continue
          const payload = line.slice(5).trim()
          if (!payload) continue
          try {
            onEvent(JSON.parse(payload) as AiStreamEvent)
          } catch {
            // 忽略非 JSON 心跳帧
          }
        }
        sep = buf.indexOf('\n\n')
      }
    }
  } catch (err) {
    if (!signal?.aborted) {
      onEvent({
        type: 'error',
        message: err instanceof Error ? `流式读取中断：${err.message}` : '流式读取中断',
      })
    }
  } finally {
    reader.releaseLock()
  }
}
