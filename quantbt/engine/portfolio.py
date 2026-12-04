"""Multi-strategy portfolio (PRD F-18).

A ``PortfolioStrategy`` wraps several registered strategies and aggregates
their *target-position* signals by weighted mean or majority vote. Because it
inherits from the same ``Strategy`` base and observes the same clamped
``BarView``, it cannot introduce lookahead. ``run_portfolio`` additionally
reports the Pearson correlation of each component's equity returns.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Sequence, Tuple

from ..core.models import FLAT, LONG, SHORT, Bar, Signal
from ..data.base import BarView
from ..strategy import STRATEGIES, get_strategy
from ..strategy.base import Strategy, StrategyError
from .backtest import BacktestEngine

# (strategy_name, params, weight)
Spec = Tuple[str, Dict[str, Any], float]


class PortfolioStrategy(Strategy):
    """Weighted / voted combination of multiple 15m strategies."""

    name = "portfolio"
    default_params: Dict[str, Any] = {}
    warmup_bars = 0

    def __init__(self, specs: Sequence[Spec], rule: str = "mean") -> None:
        if not specs:
            raise StrategyError("portfolio: at least one component strategy is required")
        if rule not in ("mean", "vote"):
            raise StrategyError("portfolio: rule must be 'mean' or 'vote'")
        self.specs: List[Spec] = [(n, dict(p), float(w)) for n, p, w in specs]
        if any(w <= 0 for _, _, w in self.specs):
            raise StrategyError("portfolio: weights must be positive")
        self.rule = rule
        super().__init__({})

    def _setup(self) -> None:
        self.sub: List[Strategy] = [get_strategy(n, p) for n, p, _ in self.specs]
        self.warmup_bars = max(s.warmup_bars for s in self.sub)
        self._sub_signals: List[Signal] = []

    def _update(self, bar: Bar) -> None:
        # ``self._bars`` is owned by the base class and contains exactly the
        # bars visible so far, so re-wrapping it is still physically clamped.
        view = BarView(self._bars, self._n)
        self._sub_signals = [s.on_bar(view) for s in self.sub]

    def _signal(self, view: BarView) -> Signal:
        bar = view.last()
        sigs = self._sub_signals
        votes = {"LONG": 0.0, "SHORT": 0.0}
        for (_, _, w), s in zip(self.specs, sigs):
            if s.direction in votes:
                votes[s.direction] += w * max(s.target_weight, 0.0)
        total = sum(w for _, _, w in self.specs)
        if self.rule == "vote":
            long_n = sum(1 for s in sigs if s.direction == LONG)
            short_n = sum(1 for s in sigs if s.direction == SHORT)
            if long_n > short_n and long_n > 0:
                weight = sum(s.target_weight for s in sigs
                             if s.direction == LONG) / long_n
                return self._long(bar, weight, f"portfolio vote {long_n}/{len(sigs)} long")
            if short_n > long_n and short_n > 0:
                weight = sum(s.target_weight for s in sigs
                             if s.direction == SHORT) / short_n
                return self._short(bar, weight, f"portfolio vote {short_n}/{len(sigs)} short")
            return self._flat(bar, "portfolio vote: no majority")
        score = (votes[LONG] - votes[SHORT]) / total if total else 0.0
        if score >= 0.05:
            return self._long(bar, min(1.0, score),
                              f"portfolio weighted score {score:+.3f}")
        if score <= -0.05:
            return self._short(bar, min(1.0, -score),
                               f"portfolio weighted score {score:+.3f}")
        return self._flat(bar, f"portfolio weighted score {score:+.3f} -> flat")


def portfolio_factory(specs: Sequence[Spec], rule: str = "mean") -> Callable[[str], Strategy]:
    """Build a strategy factory understood by BacktestEngine."""
    def make(symbol: str) -> Strategy:
        return PortfolioStrategy(specs, rule)
    return make


def _returns(curve) -> List[float]:
    eq = [p.equity for p in curve]
    return [(eq[i] / eq[i - 1] - 1.0) if eq[i - 1] else 0.0
            for i in range(1, len(eq))]


def _pearson(a: Sequence[float], b: Sequence[float]) -> float:
    n = min(len(a), len(b))
    if n < 2:
        return 0.0
    x, y = list(a[:n]), list(b[:n])
    mx, my = sum(x) / n, sum(y) / n
    num = sum((u - mx) * (v - my) for u, v in zip(x, y))
    dx = math.sqrt(sum((u - mx) ** 2 for u in x))
    dy = math.sqrt(sum((v - my) ** 2 for v in y))
    return num / (dx * dy) if dx > 0 and dy > 0 else 0.0


def run_portfolio(cfg: Dict[str, Any], series: Dict[str, List[Bar]],
                  specs: Sequence[Spec], rule: str = "mean") -> Dict[str, Any]:
    """Run the combined portfolio plus each standalone component."""
    combined = BacktestEngine(cfg, bars_by_symbol=series,
                              strategy_factory=portfolio_factory(specs, rule)).run()
    components = []
    rets: Dict[str, List[float]] = {}
    for name, params, weight in specs:
        local = {**cfg, "strategy": {"name": name, "params": dict(params)}}
        res = BacktestEngine(local, bars_by_symbol=series).run()
        components.append({
            "name": name, "weight": weight, "metrics": res.metrics,
        })
        rets[name] = _returns(res.equity_curve)
    corr: Dict[str, float] = {}
    names = [c["name"] for c in components]
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            corr[f"{a}|{b}"] = round(_pearson(rets[a], rets[b]), 6)
    curve = combined.equity_curve
    stride = max(1, len(curve) // 400)
    sampled = [[p.ts, round(p.equity, 4)] for p in curve[::stride]]
    return {
        "rule": rule,
        "components": components,
        "combined_metrics": combined.metrics,
        "correlation": corr,
        "equity_curve_sampled": sampled,
        "note": "组合信号由各子策略目标仓位加权/投票产生；相关性为子策略权益收益的 Pearson 系数。",
    }


def default_specs(names: Sequence[str]) -> List[Spec]:
    """Equal-weight specs built from the registry's default parameters."""
    out: List[Spec] = []
    for name in names:
        if name not in STRATEGIES:
            raise StrategyError(f"unknown portfolio component {name!r}; "
                                f"available: {', '.join(sorted(STRATEGIES))}")
        out.append((name, dict(STRATEGIES[name].default_params), 1.0 / len(names)))
    return out
