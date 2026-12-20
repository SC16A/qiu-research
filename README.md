# Qiu Research Platform (Open-Core) · 绿茵数研（足球量化研究平台）

**Quantitative Football Probability Calibration, Free ESPN Live Lineups, Multi-Source Market Consensus Tracking & Dual-Track Blind-AI Verification.**

*足球量化分析 · 五大联赛概率建模（Shin 去水 + Dixon-Coles）· 免费 ESPN 实时首发轮换预警 · 双轨盲测 AI 三重验证与量化组合实验室（AGPL-3.0 开源核心版）*

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](./LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](https://www.python.org/)
[![React 19 + TypeScript](https://img.shields.io/badge/Frontend-React_19_+_TS-61DAFB.svg)](./frontend)
[![Live Demo](https://img.shields.io/badge/Live_Demo-6a6a6.xyz-10B981.svg)](https://6a6a6.xyz)

**English** | [简体中文](./README_CN.md)

> **Academic & Research Disclaimer**
> This repository is built strictly for **sports statistical modeling, probability calibration (ECE / Brier / LogLoss), zero-leakage out-of-sample backtesting, and LLM de-anchoring research**. It does not process financial transactions and does **not** constitute betting, gambling, or investment advice.

---

## Interface Preview

### 1. Matchday Dashboard & Dual-Track Triple-Verification Card
*Full Big-5 schedule, live rotation-shock badges (free ESPN), Shin-devigged Model vs. Market probabilities, and the 3-column Triple-Verification panel (`Quant Model` × `Market-Audit AI` × `Pure Blind AI`).*

![Matchday Dashboard & Triple Verification](./docs/screenshots/triple_verification.png)

### 2. Walk-Forward Out-of-Sample Backtest & Blind-AI Empirical Audit (`N = 5,982` / `N = 144`)
*Zero-leakage rolling evaluation (`0.0110 ECE`, `67.53%` high-confidence hit rate) and 4-tier Triple-Verification accuracy ladder (`62.8%` Strong Triple Agreement vs. `25.6%` Diverge).*

![Out-of-Sample Backtest & Triple-Verification Audit](./docs/screenshots/backtest_audit.png)

### 3. AI Quantitative Portfolio Lab (Lineup-Triggered Virtual Ledger)
*Waits dynamically for the primary kickoff wave's official starting XIs, records auditable 100-pt virtual research allocations with full DeepSeek reasoning chains, and tracks real cumulative equity (including drawdowns).*

![AI Quantitative Portfolio Lab](./docs/screenshots/quant_lab.png)

---

## Why This Project?

Most open-source football prediction repositories are static notebooks fitting a single classifier on an old CSV. **Qiu Research Platform** is a full, unattended, production-grade quantitative research stack covering Europe's Big-5 leagues (`E0` Premier League, `D1` Bundesliga, `SP1` La Liga, `I1` Serie A, `F1` Ligue 1):

- **Zero-Key Core Bootstrap**: Runs out of the box with **zero paid API keys** using free historical match archives (`football-data.co.uk`), free `ClubElo` ratings, and a custom **free unlimited ESPN adapter** (`espn_source.py`) for official pre-match starting XIs and post-match stats/events.
- **Shin (1991/1993) De-Vig & Sharp-Weighted Consensus**: Exact monotonic bisection solver stripping favorite–longshot overround bias, weighted by `1 / margin^1.5` so sharp low-margin markets dominate over retail noise, coupled with **Dixon-Coles** & aligned Poisson exact-score matrices.
- **Free 3-Minute Pre-Match Lineups & Rotation Shock Detection**: Automatically polls ESPN every 3 minutes inside `T-80m..T-0m` (`0` quota), maps 96/96 Big-5 clubs, compares official XI against each team's recent regular starters, and triggers live **Heavy Rotation Alerts** immediately.
- **UTC-Anchored Adaptive Market-Movement Engine**: Dedicates optional `API-Football` free-tier quota (`100 req/day`) to 5-tier kickoff-aware multi-source market benchmark tracking (`1X2` + Asian Handicap + `Over/Under 2.5`), with adaptive closing-benchmark quota reservation so heavy weekend slates never exhaust quota before late headliners.
- **Dual-Track Blind-AI Triple Verification (De-Anchored LLM Audit)**: Combines the quantitative model with two independent DeepSeek tracks—**Track 1 (De-Anchored Market & News Auditor)** and **Track 2 (Pure Blind Context Verdict with zero odds & zero model hints)**—to empirically detect high-conviction consensus vs. traps.
- **AI Quantitative Portfolio Lab (`arena.py`)**: Waits dynamically for each matchday's primary kickoff wave to publish official lineups, refreshes post-lineup odds, and logs auditable, immutable 100-pt virtual research allocations with full reasoning traces and automatic post-match settlement.

---

## Empirical Out-of-Sample Results

### 1. Walk-Forward Quantitative Calibration (`N = 5,982` Big-5 matches, `2023-08` – `2026-12`)
- **Global 1X2 Accuracy**: `53.98%` (`54.58%` closing-line benchmark) · **High-Confidence (`≥ 55%`)**: **`67.53%`** (`2,387` matches) · **Top-1 Exact Score**: `13.31%` (Top-3 coverage `34.10%`).
- **Expected Calibration Error (ECE)**: **`0.0110`** (Brier `0.5740`) — Shin (1991/1993) de-vig reduced global ECE by **7.4%** vs. Power de-vig.

### 2. Dual-Track Blind-AI Triple Verification (`N = 144` strictly pre-match zero-leakage matches)

| Verification Bucket | Sample Size | Model / AI Hit Rate | Statistical Signal |
|---|---:|---:|---|
| **Strong Triple Agreement** (High-Conf + 3-Way Consensus, No Warning) | 43 | **62.8%** (27/43) | Monotonic top tier across 4-level ladder |
| **All-3-Way Consensus** (`Model == Market AI == Blind AI`) | 92 | **54.4%** (50/92) | vs. Any Diverge `30.8%` (`+23.6 pt`, **`p = 0.006`**) |
| **Both AIs Diverge from Model** (`Market AI != Model & Blind AI != Model`) | 24 | Model drops to **25.0%** (6/24) | Both AIs hit **41.7%** — effective trap filter |
| **Blind Exact-Score Resonance** (Model Single-Pick = Blind Top-1) | 56 | **17.9%** exact score (10/56) | vs. Non-Resonance `10.2%` (Blind Top-1 `14.6%`, Top-2 `24.3%`) |

---

## System Architecture

```mermaid
flowchart LR
    FD["football-data.co.uk\n(Free CSVs & Fixtures)"] --> Core["Quantitative Engine\nShin De-Vig + Dixon-Coles\n+ Poisson Score Matrix"]
    CE["ClubElo & xG\n(Free Ratings)"] --> Core
    ESPN["ESPN Public Soccer API\n(Free, 0 Quota, T-80m..0m)"] --> LU["Lineups, Rotation Shock\n& Post-Match Stats/Events"]
    AF["API-Football (Optional)\n100/day Dedicated to Live Odds"] --> Odds["5-Tier Adaptive Odds Engine\n1X2 + Asian Handicap + O/U 2.5"]
    LU --> Core
    Odds --> Core
    Core --> API["FastAPI Service\n+ Dynamic Background Scheduler"]
    DS["DeepSeek LLM (Optional)\nDual-Track Blind Audit + Quant Lab"] <--> API
    API --> UI["React 19 + TypeScript\n+ Tailwind CSS v4 SPA"]
```

---

## Open-Core Scope & Licensing

This project is released under **GNU AGPL-3.0** ([LICENSE](./LICENSE)) following an **Open-Core** model:

- **Included in this repository (AGPL-3.0)**: Complete statistical modeling & calibration engine, free ESPN live lineup & post-match adapter, adaptive multi-source market benchmark engine, dual-track blind-AI verification, AI Quant Lab, dynamic scheduler, CLI, FastAPI server, Docker deployment, and React frontend.
- **Excluded (private hosted operations on [6a6a6.xyz](https://6a6a6.xyz))**: User account registration/login, activation-code billing, transactional SMTP/Resend email, user feedback ticketing, anti-bot traffic telemetry, and promotional social-card rendering.

> Under **AGPL-3.0**, if you deploy a modified version of this software as a network service / website, you must make the complete source code of your deployed version available under AGPL-3.0.

---

## 3-Minute Quick Start

### Option A: Docker Compose (Recommended)

```bash
git clone https://github.com/SC16A/qiu-research.git
cd qiu-research

# Optional: copy .env.example to .env and fill any keys you want (all keys are optional!)
cp .env.example .env

# Launch backend (:8000) and frontend (:3000)
docker compose up -d --build

# Bootstrap free Big-5 historical dataset + upcoming fixtures (no API key needed)
docker compose exec backend python -m qiu fetch
```

Open **http://localhost:3000** (API docs at **http://localhost:8000/docs**).

### Option B: Local Development (Python 3.12+ & Node 20+)

```bash
# 1. Backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Fetch free Big-5 historical data & fixtures
python -m qiu fetch

# Start FastAPI + dynamic background scheduler
uvicorn api:app --host 0.0.0.0 --port 8000
```

```bash
# 2. Frontend (in a second terminal)
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** (Vite proxies `/api` to `localhost:8000`).
Want to preview the UI immediately without fetching data? Run `npm run dev:mock` inside `frontend/`.

---

## Configuration & API Keys (`.env`)

> **Important**: This repository contains **no built-in API keys**. Copy [`.env.example`](./.env.example) to `.env` in the project root and fill in **your own keys** for the features you want to enable (never commit `.env` or `*_key.txt`):
>
> ```bash
> cp .env.example .env
> # Edit .env and paste your own API keys, then restart the backend (or `docker compose up -d`)
> ```

| Environment Variable | Required For | Where to Obtain (Free / Pay-as-you-go) |
|---|---|---|
| *(leave all blank)* | Core Big-5 historical data, Dixon-Coles + Shin models, standings, backtests & **free ESPN live lineups / post-match stats** | Built-in free sources (no key required) |
| `DEEPSEEK_API_KEY` | **Required** for Dual-Track Blind-AI Triple Verification, daily match briefs, streaming match Q&A chat & AI Quant Lab | [DeepSeek Open Platform](https://platform.deepseek.com/) |
| `API_FOOTBALL_KEY` | **Required** for real-time multi-source market benchmarks (`1X2` / Asian Handicap / `O/U 2.5`) & pre-match injury sync (`100 req/day` free tier) | [API-Football (api-sports.io)](https://www.api-football.com/) |
| `FOOTBALL_DATA_TOKEN` | **Required** for fast recent match results & 8-day upcoming fixtures sync | [football-data.org](https://www.football-data.org/) (free tier) |
| `QIU_ADMIN_TOKEN` | Optional — remote bearer token (`X-Admin-Token`) for `POST /api/admin/*` triggers (localhost-only if unset) | Generate any random string yourself |

*(Alternatively, the backend also supports placing raw keys in git-ignored files under `backend/data/`: `deepseek_key.txt`, `apifootball_key.txt`, and `api_key.txt`.)*

---

## Repository Structure

```text
.
├── backend/
│   ├── api.py                 # Open-Core FastAPI service & local JSON chat store
│   ├── requirements.txt       # Minimal 9-package dependency list
│   ├── Dockerfile
│   └── qiu/
│       ├── models.py          # Dixon-Coles & Elo modeling
│       ├── odds.py            # Shin de-vig & sharp-weighted consensus
│       ├── espn_source.py     # Free unlimited ESPN lineups & post-match stats adapter
│       ├── prematch.py        # 3-min dynamic pre-match lineup fetcher (T-80m..0m)
│       ├── lineup_shock.py    # Starting XI vs. regular-starter rotation shock engine
│       ├── odds_api.py        # UTC-anchored 5-tier adaptive multi-source market engine
│       ├── dual_verify.py     # Dual-track blind-AI triple verification & audit engine
│       ├── ai.py              # DeepSeek Track-1 (market audit) + Track-2 (blind) + chat
│       ├── arena.py           # AI Quant Lab (wave-aligned lineup-triggered portfolio)
│       ├── backtest_view.py   # Out-of-sample rolling audit & calibration metrics
│       ├── scheduler.py       # Self-adjusting background task scheduler
│       └── cli.py             # CLI (`python -m qiu fetch|build|backtest|daily|sync`)
├── frontend/
│   ├── src/                   # React 19 + TypeScript + Tailwind CSS v4 SPA
│   ├── nginx.conf             # Production SPA + SSE streaming reverse proxy
│   └── Dockerfile
├── docker-compose.yml
├── .env.example
└── LICENSE                    # GNU AGPL-3.0
```

---

## Data Source Attribution

This software does **not** redistribute third-party historical datasets or cached feeds. Users fetch public data directly via built-in scripts and are responsible for respecting each provider's terms of service:

- Historical match CSVs & fixtures: [football-data.co.uk](https://www.football-data.co.uk/)
- Official pre-match lineups & post-match statistics/events: ESPN public soccer endpoints
- Team Elo ratings: [ClubElo](http://clubelo.com/)
- Optional live odds, injuries & fixture sync: [API-Football](https://www.api-football.com/) and [football-data.org](https://www.football-data.org/)
- Optional LLM reasoning: [DeepSeek](https://platform.deepseek.com/)
