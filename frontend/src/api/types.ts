/**
 * API response TypeScript definitions aligned with src/mocks/sample_*.json and backend/api.py.
 * Fields that may be null are typed as `| null`; optional keys are marked `?`.
 */

export type Lean = 'H' | 'D' | 'A'
export type LeagueCode = 'E0' | 'D1' | 'SP1' | 'I1' | 'F1'

/** 三项概率，0~1 */
export interface Probs {
  h: number
  d: number
  a: number
}

/** 比分：h = 主队进球，a = 客队进球 */
export interface Score {
  h: number
  a: number
}

/* ------------------------------------------------------------------ */
/* /api/days?limit=N  —— sample_days.json                              */
/* ------------------------------------------------------------------ */

export interface DaysResponse {
  today: string
  /** 升序，最后一个是最近的比赛日 */
  days: { date: string }[]
}

/* ------------------------------------------------------------------ */
/* /api/matches?date=YYYY-MM-DD  —— sample_matches.json                */
/* ------------------------------------------------------------------ */

export type MatchAlert = 'divergence' | 'hot_favorite' | 'retail_trap' | 'live_drift' | 'lineup_rotation'
export type PnlSignalType = 'aligned' | 'retail_trap' | 'popular_bias' | 'sharp_shield'
export type ConvictionLevel = 'high' | 'medium' | 'tight'
export type PredictionSource = 'sharp_market' | 'stat_model' | 'none'

export interface UclFixtureBrief {
  days_ago?: number
  days_ahead?: number
  date: string
  opponent: string
  opponent_cn: string
  venue: string
}

export interface TeamScheduleContext {
  rest_days: number | null
  recent_ucl: UclFixtureBrief | null
  next_ucl: UclFixtureBrief | null
  level: 'none' | 'medium' | 'high'
  tag: string | null
  note: string | null
}

export interface MatchScheduleContext {
  home: TeamScheduleContext
  away: TeamScheduleContext
  has_ucl: boolean
}

export interface LineupMissingPlayer {
  player: string
  player_cn: string
  value_m: number | null
  position?: string | null
  on_bench: boolean
}

export interface TeamLineupShock {
  team: string
  team_cn: string
  formation?: string | null
  regulars_in_xi: number
  regular_total: number
  core_in_xi: number
  regulars_on_bench: number
  matchday_hit: number
  reliable: boolean
  value_pct: number | null
  regular_value_pct: number | null
  missing_regulars: LineupMissingPlayer[]
  shock_level: 'normal' | 'moderate' | 'heavy'
}

export interface LineupShock {
  home: TeamLineupShock | null
  away: TeamLineupShock | null
  heavy_side: 'home' | 'away' | 'both' | null
  has_rotation: boolean
  note: string | null
}

export type MarketMoveSignal =
  | 'stable'
  | 'steam'
  | 'drift'
  | 'ah_deepen_hot'
  | 'ah_deepen_shallow'
  | 'ah_retreat'
  | 'water_shift'

export interface MarketMove1x2 {
  signal: 'stable' | 'steam' | 'drift'
  source: string
  fav: Lean
  fav_flipped: boolean
  delta_pt: Probs
  fav_delta_pt: number | null
  open: OddsMovementQuote
  now: OddsMovementQuote
  note: string | null
}

export interface MarketMoveAh {
  signal: 'stable' | 'deepen_hot' | 'deepen_shallow' | 'retreat' | 'water_shift'
  open_line: number
  now_line: number
  line_change: number
  fav_side: 'home' | 'away' | 'even'
  fav_line_shift: number
  home_odd_change: number | null
  away_odd_change: number | null
  water_swing: number | null
  note: string | null
}

export interface MarketMove {
  signal: MarketMoveSignal
  has_anomaly: boolean
  is_steam: boolean
  is_drift: boolean
  x12: MarketMove1x2 | null
  ah: MarketMoveAh | null
  note: string | null
}

export interface BookmakerPnl {
  signal: PnlSignalType
  sharp: Probs | null
  retail: Probs | null
  spread_pt: Probs | null
  target: Lean | null
  favor: Lean | null
  kelly_std: Probs | null
  note: string | null
}

/** 列表行内的亚盘摘要 */
export interface MatchAhBrief {
  line: number
  home: number
  away: number
  line_close: number | null
}

export type DualVerifyTier = 'gold' | 'agree' | 'hedge' | 'diverge'

export interface DualVerifyInfo {
  tier: DualVerifyTier
  label: string
  short: string
  tone: 'emerald' | 'teal' | 'amber' | 'red'
  agree: boolean
  ai_lean: Lean
  ai_lean_cn: string
  ai_scores: string[]
  score_resonance: boolean
  blind_score_resonance?: boolean
  market_score_resonance?: boolean
  resonance_score?: string | null
  hedge_draw: boolean
  note: string
  ai_summary?: string | null
  ai_generated_at?: string | null
  source?: string | null
  has_blind?: boolean
  triple_agree?: boolean
  both_diverge?: boolean
  blind_lean?: Lean | null
  blind_lean_cn?: string | null
  blind_scores?: string[]
  blind_confidence?: 'high' | 'medium' | 'low' | null
  blind_agree?: boolean | null
  blind_summary?: string | null
}

