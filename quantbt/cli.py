"""Command line interface: backtest / paper / validate / list-strategies / make-sample-data."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core.config import ConfigError, load_config
from .core.utils import interval_ms, ms_to_utc_iso, parse_ts
from .data import build_feed
from .data.synthetic import SyntheticFeed
from .data.validate import validate_bars
from .engine import (BacktestEngine, PaperEngine, cost_stress, default_specs,
                     param_grid_search, run_portfolio, run_walkforward)
from .engine.portfolio import portfolio_factory
from .engine.safety import scan_repo
from .report import write_outputs
from .strategy import StrategyError, list_strategies


def _apply_overrides(cfg: Dict[str, Any], args) -> Dict[str, Any]:
    if getattr(args, "symbols", None):
        cfg["run"]["symbols"] = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if getattr(args, "interval", None):
        cfg["run"]["interval"] = args.interval
    if getattr(args, "start", None):
        cfg["run"]["start"] = args.start
    if getattr(args, "end", None):
        cfg["run"]["end"] = args.end
    if getattr(args, "strategy", None):
        name = args.strategy
        if name != cfg["strategy"]["name"]:
            from .strategy import STRATEGIES
            if name in STRATEGIES:
                # switching strategies must switch to that strategy's params,
                # otherwise strict param validation would reject the CLI override
                cfg["strategy"]["params"] = dict(STRATEGIES[name].default_params)
        cfg["strategy"]["name"] = name
    if getattr(args, "params", None):
        try:
            cfg["strategy"]["params"] = json.loads(args.params)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"--params must be valid JSON: {exc}") from exc
    if getattr(args, "output", None):
        cfg["run"]["output_dir"] = args.output
        cfg["paper"]["output_dir"] = args.output
    if getattr(args, "data_source", None):
        cfg["data"]["source"] = args.data_source
    if getattr(args, "data_path", None):
        cfg["data"]["path"] = args.data_path
        cfg["data"]["source"] = "csv"
    if getattr(args, "seed", None) is not None:
        cfg["data"]["seed"] = args.seed
    if getattr(args, "bars", None) is not None:
        cfg["data"]["bars"] = args.bars
    cost_flags = {
        "fee_bps": "fee_taker_bps", "slip_bps": "slippage_bps",
        "initial_cash": "initial_cash", "max_position_weight": "max_position_weight",
        "rebalance_bps": "rebalance_threshold_bps",
        "min_notional": "min_notional",
        "position_sizing": "position_sizing", "fill_price": "fill_price",
    }
    for arg_name, cfg_key in cost_flags.items():
        value = getattr(args, arg_name, None)
        if value is not None:
            cfg["cost"][cfg_key] = value
    # The maker fee is kept in lockstep with taker unless explicitly configured.
    if getattr(args, "fee_bps", None) is not None and getattr(args, "maker_bps", None) is None:
        cfg["cost"]["fee_maker_bps"] = args.fee_bps
    if getattr(args, "maker_bps", None) is not None:
        cfg["cost"]["fee_maker_bps"] = args.maker_bps
    if getattr(args, "allow_short", False):
        cfg["cost"]["allow_short"] = True
    if getattr(args, "grid", None):
        try:
            cfg["research"]["param_grid"] = json.loads(args.grid)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"--grid must be valid JSON: {exc}") from exc
    return cfg


def _load_series(cfg: Dict[str, Any], feed) -> Dict[str, List[Any]]:
    run = cfg["run"]
    step = interval_ms(run["interval"])
    start = parse_ts(run["start"]) if run.get("start") else None
    end = parse_ts(run["end"]) if run.get("end") else None
    start = (start // step) * step if start else None
    series = {}
    for sym in run["symbols"]:
        bars = feed.load(sym, run["interval"], start, end)
        validate_bars(bars, step, sym)
        series[sym] = bars
    return series


def _print_summary(res, paths: Dict[str, str]) -> None:
    m = res.metrics
    print("\n" + "=" * 66)
    print(f"  {res.mode.upper()} 完成 | bars={len(res.bars)} signals={len(res.signals)} "
          f"fills={len(res.fills)} trades={len(res.trades)}")
    print(f"  总收益 {m['total_return'] * 100:+.2f}% | 年化 {m['annual_return'] * 100:+.2f}% | "
          f"夏普 {m['sharpe']:.3f} | 最大回撤 {m['max_drawdown'] * 100:.2f}%")
    print(f"  胜率 {m['win_rate'] * 100:.1f}% | 盈亏比 {m['profit_factor']:.2f} | "
          f"手续费 {m['total_fees']:.2f} | 期末权益 {m['final_equity']:,.2f}")
    if res.meta.get("data_is_synthetic"):
        print("  ⚠️ 合成数据（非真实 BTC/ETH 行情），结果仅用于功能验证")
    print("=" * 66)
    for k in ("report_md", "report_html", "result_json", "trades_csv", "signals_jsonl"):
        if paths.get(k):
            print(f"  {k:<16} -> {paths[k]}")


# ---------------------------------------------------------------- commands
def cmd_backtest(args) -> int:
    cfg = _apply_overrides(load_config(args.config), args)
    feed = build_feed(cfg)
    research: Dict[str, Any] = {}
    series = None
    need_series = (
        getattr(args, "walk_forward", False)
        or cfg["research"]["walkforward"].get("enabled")
        or getattr(args, "cost_stress", False)
        or cfg["research"]["cost_stress"].get("enabled")
        or getattr(args, "portfolio", None)
        or (bool(cfg["research"].get("param_grid")) and getattr(args, "run_grid", False))
    )
    if need_series:
        series = _load_series(cfg, feed)
    factory = None
    if getattr(args, "portfolio", None):
        names = [s.strip() for s in args.portfolio.split(",") if s.strip()]
        specs = default_specs(names)
        rule = getattr(args, "portfolio_rule", "mean")
        research["portfolio"] = run_portfolio(cfg, series, specs, rule)
        # The combined strategy must also drive the PRIMARY result, otherwise
        # report.md would show a single-strategy equity curve with a portfolio
        # appendix and a misleading strategy name in meta.
        cfg["strategy"]["name"] = "portfolio"
        cfg["strategy"]["params"] = {"components": names, "rule": rule}
        factory = portfolio_factory(specs, rule)
    if getattr(args, "walk_forward", False) or cfg["research"]["walkforward"].get("enabled"):
        research["walkforward"] = run_walkforward(cfg, series)
    if getattr(args, "cost_stress", False) or cfg["research"]["cost_stress"].get("enabled"):
        research["cost_stress"] = cost_stress(cfg, series)
    if cfg["research"].get("param_grid") and getattr(args, "run_grid", False):
        research["param_grid"] = param_grid_search(cfg, series)
    # Reuse the loaded bars so every sub-run sees byte-identical data.
    res = BacktestEngine(cfg, feed=feed, bars_by_symbol=series,
                         strategy_factory=factory).run()
    paths = write_outputs(res, cfg["run"]["output_dir"], cfg, research)
    _print_summary(res, paths)
    return 0


def cmd_paper(args) -> int:
    cfg = _apply_overrides(load_config(args.config), args)
    cfg["run"]["mode"] = "paper"
    # --replay is the documented default; --live opts into public read-only polling.
    if getattr(args, "replay", False):
        cfg["paper"]["mode"] = "replay"
    elif args.live:
        cfg["paper"]["mode"] = "live"
    if args.max_bars is not None:
        cfg["paper"]["max_bars"] = args.max_bars
    feed = build_feed(cfg)
    res = PaperEngine(cfg, feed=feed).run()
    paths = write_outputs(res, cfg["paper"]["output_dir"], cfg, skip_signals=True)
    _print_summary(res, paths)
    print(f"  audit.log         -> {Path(cfg['paper']['output_dir']) / 'audit.log'}")
    print(f"  positions.json    -> {Path(cfg['paper']['output_dir']) / 'positions.json'}")
    print("  真实订单数: 0（SafetyGuard 已校验）")
    return 0


def cmd_validate(args) -> int:
    cfg = _apply_overrides(load_config(args.config), args)
    feed = build_feed(cfg)
    series = _load_series(cfg, feed)
    n = min(len(b) for b in series.values())
    cut = int(args.truncate_at) if args.truncate_at else max(1, n // 2)
    cut = min(cut, n)
    full = BacktestEngine(cfg, bars_by_symbol=series).run()
    truncated = BacktestEngine(cfg, bars_by_symbol={s: b[:cut] for s, b in series.items()}).run()

    def key(sig):
        return (sig.ts, sig.symbol, sig.direction, round(sig.target_weight, 8), sig.reason)

    a = [key(s) for s in full.signals if s.ts <= truncated.signals[-1].ts] if truncated.signals else []
    b = [key(s) for s in truncated.signals]
    mismatch = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), None)
    from .strategy import get_strategy
    probe = get_strategy(cfg["strategy"]["name"], cfg["strategy"].get("params", {}))
    warmup = probe.warmup_bars
    first_allowed = {s: bars[min(warmup, len(bars) - 1)].open_time
                     for s, bars in series.items()}
    last_emit = max(bars[-1].emit_ts for bars in series.values())
    violations = scan_repo()
    checks = {
        "data_validation": {"pass": True, "bars": n, "symbols": list(series)},
        "static_safety_scan": {"pass": not violations, "violations": violations},
        "truncate_replay": {
            "pass": mismatch is None and len(a) == len(b),
            "cut": cut, "full_prefix_signals": len(a), "truncated_signals": len(b),
            "first_mismatch_index": mismatch,
        },
        "warmup_no_trade": {
            "pass": all(f.ts >= first_allowed.get(f.symbol, 0) for f in full.fills),
            "warmup_bars": warmup, "fills": len(full.fills),
        },
        "last_bar_unfilled": {
            "pass": all(s.ts == last_emit for s in full.unfilled_signals),
            "unfilled": len(full.unfilled_signals), "last_emit_utc": ms_to_utc_iso(last_emit),
        },
        "equity_identity": {
            "pass": all(abs(p.equity - (p.cash + p.holdings_value)) < 1e-6
                        for p in full.equity_curve),
            "points": len(full.equity_curve),
        },
    }
    ok = all(c["pass"] for c in checks.values())
    out = Path(args.output) if args.output else Path("artifacts/validate_result.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"ok": ok, "checks": checks,
                               "config_hash": cfg.get("_hash")}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(json.dumps({"ok": ok, "checks": checks}, ensure_ascii=False, indent=2))
    print(f"\n验证结果 -> {out}")
    return 0 if ok else 1


def cmd_list_strategies(args) -> int:
    for s in list_strategies():
        print(f"\n{s['name']}\n  {s['doc']}\n  默认参数: {json.dumps(s['defaults'], ensure_ascii=False)}")
    return 0


def cmd_make_sample_data(args) -> int:
    cfg = {
        "seed": args.seed, "bars": args.bars, "start_price": 30000.0,
        "annual_drift": 0.10, "annual_vol": 0.55,
        "symbol_overrides": {"ETH/USDT": {"start_price": 2000.0, "annual_vol": 0.70}},
    }
    feed = SyntheticFeed(cfg)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    step = interval_ms(args.interval)
    rows = 0
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write("open_time,open,high,low,close,volume,symbol,is_closed,synthetic\n")
        for sym in symbols:
            for b in feed.load(sym, args.interval, None, None):
                fh.write(f"{b.open_time},{b.o},{b.h},{b.l},{b.c},{b.v},{sym},1,1\n")
                rows += 1
    print(f"已生成 {rows} 行合成 K 线 -> {out}")
    print("⚠️ 这是 SYNTHETIC 合成数据（synthetic=1），不是 BTC/ETH 真实历史行情，仅用于功能验证。")
    print(f"可用：python -m quantbt.cli backtest --config config/backtest.example.json "
          f"--data-path {out}")
    return 0


# ---------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="quantbt", description="CryptoQuant Sim — BTC/ETH 回测与实盘信号模拟")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("--config", "-c", help="JSON 配置文件路径")
        sp.add_argument("--symbols", help="逗号分隔，如 BTC/USDT,ETH/USDT")
        sp.add_argument("--interval", help="1m/5m/15m/30m/1h")
        sp.add_argument("--start", help="UTC 起始时间")
        sp.add_argument("--end", help="UTC 结束时间")
        sp.add_argument("--strategy", help="策略名")
        sp.add_argument("--params", help="策略参数 JSON，覆盖配置中的 params")
        sp.add_argument("--output", "-o", help="输出目录")
        sp.add_argument("--data-source", choices=["csv", "synthetic", "binance"])
        sp.add_argument("--data-path", help="CSV 路径（自动切换为 csv 源）")
        sp.add_argument("--seed", type=int)
        sp.add_argument("--bars", type=int, help="合成数据 bar 数")
        sp.add_argument("--fee-bps", type=float, help="taker 手续费（基点）")
        sp.add_argument("--maker-bps", type=float, help="maker 手续费（基点）")
        sp.add_argument("--slip-bps", type=float, help="滑点（基点）")
        sp.add_argument("--initial-cash", type=float, help="初始资金")
        sp.add_argument("--max-position-weight", type=float, help="单标的最大仓位权重")
        sp.add_argument("--rebalance-bps", type=float, help="调仓阈值（占权益基点）")
        sp.add_argument("--min-notional", type=float, help="最小成交名义额")
        sp.add_argument("--position-sizing", choices=["equal_weight", "per_symbol"],
                        help="多标的仓位分配方式")
        sp.add_argument("--fill-price", choices=["next_open", "close"], help="成交参考价")
        sp.add_argument("--allow-short", action="store_true", help="允许做空")

    bt = sub.add_parser("backtest", help="运行历史回测")
    common(bt)
    bt.add_argument("--walk-forward", action="store_true", help="启用 walk-forward 样本外验证")
    bt.add_argument("--cost-stress", action="store_true", help="启用成本压力测试")
    bt.add_argument("--grid", help="参数网格 JSON，如 '{\"fast\":[8,16],\"slow\":[40]}'")
    bt.add_argument("--run-grid", action="store_true", help="运行 --grid 指定的参数网格")
    bt.add_argument("--portfolio", help="多策略组合，逗号分隔，如 'ema_trend,atr_breakout'")
    bt.add_argument("--portfolio-rule", choices=["mean", "vote"], default="mean",
                    help="组合规则：加权均值 / 多数投票")
    bt.set_defaults(func=cmd_backtest)

    pp = sub.add_parser("paper", help="实盘只读信号模拟（零真实交易）")
    common(pp)
    pp.add_argument("--live", action="store_true", help="轮询真实公开行情（默认 replay 离线回放）")
    pp.add_argument("--replay", action="store_true", help="离线回放行情（默认模式，PRD 明确命令）")
    pp.add_argument("--max-bars", type=int, help="最多处理多少根 bar（0=不限）")
    pp.set_defaults(func=cmd_paper)

    va = sub.add_parser("validate", help="数据校验 + 防前视/安全检测")
    common(va)
    va.add_argument("--truncate-at", type=int, help="截断重放的 bar 数")
    va.set_defaults(func=cmd_validate)

    ls = sub.add_parser("list-strategies", help="列出可用策略")
    ls.set_defaults(func=cmd_list_strategies)

    mk = sub.add_parser("make-sample-data", help="生成标注为合成的示例 CSV")
    mk.add_argument("--out", default="data/sample_15m.csv")
    mk.add_argument("--bars", type=int, default=5000)
    mk.add_argument("--seed", type=int, default=42)
    mk.add_argument("--interval", default="15m")
    mk.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    mk.set_defaults(func=cmd_make_sample_data)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, StrategyError, ValueError, RuntimeError) as exc:
        print(f"[ERROR] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
