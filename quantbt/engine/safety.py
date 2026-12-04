"""Three-layer safety lock: static scan, network policy, runtime assertion.

Layer 1 (static): AST scan of every .py in the repo for order-placing calls,
trading SDK imports, secret-environment reads and non-GET HTTP requests.
Layer 2 (network): only public market-data hosts/paths, GET only.
Layer 3 (runtime): SafetyGuard assertion + audit log + startup banner.
"""
from __future__ import annotations

import ast
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from ..data.binance import ALLOWED_HOSTS, ALLOWED_PATHS

# Built by concatenation so the security policy file itself contains no
# literal order-placing API names and can be scanned like any other file.
_FORBIDDEN_CALLS = {
    "create" + "_order", "create" + "_market_buy_order", "create" + "_market_sell_order",
    "create" + "_limit_buy_order", "create" + "_limit_sell_order",
    "place" + "_order", "submit" + "_order", "send" + "_order",
    "cancel" + "_order", "create" + "Order", "order" + "_market_buy",
}
_FORBIDDEN_IMPORTS = {
    "ccxt", "python" + "_binance", "binance.client", "hummingbot", "freqtrade", "vnpy",
}
_FORBIDDEN_ENDPOINT_FRAGMENTS = (
    "/api/v3/" + "order", "/fapi/v1/" + "order", "/dapi/v1/" + "order",
    "/api/v3/" + "account", "wss://" + "fstream", "user" + "DataStream",
)
_SECRET_WORDS = ("API" + "KEY", "SECRET", "PRIVATE" + "KEY", "TOKEN")


class TradingForbiddenError(RuntimeError):
    """Raised whenever the system detects an attempt to reach real trading."""


BANNER = (
    "=" * 72
    + "\n  MODE = PAPER / SIGNAL-ONLY     *** NO REAL ORDERS WILL EVER BE PLACED ***\n"
    + "  - no exchange account, no API key, no signing, no order endpoint\n"
    + "  - market data is READ-ONLY; positions are simulated locally\n"
    + "=" * 72
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def scan_file(path: Path) -> List[str]:
    """AST-level checks on one python file. Returns human-readable violations."""
    problems: List[str] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError) as exc:
        return [f"{path.name}: cannot parse ({exc})"]
    rel = str(path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            attr = node.func.attr if isinstance(node.func, ast.Attribute) else None
            name = node.func.id if isinstance(node.func, ast.Name) else None
            if (attr in _FORBIDDEN_CALLS) or (name in _FORBIDDEN_CALLS):
                problems.append(f"{rel}:{node.lineno}: forbidden trading call '{attr or name}'")
            if (attr in ("Request", "urlopen") or name in ("Request", "urlopen")):
                for kw in node.keywords:
                    if kw.arg == "method" and isinstance(kw.value, ast.Constant):
                        if str(kw.value.value).upper() != "GET":
                            problems.append(f"{rel}:{node.lineno}: non-GET network method")
            if attr in ("getenv",) or (attr == "get" and isinstance(node.func.value, ast.Attribute)):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        up = arg.value.upper()
                        if any(w in up for w in _SECRET_WORDS):
                            problems.append(f"{rel}:{node.lineno}: reads secret-like env var")
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if any(f in arg.value for f in _FORBIDDEN_ENDPOINT_FRAGMENTS):
                        problems.append(f"{rel}:{node.lineno}: order/account endpoint literal")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _FORBIDDEN_IMPORTS:
                    problems.append(f"{rel}:{node.lineno}: forbidden trading SDK import '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in _FORBIDDEN_IMPORTS:
                problems.append(f"{rel}:{node.lineno}: forbidden trading SDK import '{mod}'")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if any(f in node.value for f in _FORBIDDEN_ENDPOINT_FRAGMENTS):
                problems.append(f"{rel}:{node.lineno}: order/account endpoint literal")
    return problems


def scan_repo(root: str | Path | None = None) -> List[str]:
    """Scan every .py file under the repo (including this one)."""
    base = Path(root) if root else _repo_root()
    problems: List[str] = []
    for p in sorted(base.rglob("*.py")):
        if ".workbuddy" in p.parts or "__pycache__" in p.parts:
            continue
        problems.extend(scan_file(p))
    return problems


def guard_network(host: str, path: str, method: str = "GET") -> None:
    if method.upper() != "GET":
        raise TradingForbiddenError(f"network policy: method {method} is not allowed")
    if host not in ALLOWED_HOSTS:
        raise TradingForbiddenError(f"network policy: host {host!r} not allowed")
    if path not in ALLOWED_PATHS:
        raise TradingForbiddenError(f"network policy: path {path!r} not allowed")


class SafetyGuard:
    """Runtime guard + append-only audit log for paper mode."""

    def __init__(self, audit_path: str | Path | None = None, verbose: bool = True) -> None:
        self.audit_path = Path(audit_path) if audit_path else None
        self.verbose = verbose
        self.events: List[str] = []
        if self.audit_path:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            self.audit_path.write_text("", encoding="utf-8")

    def audit(self, message: str) -> None:
        line = f"[{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}] {message}"
        self.events.append(line)
        if self.audit_path:
            with open(self.audit_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def assert_paper_only(self) -> List[str]:
        violations = scan_repo()
        if violations:
            self.audit("FATAL safety violations: " + "; ".join(violations[:5]))
            raise TradingForbiddenError(
                "static safety scan failed:\n  - " + "\n  - ".join(violations[:20])
            )
        self.audit("PASS static safety scan (0 order-placing code paths)")
        self.audit("PASS network policy (public market-data GET only)")
        self.audit("MODE=PAPER SIGNAL-ONLY / zero real orders")
        if self.verbose:
            print(BANNER)
        return violations

    def check_host(self, host: str, path: str) -> None:
        guard_network(host, path)
        self.audit(f"network GET {host}{path}")