export interface DualVerifyBucketStat {
  n: number
  model_hits: number
  model_acc: number | null
  ai_hits: number
  ai_acc: number | null
  ai_sc1_hits: number
  ai_sc1_acc: number | null
  blind_hits?: number
  blind_acc?: number | null
}

export interface DualVerifyBacktestTier extends DualVerifyBucketStat {
  tier: DualVerifyTier
  label: string
  short: string
  tone: 'emerald' | 'teal' | 'amber' | 'red'
}

export interface DualVerifyBacktestRow {
  date: string
  league: string
  league_cn: string
  home: string
  away: string
  home_cn: string
  away_cn: string
  model_lean: Lean
  model_lean_cn: string
  model_conf: number
  model_sc1: string
  steady: boolean
  ai_lean: Lean
  ai_lean_cn: string
  ai_scores: string[]
  has_blind?: boolean
  blind_lean?: Lean | null
  blind_lean_cn?: string | null
  blind_scores?: string[]
  triple_agree?: boolean
  both_diverge?: boolean
  tier: DualVerifyTier
  tier_label: string
  tier_short: string
  tier_tone: 'emerald' | 'teal' | 'amber' | 'red'
  agree: boolean
  score_resonance: boolean
  blind_score_resonance?: boolean
  market_score_resonance?: boolean
  resonance_score?: string | null
  actual: Lean
  actual_score: string
  model_ok: boolean
  ai_ok: boolean
  blind_ok?: boolean | null
  model_sc1_ok: boolean
  ai_sc1_ok: boolean
  blind_sc1_ok?: boolean
  blind_top2_ok?: boolean
  ai_generated_at: string
}

export interface DualVerifyTripleStats {
  n: number
  all3_agree: DualVerifyBucketStat
  any_diverge: DualVerifyBucketStat
  lift_pt: number | null
  p_value: number | null
  both_diverge: DualVerifyBucketStat
  only_market_diverge: DualVerifyBucketStat
  only_blind_diverge: DualVerifyBucketStat
  blind_sc1: { n: number; hits: number; acc: number | null }
  blind_top2_sc: { n: number; hits: number; acc: number | null }
  model_sc1: { n: number; hits: number; acc: number | null }
  blind_score_resonance: {
    n: number
    hits: number
    acc: number | null
    non_n: number
    non_hits: number
    non_acc: number | null
    p_value: number | null
  }
}

export interface DualVerifyBacktestResponse {
  total_archives: number
  parsed_count: number
  date_start: string | null
  date_end: string | null
  overall: DualVerifyBucketStat
  agree: DualVerifyBucketStat
  diverge: DualVerifyBucketStat
  lift_pt: number | null
  p_value: number | null
  tiers: DualVerifyBacktestTier[]
  hc_comparison: {
    all: DualVerifyBucketStat
    clean_agree: DualVerifyBucketStat
    hedge: DualVerifyBucketStat
  }
  score_resonance: {
    n: number
    hits: number
    acc: number | null
    baseline_acc: number | null
  }
  triple?: DualVerifyTripleStats | null
  recent: DualVerifyBacktestRow[]
}

export interface MatchItem {
  league: string
  league_cn: string
  date: string
  time: string
  /** 北京时间（如 "22:00"、"次日03:45"；未知时 ""） */
  time_bj: string
  home: string
  away: string
  home_cn: string
  away_cn: string
  /** null = 未开赛，或已过开赛日但赛果未回填（stale=true） */
  result: Score | null
  /** 实际赛果方向（H/D/A）；未完赛为 null */
  outcome?: Lean | null
  /** 模型倾向 lean 是否命中实际赛果；未完赛或无预测为 null */
  correct?: boolean | null
  /** 市场共识倾向是否命中 */
  market_correct?: boolean | null
  /** 模型首选比分是否精确命中 */
  score_correct?: boolean | null
  /** true + result=null → 赛果待更新 */
  stale: boolean
  alerts: MatchAlert[]
  source?: PredictionSource
  pnl_signal?: PnlSignalType | null
  pnl_note?: string | null
  move_signal?: MarketMoveSignal | null
  move_note?: string | null
  ucl_home?: string | null
  ucl_away?: string | null
  lineup_heavy_side?: 'home' | 'away' | 'both' | null
  lineup_note?: string | null
  probs: Probs | null
  pure_probs?: Probs | null
  lean: Lean | null
  confidence?: number | null
  conviction?: ConvictionLevel | null
  /** 列表接口里是主推方向首选比分，如 "2-1" */
  score_top?: string | null
  /** 全矩阵单格概率最高比分（可能与主推不同，如 1-1） */
  score_mode?: string | null
  /** 无赔率时缺失 */
  market?: Probs | null
  /** 单位：百分点 */
  divergence_pt?: number | null
  ah?: MatchAhBrief | null
  /** 未激活用户访问当日非首场/未来赛程时由服务端标记锁定 */
  locked?: boolean
  /** 未激活用户当日开放体验的最早一场比赛 */
  free_preview?: boolean
  /** 模型 + DeepSeek 赛前深度研判双重验证结果（锁定场次为 null） */
  dual_verify?: DualVerifyInfo | null
}

