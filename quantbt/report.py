"""Report writers: JSON / Markdown / HTML(SVG) / CSV / JSONL. Zero dependencies."""
from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any, Dict, List, Sequence

from .core.models import RunResult
from .core.utils import ms_to_utc_iso
from .metrics import trade_breakdown

DISCLAIMER = (
    "> **免责声明**：以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。"
    "市场有风险，投资需谨慎。任何投资决策应结合个人风险承受能力、资金状况和投资目标"
    "独立判断，必要时咨询持牌专业机构。过往表现不预示未来收益。"
)
DISCLAIMER_TEXT = DISCLAIMER.lstrip("> ").replace("**", "")

_METRIC_LABELS = [
    ("total_return", "总收益", "pct"), ("annual_return", "年化收益", "pct"),
    ("volatility", "年化波动率", "pct"), ("sharpe", "夏普比率", "num"),
    ("sortino", "索提诺比率", "num"), ("max_drawdown", "最大回撤", "pct"),
    ("calmar", "卡玛比率", "num"), ("win_rate", "胜率", "pct"),
    ("profit_factor", "盈亏比", "num"), ("trade_count", "交易笔数", "int"),
    ("total_fees", "手续费合计 (USDT)", "num"),
    ("avg_holding_bars", "平均持仓 bar 数", "num"),
    ("exposure_ratio", "持仓时间占比", "pct"),
    ("final_equity", "期末权益 (USDT)", "num"),
    ("bars", "回测 bar 数", "int"),
]


def _fmt(value: Any, kind: str) -> str:
    if value is None:
        return "-"
    if kind == "pct":
        return f"{float(value) * 100:.2f}%"
    if kind == "int":
        return str(int(value))
    if kind == "num":
        return f"{float(value):,.4f}"
    return str(value)


def write_outputs(result: RunResult, outdir: str, cfg: Dict[str, Any],
                  research: Dict[str, Any] | None = None,
                  skip_signals: bool = False) -> Dict[str, str]:
    """Write the full PRD F-12 artifact set. Returns a path map."""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    research = research or {}
    paths = {
        "result_json": str(out / "result.json"),
        "report_md": str(out / "report.md"),
        "report_html": str(out / "report.html"),
        "trades_csv": str(out / "trades.csv"),
        "signals_jsonl": str(out / "signals.jsonl"),
    }

    payload = {
        "meta": result.meta,
        "metrics": result.metrics,
        "summary": result.summary(),
        "signals": [s.to_dict() for s in result.signals],
        "fills": [f.to_dict() for f in result.fills],
        "trades": [t.to_dict() for t in result.trades],
        "equity_curve": [p.to_dict() for p in result.equity_curve],
        "unfilled_signals": [s.to_dict() for s in result.unfilled_signals],
        "extra": result.extra,
        "research": research,
        "breakdown": trade_breakdown(result.trades),
        "disclaimer": DISCLAIMER_TEXT,
    }
    (out / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    with open(out / "trades.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["trade_id", "symbol", "direction", "entry_utc", "exit_utc",
                    "entry_price", "exit_price", "qty", "gross_pnl", "fees",
                    "net_pnl", "net_pnl_pct", "holding_bars", "exit_reason"])
        for t in result.trades:
            w.writerow([t.trade_id, t.symbol, t.direction, ms_to_utc_iso(t.entry_ts),
                        ms_to_utc_iso(t.exit_ts), f"{t.entry_price:.6f}",
                        f"{t.exit_price:.6f}", f"{t.qty:.8f}", f"{t.gross_pnl:.4f}",
                        f"{t.fees:.4f}", f"{t.net_pnl:.4f}", f"{t.net_pnl_pct:.4f}",
                        t.holding_bars, t.exit_reason])

    if not skip_signals:
        with open(out / "signals.jsonl", "w", encoding="utf-8") as fh:
            for s in result.signals:
                row = s.to_dict()
                row["ts_utc"] = ms_to_utc_iso(s.ts)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    (out / "report.md").write_text(_markdown(result, research), encoding="utf-8")
    (out / "report.html").write_text(_html(result, research), encoding="utf-8")
    return paths


