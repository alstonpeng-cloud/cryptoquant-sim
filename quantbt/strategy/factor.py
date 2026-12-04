"""Composable factor strategy — pick factors, tune coefficients, backtest.

A factor is an incremental, lookahead-safe scorer in [-1, +1]. The strategy
combines the selected factors by weighted mean / majority vote / strongest
signal, then turns the composite score into a target position.

Every factor only consumes bars that have already been fed to it. Channel
factors deliberately read the PRIOR window before updating, so a breakout can
never be trivially true on the current bar.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..core.models import FLAT, LONG, SHORT, Bar, Signal
from ..data.base import BarView
from ..indicators import ADX, EMA, RSI, RollingWindow
from .base import Strategy, StrategyError


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------- factors
class _Factor:
    name = "base"
    label = ""
    defaults: Dict[str, Any] = {}

    def __init__(self, params: Optional[Dict[str, Any]] = None) -> None:
        self.p = dict(self.defaults)
        if params:
            unknown = set(params) - set(self.defaults)
            if unknown:
                raise StrategyError(f"factor {self.name}: unknown params {sorted(unknown)}")
            self.p.update(params)
        self.validate()
        self._n = 0
        self.value: Optional[float] = None
        self.gate: float = 1.0
        self.setup()

    def validate(self) -> None:
        for k, v in self.p.items():
            if isinstance(self.defaults[k], int) and not isinstance(v, int):
                raise StrategyError(f"factor {self.name}: {k} must be an int")
            if isinstance(self.defaults[k], (int, float)) and v <= 0:
                raise StrategyError(f"factor {self.name}: {k} must be positive")

    def setup(self) -> None:
        pass

    def update(self, bar: Bar) -> None:
        self._n += 1

    @property
    def warmup(self) -> int:
        return max(int(v) for v in self.p.values()
                   if isinstance(v, int) and not isinstance(v, bool)) + 2

    @property
    def score(self) -> Optional[float]:
        return self.value


class EmaTrendFactor(_Factor):
    name = "ema_trend"
    label = "EMA 趋势（快慢均线差）"
    defaults = {"fast": 12, "slow": 48, "scale_pct": 0.5}

    def validate(self) -> None:
        super().validate()
        if self.p["fast"] >= self.p["slow"]:
            raise StrategyError("factor ema_trend: require fast < slow")

    def setup(self) -> None:
        self._f, self._s = EMA(self.p["fast"]), EMA(self.p["slow"])

    def update(self, bar: Bar) -> None:
        super().update(bar)
        f, s = self._f.update(bar.c), self._s.update(bar.c)
        if f is not None and s is not None and bar.c > 0:
            norm = bar.c * self.p["scale_pct"] / 100.0
            self.value = _clamp((f - s) / norm) if norm > 0 else 0.0

    @property
    def warmup(self) -> int:
        return self.p["slow"] + 2


class RsiReversionFactor(_Factor):
    name = "rsi_reversion"
    label = "RSI 均值回归（超卖买 / 超买卖）"
    defaults = {"period": 14, "oversold": 32.0, "overbought": 68.0}

    def validate(self) -> None:
        super().validate()
        if not 0 < self.p["oversold"] < 50 < self.p["overbought"] < 100:
            raise StrategyError("factor rsi_reversion: need 0 < oversold < 50 < overbought < 100")

    def setup(self) -> None:
        self._rsi = RSI(self.p["period"])

    def update(self, bar: Bar) -> None:
        super().update(bar)
        v = self._rsi.update(bar.c)
        if v is None:
            return
        span = 50.0 - self.p["oversold"]
        self.value = _clamp((50.0 - v) / span)

    @property
    def warmup(self) -> int:
        return self.p["period"] + 3


class BollingerFactor(_Factor):
    name = "bollinger"
    label = "布林带位置（偏离均值反向）"
    defaults = {"period": 20, "k": 2.0}

    def setup(self) -> None:
        self._win = RollingWindow(self.p["period"])

    def update(self, bar: Bar) -> None:
        super().update(bar)
        self._win.update(bar.c)
        if not self._win.warmed:
            return
        s = self._win.std
        z = (bar.c - self._win.mean) / s if s > 1e-12 else 0.0
        self.value = _clamp(-z / self.p["k"])

    @property
    def warmup(self) -> int:
        return self.p["period"] + 2


class MomentumFactor(_Factor):
    name = "momentum"
    label = "ROC 动量（涨速）"
    defaults = {"period": 20, "scale_pct": 2.0}

    def setup(self) -> None:
        # Bounded price history for the ROC lookback (period + 1 closes).
        self._prices: List[float] = []

    def update(self, bar: Bar) -> None:
        super().update(bar)
        self._prices.append(bar.c)
        if len(self._prices) > self.p["period"] + 1:
            self._prices.pop(0)
        if len(self._prices) < self.p["period"] + 1:
            return
        old = self._prices[0]
        if old > 0:
            roc = (bar.c / old - 1.0) * 100.0
            self.value = _clamp(roc / self.p["scale_pct"])

    @property
    def warmup(self) -> int:
        return self.p["period"] + 2


class DonchianFactor(_Factor):
    name = "donchian"
    label = "Donchian 通道突破"
    defaults = {"period": 24}

    def setup(self) -> None:
        self._hi = RollingWindow(self.p["period"])
        self._lo = RollingWindow(self.p["period"])

    def update(self, bar: Bar) -> None:
        super().update(bar)
        # PRIOR window only — including the current bar is a lookahead bug.
        ph = self._hi.highest if self._hi.warmed else None
        pl = self._lo.lowest if self._lo.warmed else None
        self._hi.update(bar.h)
        self._lo.update(bar.l)
        if ph is None or pl is None:
            return
        if bar.c > ph:
            self.value = 1.0
        elif bar.c < pl:
            self.value = -1.0
        else:
            span = ph - pl
            self.value = _clamp((bar.c - (ph + pl) / 2.0) / (span / 2.0)) if span > 0 else 0.0

    @property
    def warmup(self) -> int:
        return self.p["period"] + 2


class AdxGateFactor(_Factor):
    """Regime gate, not a directional score: weak trend dampens confidence."""

    name = "adx_gate"
    label = "ADX 趋势强度门控（只降权，不产生方向）"
    defaults = {"period": 14, "adx_min": 20.0, "weak_multiplier": 0.25}

    def validate(self) -> None:
        super().validate()
        if not 0 < self.p["weak_multiplier"] <= 1:
            raise StrategyError("factor adx_gate: weak_multiplier must be in (0,1]")

    def setup(self) -> None:
        self._adx = ADX(self.p["period"])

    def update(self, bar: Bar) -> None:
        super().update(bar)
        v = self._adx.update(bar.h, bar.l, bar.c)
        self.value = 0.0
        self.gate = 1.0 if (v is None or v >= self.p["adx_min"]) else self.p["weak_multiplier"]

    @property
    def warmup(self) -> int:
        return self.p["period"] * 2 + 2


FACTOR_CLASSES = {
    c.name: c for c in (EmaTrendFactor, RsiReversionFactor, BollingerFactor,
                        MomentumFactor, DonchianFactor, AdxGateFactor)
}


def factor_catalogue() -> List[Dict[str, Any]]:
    """Machine-readable catalogue for the console's factor picker.

    Human-readable definitions come from ``quantbt.param_docs`` so the lab
    help, the generated manual and the coverage tests share one source.
    """
    from ..param_docs import FACTOR_DOCS  # local import: data-only module
    out = []
    for n, c in FACTOR_CLASSES.items():
        item: Dict[str, Any] = {
            "name": n, "label": c.label, "defaults": dict(c.defaults),
            "is_gate": n == "adx_gate",
        }
        item.update({k: v for k, v in FACTOR_DOCS.get(n, {}).items()
                     if k != "label"})
        out.append(item)
    return out


# ---------------------------------------------------------------- strategy
class FactorComboStrategy(Strategy):
    """Backtest any subset of registered factors with per-factor coefficients."""

    name = "factor_combo"
    default_params: Dict[str, Any] = {
        "factors": ["ema_trend", "rsi_reversion", "momentum"],
        "factor_params": {},
        "weights": {},
        "rule": "weighted",
        "entry_threshold": 0.20,
        "exit_threshold": 0.0,
        "weight": 0.90,
        "allow_short_signals": False,
    }

    def validate_params(self) -> None:
        p = self.params
        if not isinstance(p["factors"], list) or not p["factors"]:
            raise StrategyError("factor_combo: factors must be a non-empty list")
        for n in p["factors"]:
            if n not in FACTOR_CLASSES:
                raise StrategyError(f"factor_combo: unknown factor {n!r}; "
                                    f"available: {', '.join(sorted(FACTOR_CLASSES))}")
        if len(set(p["factors"])) != len(p["factors"]):
            raise StrategyError("factor_combo: duplicate factors")
        if p["rule"] not in ("weighted", "vote", "any"):
            raise StrategyError("factor_combo: rule must be weighted / vote / any")
        if not 0 <= p["exit_threshold"] <= p["entry_threshold"] <= 1:
            raise StrategyError("factor_combo: need 0 <= exit_threshold <= entry_threshold <= 1")
        if p["entry_threshold"] <= 0:
            raise StrategyError("factor_combo: entry_threshold must be > 0")
        if not 0 < p["weight"] <= 1:
            raise StrategyError("factor_combo: weight must be in (0,1]")
        for key in ("factor_params", "weights"):
            if not isinstance(p[key], dict):
                raise StrategyError(f"factor_combo: {key} must be an object")
            unknown = set(p[key]) - set(FACTOR_CLASSES)
            if unknown:
                raise StrategyError(f"factor_combo: {key} references unknown factors {sorted(unknown)}")

    def _setup(self) -> None:
        p = self.params
        self.factors: List[_Factor] = []
        for n in p["factors"]:
            self.factors.append(FACTOR_CLASSES[n](p["factor_params"].get(n)))
        self.warmup_bars = max(f.warmup for f in self.factors) + 5

    def _update(self, bar: Bar) -> None:
        for f in self.factors:
            f.update(bar)

    def _combine(self) -> Optional[float]:
        p = self.params
        scores = [(f, f.score) for f in self.factors
                  if not isinstance(f, AdxGateFactor) and f.score is not None]
        if not scores:
            return None
        gate = 1.0
        for f in self.factors:
            if isinstance(f, AdxGateFactor):
                gate *= f.gate
        if p["rule"] == "weighted":
            num = sum(float(p["weights"].get(f.name, 1.0)) * s for f, s in scores)
            den = sum(abs(float(p["weights"].get(f.name, 1.0))) for f, _ in scores)
            score = num / den if den > 0 else 0.0
        elif p["rule"] == "vote":
            pos = sum(1 for _, s in scores if s > 0)
            neg = sum(1 for _, s in scores if s < 0)
            score = (pos - neg) / len(scores)
        else:  # any: strongest absolute factor score wins
            score = max(scores, key=lambda fs: abs(fs[1]))[1]
        return _clamp(score * gate)

    def _signal(self, view: BarView) -> Signal:
        bar = view.last()
        score = self._combine()
        if score is None:
            return self._flat(bar, "factors warming")
        p = self.params
        w = p["weight"]
        if self._state == FLAT:
            if score >= p["entry_threshold"]:
                self._state = LONG
                return self._long(bar, w, f"factor score {score:+.3f} >= {p['entry_threshold']}")
            if p["allow_short_signals"] and score <= -p["entry_threshold"]:
                self._state = SHORT
                return self._short(bar, w, f"factor score {score:+.3f} <= -{p['entry_threshold']}")
            return self._flat(bar, f"factor score {score:+.3f}")
        if self._state == LONG:
            if score <= p["exit_threshold"]:
                self._state = FLAT
                return self._flat(bar, f"factor exit {score:+.3f}")
            return self._long(bar, w, f"factor hold {score:+.3f}")
        if score >= -p["exit_threshold"]:
            self._state = FLAT
            return self._flat(bar, f"factor cover {score:+.3f}")
        return self._short(bar, w, f"factor hold short {score:+.3f}")
