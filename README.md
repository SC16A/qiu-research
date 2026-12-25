# 绿茵数研 · 足球量化研究平台（Qiu Research Open-Core）

**足球量化分析 · 五大联赛概率校准建模 · 免费 ESPN 实时首发与轮换预警 · 多源市场基准追踪 · 双轨盲测 AI 三重验证与量化实验室**

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](./LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](https://www.python.org/)
[![React 19 + TypeScript](https://img.shields.io/badge/Frontend-React_19_+_TS-61DAFB.svg)](./frontend)
[![在线体验](https://img.shields.io/badge/Online_Demo-6a6a6.xyz-10B981.svg)](https://6a6a6.xyz)

**简体中文** | [English](./README_EN.md)

> **学术与合规免责声明**
> 本项目严格定位为**体育统计学建模、概率校准（ECE / Brier / LogLoss）、零泄露样本外回测与大语言模型去锚定决策研究工具**。系统不涉及任何真实资金交易，不构成任何投注、购彩或财务建议。

---

## 界面实拍预览

### 1. 赛事总览与「三重交叉验证」详情页
*完整五大联赛赛程、免费 ESPN 首发轮换预警标签、Shin 去水模型概率分布，以及三栏并排「量化模型 × 市场审计 AI × 独立盲测 AI」交叉验证卡片。*

![赛事总览与三重交叉验证](./docs/screenshots/triple_verification.png)

### 2. 严格样本外滚动回测与双轨盲测实证审计（`5,982` 场 / `144` 场）
*时间序列逐月滚动重训（`0.0110 ECE`、高置信 `67.53%`）与四档三重验证命中阶梯（三重强验证 `62.8%` vs AI 分歧 `25.6%`）。*

![样本外回测与双轨盲测审计](./docs/screenshots/backtest_audit.png)

### 3. AI 量化组合实验室（等官方首发落地后的可审计账本）
*按当日主波次动态等待官方首发公布后自动生成 `100 pts` 模拟研究组合，完整保留 DeepSeek 思考链与真实累计净值曲线（含回撤，全公开可交叉审计）。*

![AI 量化组合实验室](./docs/screenshots/quant_lab.png)

---

## 项目亮点

与 GitHub 上常见的「静态 CSV + 单次脚本 Demo」不同，这是一套**可长期无人值守运行的端到端足球量化研究平台**，完整覆盖欧洲五大联赛（英超 `E0` / 德甲 `D1` / 西甲 `SP1` / 意甲 `I1` / 法甲 `F1`）：

- **零付费 Key 即可跑通核心闭环**：不填任何付费 Key 也能直接基于免费 `football-data.co.uk` 历史赛果、免费 `ClubElo` 欧战战力，以及自研**免费无限制 ESPN 通道（`espn_source.py`）**跑齐概率建模、赛前官方首发与赛后技术统计。
- **Shin（申氏）去水 + 逆溢价率加权共识**：内置精确二分法求解 Shin (1991/1993) 模型剥离冷门长尾抽水偏差，按 `1 / margin^1.5` 向低溢价做市源倾斜，并与 **Dixon-Coles** 及泊松精确对齐比分矩阵融合。
- **免费 3 分钟级赛前首发与轮换冲击评估**：赛前 `T-80m ~ T-0m` 动态切至每 3 分钟并发轮询免费 ESPN 接口（`0` API 额度，96/96 五大联赛球队全映射），对比近期常规主力名单，首发公布后秒级点亮**大幅轮换预警**。
- **UTC 锚定 5 档自适应市场基准追踪引擎**：配置可选的 `API-Football` 免费档（100 次/天）后，将 ~90% 额度专攻多源实时 `1X2` + 让球指数 + `大小球 2.5` 走势，内置 `92 - 2 × 未开赛场数` 留存护栏与临场终值冲刺档，大周末也不会提前耗尽额度，跨零点欧陆夜场（`00:30–04:00`）全程不丢赛前终值。
- **去锚定双轨 AI 三重验证**：在量化模型之外并行引入两套独立的 DeepSeek 验证轨——**Track 1（去锚定市场+资讯审计）** 与 **Track 2（纯基本面盲测，彻底隐去市场基准与模型结论）**，实证筛选高置信共识与低效陷阱。
- **AI 量化组合实验室（`arena.py`）**：自动识别当日主波次开球时间，等待免费通道抓齐官方首发并刷新首发后市场基准再由 DeepSeek 生成每期 `100 pts` 不可篡改模拟研究组合，留存完整推理链并在完赛后自动核验净值。

---

## 样本外实证回测数据

### 1. 严格样本外滚动回测（五大联赛 `5,982` 场，`2023-08` ～ `2026-12`）
- **全场次 1X2 命中率**：`53.98%`（临场终值基准 `54.58%`） · **高置信区间（`≥ 55%`）**：**`67.53%`**（共 `2,387` 场） · **首选精确比分命中率**：`13.31%`（前三比分覆盖 `34.10%`）；
- **概率校准误差（ECE）**：**`0.0110`**（Brier `0.5740`），相比 Power 幂次去水全局 ECE 进一步下降 **7.4%**。

### 2. 双轨盲测 AI 三重验证（`144` 场严格赛前零泄露回测）

| 验证分层 | 样本数 | 模型 / AI 命中率 | 统计检验结论 |
|---|---:|---:|---|
| **三重强验证**（高置信 + 三方一致且无预警） | 43 | **62.8%**（27/43） | 四档阶梯最高层，单调递减 |
| **三方方向全一致**（模型 = 市场审计 AI = 纯盲测 AI） | 92 | **54.4%**（50/92） | 对比任一分歧 `30.8%`（`+23.6 pt`，**`p = 0.006`**） |
| **双 AI 同时否定模型** | 24 | 模型骤降至 **25.0%**（6/24） | 双 AI 反方均达 **41.7%**，显著排雷 |
| **盲测精确比分强共振**（模型单格 = 盲测首选） | 56 | **17.9%** 精确命中比分（10/56） | 对比非共振 `10.2%`（盲测首选 `14.6%`，前二覆盖 `24.3%`） |

---

## 系统架构

```mermaid
flowchart LR
    FD["football-data.co.uk\n免费历史赛果与赛程"] --> Core["量化建模核心\nShin 去水 + Dixon-Coles\n+ 泊松对齐比分矩阵"]
    CE["ClubElo & xG\n免费欧战战力"] --> Core
    ESPN["ESPN 公开足球接口\n免费 0 额度 · T-80m..0m"] --> LU["官方首发 / 轮换冲击\n赛后统计与关键事件"]
    AF["API-Football（可选）\n100次/天专攻实时市场基准"] --> Odds["5档自适应市场基准引擎\n1X2 + 让球指数 + 大小球2.5"]
    LU --> Core
    Odds --> Core
    Core --> API["FastAPI 服务\n+ 动态后台调度器"]
    DS["DeepSeek LLM（可选）\n双轨盲测三重验证 + 量化实验"] <--> API
    API --> UI["React 19 + TypeScript\n+ Tailwind CSS v4 前端"]
```

---

## Open-Core 开源边界与 AGPL-3.0 协议

本仓库采用 **Open-Core + GNU AGPL-3.0** 模式（详见 [LICENSE](./LICENSE)）：

- **本仓库完整开源（AGPL-3.0）**：核心概率与比分建模引擎、免费 ESPN 首发与赛后统计通道、5 档自适应市场基准引擎、双轨盲测 AI 三重验证、AI 量化实验室、动态调度器、FastAPI 接口、Docker 一键部署配置与 React 前端界面。
- **保留为线上站私有模块（未包含于本仓库）**：托管站 [6a6a6.xyz](https://6a6a6.xyz) 的账号注册登录、激活码计费系统、邮件发信服务、用户反馈工单、访客反爬统计与宣传图文生成后台。

> 根据 **AGPL-3.0** 第 13 条：如果你修改本项目并将其部署到服务器对外提供网站或网络 API 服务，必须以 AGPL-3.0 协议向所有联网用户公开完整的服务端源代码。

---

## 3 分钟快速启动

### 方式一：Docker Compose 一键部署（推荐）

```bash
git clone https://github.com/SC16A/qiu-research.git
cd qiu-research

# 可选：复制环境变量模板（所有 API Key 均可留空，零成本直接启动）
cp .env.example .env

# 启动后端 (:8000) 与前端 (:3000)
docker compose up -d --build

# 拉取免费五大联赛历史赛果与最新赛程（无需任何 API Key）
docker compose exec backend python -m qiu fetch
```

访问 **http://localhost:3000** 即可使用（接口文档位于 **http://localhost:8000/docs**）。

### 方式二：本地源码运行（Python 3.12+ & Node 20+）

```bash
# 1. 启动后端
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 拉取免费五大联赛历史数据与待赛赛程
python -m qiu fetch

# 启动 FastAPI 与后台动态调度器
uvicorn api:app --host 0.0.0.0 --port 8000
```

```bash
# 2. 另开终端启动前端
cd frontend
npm install
npm run dev
```

访问 **http://localhost:5173**（Vite 已内置 `/api` 代理转发至 `localhost:8000`）。
如果只想先离线预览前端界面，在 `frontend/` 下运行 `npm run dev:mock` 即可加载内置样例数据。

---

## 配置与 API Key 填写说明（`.env`）

> **重要提示**：本开源仓库**不包含任何内置 API Key**。请先在项目根目录复制 [`.env.example`](./.env.example) 为 `.env`，再按你需要开启的功能**自行申请并填入你自己的 Key**（`.gitignore` 已屏蔽 `.env` 与 `*_key.txt`，请勿提交到仓库）：
>
> ```bash
> cp .env.example .env
> # 打开 .env 填入你自己的 API Key，然后重启后端（或执行 docker compose up -d）
> ```

| 环境变量 | 对应必填场景 | 官方申请地址 |
|---|---|---|
| *（全部留空）* | 基础核心闭环：五大联赛历史数据、Shin + Dixon-Coles 建模、积分榜、样本外回测、**免费 ESPN 赛前首发与赛后统计** | 免费公开源，无需 Key |
| `DEEPSEEK_API_KEY` | 开启**双轨盲测 AI 三重验证、单场/每日 AI 简报、流式联网追问、AI 量化实验室**必填 | [DeepSeek 开放平台](https://platform.deepseek.com/) |
| `API_FOOTBALL_KEY` | 开启**多源实时市场基准（`1X2` / 让球指数 / `大小球 2.5` 走势）与赛前伤停同步**必填（免费档 100 次/天） | [API-Football (api-sports.io)](https://www.api-football.com/) |
| `FOOTBALL_DATA_TOKEN` | 开启**近期赛果高频同步与未来 8 天赛程自动补全**必填（免费档即可） | [football-data.org](https://www.football-data.org/) |
| `QIU_ADMIN_TOKEN` | 可选：远程调用 `POST /api/admin/*` 手动刷新接口时的鉴权令牌（不填则仅允许本机调用） | 自行生成任意随机字符串 |

*（除 `.env` 环境变量外，后端也兼容在已被 `.gitignore` 忽略的 `backend/data/` 目录下放置 `deepseek_key.txt`、`apifootball_key.txt`、`api_key.txt`。）*

---

## 仓库目录结构

```text
.
├── backend/
│   ├── api.py                 # 开源核心版 FastAPI 服务与本地 JSON 对话持久化
│   ├── requirements.txt       # 极简 9 项 Python 依赖
│   ├── Dockerfile
│   └── qiu/
│       ├── models.py          # Dixon-Coles 与 Elo 战力建模
│       ├── odds.py            # Shin 去水与逆溢价率加权共识
│       ├── espn_source.py     # 免费无限制 ESPN 赛前首发与赛后统计适配器
│       ├── prematch.py        # 赛前 T-80m..0m 每 3 分钟动态首发抓取
│       ├── lineup_shock.py    # 官方首发与常规主力对比轮换冲击引擎
│       ├── odds_api.py        # UTC 锚定 5 档自适应市场基准追踪引擎
│       ├── dual_verify.py     # 双轨盲测 AI 三重交叉验证与实证审计引擎
│       ├── ai.py              # DeepSeek 市场审计轨 + 纯盲测轨 + 流式问答
│       ├── arena.py           # AI 量化组合实验室（主波次首发触发）
│       ├── backtest_view.py   # 样本外逐月滚动回测与校准指标
│       ├── scheduler.py       # 自适应后台动态调度器
│       └── cli.py             # 命令行入口（fetch / build / backtest / daily / sync）
├── frontend/
│   ├── src/                   # React 19 + TypeScript + Tailwind CSS v4 前端
│   ├── nginx.conf             # 生产 SPA 与 DeepSeek SSE 流式反代配置
│   └── Dockerfile
├── docs/screenshots/          # 高清界面实拍图
├── docker-compose.yml
├── .env.example
└── LICENSE                    # GNU AGPL-3.0
```

---

## 数据源声明

本仓库**不包含也不分发**任何第三方历史原始数据与抓取缓存；运行初始化脚本时由部署者自行从公开源拉取，请遵守各数据源的使用条款：

- 历史赛果与基础赛程：[football-data.co.uk](https://www.football-data.co.uk/)
- 官方赛前首发与赛后技术统计/事件：ESPN 公开足球数据接口
- 欧战战力评级：[ClubElo](http://clubelo.com/)
- 可选实时市场基准、伤停与赛程同步：[API-Football](https://www.api-football.com/)、[football-data.org](https://www.football-data.org/)
- 可选大语言模型推理：[DeepSeek](https://platform.deepseek.com/)