def _warning_block(meta: Dict[str, Any]) -> str:
    if meta.get("data_is_synthetic"):
        return ("> ⚠️ **数据警示：本报告使用合成数据（synthetic）**，"
                "由内置生成器产生，**不是 BTC/ETH 真实历史行情**，"
                "结果仅用于验证系统功能，不得用于任何投资判断。\n")
    return (f"> 数据来源：`{html.escape(str(meta.get('data_source')))}`；"
            f"区间 {meta.get('start_utc')} ~ {meta.get('end_utc')}（UTC）。\n")


def _metric_table(metrics: Dict[str, Any]) -> str:
    rows = "\n".join(
        f"| {label} | {_fmt(metrics.get(key), kind)} |"
        for key, label, kind in _METRIC_LABELS
    )
    return f"| 指标 | 数值 |\n|---|---|\n{rows}"


def _research_md(research: Dict[str, Any]) -> str:
    if not research:
        return "_未启用研究附录。_"
    chunks = []
    port = research.get("portfolio")
    if port:
        m = port["combined_metrics"]
        chunks.append("### 多策略组合（F-18）\n")
        chunks.append(f"- 组合规则：`{port['rule']}`；组合总收益 "
                      f"{_fmt(m['total_return'], 'pct')}，夏普 {m['sharpe']:.4f}，"
                      f"最大回撤 {_fmt(m['max_drawdown'], 'pct')}，交易数 {m['trade_count']}\n")
        chunks.append("| 子策略 | 权重 | 总收益 | 夏普 | 交易数 |\n|---|---|---|---|---|")
        for c in port["components"]:
            cm = c["metrics"]
            chunks.append(f"| `{c['name']}` | {c['weight']:.2f} | "
                          f"{_fmt(cm['total_return'], 'pct')} | {cm['sharpe']:.4f} | "
                          f"{cm['trade_count']} |")
        if port.get("correlation"):
            chunks.append("\n**子策略权益收益相关性（Pearson）**\n")
            chunks.append("| 策略对 | 相关系数 |\n|---|---|")
            for pair, value in port["correlation"].items():
                chunks.append(f"| `{pair}` | {value:+.4f} |")
        chunks.append(f"\n> {port['note']}\n")
    wf = research.get("walkforward")
    if wf and wf.get("folds"):
        s = wf["summary"]
        chunks.append("### Walk-forward 样本外验证\n")
        chunks.append(f"- Fold 数：{s['fold_count']}；平均 IS 夏普：{s['avg_is_sharpe']:.3f}；"
                      f"平均 OOS 夏普：{s['avg_oos_sharpe']:.3f}；"
                      f"OOS 正收益 fold：{s['oos_positive_folds']}/{s['fold_count']}")
        chunks.append(f"- 约束：purge + embargo 已启用；{s['note']}\n")
        chunks.append("| Fold | 训练区间 | OOS 区间 | 选中参数 | IS 夏普 | OOS 夏普 | OOS 收益 |\n"
                      "|---|---|---|---|---|---|---|")
        for f in wf["folds"]:
            chunks.append(
                f"| {f['fold']} | [{f['train_start']}, {f['train_end']}) | "
                f"[{f['oos_start']}, {f['oos_end']}) | `{json.dumps(f['selected_params'], ensure_ascii=False)}` | "
                f"{_fmt(f['is_sharpe'], 'num')} | {f['oos_metrics']['sharpe']:.4f} | "
                f"{_fmt(f['oos_metrics']['total_return'], 'pct')} |")
    stress = research.get("cost_stress")
    if stress:
        chunks.append("\n### 成本压力测试（手续费 + 滑点同时缩放）\n")
        chunks.append("| 倍数 | taker 费 (bps) | 滑点 (bps) | 总收益 | 夏普 | 交易数 |\n|---|---|---|---|---|---|")
        for r in stress:
            m = r["metrics"]
            chunks.append(f"| {r['multiplier']}× | {r['fee_taker_bps']:.2f} | "
                          f"{r['slippage_bps']:.2f} | {_fmt(m['total_return'], 'pct')} | "
                          f"{m['sharpe']:.4f} | {m['trade_count']} |")
    grid = research.get("param_grid")
    if grid:
        chunks.append("\n### 参数网格（按夏普排序，前 10）\n")
        chunks.append("| 参数 | 夏普 | 总收益 | 最大回撤 | 交易数 |\n|---|---|---|---|---|")
        for g in sorted([x for x in grid if x["ok"]],
                        key=lambda x: x["metrics"]["sharpe"], reverse=True)[:10]:
            m = g["metrics"]
            chunks.append(f"| `{json.dumps(g['params'], ensure_ascii=False)}` | {m['sharpe']:.4f} | "
                          f"{_fmt(m['total_return'], 'pct')} | {_fmt(m['max_drawdown'], 'pct')} | "
                          f"{m['trade_count']} |")
        chunks.append("\n> 参数为样本内网格搜索结果，存在过拟合风险，必须以 OOS 结果为准。")
    return "\n".join(chunks) if chunks else "_未启用研究附录。_"


