"""命令行入口：python -m qiu <fetch|build|backtest|daily|all>"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .data import (build_dataset, build_upcoming, download, download_fixtures,
                   ensure_data, load_fixtures, load_upcoming, update_all)
from .report import build_report


def _fix_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def cmd_fetch(args) -> None:
    def prog(done, total, label, ok):
        if total:
            flag = "ok  " if ok else "FAIL"
            print(f"[{done}/{total}] {flag} {label}")

    update_all(force=args.force, on_progress=prog)


def cmd_build(args) -> None:
    build_dataset()
    build_upcoming()


def cmd_backtest(args) -> None:
    from .backtest import export_artifacts, run_backtest

    df = ensure_data()
    preds, summary = run_backtest(df, start=args.start, end=args.end,
                                  verbose=not args.quiet)
    paths = export_artifacts(preds, summary)

    print()
    print((paths["md"]).read_text(encoding="utf-8"))
    for p in paths.values():
        print(f"[out] {p}")


def cmd_daily(args) -> None:
    df = ensure_data()

    if args.fixtures:
        fixtures = load_fixtures(Path(args.fixtures))
        if args.date:
            fixtures = fixtures[fixtures["date"].dt.normalize() == pd.Timestamp(args.date)]
            if fixtures.empty:
                raise SystemExit(f"{args.fixtures} 中没有 {args.date} 的赛程")
        day = pd.Timestamp(fixtures["date"].dt.normalize().min())
    else:
        if not args.date:
            raise SystemExit("请提供 --date，或用 --fixtures 指定赛程文件")
        day = pd.Timestamp(args.date)
        fixtures = df[df["date"].dt.normalize() == day].copy()
        if fixtures.empty:
            up = load_upcoming()
            if not up.empty:
                fixtures = up[up["date"].dt.normalize() == day].copy()
        if fixtures.empty:
            near = df["date"].dt.normalize().drop_duplicates().sort_values()
            near = near[near <= day].tail(3).dt.date.tolist()
            raise SystemExit(
                f"{day:%Y-%m-%d} 既无赛果也无赛程。最近有赛果的日期：{near}\n"
                f"提示：先运行 `python -m qiu fetch` 拉取最新赛程")

    path = build_report(df, fixtures, day)
    print(f"[out] {path}")


def cmd_all(args) -> None:
    cmd_fetch(args)
    cmd_build(args)
    cmd_backtest(args)
    if args.date:
        cmd_daily(args)


def cmd_sync(args) -> None:
    from .api_source import sync_recent

    ensure_data()
    res = sync_recent(days_back=args.days)
    if not res.get("ok"):
        print(f"[!] 同步失败：{res.get('error')}")
        print("    检查 data/api_key.txt 或环境变量 FOOTBALL_DATA_TOKEN")
        return
    print(f"[sync] 读取 {res['rows']} 场，新增 {res['added']} 场")
    if res.get("unknown"):
        print("[!] 未识别的队名：", "、".join(res["unknown"]))


def main(argv: list[str] | None = None) -> None:
    _fix_stdout()
    p = argparse.ArgumentParser(prog="qiu", description="本地赛事分析与预测研究工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="下载历史数据")
    f.add_argument("--force", action="store_true")
    f.set_defaults(func=cmd_fetch)

    b = sub.add_parser("build", help="清洗合并为 processed/matches.csv")
    b.set_defaults(func=cmd_build)

    bt = sub.add_parser("backtest", help="滚动回测")
    bt.add_argument("--start", default="2022-07-01")
    bt.add_argument("--end", default=None)
    bt.add_argument("--quiet", action="store_true")
    bt.set_defaults(func=cmd_backtest)

    d = sub.add_parser("daily", help="生成某日日报")
    d.add_argument("--date", default=None)
    d.add_argument("--fixtures", default=None, help="待预测赛程 CSV（缺省则用当日已完赛数据做复盘）")
    d.set_defaults(func=cmd_daily)

    a = sub.add_parser("all", help="fetch + build + backtest (+ daily)")
    a.add_argument("--start", default="2022-07-01")
    a.add_argument("--end", default=None)
    a.add_argument("--quiet", action="store_true")
    a.add_argument("--date", default=None)
    a.add_argument("--force", action="store_true")
    a.set_defaults(func=cmd_all)

    sy = sub.add_parser("sync", help="用官方 API 补最近几天的赛果")
    sy.add_argument("--days", type=int, default=6)
    sy.set_defaults(func=cmd_sync)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
