import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { FlaskConical } from 'lucide-react'
import { api, MATCH_AI_EVENT } from '../../api/client'
import type {
  AiChatMessage,
  AiMatchAnalysis,
  AiSource,
  AiStatus,
  MatchItem,
} from '../../api/types'
import { AiDisabledNotice, AiModelSelect } from '../ai/AiControls'
import { AiMarkdown, AiReasoningBlock, AiSourcesList } from '../ai/AiMarkdown'
import { LEAN_LABEL } from '../../lib/format'
import { Card, Spinner, Tag } from '../ui'
import { useLicense } from '../../lib/license'

const PREMATCH_PROMPTS = [
  '这场让球指数与双方攻防实力是否匹配？有无热度偏离？',
  '帮我搜最新伤停、预计首发和主帅赛前发布会表态',
  '两队近期赛程体能、战意和战术球风如何相克？',
  '进球节奏怎么看？双方攻防风格最可能呈现什么比赛走势？',
]

const POSTMATCH_PROMPTS = [
  '搜一下赛后战报：比分真实反映场面吗？转折点在哪？',
  '复盘赛前模型与市场因子信号，哪边表现超预期？',
  '从这场暴露出的战术问题看两队下一轮走势',
]

function shortTime(ts?: string | null): string {
  if (!ts) return ''
  return ts.length >= 16 ? ts.slice(5, 16) : ts
}