def _breakdown_md(trades: Sequence) -> str:
    """PRD F-20: realised PnL by UTC period, direction and symbol."""
    bd = trade_breakdown(trades)
    if not bd["trade_count"]:
        return "_本次运行没有完整平仓交易，无盈亏分解。_"
    lines = [f"- 已实现净盈亏合计：**{bd['total_net_pnl']:+.2f} USDT**"
             f"（{bd['trade_count']} 笔完整平仓交易）", ""]
    for key, label, cap in (("by_month", "按 UTC 月", 24),
                            ("by_week", "按 ISO 周", 24),
                            ("by_day", "按 UTC 日（最近 30 天）", 30),
                            ("by_direction", "按多空方向", 10),
                            ("by_symbol", "按标的", 20)):
        rows = bd[key]
        lines.append(f"**{label}**\n")
        lines.append("| 分组 | 笔数 | 净盈亏 (USDT) | 手续费 | 盈 / 亏 |")
        lines.append("|---|---|---|---|---|")
        for group, v in list(sorted(rows.items()))[-cap:]:
            lines.append(f"| {group} | {v['trade_count']} | {v['net_pnl']:+.2f} | "
                         f"{v['fees']:.2f} | {v['wins']} / {v['losses']} |")
        lines.append("")
    return "\n".join(lines)