export interface LeagueGroup {
  code: string
  name: string
  matches: MatchItem[]
  count: number
  avg_confidence: number | null
  steady_count?: number
  max_divergence_pt?: number | null
}

export interface FreeMatchPreview {
  home: string
  away: string
  home_cn: string
  away_cn: string
  time_bj: string
  league_cn: string
}

export interface MatchesResponse {
  date: string
  leagues: LeagueGroup[]
  total: number
  alerts: number
  finished?: number
  evaluated?: number
  correct?: number
  accuracy?: number | null
  market_evaluated?: number
  market_correct?: number
  score_correct?: number
  high_conviction?: number
  high_conviction_evaluated?: number
  high_conviction_correct?: number
  restricted?: boolean
  daily_overview_locked?: boolean
  free_match?: FreeMatchPreview | null
  dual_verify_counts?: {
    gold: number
    agree: number
    hedge: number
    diverge: number
    total: number
    triple_agree?: number
    score_resonance?: number
  }
}

/* ------------------------------------------------------------------ */
/* /api/matches/{date}/{home}/{away}/prediction —— sample_prediction   */
/* ------------------------------------------------------------------ */

export interface ExpectedGoals {
  home: number
  away: number
  total: number
  injury_adjust: number | null
}

/** [比分, 概率]，如 ["1-1", 0.1239] */
export type ScoreProb = [string, number]

export interface Fused {
  probs: Probs
  lean: Lean
  /** 0~1 */
  model_weight: number
}

/** 偏差来源，单位全是百分点；样例中 injury_pt 为 null */
export interface Attribution {
  poisson_pt: number | null
  elo_pt: number | null
  home_adv_pt: number | null
  form_pt: number | null
  injury_pt: number | null
  residual_pt: number | null
}

export interface SquadValue {
  home: number
  away: number
  ratio: number
  updated_at?: string | null
}

export interface XgView {
  probs: Probs
  lean: Lean
  /** 单位：百分点 */
  delta_pt: number
}

/** W/D/L 字母串，左侧最早，可能不足 5 位，如 "LWLWL" */
export interface Form5 {
  home: string
  away: string
}

export interface TeamStrength {
  attack: number
  defense: number
  attack_rank: number
  defense_rank: number
  n_teams: number
}

export interface Prediction {
  home: string
  away: string
  home_cn: string
  away_cn: string
  league: string
  league_cn: string
  date: string
  time: string
  /** 北京时间（如 "22:00"、"次日03:45"；未知时 ""） */
  time_bj: string
  source?: PredictionSource
  probs: Probs
  pure_probs?: Probs | null
  lean: Lean
  pure_lean?: Lean | null
  confidence: number
  confidence_label: string
  conviction?: ConvictionLevel | null
  expected_goals: ExpectedGoals
  over25: number
  btts: number
  score_top: ScoreProb[]
  /** 与核心胜平负主推方向一致的最高概率比分，如 ["2-1", 0.100] */
  lean_score?: ScoreProb | null
  /** 比分矩阵主胜/平局/客胜三区概率总和（与核心 probs 精确对齐） */
  matrix_1x2?: Probs | null
  poisson?: Probs
  elo?: Probs
  rho?: number | null
  market?: Probs | null
  divergence_pt?: number | null
  fused?: Fused | null
  pnl?: BookmakerPnl | null
  market_move?: MarketMove | null
  schedule?: MatchScheduleContext | null
  lineup_shock?: LineupShock | null
  attribution?: Attribution | null
  squad_value: SquadValue | null
  xg_view?: XgView | null
  form5: Form5
  strength?: {
    home: TeamStrength
    away: TeamStrength
  } | null
  result: Score | null
  outcome?: Lean | null
  correct?: boolean | null
  market_correct?: boolean | null
  score_correct?: boolean | null
  /** 模型 + AI 赛前双重验证结论 */
  dual_verify?: DualVerifyInfo | null
}

/* ------------------------------------------------------------------ */
/* /api/matches/{date}/{home}/{away}/info —— sample_info.json           */
/* ------------------------------------------------------------------ */

export interface Injury {
  player: string
  player_cn: string
  status: string | null
  role: string | null
  impact: number | null
}

export interface InjuryPenalty {
  home: number | null
  away: number | null
  net: number | null
}

export interface BookOdds {
  book: string
  sharp?: boolean
  desc?: string
  h: number
  d: number
  a: number
  probs: Probs
}

export interface OddsMovementQuote {
  h: number | null
  d: number | null
  a: number | null
}

export interface OddsLiveQuote {
  /** 我们首次记录到的赔率（非真实开盘价） */
  open: OddsMovementQuote | null
  /** 最新抓到的赔率 */
  now: OddsMovementQuote | null
  observed_at: string | null
  /** 已抓到的时间点次数 */
  points: number
  moved: boolean
}

export interface OddsCurvePoint {
  t: string
  h: number | null
  d: number | null
  a: number | null
}

export interface OddsCurveResponse {
  kind: 'live' | 'open_close' | 'snapshot' | 'none'
  series: OddsCurvePoint[]
}