/** 单场 AI 分析 Tab：直接调用后端内置 DeepSeek 服务，含赛前/赛后解读、联网引用与多轮追问 */
export function AiTab({ match }: { match: MatchItem }) {
  const { status: license, openModal: openLicenseModal, refresh: refreshLicense } = useLicense()
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null)
  const [selectedModel, setSelectedModel] = useState('deepseek-flash')
  const [loadingCache, setLoadingCache] = useState(true)
  const [cacheError, setCacheError] = useState<string | null>(null)

  const [mode, setMode] = useState<'prematch' | 'postmatch'>(match.result ? 'postmatch' : 'prematch')
  const [analysis, setAnalysis] = useState<AiMatchAnalysis | null>(null)
  const [stale, setStale] = useState(false)

  // 单场多轮追问状态（按用户持久化到后端数据库，始终默认补充联网资讯）
  const [messages, setMessages] = useState<AiChatMessage[]>([])
  const [loadingHistory, setLoadingHistory] = useState(false)
  const [clearingChat, setClearingChat] = useState(false)
  const [question, setQuestion] = useState('')
  const [chatStreaming, setChatStreaming] = useState(false)
  const [chatStatus, setChatStatus] = useState<string | null>(null)
  const [chatDraft, setChatDraft] = useState('')
  const [chatReasoning, setChatReasoning] = useState('')
  const [chatSources, setChatSources] = useState<AiSource[]>([])
  const [chatError, setChatError] = useState<string | null>(null)
  const chatAbortRef = useRef<AbortController | null>(null)
  const chatStreamingRef = useRef(false)
  chatStreamingRef.current = chatStreaming
  const chatScrollRef = useRef<HTMLDivElement | null>(null)

  const loadInitial = useCallback(async (silent = false, force = false) => {
    if (!silent) {
      setLoadingCache(true)
      setCacheError(null)
    }
    try {
      const [st, cache] = await Promise.all([
        api.aiStatus(),
        api.matchAiCache(match.date, match.home, match.away, force),
      ])
      setAiStatus(st)
      setMode(cache.mode)
      setAnalysis(cache.analysis)
      setStale(cache.stale)
      setSelectedModel(st.model || 'deepseek-flash')
    } catch (err) {
      if (!silent) {
        setCacheError(err instanceof Error ? err.message : '加载 AI 状态失败')
      }
    } finally {
      if (!silent) setLoadingCache(false)
    }
  }, [match.date, match.home, match.away])

  useEffect(() => {
    void loadInitial(false, false)
    const onBatchUpdate = () => {
      if (!chatStreamingRef.current) {
        void loadInitial(true, true)
      }
    }
    window.addEventListener(MATCH_AI_EVENT, onBatchUpdate)
    return () => {
      window.removeEventListener(MATCH_AI_EVENT, onBatchUpdate)
      chatAbortRef.current?.abort()
    }
  }, [loadInitial])

  // 按当前登录用户 + 比赛加载已保存的追问历史，切场次或切换账号自动同步
  const currentUserId = license.logged_in ? (license.user?.id ?? null) : null
  useEffect(() => {
    chatAbortRef.current?.abort()
    setChatStreaming(false)
    setChatStatus(null)
    setChatDraft('')
    setChatReasoning('')
    setChatSources([])
    setChatError(null)

    if (!license.logged_in) {
      setMessages([])
      setLoadingHistory(false)
      return
    }

    let cancelled = false
    setLoadingHistory(true)
    void api
      .matchAiChatHistory(match.date, match.home, match.away)
      .then((res) => {
        if (!cancelled) setMessages(res.messages ?? [])
      })
      .catch(() => {
        if (!cancelled) setMessages([])
      })
      .finally(() => {
        if (!cancelled) setLoadingHistory(false)
      })
    return () => {
      cancelled = true
    }
  }, [match.date, match.home, match.away, license.logged_in, currentUserId])

  useEffect(() => {
    const el = chatScrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages.length, chatDraft, chatStreaming])

  const sendQuestion = async (raw: string, baseHistory?: AiChatMessage[]) => {
    const q = raw.trim()
    if (!q || chatStreaming || loadingHistory) return
    chatAbortRef.current?.abort()
    const ctrl = new AbortController()
    chatAbortRef.current = ctrl

    const prior = baseHistory ?? messages
    const nextHistory: AiChatMessage[] = [...prior, { role: 'user', content: q }]
    setMessages(nextHistory)
    setQuestion('')
    setChatStreaming(true)
    setChatError(null)
    setChatStatus('正在联网检索最新公开资讯…')
    setChatDraft('')
    setChatReasoning('')
    setChatSources([])

    await api.streamMatchAiChat(
      match.date,
      match.home,
      match.away,
      { question: q, history: prior, model: selectedModel },
      (evt) => {
        if (ctrl.signal.aborted) return
        if (evt.type === 'status') {
          setChatStatus(evt.message)
        } else if (evt.type === 'sources') {
          setChatSources(evt.sources)
        } else if (evt.type === 'reasoning') {
          setChatReasoning((prev) => prev + evt.text)
        } else if (evt.type === 'delta') {
          setChatDraft((prev) => prev + evt.text)
        } else if (evt.type === 'done' && evt.reply) {
          setMessages((prev) => [...prev, evt.reply!])
          setChatDraft('')
          setChatReasoning('')
          setChatSources([])
          setChatStatus(null)
          void refreshLicense()
        } else if (evt.type === 'error') {
          setChatError(evt.message)
          setChatStatus(null)
          void refreshLicense()
        }
      },
      ctrl.signal,
    )

    if (!ctrl.signal.aborted) {
      setChatStreaming(false)
      setChatStatus(null)
    }
  }

  const handleClearChat = async () => {
    if (clearingChat) return
    chatAbortRef.current?.abort()
    setChatStreaming(false)
    setChatDraft('')
    setChatReasoning('')
    setChatSources([])
    setChatError(null)
    setClearingChat(true)
    try {
      await api.clearMatchAiChat(match.date, match.home, match.away)
      setMessages([])
    } catch (err) {
      setChatError(err instanceof Error ? err.message : '清空对话失败')
    } finally {
      setClearingChat(false)
    }
  }

  const handleChatSubmit = (e: FormEvent) => {
    e.preventDefault()
    void sendQuestion(question)
  }

  if (loadingCache) {
    return <Spinner label="检查 AI 分析缓存…" />
  }

  if (cacheError) {
    return (
      <Card title="AI 分析">
        <div className="flex items-center justify-between text-xs text-ink-3">
          <span>{cacheError}</span>
          <button type="button" onClick={() => void loadInitial()} className="text-ink-2 hover:text-ink hover:underline">
            重试
          </button>
        </div>
      </Card>
    )
  }

  const configured = Boolean(aiStatus?.configured)
  const quickPrompts = mode === 'postmatch' ? POSTMATCH_PROMPTS : PREMATCH_PROMPTS

  return (
    <div className="space-y-3">
      <Card
        title={mode === 'postmatch' ? 'AI 赛后复盘' : 'AI 赛前分析'}
        extra={<Tag>DeepSeek V4.1 Flash</Tag>}
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-line-soft pb-2 text-[11px] text-ink-3 tabular">
          <span>
            {analysis
              ? `缓存生成于 ${shortTime(analysis.generated_at)} · ${analysis.web_used ? '含联网资讯' : '纯本地数据'}`
              : '每天 18:10 自动一键分析当日全部比赛并缓存'}
          </span>
          {analysis && <Tag tone="accent">已缓存</Tag>}
        </div>

        {!configured && (
          <div className="mb-3">
            <AiDisabledNotice />
          </div>
        )}

        {/* 缓存提示：只读说明，不提供手动重新生成 */}
        {stale && analysis && (
          <div className="mb-3 rounded-md border border-amber-200 bg-amber-50/70 px-2.5 py-1.5 text-[11px] text-amber-800">
            市场因子、赛果或 AI 分析引擎已有新版升级，将在后台任务刷新；你也可以直接在下方「单场问答」让 AI 实时搜集资料给出最新整理。
          </div>
        )}

        {/* 主体缓存内容或等待提示 */}
        {analysis ? (
          <div>
            {analysis.blind_verdict && (
              <div className="mb-3 rounded-lg border border-line border-l-2 border-l-indigo-500 bg-canvas/45 px-3.5 py-2.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
                      <FlaskConical className="h-3.5 w-3.5 text-indigo-600" />
                      <span>独立盲测轨道结论（零模型·零系数）</span>
                    </span>
                    <Tag tone="indigo">
                      倾向 {LEAN_LABEL[analysis.blind_verdict.lean]}
                      {(analysis.blind_verdict.scores?.length ?? 0) > 0
                        ? ` · ${analysis.blind_verdict.scores!.slice(0, 2).join(' / ')}`
                        : ''}
                    </Tag>
                    {analysis.blind_verdict.hedge_draw && <Tag tone="amber">防平提醒</Tag>}
                  </div>
                  {analysis.blind_verdict.confidence && (
                    <span className="text-[11px] text-ink-3">
                      盲测置信：
                      {analysis.blind_verdict.confidence === 'high'
                        ? '高'
                        : analysis.blind_verdict.confidence === 'low'
                          ? '偏低'
                          : '中等'}
                    </span>
                  )}
                </div>
                {analysis.blind_verdict.summary && (
                  <p className="mt-1.5 text-xs leading-relaxed text-ink-2">
                    {analysis.blind_verdict.summary}
                  </p>
                )}
              </div>
            )}
            {analysis.reasoning && <AiReasoningBlock reasoning={analysis.reasoning} />}
            <AiMarkdown content={analysis.content} />
            <AiSourcesList sources={analysis.sources} />
          </div>
        ) : (
          <div className="rounded-md bg-canvas px-3.5 py-4 text-center">
            <p className="text-xs font-medium text-ink">
              暂未生成本场{mode === 'postmatch' ? '复盘' : '资讯整理'}缓存
            </p>
            <p className="mt-1 text-[11px] text-ink-3">
              系统每天 18:10 会自动一键整理当日全部比赛并缓存展示（含概率模型对比、市场因子波动、伤停排名与公开新闻资讯）；你也可以直接在下方「单场问答」主动提问模型。
            </p>
            <div className="mt-2.5 flex flex-wrap justify-center gap-1.5">
              <Tag>每日 18:10 自动缓存</Tag>
              <Tag tone="accent">下方支持实时问答</Tag>
            </div>
          </div>
        )}

        <p className="mt-3 border-t border-line-soft pt-2 text-[10px] text-ink-3">
          基于公开统计模型与联网体育新闻自动整理，仅供足球数据分析与技战术研究参考，不涉及资金交易，不构成任何投注建议。
        </p>
      </Card>

      {/* 单场多轮追问对话（仅限已激活用户使用，每日限额 10 次） */}
      <Card
        title="单场情报问答"
        extra={
          !license.active ? (
            <Tag tone="amber">需激活解锁</Tag>
          ) : (
            <div className="flex items-center gap-2">
              <Tag tone="accent">本地自托管 · 联网检索</Tag>
              {messages.length > 0 ? (
                <button
                  type="button"
                  disabled={clearingChat}
                  onClick={() => void handleClearChat()}
                  className="text-[11px] text-ink-3 hover:text-ink disabled:opacity-45"
                >
                  {clearingChat ? '清空中…' : '清空对话'}
                </button>
              ) : (
                <AiModelSelect
                  value={selectedModel}
                  options={aiStatus?.available_models}
                  disabled={chatStreaming}
                  onChange={setSelectedModel}
                />
              )}
            </div>
          )
        }
      >
        {!license.active ? (
          <div className="space-y-3">
            {messages.length > 0 && (
              <div className="max-h-80 space-y-2.5 overflow-y-auto pr-1">
                {messages.map((m, idx) =>
                  m.role === 'user' ? (
                    <div key={m.id ?? idx} className="flex justify-end">
                      <div className="max-w-[85%] rounded-lg bg-ink px-3 py-1.5 text-xs text-white">
                        {m.content}
                      </div>
                    </div>
                  ) : (
                    <div key={m.id ?? idx} className="rounded-lg border border-line-soft bg-canvas/60 px-3 py-2">
                      {m.reasoning && <AiReasoningBlock reasoning={m.reasoning} />}
                      <AiMarkdown content={m.content} />
                      {m.sources && m.sources.length > 0 && <AiSourcesList sources={m.sources} />}
                      {m.created_at && (
                        <div className="mt-1.5 text-right text-[10px] text-ink-3 tabular">
                          保存于 {shortTime(m.created_at)}
                        </div>
                      )}
                    </div>
                  ),
                )}
              </div>
            )}
            <div className="rounded-lg border border-amber-200/80 bg-amber-50/60 px-3.5 py-4 text-center">
              <div className="text-xs font-semibold text-ink">🔒 单场 DeepSeek 联网资料检索与问答</div>
              <p className="mt-1 text-[11px] leading-relaxed text-ink-2">
                激活研究版后即可针对任意场次自由提问战术对位、最新伤停、预计首发与数据指标拆解，DeepSeek 会自动联网检索公开资料并输出结构化研究回复，回答自动保存至个人账号（每日限额 10 次）。
              </p>
              <button
                type="button"
                onClick={() =>
                  openLicenseModal(
                    license.logged_in
                      ? 'AI 单场资料问答仅限研究版使用，兑换激活码后每日可使用 10 次 DeepSeek 联网检索问答'
                      : '请先登录账号并兑换激活码，即可使用每日 10 次 DeepSeek 单场联网检索问答',
                  )
                }
                className="mt-2.5 rounded-lg bg-accent px-4 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90"
              >
                {license.logged_in ? '兑换激活码解锁问答' : '登录 / 注册解锁问答'}
              </button>
            </div>
          </div>
        ) : (
          <>
            {license.chat_remaining_today <= 0 && !chatStreaming && (
              <div className="mb-2.5 rounded-md border border-amber-200 bg-amber-50/80 px-2.5 py-1.5 text-[11px] text-amber-800">
                当前账号今日 DeepSeek 追问额度已用完（{license.chat_used_today}/{license.daily_chat_limit} 次），明天 00:00 自动重置。
              </div>
            )}

            {loadingHistory && messages.length === 0 && !chatStreaming && (
              <div className="mb-2.5 text-[11px] text-ink-3">正在加载历史追问记录…</div>
            )}

            {/* 快捷追问 */}
            {!loadingHistory && messages.length === 0 && !chatStreaming && (
              <div className="mb-3 flex flex-wrap gap-1.5">
                {quickPrompts.map((p) => (
                  <button
                    key={p}
                    type="button"
                    disabled={!configured || license.chat_remaining_today <= 0}
                    onClick={() => void sendQuestion(p)}
                    className="rounded-full border border-line bg-canvas px-2.5 py-1 text-[11px] text-ink-2 transition-colors hover:border-accent/50 hover:bg-white hover:text-ink disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    {p}
                  </button>
                ))}
              </div>
            )}

            {/* 对话历史 */}
            {(messages.length > 0 || chatStreaming) && (
              <div ref={chatScrollRef} className="mb-3 max-h-96 space-y-2.5 overflow-y-auto pr-1">
                {messages.map((m, idx) =>
                  m.role === 'user' ? (
                    <div key={m.id ?? idx} className="flex justify-end">
                      <div className="max-w-[85%] rounded-lg bg-ink px-3 py-1.5 text-xs text-white">
                        {m.content}
                      </div>
                    </div>
                  ) : (
                    <div key={m.id ?? idx} className="rounded-lg border border-line-soft bg-canvas/60 px-3 py-2">
                      {m.reasoning && <AiReasoningBlock reasoning={m.reasoning} />}
                      <AiMarkdown content={m.content} />
                      {m.sources && m.sources.length > 0 && <AiSourcesList sources={m.sources} />}
                      {m.created_at && (
                        <div className="mt-1.5 text-right text-[10px] text-ink-3 tabular">
                          已保存 · {shortTime(m.created_at)}
                        </div>
                      )}
                    </div>
                  ),
                )}

                {chatStreaming && (
                  <div className="rounded-lg border border-line-soft bg-canvas/60 px-3 py-2">
                    {chatStatus && !chatDraft && (
                      <div className="flex items-center gap-2 text-[11px] text-accent">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
                        <span>{chatStatus}</span>
                      </div>
                    )}
                    {chatReasoning && <AiReasoningBlock reasoning={chatReasoning} streaming={!chatDraft} />}
                    {chatDraft && <AiMarkdown content={chatDraft} streaming />}
                    {chatSources.length > 0 && <AiSourcesList sources={chatSources} />}
                  </div>
                )}
              </div>
            )}

            {chatError && (
              <div className="mb-2.5 flex items-center justify-between gap-2 rounded-md border border-red-200 bg-red-50/70 px-2.5 py-1.5 text-xs text-red-700">
                <span>{chatError}</span>
                {messages.length > 0 && messages[messages.length - 1]?.role === 'user' && !chatStreaming && license.chat_remaining_today > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      const lastQ = messages[messages.length - 1].content
                      void sendQuestion(lastQ, messages.slice(0, -1))
                    }}
                    className="shrink-0 rounded border border-red-300 bg-white px-2 py-0.5 text-[11px] font-medium text-red-700 hover:bg-red-50"
                  >
                    重试
                  </button>
                )}
              </div>
            )}

            {/* 输入条 */}
            <form onSubmit={handleChatSubmit} className="space-y-2">
              <div className="flex gap-2">
                <input
                  type="text"
                  value={question}
                  disabled={!configured || chatStreaming || loadingHistory || license.chat_remaining_today <= 0}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder={
                    !configured
                      ? '后端未启用 AI 服务'
                      : license.chat_remaining_today <= 0
                        ? '今日 10 次追问额度已用完，明天 00:00 重置'
                        : `继续追问 ${match.home_cn} vs ${match.away_cn}…`
                  }
                  className="h-9 flex-1 rounded-md border border-line bg-white px-2.5 text-[14px] text-ink placeholder:text-ink-3 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/15 disabled:bg-canvas sm:h-8 sm:text-xs"
                />
                {chatStreaming ? (
                  <button
                    type="button"
                    onClick={() => {
                      chatAbortRef.current?.abort()
                      setChatStreaming(false)
                      setChatStatus(null)
                    }}
                    className="h-9 shrink-0 rounded-md border border-line bg-white px-3 text-xs text-ink-2 hover:text-ink sm:h-8"
                  >
                    停止
                  </button>
                ) : (
                  <button
                    type="submit"
                    disabled={!configured || loadingHistory || !question.trim() || license.chat_remaining_today <= 0}
                    className="h-9 shrink-0 rounded-md bg-ink px-3.5 text-xs font-medium text-white transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45 sm:h-8"
                  >
                    发送
                  </button>
                )}
              </div>
              <div className="flex items-center gap-1.5 text-[11px] text-ink-3">
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
                <span>默认自动联网补充最新公开资讯 · 追问回答自动保存至当前账号</span>
              </div>
            </form>
          </>
        )}
      </Card>
    </div>
  )
}
