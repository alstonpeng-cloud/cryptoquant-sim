"""Engine tests: event loop, determinism, next-open fill, anti-lookahead (F-02/F-04/F-06)."""
from __future__ import annotations

import time
import unittest

from quantbt.core.config import load_config
from quantbt.core.models import Bar
from quantbt.data.base import BarView, VisibilityError
from quantbt.engine.backtest import BacktestEngine
from quantbt.engine.loop import build_timeline
from quantbt.strategy import STRATEGIES
from quantbt.strategy.base import Strategy
from tests.helpers import STEP_MS, fixed_bars, make_bars, signal_keys


class ScriptedStrategy(Strategy):
    """One LONG on visible bar 2, then FLAT — an exact two-fill probe."""

    name = "scripted"
    default_params = {}
    warmup_bars = 2

    def _setup(self) -> None:
        pass

    def _update(self, bar: Bar) -> None:
        pass

    def _signal(self, view):
        bar = view.last()
        if self._n == 2:
            return self._long(bar, 0.9, "scripted long")
        return self._flat(bar, "scripted flat")


class AlternateStrategy(Strategy):
    """Alternates LONG/FLAT so the final bar is guaranteed to queue an order."""

    name = "alternate"
    default_params = {}
    warmup_bars = 0

    def _setup(self) -> None:
        pass

    def _update(self, bar: Bar) -> None:
        pass

    def _signal(self, view):
        bar = view.last()
        if self._n % 2:
            return self._long(bar, 0.5, "alternate long")
        return self._flat(bar, "alternate flat")


def make_cfg(symbols, name="ema_trend", params=None):
    return load_config(overrides={
        "run": {"symbols": list(symbols), "start": None, "end": None},
        "strategy": {"name": name,
                     "params": dict(params if params is not None
                                    else STRATEGIES[name].default_params)},
    })


def run_bt(series, factory=None, cfg=None, **kw):
    return BacktestEngine(cfg or make_cfg(series), bars_by_symbol=series,
                          strategy_factory=factory, **kw).run()


class TestNextOpenFill(unittest.TestCase):
    def setUp(self):
        self.bars = fixed_bars([100.0 + i for i in range(12)])
        self.series = {"BTC/USDT": self.bars}

    def test_signal_is_emitted_at_bar_close(self):
        res = run_bt(self.series, lambda s: ScriptedStrategy())
        longs = [s for s in res.signals if s.direction == "LONG"]
        self.assertTrue(longs)
        self.assertEqual(longs[0].ts, self.bars[1].emit_ts)
        self.assertEqual(longs[0].ts, self.bars[1].close_time)

    def test_order_fills_on_next_bar_open_only(self):
        res = run_bt(self.series, lambda s: ScriptedStrategy())
        self.assertEqual(len(res.fills), 2)
        first, second = res.fills
        # LONG signal on bar 1 -> BUY on bar 2 open
        self.assertEqual(first.ts, self.bars[2].open_time)
        self.assertEqual(first.ref_price, self.bars[2].o)
        self.assertGreater(first.ts, self.bars[1].emit_ts)
        # FLAT signal on bar 2 -> SELL on bar 3 open
        self.assertEqual(second.ts, self.bars[3].open_time)
        self.assertEqual(second.ref_price, self.bars[3].o)

    def test_every_fill_is_on_the_open_after_its_own_signal(self):
        res = run_bt(self.series, lambda s: ScriptedStrategy())
        orders = {o["id"]: o for o in res.extra["orders"]}
        self.assertEqual(len(orders), len(res.fills))
        by_ts = {b.open_time: b for b in self.bars}
        for f in res.fills:
            src = orders[f.order_id]
            # emit_ts = open_time + interval - 1, so next open is exactly +1 ms
            self.assertEqual(f.ts, src["ts"] + 1)
            self.assertGreater(f.ts, src["ts"])
            self.assertEqual(f.ref_price, by_ts[f.ts].o)
            self.assertEqual(src["reason"], res.signals[
                next(i for i, s in enumerate(res.signals) if s.ts == src["ts"])].reason)

    def test_real_strategy_fills_also_obey_next_open(self):
        bars = make_bars(600, seed=9, trend=0.0004, vol=0.007)
        res = run_bt({"BTC/USDT": bars})
        orders = {o["id"]: o for o in res.extra["orders"]}
        for f in res.fills:
            self.assertEqual(f.ts, orders[f.order_id]["ts"] + 1)

    def test_fill_price_never_outside_next_bar(self):
        res = run_bt(self.series, lambda s: ScriptedStrategy())
        by_ts = {b.open_time: b for b in self.bars}
        for f in res.fills:
            self.assertLessEqual(f.price, by_ts[f.ts].h)
            self.assertGreaterEqual(f.price, by_ts[f.ts].l)