export interface Odds {
  books: BookOdds[]
  /** 同家基准机构欧盘初盘；部分场次缺失时为 null */
  open?: OddsMovementQuote | null
  /** 同家基准机构欧盘终盘；未开赛或缺失时为 null */
  close?: OddsMovementQuote | null
  /** 未开赛比赛的赔率追踪（仅未开赛且有追踪记录时有值，已完赛为 null） */
  live?: OddsLiveQuote | null
  consensus: Probs | null
  n_books: number | null
  overround: number | null
  pnl?: BookmakerPnl | null
}

export interface AhQuote {
  line: number
  home: number
  away: number
}

export interface AhCloseQuote {
  line: number
  home: number | null
  away: number | null
}

export interface AhPoint {
  t: string
  line: number
  h: number | null
  a: number | null
}

export interface AsianHandicap {
  open: AhQuote
  close: AhCloseQuote | null
  movement: {
    line_change: number
    home_change?: number | null
    away_change?: number | null
    bias: string
  } | null
  model: {
    home_ev: number | null
    away_ev: number | null
    home_fair: number | null
    away_fair: number | null
  } | null
  hot_favorite: boolean
  is_live?: boolean
  updated_at?: string | null
  points?: number
  series?: AhPoint[]
}

/** 技术统计一行。home/away 是原始值（可能是数字，也可能是 "59%" 这类字符串），单侧缺失时可能为 null */
export interface StatRow {
  label: string
  home: number | string | null
  away: number | string | null
  /** 主队占比 0~1，直接用来画左右分栏条 */
  share: number
}

export interface MatchStats {
  /** 数据源的英文队名（如 "Manchester United"），可能与 home/away 写法不同，展示用 *_cn */
  teams: string[]
  rows: StatRow[]
  halftime?: { home: number; away: number } | null
}

export type MatchEventKind =
  | 'goal'
  | 'penalty'
  | 'own_goal'
  | 'missed_penalty'
  | 'yellow'
  | 'red'
  | 'second_yellow'
  | 'subst'
  | 'var'
  | 'other'

export interface MatchEventItem {
  elapsed: number | null
  extra: number | null
  minute: string
  side: 'home' | 'away'
  kind: MatchEventKind
  label: string
  is_key: boolean
  player: string
  player_cn: string
  assist: string | null
  assist_cn: string | null
}

export interface GoalSummaryItem {
  minute: string
  player: string
  player_cn: string
  assist_cn: string | null
  kind: MatchEventKind
  label: string
}

export interface MatchEvents {
  total: number
  key_count: number
  yellow_count: number
  red_count: number
  subst_count: number
  halftime?: { home: number; away: number } | null
  goals: {
    home: GoalSummaryItem[]
    away: GoalSummaryItem[]
  }
  items: MatchEventItem[]
}

export interface LineupPlayer {
  name: string
  cn: string
  number?: number | null
  pos?: string | null
  grid?: string | null
}

export interface TeamLineup {
  /** 数据源的英文队名，可能与 home/away 写法不同 */
  team: string
  formation: string | null
  start: LineupPlayer[]
  /** 替补人数 */
  subs: number
  subs_list?: LineupPlayer[]
}

export interface Lineups {
  /** [主队, 客队] */
  teams: TeamLineup[]
}

export interface H2hGame {
  date: string
  home: string
  away: string
  score: string
}

export interface H2h {
  meetings: number
  /** 以当前主队为视角的胜平负 */
  record: {
    home: number
    draw: number
    away: number
  }
  /** 按时间倒序，最多 5 场 */
  games: H2hGame[]
}

/** 对阵信息页关联的竞彩单场赔率；无竞彩开售时为 null */
export interface JingcaiMatchOdds {
  date?: string
  match_num: string
  h: number | null
  d: number | null
  a: number | null
  goal_line: string | null
  hh: number | null
  hd: number | null
  ha: number | null
}

export interface ClubEloTeam {
  elo: number
  golo?: number | null
  rank?: number | null
  delta?: number | null
  country?: string | null
  level?: number | null
  updated_at?: string | null
}

export interface TeamXgProfile {
  n5: number
  n10: number
  xg5: number
  xga5: number
  xgd5: number
  gf5: number
  ga5: number
  xg10: number
  xga10: number
  xgd10: number
  finish_delta5: number
  keeper_delta5: number
  finish_tag: string
  ppg5: number
  sot_diff10: number
  exact_xg_n5: number
  exact_xg_n10: number
  xg_source_label: string
}

export interface RadarAxisItem {
  key: string
  label: string
  home_score: number
  away_score: number
  home_raw: string
  away_raw: string
}

export interface MatchExtIntel {
  axes: RadarAxisItem[]
  home_xg: TeamXgProfile
  away_xg: TeamXgProfile
  clubelo?: {
    home?: ClubEloTeam | null
    away?: ClubEloTeam | null
    elo_diff?: number | null
    golo_diff?: number | null
    updated_at?: string | null
  } | null
}

