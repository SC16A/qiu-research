# 赛事分析前端

React + Vite + TypeScript + Tailwind CSS v4，无 UI 组件库。

## 运行

```bash
npm install
npm run dev        # 连真实后端：/api 代理到 http://localhost:8000
npm run dev:mock   # 样例数据模式：读取 src/mocks/sample_*.json，不请求后端
npm run build      # tsc 类型检查 + 打包
```

部署时如果前后端不同源，设置 `VITE_API_BASE=http://host:8000`（后端需开 CORS）。

## 页面与功能

- `/` 比赛列表 + 详情（两栏布局）
  - 顶部工具条：按 `/api/days` 跳到相邻比赛日（◀ ▶）、今天、置信度筛选、只看报警、队名搜索
  - 列表与详情标题展示北京时间（`time_bj`，悬停显示英国时间）
  - 预测 Tab：`<ProbBars>`（模型 vs 市场并列概率条 + 泊松/Elo 子模型概率）、进球、球队实力与身价、比分分布 Top 6、融合建议、偏差来源、xG 视角、近 5 场
  - 对阵信息 Tab（点开时按需请求 `?stats=1&lineups=1` 并做会话缓存，异常/5xx 自动退避重试）：技术统计左右分栏条、亚盘初盘→终盘与强热门警告、伤停名单、各家欧赔与去水概率、首发阵容
- `/standings` 积分榜：5 大联赛与 15/16 至今多赛季切换，前三名与降级区颜色区分，支持跳转球队页
- `/team/:name` 球队页：队徽文字占位/排名/赛季、主客场战绩对比、近 10 场战绩、按身价降序的阵容列表（`squad === null` 时显示"暂无阵容数据"）
- 顶部栏：实时显示 `/api/jobs` 定时任务状态（绿点指示 + 悬停明细，数据更新后自动静默刷新列表）与 `/api/usage` 外部请求额度（样例模式下展示样例标识）

## 目录

```
src/
  api/types.ts        接口类型（严格按 sample_*.json）
  api/client.ts       请求封装 + 1 小时 staleTime 内存缓存 + mock 开关
  components/
    ProbBars.tsx      核心组件：模型 vs 市场 并列概率条
    ui.tsx            Card / Tag / FormSquares / 状态组件
    AppLayout.tsx     顶部导航 + 底部免责声明
    matches/          列表页：工具条、分组列表、详情、预测 Tab、对阵信息 Tab
  pages/              MatchesPage / StandingsPage / TeamPage
  mocks/              接口响应样例
```
