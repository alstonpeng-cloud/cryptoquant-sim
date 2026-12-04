"""Walk-forward (purged + embargoed), parameter grid and cost stress testing."""
from __future__ import annotations

import itertools
from typing import Any, Dict, List, Sequence

from ..core.models import Bar
from ..core.utils import config_hash
from .backtest import BacktestEngine
from .handlers import CostModel


def split_folds(n_bars: int, train_bars: int, oos_bars: int,
                purge_bars: int = 0, embargo_bars: int = 0,
                step: int | None = None) -> List[Dict[str, int]]:
    """Rolling walk-forward splits.

    ``purge_bars`` removes the tail of the training window (labels that could
    overlap the test window); ``embargo_bars`` leaves a gap after training.
    The OOS segment is NEVER used for parameter selection.
    """
    if min(n_bars, train_bars, oos_bars) <= 0 or purge_bars < 0 or embargo_bars < 0:
        return []
    stride = step or oos_bars
    folds: List[Dict[str, int]] = []
    i = 0
    while True:
        train_start = i
        train_end = i + train_bars
        oos_start = train_end + embargo_bars
        oos_end = oos_start + oos_bars
        if oos_end > n_bars:
            break
        eff_train_end = max(train_start, train_end - purge_bars)
        if eff_train_end - train_start < 10:
            break
        folds.append({
            "fold": len(folds) + 1,
            "train_start": train_start, "train_end": train_end,
            "train_effective_end": eff_train_end,
            "purge_bars": purge_bars, "embargo_bars": embargo_bars,
            "oos_start": oos_start, "oos_end": oos_end,
        })
        i += stride
    return folds


def _slice(series: Dict[str, List[Bar]], a: int, b: int) -> Dict[str, List[Bar]]:
    return {s: bars[a:b] for s, bars in series.items() if bars[a:b]}


def _grid(params: Dict[str, Sequence[Any]]) -> List[Dict[str, Any]]:
    if not params:
        return [{}]
    keys = list(params)
    return [dict(zip(keys, combo))
            for combo in itertools.product(*(params[k] for k in keys))]


def param_grid_search(cfg: Dict[str, Any], series: Dict[str, List[Bar]],
                      grid: Dict[str, Sequence[Any]] | None = None,
                      region: tuple | None = None) -> List[Dict[str, Any]]:
    """Run a cartesian parameter sweep on a fixed data region."""
    grid = grid or cfg.get("research", {}).get("param_grid", {}) or {}
    data = _slice(series, *region) if region else series
    base = dict(cfg["strategy"].get("params", {}))
    out = []
    for combo in _grid(grid):
        params = {**base, **combo}
        local = {**cfg, "strategy": {**cfg["strategy"], "params": params}}
        # Every candidate must carry its own config fingerprint, otherwise
        # reports from a sweep are indistinguishable from each other.
        local["_hash"] = config_hash({k: v for k, v in local.items()
                                      if not k.startswith("_")})
        try:
            res = BacktestEngine(local, bars_by_symbol=data).run()
            out.append({"params": params, "metrics": res.metrics, "ok": True,
                        "config_hash": res.meta.get("config_hash", "")})
        except Exception as exc:  # keep the sweep alive, record the failure
            out.append({"params": params, "ok": False, "error": str(exc)})
    return out


def run_walkforward(cfg: Dict[str, Any], series: Dict[str, List[Bar]]) -> Dict[str, Any]:
    """Fold-by-fold IS parameter selection -> OOS evaluation."""
    wf = cfg["research"]["walkforward"]
    n = min(len(b) for b in series.values())
    folds = split_folds(n, int(wf["train_bars"]), int(wf["oos_bars"]),
                        int(wf.get("purge_bars", 0)), int(wf.get("embargo_bars", 0)))
    grid = cfg.get("research", {}).get("param_grid", {}) or {}
    if not folds:
        return {"folds": [], "summary": {"error": "not enough bars for walk-forward"}}
    results = []
    for f in folds:
        train = _slice(series, f["train_start"], f["train_effective_end"])
        oos = _slice(series, f["oos_start"], f["oos_end"])
        if grid:
            candidates = [c for c in param_grid_search(cfg, series,
                          region=(f["train_start"], f["train_effective_end"])) if c["ok"]]
            best = max(candidates, key=lambda c: c["metrics"]["sharpe"]) if candidates else None
            params = best["params"] if best else dict(cfg["strategy"].get("params", {}))
            is_sharpe = best["metrics"]["sharpe"] if best else None
        else:
            params = dict(cfg["strategy"].get("params", {}))
            is_res = BacktestEngine(cfg, bars_by_symbol=train).run()
            is_sharpe = is_res.metrics["sharpe"]
        local = {**cfg, "strategy": {**cfg["strategy"], "params": params}}
        oos_res = BacktestEngine(local, bars_by_symbol=oos).run()
        results.append({
            "fold": f["fold"], "train_start": f["train_start"],
            "train_end": f["train_effective_end"], "oos_start": f["oos_start"],
            "oos_end": f["oos_end"], "purge_bars": f["purge_bars"],
            "embargo_bars": f["embargo_bars"], "selected_params": params,
            "is_sharpe": is_sharpe, "oos_metrics": oos_res.metrics,
        })
    oos_sharpes = [r["oos_metrics"]["sharpe"] for r in results]
    oos_returns = [r["oos_metrics"]["total_return"] for r in results]
    is_vals = [r["is_sharpe"] for r in results if r["is_sharpe"] is not None]
    return {
        "folds": results,
        "summary": {
            "fold_count": len(results),
            "avg_oos_sharpe": sum(oos_sharpes) / len(oos_sharpes) if oos_sharpes else 0.0,
            "avg_is_sharpe": sum(is_vals) / len(is_vals) if is_vals else 0.0,
            "oos_sharpe_std": (
                (sum((x - sum(oos_sharpes) / len(oos_sharpes)) ** 2 for x in oos_sharpes)
                 / len(oos_sharpes)) ** 0.5 if oos_sharpes else 0.0),
            "sum_oos_return": sum(oos_returns),
            "oos_positive_folds": sum(1 for x in oos_returns if x > 0),
            "note": "OOS segments never participate in parameter selection.",
        },
    }


def cost_stress(cfg: Dict[str, Any], series: Dict[str, List[Bar]],
                multipliers: Sequence[float] | None = None) -> List[Dict[str, Any]]:
    """Re-run the same backtest under scaled fee/slippage assumptions."""
    multipliers = multipliers or cfg["research"]["cost_stress"].get("multipliers", [1.0])
    base = CostModel.from_config(cfg)
    out = []
    for m in multipliers:
        res = BacktestEngine(cfg, bars_by_symbol=series, cost=base.scaled(float(m))).run()
        out.append({"multiplier": m,
                    "fee_taker_bps": base.fee_taker_bps * m,
                    "slippage_bps": base.slippage_bps * m,
                    "metrics": res.metrics})
    return out