export interface MatchInfo {
  home: string
  away: string
  home_cn: string
  away_cn: string
  /** 默认 null；?stats=1 才拉（消耗 API 额度） */
  stats: MatchStats | null
  /** 完赛事件时间轴（进球/助攻/红黄牌/换人/VAR），随完赛存档零额外消耗返回 */
  events?: MatchEvents | null
  /** 默认 null；?lineups=1 才拉（消耗 API 额度） */
  lineups: Lineups | null
  lineup_shock?: LineupShock | null
  schedule?: MatchScheduleContext | null
  market_move?: MarketMove | null
  ext_intel?: MatchExtIntel | null
  injuries: {
    home: Injury[]
    away: Injury[]
    penalty: InjuryPenalty
  }
  /** 近 5 场战绩（左侧最早） */
  form5?: Form5 | null
  /** 全队身价对比 */
  squad_value?: SquadValue | null
  /** 常规主力阵容与球员身价 */
  regulars?: {
    home: TeamSquad | null
    away: TeamSquad | null
  } | null
  /** 历史交锋（本地计算，无历史交手或旧样例可能缺失/为 null） */
  h2h?: H2h | null
  odds: Odds | null
  ah: AsianHandicap | null
  /** 竞彩赔率；无竞彩时为 null */
  jingcai?: JingcaiMatchOdds | null
}

/* ------------------------------------------------------------------ */
/* /api/standings?league=E0 —— sample_standings.json                    */
/* ------------------------------------------------------------------ */

export interface StandingRow {
  team: string
  team_cn: string
  played: number
  won: number
  drawn: number
  lost: number
  gf: number
  ga: number
  gd: number
  points: number
  ppg: number
  /** 最近 5 场 W/D/L，左侧最早，如 "WWLWW" */
  form: string
  rank: number
}

export interface StandingsResponse {
  league: string
  league_cn?: string
  season: string
  asof: string | null
  rows: StandingRow[]
}

/* ------------------------------------------------------------------ */
/* /api/team/{name} —— sample_team.json                                 */
/* ------------------------------------------------------------------ */

export interface VenueRecord {
  played: number
  won: number
  drawn: number
  lost: number
  gf: number
  ga: number
  ppg: number
}

export interface RecentMatch {
  date: string
  opponent: string
  opponent_cn: string
  venue: 'home' | 'away'
  score: string
  result: 'W' | 'D' | 'L'
}

export interface SquadPlayer {
  player: string
  player_cn: string
  value: number
  starts: number
  position?: string | null
  is_starter?: boolean
  /** 联动当日伤停名单的精确状态：out=缺阵 / doubt=存疑 / null=健康 */
  injury_status?: 'out' | 'doubt' | null
}

export interface TeamSquad {
  total_value: number
  starters_value?: number
  squad_size?: number
  updated_at?: string | null
  players: SquadPlayer[]
}

export interface TeamResponse {
  team: string
  team_cn: string
  league: string
  league_cn: string
  season: string
  rank: number | null
  asof: string
  home: VenueRecord
  away: VenueRecord
  season_form: string
  recent: RecentMatch[]
  scored: {
    mean: number
    max: number
    blank: number
  }
  /** 升班马无 Transfermarkt 数据时为 null */
  squad: TeamSquad | null
}

/* ------------------------------------------------------------------ */
/* /api/usage —— 本地额度统计（不触发外部请求）                          */
/* ------------------------------------------------------------------ */

export interface UsageService {
  service: string
  label: string
  used: number
  limit: number | null
  ratio: number
}

export interface UsageResponse {
  services: UsageService[]
  breakdown: [string, number][]
}

/* ------------------------------------------------------------------ */
/* /api/jobs —— 后台定时调度任务状态（sample_jobs.json）                 */
/* ------------------------------------------------------------------ */

export interface JobStatus {
  name: string
  label: string
  schedule: string
  last_run: string | null
  last_result: string | null
  next_run: string | null
  in_seconds: number | null
}

export interface JobsResponse {
  enabled: boolean
  started_at: string | null
  jobs: JobStatus[]
}

/* ------------------------------------------------------------------ */
/* /api/postmatch —— 赛后数据本地存档覆盖情况（sample_postmatch.json）   */
/* ------------------------------------------------------------------ */

export interface PostmatchSummary {
  days: number
  matches: number
  latest?: string | null
}

/* ------------------------------------------------------------------ */
/* /api/jingcai —— 当天竞彩足球在售对阵与赔率（sample_jingcai.json）   */
/* ------------------------------------------------------------------ */

export interface JingcaiSaleMatch extends JingcaiMatchOdds {
  league_cn: string
  home_cn: string
  away_cn: string
  matched: boolean
  home: string | null
  away: string | null
}

export interface JingcaiResponse {
  date: string | null
  count: number
  matches: JingcaiSaleMatch[]
}

/* ------------------------------------------------------------------ */
/* DeepSeek AI 分析（单场结构化解读 / 单场追问 / 每日焦点简报）          */
/* ------------------------------------------------------------------ */

export interface AiSource {
  title: string
  snippet: string
  source: string
  published: string
  url: string
  match?: string
}

export interface AiModelOption {
  id: string
  label: string
}

export interface AiStatus {
  configured: boolean
  model: string
  available_models: AiModelOption[]
}

export interface AiBlindVerdict {
  lean: Lean
  confidence?: 'high' | 'medium' | 'low'
  scores?: string[]
  hedge_draw?: boolean
  upset_risk?: boolean
  summary?: string | null
  source?: string | null
  generated_at?: string | null
}