def _markdown(result: RunResult, research: Dict[str, Any]) -> str:
    m, meta = result.metrics, result.meta
    lines = [
        f"# 量化回测报告 — {meta.get('mode', '').upper()}",
        "",
        f"- 生成时间（UTC）：{meta.get('generated_at')}",
        f"- 配置哈希：`{meta.get('config_hash')}`",
        f"- 标的 / 周期：{', '.join(meta.get('symbols', []))} · {meta.get('interval')}",
        f"- 策略：`{meta.get('strategy', {}).get('name')}` · 参数 `{json.dumps(meta.get('strategy', {}).get('params', {}), ensure_ascii=False)}`",
        f"- 数据来源：`{meta.get('data_source')}`",
        f"- 时间范围：{meta.get('start_utc')} ~ {meta.get('end_utc')}（北京时间 {meta.get('start_beijing')} ~ {meta.get('end_beijing')}）",
        f"- 撮合保真度：`{meta.get('fidelity')}` — {meta.get('fidelity_note')}",
        "",
        _warning_block(meta),
        "## 一、核心绩效",
        "",
        _metric_table(m),
        "",
        "## 二、假设与口径",
        "",
        f"- 起始资金：{result.equity_curve[0].equity if result.equity_curve else '—'} USDT（配置值）",
        f"- 手续费 taker：{meta.get('cost_assumption', {}).get('fee_taker_bps')} bps（双边）；"
        f"滑点：{meta.get('cost_assumption', {}).get('slippage_bps')} bps，成交价钳制在当根 bar 的 high/low 内",
        f"- 成交价：{meta.get('cost_assumption', {}).get('fill_price')}（信号在 bar 收盘产生，下一根 bar 开盘成交）",
        f"- {meta.get('cost_assumption', {}).get('note')}",
        f"- 信号数：{len(result.signals)}；成交数：{len(result.fills)}；"
        f"完整平仓交易：{len(result.trades)}；因无未来 bar 而未成交的末根信号：{len(result.unfilled_signals)}",
        "",
        "## 三、交易明细（最近 20 笔）",
        "",
    ]
    if result.trades:
        lines.append("| # | 标的 | 方向 | 开仓(UTC) | 平仓(UTC) | 净盈亏 | 收益率 | 持仓bar |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for t in result.trades[-20:]:
            lines.append(f"| {t.trade_id} | {t.symbol} | {t.direction} | "
                         f"{ms_to_utc_iso(t.entry_ts)} | {ms_to_utc_iso(t.exit_ts)} | "
                         f"{t.net_pnl:+.2f} | {t.net_pnl_pct:+.2f}% | {t.holding_bars} |")
    else:
        lines.append("_本次运行没有产生完整平仓交易。_")
    lines += ["", "## 四、交易盈亏分解（F-20）", "",
              _breakdown_md(result.trades), "",
              "## 五、研究附录", "", _research_md(research), "",
              "## 六、数据来源与时点", "",
              f"- 数据来源：{meta.get('data_source')}；数据性质："
              f"{'合成数据（非真实行情）' if meta.get('data_is_synthetic') else '真实行情（用户 CSV / 公开只读端点）'}",
              f"- 数据时点：{meta.get('start_utc')} ~ {meta.get('end_utc')}（UTC）",
              f"- 手续费与滑点为配置假设，非交易所实际费率，需按实际情况重新校准。",
              "", "---", "", DISCLAIMER, ""]
    return "\n".join(lines)


def _line_svg(values: Sequence[float], color: str, width: int = 880,
              height: int = 240, area: bool = True) -> str:
    if not values:
        return '<p class="muted">无数据</p>'
    lo, hi = min(values), max(values)
    rng = (hi - lo) or 1.0
    pad_x, pad_y = 46, 22
    n = len(values)
    pts = []
    for i, v in enumerate(values):
        x = pad_x + (width - 2 * pad_x) * (i / max(1, n - 1))
        y = height - pad_y - (v - lo) / rng * (height - 2 * pad_y)
        pts.append((x, y))
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    fill = (f'<polygon points="{pad_x},{height - pad_y} {poly} {width - pad_x},{height - pad_y}" '
            f'fill="{color}" opacity="0.10"/>') if area else ""
    grid = []
    for j in range(5):
        y = pad_y + (height - 2 * pad_y) * j / 4
        val = hi - rng * j / 4
        grid.append(f'<line x1="{pad_x}" y1="{y:.1f}" x2="{width - pad_x}" y2="{y:.1f}" '
                    f'stroke="#e5e7eb" stroke-width="1"/>')
        grid.append(f'<text x="4" y="{y + 4:.1f}" font-size="10" fill="#6b7280">{val:,.2f}</text>')
    return (f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" '
            f'role="img" aria-label="chart">{"".join(grid)}{fill}'
            f'<polyline points="{poly}" fill="none" stroke="{color}" stroke-width="2" '
            f'stroke-linejoin="round"/></svg>')


def _html(result: RunResult, research: Dict[str, Any]) -> str:
    m, meta = result.metrics, result.meta
    eq = [p.equity for p in result.equity_curve]
    dd = [p.drawdown * 100 for p in result.equity_curve]
    warn = ""
    if meta.get("data_is_synthetic"):
        warn = ('<div class="warn">⚠️ <b>数据警示：本报告使用合成数据（synthetic）</b>，'
                '由内置生成器产生，不是 BTC/ETH 真实历史行情，结果仅用于验证系统功能，'
                '不得用于任何投资判断。</div>')
    cards = "".join(
        f'<div class="card"><div class="k">{html.escape(label)}</div>'
        f'<div class="v">{_fmt(m.get(key), kind)}</div></div>'
        for key, label, kind in _METRIC_LABELS[:10]
    )
    trade_rows = "".join(
        f"<tr><td>{t.trade_id}</td><td>{t.symbol}</td><td>{t.direction}</td>"
        f"<td>{ms_to_utc_iso(t.entry_ts)}</td><td>{ms_to_utc_iso(t.exit_ts)}</td>"
        f"<td>{t.net_pnl:+.2f}</td><td>{t.net_pnl_pct:+.2f}%</td><td>{t.holding_bars}</td></tr>"
        for t in result.trades[-20:]
    ) or '<tr><td colspan="8" class="muted">无完整平仓交易</td></tr>'
    research_html = ""
    if research:
        research_html = ("<h2>研究附录</h2><pre>"
                         + html.escape(json.dumps(research, ensure_ascii=False, indent=2,
                                                  default=str)[:20000]) + "</pre>")
    breakdown_html = ("<h2>六、交易盈亏分解（F-20）</h2><pre>"
                      + html.escape(json.dumps(trade_breakdown(result.trades),
                                               ensure_ascii=False, indent=2)[:12000])
                      + "</pre>")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>量化回测报告 — {html.escape(str(meta.get('mode','')).upper())}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
background:#f7f8fa;color:#1f2937;margin:0;padding:32px;line-height:1.65}}
.wrap{{max-width:1040px;margin:auto;background:#fff;border:1px solid #e5e7eb;
border-radius:12px;padding:32px 36px;box-shadow:0 2px 12px rgba(0,0,0,.04)}}
h1{{font-size:26px;margin:0 0 6px}} h2{{font-size:18px;margin-top:32px;
border-left:4px solid #2563eb;padding-left:10px}}
.meta{{color:#6b7280;font-size:13px;margin-bottom:18px}}
.warn{{background:#fef2f2;border:1px solid #fecaca;color:#991b1b;
padding:12px 16px;border-radius:8px;margin:16px 0;font-size:14px}}
.grid{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:18px 0}}
.card{{background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;padding:12px}}
.k{{font-size:12px;color:#6b7280}} .v{{font-size:19px;font-weight:600;margin-top:4px}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin:10px 0}}
th,td{{border:1px solid #e5e7eb;padding:7px 9px;text-align:left}}
th{{background:#f3f4f6}} .muted{{color:#9ca3af}}
pre{{background:#f9fafb;border:1px solid #e5e7eb;padding:14px;overflow:auto;
font-size:12px;border-radius:8px}}
.foot{{margin-top:30px;padding-top:16px;border-top:1px solid #e5e7eb;
color:#6b7280;font-size:13px}}
</style></head><body><div class="wrap">
<h1>量化回测报告 — {html.escape(str(meta.get('mode','')).upper())}</h1>
<div class="meta">生成 {html.escape(str(meta.get('generated_at')))} · 配置哈希
<code>{html.escape(str(meta.get('config_hash')))}</code> · 标的
{html.escape(', '.join(meta.get('symbols', [])))} · 周期 {html.escape(str(meta.get('interval')))}
· 策略 <code>{html.escape(str(meta.get('strategy', {}).get('name')))}</code></div>
{warn}
<h2>一、核心绩效</h2><div class="grid">{cards}</div>
<h2>二、权益曲线</h2>{_line_svg(eq, '#2563eb')}
<h2>三、回撤曲线 (%)</h2>{_line_svg(dd, '#dc2626')}
<h2>四、假设与口径</h2>
<p>数据来源：<code>{html.escape(str(meta.get('data_source')))}</code>，时点
{html.escape(str(meta.get('start_utc')))} ~ {html.escape(str(meta.get('end_utc')))} (UTC)。<br>
撮合：<code>{html.escape(str(meta.get('fill_model')))}</code>，保真度
<code>{html.escape(str(meta.get('fidelity')))}</code> — {html.escape(str(meta.get('fidelity_note')))}<br>
成本：taker {html.escape(str(meta.get('cost_assumption', {}).get('fee_taker_bps')))} bps 双边、
滑点 {html.escape(str(meta.get('cost_assumption', {}).get('slippage_bps')))} bps（钳制于当根 bar 高低价内）。
{html.escape(str(meta.get('cost_assumption', {}).get('note')))}</p>
<h2>五、交易明细（最近 20 笔）</h2>
<table><tr><th>#</th><th>标的</th><th>方向</th><th>开仓(UTC)</th><th>平仓(UTC)</th>
<th>净盈亏</th><th>收益率</th><th>持仓bar</th></tr>{trade_rows}</table>
{breakdown_html}
{research_html}
<div class="foot"><p><b>免责声明</b>：以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。
市场有风险，投资需谨慎。任何投资决策应结合个人风险承受能力、资金状况和投资目标独立判断，
必要时咨询持牌专业机构。过往表现不预示未来收益。</p></div>
</div></body></html>"""
