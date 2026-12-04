"""Performance metrics. Pure standard library, independently recomputable."""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

from .core.models import EquityPoint, Trade
from .core.utils import safe_div


def compute_metrics(
    equity_curve: Sequence[EquityPoint],
    trades: Sequence[Trade],
    initial_cash: float,
    periods_per_year: float,
    exposure_ratio: float = 0.0,
) -> Dict[str, Any]:
    """Return the full PRD F-05 metric set."""
    empty = {
        "total_return": 0.0, "annual_return": 0.0, "volatility": 0.0,
        "sharpe": 0.0, "sortino": 0.0, "max_drawdown": 0.0, "calmar": 0.0,
        "win_rate": 0.0, "profit_factor": 0.0, "trade_count": 0,
        "total_fees": 0.0, "avg_holding_bars": 0.0, "exposure_ratio": 0.0,
        "final_equity": float(initial_cash), "bars": 0,
    }
    if not equity_curve:
        return empty
    eqs = [p.equity for p in equity_curve]
    final = eqs[-1]
    n = len(eqs)
    rets = [safe_div(eqs[i], eqs[i - 1], 1.0) - 1.0 for i in range(1, n)]
    total_return = safe_div(final, initial_cash, 1.0) - 1.0
    years = safe_div(n, periods_per_year, 0.0)
    if years > 0 and final > 0 and initial_cash > 0:
        # Log-space annualisation: a very short sample (e.g. 3 bars) would make
        # (final/initial) ** (1/years) overflow. Cap the exponent at 20 so the
        # reported number stays finite; such extrapolation is not meaningful
        # anyway and is flagged by the report's sample-size note.
        log_growth = math.log(final / initial_cash) / years
        annual_return = math.exp(min(log_growth, 20.0)) - 1.0
    else:
        annual_return = 0.0
    vol = (statistics.pstdev(rets) * math.sqrt(periods_per_year)) if len(rets) > 1 else 0.0
    mean_r = statistics.fmean(rets) if rets else 0.0
    std_r = statistics.pstdev(rets) if len(rets) > 1 else 0.0
    sharpe = safe_div(mean_r, std_r) * math.sqrt(periods_per_year)
    downside = [min(r, 0.0) for r in rets]
    dd_dev = math.sqrt(sum(x * x for x in downside) / len(downside)) if downside else 0.0
    sortino = safe_div(mean_r, dd_dev) * math.sqrt(periods_per_year)
    max_dd = max((abs(p.drawdown) for p in equity_curve), default=0.0)
    calmar = safe_div(annual_return, max_dd)

    wins = [t.net_pnl for t in trades if t.net_pnl > 0]
    losses = [t.net_pnl for t in trades if t.net_pnl < 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    pf = safe_div(gross_win, gross_loss) if gross_loss > 0 else (float("inf") if wins else 0.0)
    if pf == float("inf"):
        pf = 999.0  # keep JSON finite
    return {
        "total_return": round(total_return, 8),
        "annual_return": round(annual_return, 8),
        "volatility": round(vol, 8),
        "sharpe": round(sharpe, 6),
        "sortino": round(sortino, 6),
        "max_drawdown": round(max_dd, 8),
        "calmar": round(calmar, 6),
        "win_rate": round(safe_div(len(wins), len(trades)), 6) if trades else 0.0,
        "profit_factor": round(pf, 6),
        "trade_count": len(trades),
        "total_fees": round(sum(t.fees for t in trades), 6),
        "avg_holding_bars": round(statistics.fmean([t.holding_bars for t in trades]), 2) if trades else 0.0,
        "exposure_ratio": round(exposure_ratio, 6),
        "final_equity": round(final, 6),
        "bars": n,
    }


def recompute_net_pnl(trades: Sequence[Trade]) -> float:
    """Independent cross-check: sum of net PnL plus fees equals sum of gross PnL."""
    return round(sum(t.net_pnl for t in trades) + sum(t.fees for t in trades)
                 - sum(t.gross_pnl for t in trades), 6)


def _aggregate(rows: Dict[str, List[Trade]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for key, group in sorted(rows.items()):
        out[key] = {
            "trade_count": len(group),
            "net_pnl": round(sum(t.net_pnl for t in group), 6),
            "gross_pnl": round(sum(t.gross_pnl for t in group), 6),
            "fees": round(sum(t.fees for t in group), 6),
            "wins": sum(1 for t in group if t.net_pnl > 0),
            "losses": sum(1 for t in group if t.net_pnl < 0),
        }
    return out


def trade_breakdown(trades: Sequence[Trade]) -> Dict[str, Any]:
    """Realised-PnL decomposition by UTC day/week/month, direction and symbol.

    PRD F-20. Buckets are keyed by the *exit* timestamp in UTC, so the sum of
    every bucket always equals total realised net PnL.
    """
    buckets: Dict[str, Dict[str, List[Trade]]] = {
        "by_day": {}, "by_week": {}, "by_month": {},
        "by_direction": {}, "by_symbol": {},
    }
    for t in trades:
        dt = datetime.fromtimestamp(t.exit_ts / 1000, tz=timezone.utc)
        iso = dt.isocalendar()
        keys = {
            "by_day": dt.strftime("%Y-%m-%d"),
            "by_week": f"{iso[0]}-W{iso[1]:02d}",
            "by_month": dt.strftime("%Y-%m"),
            "by_direction": t.direction,
            "by_symbol": t.symbol,
        }
        for name, key in keys.items():
            buckets[name].setdefault(key, []).append(t)
    out = {name: _aggregate(rows) for name, rows in buckets.items()}
    out["total_net_pnl"] = round(sum(t.net_pnl for t in trades), 6)
    out["trade_count"] = len(trades)
    return out