export interface AiMatchAnalysis {
  date: string
  home: string
  away: string
  home_cn: string
  away_cn: string
  mode: 'prematch' | 'postmatch'
  model: string
  web_used: boolean
  sources: AiSource[]
  content: string
  reasoning: string | null
  blind_verdict?: AiBlindVerdict | null
  context_hash: string
  generated_at: string
}

export interface AiMatchCacheResponse {
  configured: boolean
  model: string
  mode: 'prematch' | 'postmatch'
  exists: boolean
  stale: boolean
  analysis: AiMatchAnalysis | null
}

export interface AiDailyBrief {
  date: string
  match_count: number
  alerts_count: number
  jingcai_count: number
  model: string
  web_used: boolean
  sources: AiSource[]
  content: string
  reasoning: string | null
  context_hash: string
  generated_at: string
}

export interface AiDailyCacheResponse {
  configured: boolean
  model: string
  exists: boolean
  stale: boolean
  locked?: boolean
  brief: AiDailyBrief | null
}

export interface AiChatMessage {
  id?: number
  role: 'user' | 'assistant'
  content: string
  reasoning?: string | null
  sources?: AiSource[]
  model?: string
  created_at?: string | null
}

export interface AiChatHistoryResponse {
  logged_in: boolean
  messages: AiChatMessage[]
}

export type AiBatchStateStatus =
  | 'idle'
  | 'preparing'
  | 'running'
  | 'stopping'
  | 'completed'
  | 'stopped'
  | 'error'

export interface AiBatchMatchStatus {
  home: string
  away: string
  home_cn: string
  away_cn: string
  cached: boolean
  stale: boolean
  generated_at: string | null
  web_used: boolean | null
}

export interface AiBatchActiveItem {
  home: string
  away: string
  home_cn: string
  away_cn: string
}

export interface AiBatchErrorItem {
  match: string
  message: string
}

export interface AiBatchProgress {
  date: string
  status: AiBatchStateStatus
  total: number
  target_count: number
  skipped: number
  completed: number
  succeeded: number
  failed: number
  active_matches: AiBatchActiveItem[]
  recent_finished: string | null
  errors: AiBatchErrorItem[]
  fatal_error: string | null
  web_search: boolean
  refresh: boolean
  started_at: string | null
  finished_at: string | null
}

export interface AiDailyBatchStatusResponse {
  configured: boolean
  model: string
  date: string
  total: number
  cached_count: number
  stale_count: number
  items: AiBatchMatchStatus[]
  batch: AiBatchProgress | null
}

export type AiStreamEvent =
  | { type: 'status'; message: string }
  | { type: 'sources'; sources: AiSource[] }
  | { type: 'reasoning'; text: string }
  | { type: 'delta'; text: string }
  | {
      type: 'done'
      analysis?: AiMatchAnalysis
      brief?: AiDailyBrief
      reply?: AiChatMessage
      cached?: boolean
    }
  | { type: 'error'; message: string }

/* ------------------------------------------------------------------ */
/* /api/pulse & /api/admin/overview —— 后台运维监控                    */
/* ------------------------------------------------------------------ */

export interface PulseResponse {
  rev: string
}

export interface TrafficDailyPoint {
  date: string
  pv: number
  uv: number
  requests: number
  chat_calls: number
  rate_limited: number
  errors_5xx: number
}

export interface TrafficHourlyPoint {
  hour: string
  pv: number
  requests: number
}

export interface TrafficTopMatch {
  home: string
  away: string
  home_cn: string
  away_cn: string
  views: number
}

export interface UsageHistoryPoint {
  date: string
  api_football: number
  football_data_org: number
  deepseek: number
  ai_match: number
  ai_chat: number
  ai_daily: number
}

export interface AuthUserInfo {
  id: number
  email: string
  created_at: string | null
  last_login_at?: string | null
  active_sessions: number
}

export interface RedemptionRecord {
  code_masked: string | null
  duration_days: number
  redeemed_at: string
  expires_after: string
}

export interface LicenseStatus {
  logged_in?: boolean
  user?: AuthUserInfo | null
  active: boolean
  status:
    | 'active'
    | 'none'
    | 'guest'
    | 'no_membership'
    | 'invalid'
    | 'unused'
    | 'expired'
    | 'revoked'
    | 'banned'
  code?: string
  code_masked: string | null
  duration_days: number
  activated_at: string | null
  expires_at: string | null
  days_left: number | null
  daily_chat_limit: number
  chat_used_today: number
  chat_remaining_today: number
  redemptions?: RedemptionRecord[]
  mail_configured?: boolean
  redeemed_days?: number
}

export interface AuthSendCodeResponse {
  ok: boolean
  email: string
  cooldown_sec: number
  expire_minutes: number
  is_registered: boolean
}

export interface AuthSessionResponse {
  ok: boolean
  token: string
  is_new_user?: boolean
  status: LicenseStatus
}

export interface LicenseSummary {
  total: number
  active: number
  redeemed?: number
  unused: number
  expired: number
  revoked: number
  chat_used_today: number
}

