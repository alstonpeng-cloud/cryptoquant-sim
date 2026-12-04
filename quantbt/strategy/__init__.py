"""Strategy registry."""
from __future__ import annotations

from typing import Any, Dict, List

from ..param_docs import RULE_DOCS, STRATEGY_DOCS
from .base import Strategy, StrategyError
from .trend import EmaTrendStrategy
from .mean_reversion import BbRsiReversionStrategy
from .breakout import AtrBreakoutStrategy
from .factor import FactorComboStrategy, factor_catalogue

STRATEGIES: Dict[str, type] = {
    EmaTrendStrategy.name: EmaTrendStrategy,
    BbRsiReversionStrategy.name: BbRsiReversionStrategy,
    AtrBreakoutStrategy.name: AtrBreakoutStrategy,
    FactorComboStrategy.name: FactorComboStrategy,
}


def get_strategy(name: str, params: Dict[str, Any] | None = None) -> Strategy:
    if name not in STRATEGIES:
        raise StrategyError(
            f"unknown strategy {name!r}; available: {', '.join(sorted(STRATEGIES))}"
        )
    return STRATEGIES[name](params)


def _param_schema(defaults: Dict[str, Any], name: str) -> Dict[str, Dict[str, Any]]:
    """Machine-readable form description for the console's parameter editor."""
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in defaults.items():
        if isinstance(v, bool):
            t = "bool"
        elif isinstance(v, int):
            t = "int"
        elif isinstance(v, float):
            t = "float"
        elif isinstance(v, list):
            t = "list"
        elif isinstance(v, dict):
            t = "object"
        else:
            t = "str"
        out[k] = {"type": t, "default": v}
    if name == "factor_combo":
        out["factors"]["type"] = "factor_list"
        out["rule"] = {"type": "enum", "default": "weighted",
                       "options": ["weighted", "vote", "any"]}
        out["factor_params"]["type"] = "factor_params"
        out["weights"]["type"] = "weights"
    help_map = STRATEGY_DOCS.get(name, {}).get("param_help", {})
    for k, meta in out.items():
        meta["help"] = help_map.get(k, "")
    return out


def list_strategies() -> List[Dict[str, Any]]:
    """Catalogue including declared warmup and editable parameter schema."""
    out = []
    for n, cls in sorted(STRATEGIES.items()):
        inst = cls()
        doc = STRATEGY_DOCS.get(n, {})
        item = {
            "name": n,
            "defaults": dict(cls.default_params),
            "doc": (cls.__doc__ or "").strip(),
            "label": doc.get("label", n),
            "description": doc.get("description", (cls.__doc__ or "").strip()),
            "entry": doc.get("entry", ""),
            "exit": doc.get("exit", ""),
            "position": doc.get("position", ""),
            "bounds": doc.get("bounds", ""),
            "warmup_rule": doc.get("warmup", ""),
            "warmup_bars": int(inst.warmup_bars),
            "param_schema": _param_schema(cls.default_params, n),
        }
        if n == "factor_combo":
            item["factor_catalogue"] = factor_catalogue()
            item["rule_docs"] = RULE_DOCS
        out.append(item)
    return out


__all__ = ["Strategy", "StrategyError", "STRATEGIES", "get_strategy",
           "list_strategies", "factor_catalogue"]
