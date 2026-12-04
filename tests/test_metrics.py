"""Performance metrics tests (F-05 / AC-05): full metric set + independent recompute."""
from __future__ import annotations

import unittest

from quantbt.core.models import EquityPoint, LONG, Trade
from quantbt.metrics import compute_metrics, recompute_net_pnl
from quantbt.strategy.base import Strategy
from quantbt.engine.backtest import BacktestEngine
from quantbt.core.models import Bar
from tests.helpers import fixed_bars
from tests.test_engine import make_cfg

METRIC_KEYS = {
    "total_return", "annual_return", "volatility", "sharpe", "sortino",
    "max_drawdown", "calmar", "win_rate", "profit_factor", "trade_count",
    "total_fees", "avg_holding_bars", "exposure_ratio", "final_equity", "bars",
}


def curve(equities, drawdowns=None):
    dd = drawdowns or [0.0] * len(equities)
    return [EquityPoint(ts=i, cash=0.0, holdings_value=0.0,
                        equity=e, drawdown=d)
            for i, (e, d) in enumerate(zip(equities, dd))]


def trade(net, fee, gross=None, bars=3):
    g = net + fee if gross is None else gross
    return Trade(trade_id="T", symbol="BTC/USDT", direction=LONG,
                 entry_ts=0, exit_ts=bars, entry_price=100.0, exit_price=100.0,
                 qty=1.0, gross_pnl=g, fees=fee, net_pnl=net,
                 net_pnl_pct=net, holding_bars=bars)


class OneRoundTrip(Strategy):
    """One full entry/exit so the end-of-run position is flat."""

    name = "one_round_trip"
    default_params = {}
    warmup_bars = 1

    def _setup(self) -> None:
        pass

    def _update(self, bar: Bar) -> None:
        pass

    def _signal(self, view):
        bar = view.last()
        return (self._long(bar, 0.8, "entry") if self._n == 2
                else self._flat(bar, "exit"))


class TestMetrics(unittest.TestCase):
    def test_full_metric_set_present(self):
        m = compute_metrics(curve([100, 110, 105]), [trade(10, 1)], 100.0, 35040.0)
        self.assertEqual(set(m), METRIC_KEYS)

    def test_total_return_and_final_equity(self):
        m = compute_metrics(curve([100, 110, 121]), [], 100.0, 35040.0)
        self.assertAlmostEqual(m["total_return"], 0.21, places=6)
        self.assertAlmostEqual(m["final_equity"], 121.0, places=6)
        self.assertEqual(m["bars"], 3)

    def test_max_drawdown_and_calmar(self):
        m = compute_metrics(curve([100, 120, 90], [0.0, 0.0, -0.25]),
                            [], 100.0, 35040.0)
        self.assertAlmostEqual(m["max_drawdown"], 0.25, places=6)
        self.assertAlmostEqual(m["calmar"], m["annual_return"] / 0.25, places=5)

    def test_trade_statistics_recomputable(self):
        trades = [trade(100, 2), trade(-50, 2), trade(200, 2, bars=5)]
        m = compute_metrics(curve([100, 110]), trades, 100.0, 35040.0, exposure_ratio=0.5)
        self.assertEqual(m["trade_count"], 3)
        self.assertAlmostEqual(m["win_rate"], 2 / 3, places=5)
        self.assertAlmostEqual(m["profit_factor"], 300 / 50, places=5)
        self.assertAlmostEqual(m["total_fees"], 6.0, places=6)
        self.assertAlmostEqual(m["avg_holding_bars"], (3 + 3 + 5) / 3, places=2)
        self.assertAlmostEqual(m["exposure_ratio"], 0.5, places=6)

    def test_net_pnl_identity(self):
        trades = [trade(100, 2), trade(-50, 3), trade(200, 1)]
        self.assertAlmostEqual(recompute_net_pnl(trades), 0.0, places=6)

    def test_empty_curve_returns_neutral_metrics(self):
        m = compute_metrics([], [], 10000.0, 35040.0)
        self.assertEqual(set(m), METRIC_KEYS)
        self.assertEqual(m["trade_count"], 0)
        self.assertAlmostEqual(m["final_equity"], 10000.0)
        self.assertAlmostEqual(m["total_return"], 0.0)

    def test_sharpe_and_sortino_finite(self):
        eqs = [100.0]
        for i in range(1, 200):
            eqs.append(eqs[-1] * (1.0 + (0.001 if i % 3 else -0.0008)))
        m = compute_metrics(curve(eqs), [], 100.0, 35040.0)
        self.assertTrue(abs(m["sharpe"]) < 1e6)
        self.assertTrue(abs(m["sortino"]) < 1e6)
        self.assertGreaterEqual(m["volatility"], 0.0)

    def test_backtest_equity_recomputes_from_trade_list(self):
        bars = fixed_bars([100.0 + (i % 7) for i in range(30)])
        cfg = make_cfg(["BTC/USDT"])
        res = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars},
                             strategy_factory=lambda s: OneRoundTrip()).run()
        self.assertGreater(len(res.trades), 0)
        initial = cfg["cost"]["initial_cash"]
        recomputed = initial + sum(t.net_pnl for t in res.trades)
        self.assertAlmostEqual(res.metrics["final_equity"], recomputed, places=4)
        self.assertAlmostEqual(recompute_net_pnl(res.trades), 0.0, places=6)
        self.assertEqual(res.metrics["trade_count"], len(res.trades))


if __name__ == "__main__":
    unittest.main()