export interface AdminLicenseItem {
  code: string
  status: 'active' | 'redeemed' | 'unused' | 'expired' | 'revoked'
  duration_days: number
  daily_chat_limit: number
  note: string
  created_at: string | null
  activated_at: string | null
  expires_at: string | null
  days_left: number | null
  revoked: boolean
  revoked_at: string | null
  last_seen_at: string | null
  redeemed_at?: string | null
  redeemed_by_user_id?: number | null
  redeemed_by_email?: string | null
  chat_used_today: number
  chat_remaining_today: number
}

export interface AdminLicensesResponse {
  summary: LicenseSummary
  items: AdminLicenseItem[]
}

export interface AdminUsersSummary {
  total: number
  active: number
  no_membership: number
  expired: number
  banned: number
  chat_used_today: number
  active_sessions: number
}

export interface AdminUserItem {
  id: number
  email: string
  status: 'active' | 'no_membership' | 'expired' | 'banned'
  created_at: string | null
  last_login_at: string | null
  expires_at: string | null
  days_left: number | null
  daily_chat_limit: number
  chat_used_today: number
  chat_remaining_today: number
  active_sessions: number
  active_ips: number
  redemptions_count: number
  last_redeemed_at: string | null
  banned: boolean
  banned_at: string | null
  note: string
}

export interface AdminUsersResponse {
  summary: AdminUsersSummary
  items: AdminUserItem[]
}

export interface AdminMailConfig {
  configured: boolean
  provider: 'smtp' | 'resend'
  smtp_host: string
  smtp_port: number
  smtp_user: string
  smtp_tls: 'ssl' | 'starttls' | 'none'
  has_smtp_pass: boolean
  has_resend_key: boolean
  from_email: string
  from_name: string
}

export type FeedbackCategory = 'feature' | 'bug' | 'data' | 'other'
export type FeedbackStatus = 'pending' | 'replied' | 'resolved' | 'archived'

export interface FeedbackItem {
  id: number
  user_id: number | null
  user_email: string
  category: FeedbackCategory
  category_label: string
  content: string
  contact: string
  page_path: string
  status: FeedbackStatus
  admin_reply: string
  replied_at: string | null
  created_at: string
  user_agent?: string
  ip_hash?: string
}

export interface FeedbackSummary {
  total: number
  pending: number
  replied: number
  resolved: number
  archived: number
  today: number
}

export interface AdminFeedbackResponse {
  summary: FeedbackSummary
  items: FeedbackItem[]
}

export interface DeepSeekBalanceInfo {
  configured: boolean
  ok: boolean
  is_available: boolean
  currency: string
  total_balance: number | null
  granted_balance: number | null
  topped_up_balance: number | null
  checked_at: string | null
  error: string | null
  stale_error?: string
}

export interface AdminOverviewResponse {
  traffic: {
    today: {
      date: string
      pv: number
      uv: number
      requests: number
      bot_requests?: number
      bot_uv?: number
      chat_calls: number
      rate_limited: number
      errors_5xx: number
      views: Record<string, number>
    }
    hourly: TrafficHourlyPoint[]
    daily: TrafficDailyPoint[]
    top_matches: TrafficTopMatch[]
    chat_limits: {
      per_min: number
      per_day: number
    }
  }
  usage: {
    services: UsageService[]
    af_breakdown: [string, number][]
    ds_breakdown: [string, number][]
    ds_tokens_today?: number
    history: UsageHistoryPoint[]
  }
  jobs: JobsResponse
  system: {
    uptime_sec: number
    matches_count: number
    upcoming_count: number
    latest_result: string
    admin_token_configured: boolean
    ai_configured: boolean
    deepseek_balance?: DeepSeekBalanceInfo
    today_ai_batch?: AiDailyBatchStatusResponse
    arena_today?: {
      date: string
      exists: boolean
      status: string
      ticket_count: number
      total_stake: number
      generated_at?: string | null
      net_profit?: number | null
    }
    licenses?: LicenseSummary
    predictions: {
      files: number
      days: string[]
      latest: string | null
      fresh: number
    }
    backtest?: {
      exists: boolean
      rows: number
      start: string | null
      end: string | null
      updated_at: string | null
      acc: number | null
      steady_acc: number | null
      score_top1: number | null
    }
  }
}

/* ---------------- 模型样本外历史回测与准确率验证 (/api/backtest) ---------------- */

export interface BacktestKpis {
  total: number
  acc: number | null
  close_acc: number | null
  brier: number | null
  ece: number | null
  steady_n: number
  steady_coverage: number | null
  steady_acc: number | null
  score_top1: number | null
  score_top2: number | null
  score_top3: number | null
}

export interface BacktestBenchmarkRow {
  id: string
  name: string
  desc: string
  is_active: boolean
  n: number
  acc: number | null
  brier: number | null
  logloss: number | null
  ece: number | null
}

export interface BacktestTierRow {
  threshold: number
  label: string
  tag: string
  n: number
  coverage: number | null
  avg_conf: number | null
  acc: number | null
}

export interface BacktestReliabilityPoint {
  conf: number
  acc: number
  n: number
}

export interface BacktestMonthlyPoint {
  month: string
  n: number
  acc: number
  close_acc: number
  steady_acc: number | null
}