class TestEngineInvariants(unittest.TestCase):
    def test_equity_identity_on_every_bar(self):
        bars = make_bars(400, seed=4, trend=0.0004, vol=0.007)
        res = run_bt({"BTC/USDT": bars})
        self.assertEqual(len(res.equity_curve), len(bars))
        for p in res.equity_curve:
            self.assertAlmostEqual(p.equity, p.cash + p.holdings_value, places=6)

    def test_two_runs_are_byte_identical(self):
        bars = make_bars(400, seed=11, trend=0.0003, vol=0.008)
        a = run_bt({"BTC/USDT": bars})
        b = run_bt({"BTC/USDT": bars})
        self.assertEqual(signal_keys(a.signals), signal_keys(b.signals))
        self.assertEqual([f.to_dict() for f in a.fills], [f.to_dict() for f in b.fills])
        self.assertEqual([t.to_dict() for t in a.trades], [t.to_dict() for t in b.trades])
        self.assertEqual([p.to_dict() for p in a.equity_curve],
                         [p.to_dict() for p in b.equity_curve])

    def test_timeline_merges_symbols_in_chronological_order(self):
        a = make_bars(10, "BTC/USDT", seed=1)
        b = make_bars(6, "ETH/USDT", seed=2)
        tl = build_timeline({"BTC/USDT": a, "ETH/USDT": b})
        self.assertEqual(len(tl), 10)
        for i, (ts, bars_at_ts, views) in enumerate(tl):
            self.assertEqual(ts, a[i].open_time)
            self.assertEqual(views["BTC/USDT"].end, i + 1)
            self.assertEqual(views["BTC/USDT"].last(), a[i])
            if i < 6:
                self.assertEqual(views["ETH/USDT"].end, i + 1)
            else:
                self.assertNotIn("ETH/USDT", views)

    def test_two_symbol_run_produces_one_signal_per_symbol_per_step(self):
        a = make_bars(120, "BTC/USDT", seed=1)
        b = make_bars(120, "ETH/USDT", seed=2)
        res = run_bt({"BTC/USDT": a, "ETH/USDT": b})
        self.assertEqual(len(res.signals), 240)
        self.assertEqual(len(res.equity_curve), 120)
        self.assertEqual({s.symbol for s in res.signals}, {"BTC/USDT", "ETH/USDT"})

    def test_performance_smoke_20k_bars(self):
        bars = make_bars(20_000, seed=8, trend=0.0002, vol=0.004)
        t0 = time.perf_counter()
        res = run_bt({"BTC/USDT": bars})
        elapsed = time.perf_counter() - t0
        self.assertEqual(len(res.equity_curve), 20_000)
        self.assertLess(elapsed, 15.0, f"20k bars took {elapsed:.1f}s")


class TestLookahead(unittest.TestCase):
    def test_bar_view_physically_blocks_future(self):
        bars = make_bars(10)
        view = BarView(bars, 3)
        self.assertEqual(len(view), 3)
        self.assertEqual(view.last(), bars[2])
        self.assertEqual(view[-1], bars[2])
        self.assertEqual(len(view[0:99]), 3)
        self.assertEqual(len(view.closes()), 3)
        with self.assertRaises(VisibilityError):
            _ = view[3]
        with self.assertRaises(VisibilityError):
            _ = view[50]
        with self.assertRaises(VisibilityError):
            _ = BarView(bars, 0).last()

    def test_truncate_replay_signal_prefix_identical(self):
        bars = make_bars(400, seed=6, trend=0.0004, vol=0.008)
        cfg = make_cfg(["BTC/USDT"])
        full = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars}).run()
        cut = 220
        truncated = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars[:cut]}).run()
        keys = signal_keys(full.signals)
        cut_ts = signal_keys(truncated.signals)[-1][0]
        self.assertEqual([k for k in keys if k[0] <= cut_ts],
                         signal_keys(truncated.signals))

    def test_future_data_tampering_does_not_change_past_signals(self):
        bars = make_bars(300, seed=5, trend=0.0005, vol=0.008)
        tampered = list(bars)
        cut = 150
        for i in range(cut, len(tampered)):
            d = tampered[i].to_dict()
            for k in ("o", "h", "l", "c"):
                d[k] = d[k] * 1.7
            tampered[i] = Bar(**d)
        self.assertNotEqual(tampered[cut].c, bars[cut].c)  # probe really changed the future
        cfg = make_cfg(["BTC/USDT"])
        original = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars}).run()
        poisoned = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": tampered}).run()
        boundary = bars[cut - 1].emit_ts
        self.assertEqual([k for k in signal_keys(original.signals) if k[0] <= boundary],
                         [k for k in signal_keys(poisoned.signals) if k[0] <= boundary])

    def test_warmup_period_has_no_fills(self):
        bars = fixed_bars([100.0 + i for i in range(14)])
        res = run_bt({"BTC/USDT": bars}, lambda s: ScriptedStrategy())
        warmup = ScriptedStrategy().warmup_bars
        self.assertGreater(warmup, 0)
        self.assertTrue(all(f.ts >= bars[warmup].open_time for f in res.fills))

    def test_last_bar_signal_is_discarded_unfilled(self):
        bars = fixed_bars([100.0 + i for i in range(11)])  # odd -> last signal LONG
        res = run_bt({"BTC/USDT": bars}, lambda s: AlternateStrategy())
        last = bars[-1]
        self.assertTrue(res.unfilled_signals, "last bar must queue an unfilled order")
        self.assertTrue(all(s.ts == last.emit_ts for s in res.unfilled_signals))
        self.assertTrue(all(f.ts <= last.open_time for f in res.fills))
        self.assertEqual(res.extra["broker_snapshot"]["fills"], len(res.fills))


if __name__ == "__main__":
    unittest.main()
