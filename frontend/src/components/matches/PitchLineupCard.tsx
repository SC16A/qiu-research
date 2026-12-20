import { useMemo, useState } from 'react'
import type { LineupPlayer, Lineups, TeamLineup } from '../../api/types'
import { cx, Card, Tag } from '../ui'

interface PlacedPlayer {
  player: LineupPlayer
  side: 'home' | 'away'
  role: 'GK' | 'DEF' | 'MID' | 'FWD'
  xPct: number
  yPct: number
}

const ROLE_CN: Record<PlacedPlayer['role'], string> = {
  GK: '门将',
  DEF: '后卫',
  MID: '中场',
  FWD: '前锋',
}

const ROLE_SHORT: Record<PlacedPlayer['role'], string> = {
  GK: '门',
  DEF: '卫',
  MID: '中',
  FWD: '锋',
}

/** 根据 grid（如 "2:3"）或 formation（如 "4-2-3-1"）排布 11 名首发在半场内的相对坐标 */
function buildTeamNodes(team: TeamLineup, side: 'home' | 'away'): PlacedPlayer[] {
  const players = team.start
  if (players.length === 0) return []

  let rows: { items: LineupPlayer[]; role: PlacedPlayer['role'] }[] = []

  // 1) 若 11 人全部携带 API-Football 的 grid（"row:col"），优先按 grid 精确落位
  const parsedGrids = players.map((p) => {
    const m = p.grid?.match(/^(\d+):(\d+)$/)
    return m ? { r: Number(m[1]), c: Number(m[2]), p } : null
  })

  if (parsedGrids.every((g): g is NonNullable<typeof g> => g !== null)) {
    const byRow = new Map<number, { c: number; p: LineupPlayer }[]>()
    for (const g of parsedGrids) {
      const list = byRow.get(g.r) ?? []
      list.push({ c: g.c, p: g.p })
      byRow.set(g.r, list)
    }
    const sortedRows = [...byRow.keys()].sort((a, b) => a - b)
    rows = sortedRows.map((rk, rIdx) => {
      const items = (byRow.get(rk) ?? []).sort((a, b) => a.c - b.c).map((x) => x.p)
      const role: PlacedPlayer['role'] =
        rIdx === 0
          ? 'GK'
          : rIdx === 1
            ? 'DEF'
            : rIdx === sortedRows.length - 1
              ? 'FWD'
              : 'MID'
      return { items, role }
    })
  } else {
    // 2) 解析阵型字符串（如 "4-2-3-1" -> 后4、腰2、前腰3、锋1），索引 0 为门将
    const parts = (team.formation || '')
      .split('-')
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isInteger(n) && n > 0)

    const sumOutfield = parts.reduce((a, b) => a + b, 0)
    const lines =
      parts.length >= 2 && 1 + sumOutfield === players.length
        ? parts
        : players.length === 11
          ? [4, 4, 2]
          : [Math.max(1, players.length - 1)]

    rows.push({ items: [players[0]], role: 'GK' })
    let cursor = 1
    for (let li = 0; li < lines.length; li++) {
      const cnt = lines[li]
      const slice = players.slice(cursor, cursor + cnt)
      cursor += cnt
      if (slice.length > 0) {
        const role: PlacedPlayer['role'] =
          li === 0 ? 'DEF' : li === lines.length - 1 ? 'FWD' : 'MID'
        rows.push({ items: slice, role })
      }
    }
    if (cursor < players.length) {
      rows.push({ items: players.slice(cursor), role: 'FWD' })
    }
  }

  const totalRows = Math.max(2, rows.length)
  const nodes: PlacedPlayer[] = []

  rows.forEach((row, rIdx) => {
    // 顶部客队由上往下（7% -> 43%），底部主队由下往上（93% -> 57%）
    const progress = rIdx / (totalRows - 1)
    const yPct = side === 'away' ? 7.2 + progress * 35.8 : 92.8 - progress * 35.8
    const n = row.items.length
    row.items.forEach((p, cIdx) => {
      // 主客队面对面站位时，让客队横向左右镜像以符合对攻视角
      const rawX = 11 + (78 * (cIdx + 0.5)) / n
      const xPct = side === 'away' ? 100 - rawX : rawX
      nodes.push({ player: p, side, role: row.role, xPct, yPct })
    })
  })

  return nodes
}

