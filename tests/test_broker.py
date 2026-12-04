"""Broker / fill / cost tests."""
from __future__ import annotations

import unittest

from quantbt.core.models import FLAT, LONG, BUY, SELL, Order, Signal
from quantbt.engine.broker import SimBroker
from quantbt.engine.handlers import BarFillHandler, CostModel
from tests.helpers import STEP_MS, fixed_bars


def setup(**kw):
    cost = CostModel(initial_cash=kw.pop("initial_cash", 10_000.0), **kw)
    return cost, SimBroker(cost), BarFillHandler(cost)


class TestFills(unittest.TestCase):
    def test_buy_reduces_cash_by_notional_plus_fee(self):
        cost, broker, handler = setup()
        bar = fixed_bars([100.0])[0]
        fill = handler.execute(Order("O1", bar.open_time, "BTC/USDT", BUY, 1.0), bar, broker)
        self.assertIsNotNone(fill)
        self.assertAlmostEqual(fill.price, 100.05, places=6)
        self.assertAlmostEqual(broker.cash, 10_000.0 - fill.notional - fill.fee, places=6)

    def test_sell_realizes_round_trip_pnl(self):
        cost, broker, handler = setup()
        b1, b2 = fixed_bars([100.0, 110.0])
        handler.execute(Order("O1", b1.open_time, "BTC/USDT", BUY, 1.0), b1, broker)
        handler.execute(Order("O2", b2.open_time, "BTC/USDT", SELL, 1.0), b2, broker)
        self.assertEqual(len(broker.trades), 1)
        self.assertGreater(broker.trades[0].gross_pnl, 0.0)
        self.assertAlmostEqual(broker.position_qty("BTC/USDT"), 0.0)

    def test_fee_charged_on_both_sides(self):
        cost, broker, handler = setup()
        b1, b2 = fixed_bars([100.0, 100.0])
        handler.execute(Order("O1", b1.open_time, "BTC/USDT", BUY, 1.0), b1, broker)
        handler.execute(Order("O2", b2.open_time, "BTC/USDT", SELL, 1.0), b2, broker)
        self.assertEqual(len(broker.fills), 2)
        self.assertTrue(all(f.fee > 0 for f in broker.fills))
        self.assertGreater(broker.trades[0].fees, broker.fills[0].fee)

    def test_slippage_clamped_inside_bar(self):
        cost, broker, handler = setup(slippage_bps=100_000.0)
        bar = fixed_bars([100.0])[0]
        fill = handler.execute(Order("O1", bar.open_time, "BTC/USDT", BUY, 1.0), bar, broker)
        self.assertEqual(fill.price, bar.h)
        self.assertLessEqual(fill.price, bar.h)
        self.assertGreaterEqual(fill.price, bar.l)

    def test_sell_slippage_clamped_to_low(self):
        cost, broker, handler = setup(slippage_bps=100_000.0)
        b1, b2 = fixed_bars([100.0, 100.0])
        handler.execute(Order("O1", b1.open_time, "BTC/USDT", BUY, 1.0), b1, broker)
        fill = handler.execute(Order("O2", b2.open_time, "BTC/USDT", SELL, 1.0), b2, broker)
        self.assertEqual(fill.price, b2.l)

    def test_insufficient_cash_rejects_order(self):
        cost, broker, handler = setup(initial_cash=10.0)
        bar = fixed_bars([100.0])[0]
        self.assertIsNone(handler.execute(
            Order("O1", bar.open_time, "BTC/USDT", BUY, 1.0), bar, broker))
        self.assertEqual(len(broker.fills), 0)

    def test_below_min_notional_rejects(self):
        cost, broker, handler = setup(min_notional=1000.0)
        bar = fixed_bars([100.0])[0]
        self.assertIsNone(handler.execute(
            Order("O1", bar.open_time, "BTC/USDT", BUY, 1.0), bar, broker))

    def test_short_disabled_rejects_naked_sell(self):
        cost, broker, handler = setup()
        bar = fixed_bars([100.0])[0]
        self.assertIsNone(handler.execute(
            Order("O1", bar.open_time, "BTC/USDT", SELL, 1.0), bar, broker))

    def test_equity_identity(self):
        cost, broker, handler = setup()
        bar = fixed_bars([100.0])[0]
        handler.execute(Order("O1", bar.open_time, "BTC/USDT", BUY, 1.0), bar, broker)
        p = broker.mark(bar.emit_ts, {"BTC/USDT": bar.c})
        self.assertAlmostEqual(p.equity, p.cash + p.holdings_value, places=6)

    def test_make_order_noop_when_already_flat(self):
        cost, broker, handler = setup()
        bar = fixed_bars([100.0])[0]
        sig = Signal(ts=bar.emit_ts, symbol="BTC/USDT", direction=FLAT)
        self.assertIsNone(broker.make_order(sig, bar.c, 10_000.0))

    def test_make_order_respects_max_weight(self):
        cost, broker, handler = setup(max_position_weight=0.5)
        bar = fixed_bars([100.0])[0]
        sig = Signal(ts=bar.emit_ts, symbol="BTC/USDT", direction=LONG,
                     target_weight=0.99)
        order = broker.make_order(sig, bar.c, 10_000.0)
        self.assertAlmostEqual(order.qty * bar.c, 5_000.0, places=4)

    def test_holding_bars_non_negative(self):
        cost, broker, handler = setup()
        b1, b2 = fixed_bars([100.0, 110.0])
        broker.bar_index = 3
        handler.execute(Order("O1", b1.open_time, "BTC/USDT", BUY, 1.0), b1, broker)
        broker.bar_index = 9
        handler.execute(Order("O2", b2.open_time, "BTC/USDT", SELL, 1.0), b2, broker)
        self.assertEqual(broker.trades[0].holding_bars, 6)

    def test_cost_scaled_for_stress(self):
        cost = CostModel(fee_taker_bps=10, slippage_bps=5)
        self.assertEqual(cost.scaled(2.0).fee_taker_bps, 20.0)
        self.assertEqual(cost.scaled(2.0).slippage_bps, 10.0)
        self.assertEqual(cost.fee_taker_bps, 10.0)


if __name__ == "__main__":
    unittest.main()
