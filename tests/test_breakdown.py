"""F-20 trade PnL decomposition tests."""
from __future__ import annotations

import unittest

from quantbt.core.models import LONG, SHORT, Trade
from quantbt.metrics import trade_breakdown
from quantbt.report import _breakdown_md

DAY_MS = 86_400_000


def t(exit_ts, net, symbol="BTC/USDT", direction=LONG, fee=1.0):
    return Trade(trade_id="T", symbol=symbol, direction=direction,
                 entry_ts=exit_ts - DAY_MS, exit_ts=exit_ts,
                 entry_price=100.0, exit_price=100.0, qty=1.0,
                 gross_pnl=net + fee, fees=fee, net_pnl=net,
                 net_pnl_pct=net, holding_bars=4)


BASE = 1_704_067_200_000  # 2024-01-01T00:00:00Z


class TestBreakdown(unittest.TestCase):
    def test_bucket_sums_equal_total(self):
        trades = [t(BASE, 10.0), t(BASE + DAY_MS, -5.0),
                  t(BASE + 40 * DAY_MS, 20.0, "ETH/USDT")]
        bd = trade_breakdown(trades)
        for key in ("by_day", "by_week", "by_month", "by_direction", "by_symbol"):
            self.assertAlmostEqual(sum(v["net_pnl"] for v in bd[key].values()),
                                   bd["total_net_pnl"], places=4)
        self.assertEqual(bd["trade_count"], 3)
        self.assertAlmostEqual(bd["total_net_pnl"], 25.0)

    def test_grouping_by_symbol_direction_and_period(self):
        trades = [t(BASE, 10.0), t(BASE + DAY_MS, -5.0, "ETH/USDT", SHORT),
                  t(BASE + 40 * DAY_MS, 20.0)]
        bd = trade_breakdown(trades)
        self.assertEqual(set(bd["by_symbol"]), {"BTC/USDT", "ETH/USDT"})
        self.assertEqual(set(bd["by_direction"]), {LONG, SHORT})
        self.assertEqual(len(bd["by_month"]), 2)
        self.assertEqual(bd["by_symbol"]["BTC/USDT"]["trade_count"], 2)
        self.assertEqual(bd["by_direction"][SHORT]["wins"], 0)
        self.assertEqual(bd["by_direction"][SHORT]["losses"], 1)

    def test_win_loss_and_fee_aggregation(self):
        trades = [t(BASE, 10.0, fee=2.0), t(BASE, -3.0, fee=2.0)]
        bd = trade_breakdown(trades)
        day = next(iter(bd["by_day"].values()))
        self.assertEqual(day["wins"], 1)
        self.assertEqual(day["losses"], 1)
        self.assertAlmostEqual(day["fees"], 4.0)
        self.assertAlmostEqual(day["net_pnl"], 7.0)

    def test_empty_trades(self):
        bd = trade_breakdown([])
        self.assertEqual(bd["trade_count"], 0)
        self.assertAlmostEqual(bd["total_net_pnl"], 0.0)
        self.assertIn("没有完整平仓交易", _breakdown_md([]))

    def test_markdown_section_lists_all_dimensions(self):
        md = _breakdown_md([t(BASE, 10.0), t(BASE + 5 * DAY_MS, -2.0, "ETH/USDT")])
        for label in ("按 UTC 月", "按 ISO 周", "按 UTC 日", "按多空方向", "按标的"):
            self.assertIn(label, md)
        self.assertIn("BTC/USDT", md)


if __name__ == "__main__":
    unittest.main()
