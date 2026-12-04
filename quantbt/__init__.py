"""CryptoQuant Sim — BTC/ETH bar-level backtesting and paper-signal system.

Design goals (see docs/PRD.md):
  * one strategy code path, two modes (backtest / paper) via handler-swap
  * structural lookahead protection (emit_ts = bar close)
  * identical fill & cost model in both modes
  * zero real orders, zero third-party runtime dependencies
"""
from __future__ import annotations

__version__ = "1.0.0"
__all__ = ["__version__"]