function shortPitchName(p: LineupPlayer): string {
  const cn = (p.cn || '').trim()
  if (cn && /[\u4e00-\u9fff]/.test(cn)) {
    // 场上紧凑名牌超过 6 字时（如 "达米安-马丁内斯"）优先显示姓氏，完整名留在悬停栏与名单中
    if (cn.length > 6 && (cn.includes('-') || cn.includes('·'))) {
      const last = cn.split(/[-·]/).pop()?.trim()
      if (last) return last
    }
    return cn
  }
  const raw = (p.name || cn || '').trim()
  if (raw.length <= 10) return raw
  const tokens = raw.split(/\s+/).filter(Boolean)
  if (tokens.length >= 2) {
    const last = tokens[tokens.length - 1]
    if (tokens[0].endsWith('.') && `${tokens[0]} ${last}`.length <= 12) {
      return `${tokens[0]} ${last}`
    }
    return last.length <= 11 ? last : `${last.slice(0, 10)}…`
  }
  return `${raw.slice(0, 10)}…`
}

export function PitchLineupCard({
  lineups,
  homeCn,
  awayCn,
}: {
  lineups: Lineups
  homeCn: string
  awayCn: string
}) {
  const [view, setView] = useState<'pitch' | 'list'>('pitch')
  const [hovered, setHovered] = useState<PlacedPlayer | null>(null)

  const [home, away] = lineups.teams

  const nodes = useMemo(() => {
    const list: PlacedPlayer[] = []
    if (away) list.push(...buildTeamNodes(away, 'away'))
    if (home) list.push(...buildTeamNodes(home, 'home'))
    return list
  }, [home, away])

  if (!home && !away) return null

  return (
    <Card
      title="首发阵容与阵型站位"
      extra={
        <div className="inline-flex rounded-lg border border-line bg-canvas p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => setView('pitch')}
            className={cx(
              'rounded-md px-2 py-0.5 transition-colors',
              view === 'pitch'
                ? 'bg-white font-semibold text-ink shadow-2xs'
                : 'text-ink-3 hover:text-ink',
            )}
          >
            球场阵型
          </button>
          <button
            type="button"
            onClick={() => setView('list')}
            className={cx(
              'rounded-md px-2 py-0.5 transition-colors',
              view === 'list'
                ? 'bg-white font-semibold text-ink shadow-2xs'
                : 'text-ink-3 hover:text-ink',
            )}
          >
            完整名单
          </button>
        </div>
      }
    >
      {/* 顶部主客队阵型图例条 */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line-soft bg-canvas/60 px-3 py-2 text-xs">
        {home && (
          <div className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-full bg-home ring-2 ring-home/25" />
            <span className="font-semibold text-ink">{homeCn}</span>
            <span className="text-[11px] text-ink-3">主 · 下半场</span>
            {home.formation && <Tag tone="accent">{home.formation}</Tag>}
          </div>
        )}
        {away && (
          <div className="flex items-center gap-2">
            {away.formation && <Tag>{away.formation}</Tag>}
            <span className="text-[11px] text-ink-3">客 · 上半场</span>
            <span className="font-semibold text-ink">{awayCn}</span>
            <span className="h-2.5 w-2.5 rounded-full bg-away ring-2 ring-away/25" />
          </div>
        )}
      </div>

      {view === 'pitch' ? (
        <div>
          {/* 战术绿茵场可视化 */}
          <div
            className="relative h-[500px] w-full overflow-hidden rounded-xl border border-emerald-900/30 shadow-inner select-none sm:h-[630px]"
            style={{
              backgroundImage:
                'repeating-linear-gradient(to bottom, #1e7848 0px, #1e7848 56px, #238350 56px, #238350 112px)',
            }}
          >
            {/* 球场白线 SVG */}
            <svg
              viewBox="0 0 400 600"
              preserveAspectRatio="none"
              className="pointer-events-none absolute inset-0 h-full w-full"
              aria-hidden
            >
              <g fill="none" stroke="rgba(255,255,255,0.42)" strokeWidth="1.6">
                {/* 边线与底线 */}
                <rect x="12" y="12" width="376" height="576" rx="2" />
                {/* 中线与中圈 */}
                <line x1="12" y1="300" x2="388" y2="300" />
                <circle cx="200" cy="300" r="46" />
                <circle cx="200" cy="300" r="2.5" fill="rgba(255,255,255,0.65)" />
                {/* 客队禁区（上） */}
                <rect x="106" y="12" width="188" height="92" />
                <rect x="152" y="12" width="96" height="32" />
                <circle cx="200" cy="70" r="2" fill="rgba(255,255,255,0.65)" />
                <path d="M 162 104 A 42 42 0 0 0 238 104" />
                {/* 主队禁区（下） */}
                <rect x="106" y="496" width="188" height="92" />
                <rect x="152" y="556" width="96" height="32" />
                <circle cx="200" cy="530" r="2" fill="rgba(255,255,255,0.65)" />
                <path d="M 162 496 A 42 42 0 0 1 238 496" />
                {/* 四个角球区 */}
                <path d="M 12 22 A 10 10 0 0 0 22 12" />
                <path d="M 378 12 A 10 10 0 0 0 388 22" />
                <path d="M 12 578 A 10 10 0 0 1 22 588" />
                <path d="M 378 588 A 10 10 0 0 1 388 578" />
              </g>
            </svg>

            {/* 半场水印 */}
            {away && (
              <div className="pointer-events-none absolute left-4 top-3 text-[10px] font-semibold tracking-wider text-white/45">
                {awayCn} · {away.formation ?? '客队'}
              </div>
            )}
            {home && (
              <div className="pointer-events-none absolute bottom-3 left-4 text-[10px] font-semibold tracking-wider text-white/45">
                {homeCn} · {home.formation ?? '主队'}
              </div>
            )}

            {/* 22 名首发球员节点 */}
            {nodes.map((node, i) => {
              const isGk = node.role === 'GK'
              const isHome = node.side === 'home'
              const label = shortPitchName(node.player)
              const hasFullDiff = node.player.cn && node.player.cn !== node.player.name
              const fullTooltip = `${isHome ? homeCn : awayCn} · ${ROLE_CN[node.role]}${node.player.number != null ? ` #${node.player.number}` : ''} · ${node.player.cn}${hasFullDiff ? ` (${node.player.name})` : ''}`
              const badgeText =
                node.player.number != null ? String(node.player.number) : ROLE_SHORT[node.role]

              return (
                <button
                  key={`${node.side}-${node.player.name}-${i}`}
                  type="button"
                  title={fullTooltip}
                  onClick={() => setHovered(node)}
                  onMouseEnter={() => setHovered(node)}
                  onMouseLeave={() => setHovered((cur) => (cur === node ? null : cur))}
                  onFocus={() => setHovered(node)}
                  style={{ left: `${node.xPct}%`, top: `${node.yPct}%` }}
                  className="group absolute -translate-x-1/2 -translate-y-1/2 flex flex-col items-center focus:outline-none"
                >
                  <span
                    className={cx(
                      'flex h-6 w-6 items-center justify-center rounded-full border-2 text-[10px] font-bold text-white shadow-md transition-transform group-hover:scale-110 sm:h-7.5 sm:w-7.5 sm:text-[11px]',
                      isGk
                        ? 'border-amber-200 bg-amber-500'
                        : isHome
                          ? 'border-white bg-home'
                          : 'border-white bg-away',
                    )}
                  >
                    {badgeText}
                  </span>
                  <span className="mt-0.5 max-w-[60px] truncate rounded bg-slate-950/75 px-1 py-px text-[9px] font-medium leading-tight text-white shadow-xs backdrop-blur-[2px] sm:max-w-[78px] sm:px-1.5 sm:text-[10px]">
                    {label}
                  </span>
                </button>
              )
            })}
          </div>

          {/* 悬停球员信息栏 + 替补席统计 */}
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line-soft bg-canvas/55 px-3 py-1.5 text-[11px] text-ink-2">
            {hovered ? (
              <span>
                <b className="font-semibold text-ink">
                  {hovered.side === 'home' ? homeCn : awayCn}
                </b>{' '}
                · {ROLE_CN[hovered.role]}
                {hovered.player.number != null && ` #${hovered.player.number}`} ·{' '}
                <b className="font-semibold text-ink">{hovered.player.cn || hovered.player.name}</b>
                {hovered.player.cn && hovered.player.cn !== hovered.player.name && (
                  <span className="ml-1 text-ink-3">({hovered.player.name})</span>
                )}
              </span>
            ) : (
              <span className="text-ink-3">悬停或点击场上球员查看全名与场上位置</span>
            )}
            <span className="text-ink-3 tabular">
              替补席：{home ? `${homeCn} ${home.subs}人` : ''}
              {home && away ? ' · ' : ''}
              {away ? `${awayCn} ${away.subs}人` : ''}
            </span>
          </div>

          {/* 若有替补明细（新拉取缓存）则可展开查看 */}
          {((home?.subs_list?.length ?? 0) > 0 || (away?.subs_list?.length ?? 0) > 0) && (
            <details className="mt-2 rounded-lg border border-line-soft bg-canvas/35 px-3 py-1.5 text-[11px]">
              <summary className="cursor-pointer select-none font-medium text-ink-2">
                查看替补名单
              </summary>
              <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
                {home && (home.subs_list?.length ?? 0) > 0 && (
                  <BenchList title={homeCn} players={home.subs_list!} />
                )}
                {away && (away.subs_list?.length ?? 0) > 0 && (
                  <BenchList title={awayCn} players={away.subs_list!} />
                )}
              </div>
            </details>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {[
            home ? { lineup: home, label: homeCn } : null,
            away ? { lineup: away, label: awayCn } : null,
          ]
            .filter((x): x is NonNullable<typeof x> => x !== null)
            .map(({ lineup, label }, idx) => (
              <div key={idx}>
                <div className="mb-2 flex items-center justify-between border-b border-line-soft pb-1.5">
                  <span className="text-xs font-semibold text-ink">{label}</span>
                  <span className="flex items-center gap-1.5">
                    {lineup.formation && <Tag>{lineup.formation}</Tag>}
                    <span className="text-[11px] text-ink-3 tabular">替补 {lineup.subs}</span>
                  </span>
                </div>
                <ol className="space-y-1 text-xs">
                  {lineup.start.map((p, i) => (
                    <li key={p.name} className="flex items-baseline gap-2">
                      <span className="w-5 shrink-0 text-right text-[11px] text-ink-3 tabular">
                        {p.number != null ? `#${p.number}` : i + 1}
                      </span>
                      <span className="truncate font-medium text-ink">{p.cn || p.name}</span>
                      <span className="ml-auto truncate text-[11px] text-ink-3">{p.name}</span>
                    </li>
                  ))}
                </ol>
              </div>
            ))}
        </div>
      )}
    </Card>
  )
}

function BenchList({ title, players }: { title: string; players: LineupPlayer[] }) {
  return (
    <div>
      <div className="mb-1 font-semibold text-ink-2">{title}</div>
      <div className="flex flex-wrap gap-1">
        {players.map((p) => (
          <span
            key={p.name}
            title={p.name}
            className="rounded border border-line-soft bg-white px-1.5 py-0.5 text-[10px] text-ink-2"
          >
            {p.number != null ? `#${p.number} ` : ''}
            {p.cn || p.name}
          </span>
        ))}
      </div>
    </div>
  )
}
