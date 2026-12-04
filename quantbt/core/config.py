"""Configuration loading and schema validation (JSON only, zero deps)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List

from .utils import INTERVAL_MS, config_hash

DEFAULT_CONFIG: Dict[str, Any] = {
    "run": {
        "mode": "backtest",
        "symbols": ["BTC/USDT"],
        "interval": "15m",
        "start": None,
        "end": None,
        "output_dir": "artifacts/backtest",
    },
    "data": {
        "source": "synthetic",
        "path": None,
        "seed": 42,
        "bars": 5000,
        "start_price": 30000.0,
        "annual_drift": 0.10,
        "annual_vol": 0.55,
        "symbol_overrides": {},
        "online": {
            "host": "data-api.binance.vision",
            "path": "/api/v3/klines",
            "timeout": 10,
            "max_retries": 3,
        },
    },
    "strategy": {
        "name": "ema_trend",
        "params": {"fast": 12, "slow": 48, "use_adx_filter": True, "adx_min": 20},
    },
    "cost": {
        "initial_cash": 10000.0,
        "fee_taker_bps": 10.0,
        "fee_maker_bps": 10.0,
        "slippage_bps": 5.0,
        "min_notional": 10.0,
        "max_position_weight": 0.95,
        "allow_short": False,
        "fill_price": "next_open",
        "position_sizing": "equal_weight",
        "rebalance_threshold_bps": 100.0,
    },
    "research": {
        "walkforward": {
            "enabled": False,
            "train_bars": 2000,
            "oos_bars": 500,
            "purge_bars": 50,
            "embargo_bars": 50,
        },
        "param_grid": {},
        "cost_stress": {"enabled": False, "multipliers": [0.5, 1.0, 2.0, 4.0]},
    },
    "paper": {
        "mode": "replay",
        "poll_seconds": 60,
        "max_bars": 200,
        "speed": 0.0,
        "output_dir": "artifacts/paper",
    },
}


class ConfigError(ValueError):
    pass


# Free-form dictionaries must be REPLACED, not deep-merged with defaults.
# Otherwise switching strategy.name would inherit the default strategy's params.
_REPLACE_KEYS = frozenset({"params", "symbol_overrides", "param_grid"})


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if k in _REPLACE_KEYS:
            out[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str | None = None, overrides: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Load JSON config, merge with defaults and validate."""
    raw: Dict[str, Any] = {}
    if path:
        p = Path(path)
        if not p.exists():
            raise ConfigError(f"config file not found: {path}")
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"invalid JSON in {path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError("config root must be a JSON object")
    cfg = _deep_merge(DEFAULT_CONFIG, raw)
    if overrides:
        cfg = _deep_merge(cfg, overrides)
    errors = validate_config(cfg)
    if errors:
        raise ConfigError("invalid config:\n  - " + "\n  - ".join(errors))
    cfg["_hash"] = config_hash({k: v for k, v in cfg.items() if not k.startswith("_")})
    return cfg


def validate_config(cfg: Dict[str, Any]) -> List[str]:
    """Return a list of human-readable problems; empty list means valid."""
    errs: List[str] = []

    def section(name: str) -> Dict[str, Any]:
        v = cfg.get(name, {})
        if not isinstance(v, dict):
            errs.append(f"'{name}' must be an object")
            return {}
        return v

    run, data, strat = section("run"), section("data"), section("strategy")
    cost, research, paper = section("cost"), section("research"), section("paper")

    if run.get("mode") not in ("backtest", "paper"):
        errs.append("run.mode must be 'backtest' or 'paper'")
    syms = run.get("symbols")
    if not isinstance(syms, list) or not syms or not all(isinstance(s, str) and s for s in syms):
        errs.append("run.symbols must be a non-empty list of strings")
    if run.get("interval") not in INTERVAL_MS:
        errs.append(f"run.interval must be one of {list(INTERVAL_MS)}")
    if not isinstance(run.get("output_dir"), str) or not run.get("output_dir"):
        errs.append("run.output_dir must be a non-empty string")

    if data.get("source") not in ("csv", "synthetic", "binance"):
        errs.append("data.source must be 'csv', 'synthetic' or 'binance'")
    if data.get("source") == "csv" and not data.get("path"):
        errs.append("data.path is required when data.source == 'csv'")
    if not isinstance(data.get("seed"), int):
        errs.append("data.seed must be an int (determinism requirement)")
    if int(data.get("bars", 0) or 0) < 0:
        errs.append("data.bars must be >= 0")

    if not isinstance(strat.get("name"), str) or not strat.get("name"):
        errs.append("strategy.name must be a non-empty string")
    if not isinstance(strat.get("params"), dict):
        errs.append("strategy.params must be an object")

    for key in ("initial_cash", "fee_taker_bps", "fee_maker_bps", "slippage_bps",
                "min_notional", "max_position_weight"):
        val = cost.get(key)
        if not isinstance(val, (int, float)) or isinstance(val, bool) or val < 0:
            errs.append(f"cost.{key} must be a non-negative number")
    if float(cost.get("initial_cash", 0) or 0) <= 0:
        errs.append("cost.initial_cash must be > 0")
    if not 0 < float(cost.get("max_position_weight", 0) or 0) <= 1:
        errs.append("cost.max_position_weight must be in (0, 1]")
    if cost.get("fill_price") not in ("next_open", "close"):
        errs.append("cost.fill_price must be 'next_open' or 'close'")
    if not isinstance(cost.get("allow_short"), bool):
        errs.append("cost.allow_short must be a boolean")
    if cost.get("position_sizing") not in ("equal_weight", "per_symbol"):
        errs.append("cost.position_sizing must be 'equal_weight' or 'per_symbol'")
    reb = cost.get("rebalance_threshold_bps")
    if not isinstance(reb, (int, float)) or isinstance(reb, bool) or not 0 <= float(reb) <= 10_000:
        errs.append("cost.rebalance_threshold_bps must be a number in [0, 10000]")

    if paper.get("mode") not in ("live", "replay"):
        errs.append("paper.mode must be 'live' or 'replay'")
    if float(paper.get("poll_seconds", 0) or 0) <= 0:
        errs.append("paper.poll_seconds must be > 0")
    if int(paper.get("max_bars", 0) or 0) < 0:
        errs.append("paper.max_bars must be >= 0")

    wf = research.get("walkforward", {})
    if not isinstance(wf, dict):
        errs.append("research.walkforward must be an object")
    else:
        for key in ("train_bars", "oos_bars", "purge_bars", "embargo_bars"):
            if int(wf.get(key, 0) or 0) < 0:
                errs.append(f"research.walkforward.{key} must be >= 0")
        if int(wf.get("train_bars", 0) or 0) == 0 or int(wf.get("oos_bars", 0) or 0) == 0:
            errs.append("walkforward train_bars / oos_bars must be > 0")
    return errs