export interface BacktestLeagueRow {
  league: string
  league_cn: string
  n: number
  acc: number | null
  close_acc: number | null
  steady_n: number
  steady_acc: number | null
  score_top1: number | null
  score_top3: number | null
  brier: number | null
}

export interface BacktestRecentMatch {
  date: string
  league: string
  league_cn: string
  home: string
  away: string
  home_cn: string
  away_cn: string
  probs: { h: number; d: number; a: number }
  lean: 'H' | 'D' | 'A'
  confidence: number
  steady: boolean
  scores: string[]
  result: { h: number; a: number }
  outcome: 'H' | 'D' | 'A'
  correct: boolean
  score_top1_hit: boolean
  score_top3_hit: boolean
}

export interface BacktestResponse {
  filter: { league: string; season: string }
  available_seasons: string[]
  range: { start: string | null; end: string | null }
  kpis: BacktestKpis | null
  benchmarks: BacktestBenchmarkRow[]
  tiers: BacktestTierRow[]
  reliability: BacktestReliabilityPoint[]
  monthly: BacktestMonthlyPoint[]
  leagues: BacktestLeagueRow[]
  recent_matches: BacktestRecentMatch[]
}

/* ---------------- AI 竞彩实战演练模拟账本 (/api/arena) ---------------- */

export interface ArenaLeg {
  match_num: string
  date: string
  time_bj: string
  league: string
  league_cn: string
  home: string
  away: string
  home_cn: string
  away_cn: string
  market: 'spf' | 'rqspf'
  goal_line: number | null
  pick: 'H' | 'D' | 'A'
  pick_label: string
  odds: number
  model_prob: number | null
  ev: number | null
  lineup_verified?: boolean
  triple_verify_tier?: DualVerifyTier | null
  triple_verify_short?: string | null
  both_diverge?: boolean
  blind_score_resonance?: boolean
  resonance_score?: string | null
  reason: string
  status: 'pending' | 'won' | 'lost'
  result: { h: number; a: number } | null
}

export interface ArenaTicket {
  id: string
  title: string
  tag: string
  parlay_type: string
  stake: number
  combined_odds: number
  potential_payout: number
  rationale: string
  legs: ArenaLeg[]
  status: 'pending' | 'won' | 'lost'
  payout: number | null
  profit: number | null
}

export interface ArenaDayRecord {
  date: string
  status: 'pending' | 'partial' | 'settled' | 'skipped'
  locked: boolean
  generated_at?: string | null
  settled_at?: string | null
  model?: string | null
  engine?: 'deepseek' | 'fallback' | string | null
  fallback_reason?: string | null
  budget: number
  candidate_count: number
  lineup_verified_count?: number
  total_stake: number
  settled_stake: number
  total_payout: number
  net_profit: number | null
  roi: number | null
  risk_level?: string | null
  risk_label?: string | null
  ticket_count: number
  total_legs: number
  max_potential_payout?: number | null
  parlay_types?: string[]
  strategy_note: string | null
  reasoning?: string | null
  tickets: ArenaTicket[]
}

export interface ArenaEquityPoint {
  date: string
  stake: number
  payout: number
  profit: number
  cumulative_profit: number
  status: string
}

export interface ArenaSummary {
  daily_budget: number
  days_active: number
  days_settled: number
  days_won: number
  days_lost: number
  tickets_total: number
  tickets_won: number
  tickets_lost: number
  tickets_pending: number
  ticket_win_rate: number | null
  legs_total: number
  legs_won: number
  legs_lost: number
  leg_win_rate: number | null
  total_staked: number
  total_payout: number
  cumulative_profit: number
  roi: number | null
  streak_type: 'win' | 'loss' | null
  streak_count: number
}

export interface ArenaScheduleInfo {
  date: string
  mode: string
  trigger_at: string | null
  trigger_time_label: string | null
  capped?: boolean
  evening_cap?: string | null
  wave_kickoff: string | null
  wave_kickoff_label: string | null
  wave_match_count: number
  total_candidates: number
  unstarted_candidates: number
  lineup_ready_count: number
  source: 'jingcai' | 'upcoming'
  reason: string
}

export interface ArenaResponse {
  today: string
  vip_active: boolean
  configured: boolean
  daily_budget: number
  schedule?: ArenaScheduleInfo | null
  summary: ArenaSummary
  equity_curve: ArenaEquityPoint[]
  today_plan: ArenaDayRecord | null
  history: ArenaDayRecord[]
}

/* ---------------- 后台：小红书 / 抖音 5 张复盘图文一键生成器 ---------------- */

export interface AdminSocialCard {
  filename: string
  label: string
  size_kb: number
}

export interface AdminSocialCopy {
  title: string
  alt_title: string
  body: string
  tags: string
}

export interface AdminSocialBundle {
  bundle_id: string
  review_date: string
  preview_date: string | null
  day_num: number
  generated_at: string
  stats: {
    review_total: number
    high_total: number
    high_correct: number
    exact_hits: number
    upcoming_total: number
  }
  cards: AdminSocialCard[]
  copy: AdminSocialCopy
}

export interface AdminSocialDefaultsResponse {
  review_date: string
  preview_date: string | null
  available_review_dates: string[]
  available_preview_dates: string[]
  next_day_num: number
  recent_bundles: AdminSocialBundle[]
}

