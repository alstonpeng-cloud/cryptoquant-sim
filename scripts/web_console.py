"""Local read-only web console for CryptoQuant Sim.

Serves a single-page dashboard plus a small JSON API. The console can launch
backtests through the project's own CLI; it never connects to an exchange,
never reads credentials and never places an order.

    python scripts/web_console.py --port 8765
    python scripts/web_console.py --build-static
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantbt.core.utils import INTERVAL_MS  # noqa: E402
from quantbt.engine.safety import scan_repo  # noqa: E402
from quantbt.param_docs import COST_DOCS, RUN_DOCS  # noqa: E402
from quantbt.strategy import STRATEGIES, list_strategies  # noqa: E402

ART = ROOT / "artifacts"
DOCS = ROOT / "docs"
TPL = ROOT / "webui" / "index.html"
STATIC_OUT = ART / "console.html"
RUN_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

DATA_SOURCES = [
    {"grade": "A", "name": "Binance 官方历史归档 data.binance.vision",
     "coverage": "BTCUSDT / ETHUSDT 15m，2017-08 起逐月 zip",
     "verify": "每个 zip 附 .CHECKSUM（SHA-256），可离线验真",
     "use": "主力回测数据集（首选）", "verdict": "推荐"},
    {"grade": "A-", "name": "Binance 公开 REST K 线",
     "coverage": "1000 根/次，startTime 分页，可追到当日",
     "verify": "与归档逐 bar 比对", "use": "增量补最新 + paper 实盘同源", "verdict": "推荐"},
    {"grade": "B", "name": "Coinbase Exchange / Kraken OHLC",
     "coverage": "15m 可用；单次 300 / 720 根",
     "verify": "无发布方校验和", "use": "跨交易所稳健性检验", "verdict": "辅助"},
    {"grade": "C", "name": "Tardis.dev / Kaiko / CoinAPI（付费）",
     "coverage": "逐笔成交 + L2 订单簿历史快照",
     "verify": "商业数据 SLA", "use": "真高频、队列与冲击成本建模", "verdict": "按需"},
    {"grade": "D", "name": "Kaggle 二手包 / yfinance / CoinGecko / 免费 CSV 站",
     "coverage": "覆盖不齐，聚合价",
     "verify": "无，来源与缺口不明", "use": "粗略想法验证", "verdict": "不建议"},
]

COST_SCHEMA = [
    {"key": "fee_taker_bps", "label": "Taker 手续费 (bps)", "type": "number",
     "default": 10.0, "min": 0, "max": 200, "step": 1,
     "help": "双边收取，10 bps = 0.10%"},
    {"key": "fee_maker_bps", "label": "Maker 手续费 (bps)", "type": "number",
     "default": 10.0, "min": 0, "max": 200, "step": 1, "help": "预留，当前撮合按 taker 计"},
    {"key": "slippage_bps", "label": "滑点 (bps)", "type": "number",
     "default": 5.0, "min": 0, "max": 200, "step": 1, "help": "钳制在当根 bar 高低价内"},
    {"key": "initial_cash", "label": "初始资金 (USDT)", "type": "number",
     "default": 10000.0, "min": 100, "max": 10000000, "step": 1000, "help": "账户起始权益"},
    {"key": "max_position_weight", "label": "单标的仓位上限", "type": "number",
     "default": 0.95, "min": 0.01, "max": 1.0, "step": 0.05, "help": "0~1"},
    {"key": "min_notional", "label": "最小名义额", "type": "number",
     "default": 10.0, "min": 0, "max": 10000, "step": 10, "help": "低于此值的订单被拒"},
    {"key": "rebalance_threshold_bps", "label": "调仓阈值 (bps of equity)", "type": "number",
     "default": 100.0, "min": 0, "max": 10000, "step": 10,
     "help": "目标与当前仓位差异小于此值不下单；越小越频繁、手续费越高"},
    {"key": "position_sizing", "label": "多标的仓位分配", "type": "enum",
     "default": "equal_weight", "options": ["equal_weight", "per_symbol"],
     "help": "equal_weight 会把目标权重按标的数均分，避免超配与拒单"},
    {"key": "fill_price", "label": "成交参考价", "type": "enum",
     "default": "next_open", "options": ["next_open", "close"],
     "help": "close = 下一根 bar 收盘价近似（时间戳同步到收盘）"},
    {"key": "allow_short", "label": "允许做空", "type": "bool", "default": False,
     "help": "默认关闭；策略仍须主动发出 SHORT 信号"},
]

# Attach the full definitions (formula / effect / bounds / CLI flag) from the
# shared glossary so the lab form and the generated manual never drift apart.
for _entry in COST_SCHEMA:
    _entry.update({k: v for k, v in COST_DOCS.get(_entry["key"], {}).items()
                   if k in ("definition", "formula", "effect", "range", "cli", "caveat")})

# Console cost key -> CLI flag + strict value coercion.
COST_FLAGS = {
    "fee_taker_bps": ("--fee-bps", float),
    "fee_maker_bps": ("--maker-bps", float),
    "slippage_bps": ("--slip-bps", float),
    "initial_cash": ("--initial-cash", float),
    "max_position_weight": ("--max-position-weight", float),
    "min_notional": ("--min-notional", float),
    "rebalance_threshold_bps": ("--rebalance-bps", float),
    "position_sizing": ("--position-sizing", str),
    "fill_price": ("--fill-price", str),
}

QUALITY_RULES = [
    "统一 UTC、15m 网格对齐到 :00/:15/:30/:45，open_time 用毫秒",
    "时间戳单位必须归一化：官方归档 2025 年起用微秒(16位)，早期用毫秒(13位)；喂错单位会静默丢光所有 bar",
    "只吃已收盘 bar，正在形成的最后一根必须丢弃",
    "缺口如实记录，不用前值填充价格造 bar",
    "归档 .CHECKSUM 必验，报告带 config_hash / provenance / 数据哈希",
    "标的口径一致：现货 BTCUSDT ≠ 永续合约 ≠ BTCUSD，回测与实盘同源",
    "扩标的时警惕幸存者偏差（只用今天还活着的交易对）",
    "K 线只支撑 BAR_APPROX 撮合；真 HFT 需 tick/L2 数据并更换撮合模型",
]


def _json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _safe_run(name: str) -> Path | None:
    if not RUN_RE.match(name or ""):
        return None
    p = (ART / name / "result.json").resolve()
    if ART.resolve() not in p.parents or not p.exists():
        return None
    return p


def list_runs() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for p in sorted(ART.glob("*/result.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        d = _json(p, {})
        meta, summ = d.get("meta", {}), d.get("summary", {})
        out.append({
            "id": p.parent.name,
            "mode": summ.get("mode", meta.get("mode", "?")),
            "strategy": (meta.get("strategy") or {}).get("name", "?"),
            "bars": summ.get("bars", meta.get("bar_count", 0)),
            "trades": summ.get("trades", 0),
            "return": (d.get("metrics") or {}).get("total_return", 0.0),
            "synthetic": bool(meta.get("data_is_synthetic")),
            "source": meta.get("data_source", "?"),
            "mtime": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(),
        })
    return out


def slim_run(name: str) -> Dict[str, Any] | None:
    p = _safe_run(name)
    if not p:
        return None
    d = _json(p, {})
    if not d:
        return None
    eq = d.get("equity_curve") or []
    stride = max(1, len(eq) // 700)
    sampled = eq[::stride]
    if eq and sampled[-1] is not eq[-1]:
        sampled = sampled + [eq[-1]]
    return {
        "id": name,
        "meta": d.get("meta", {}),
        "metrics": d.get("metrics", {}),
        "summary": d.get("summary", {}),
        "equity_curve": sampled,
        "equity_points_total": len(eq),
        "trades": (d.get("trades") or [])[:200],
        "fills": (d.get("fills") or [])[-200:],
        "signals": (d.get("signals") or [])[-200:],
        "signals_total": len(d.get("signals") or []),
        "breakdown": d.get("breakdown", {}),
        "research": d.get("research", {}),
        "extra": {k: d.get("extra", {}).get(k) for k in ("rejected_orders", "orders")},
        "has_report": (p.parent / "report.html").exists(),
    }


def acceptance_summary() -> Dict[str, Any]:
    history = []
    hp = ART / "acceptance_history.jsonl"
    if hp.exists():
        for line in hp.read_text(encoding="utf-8").splitlines():
            try:
                history.append(json.loads(line))
            except ValueError:
                continue
    checks: List[Dict[str, str]] = []
    md = (DOCS / "ACCEPTANCE.md")
    text = md.read_text(encoding="utf-8") if md.exists() else ""
    # Only the two result sections carry PASS/FAIL verdicts. Later sections
    # contain the P1 backlog table, whose rows must NOT be shown as failures.
    blocks = [b for b in re.split(r"^## ", text, flags=re.M)
              if b.startswith("一、") or b.startswith("二、")]
    for block in blocks:
        for line in block.splitlines():
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not cells or not re.fullmatch(r"(?:F|N)-\d\d", cells[0]):
                continue
            checks.append({
                "id": cells[0],
                "title": cells[1] if len(cells) > 1 else "",
                "priority": next((c for c in cells if c in ("P0", "P1", "P2")), "P0"),
                "status": "PASS" if any("PASS" in c for c in cells) else "FAIL",
                "evidence": cells[-1],
            })
    last = history[-1] if history else {}
    rework = (ART / "rework_list.md").read_text(encoding="utf-8") if (ART / "rework_list.md").exists() else ""
    return {
        "round": last.get("round", 0),
        "ts": last.get("ts", ""),
        "passed": bool(last.get("passed")),
        "p0_pass": last.get("p0_pass", 0),
        "p0_total": last.get("p0_total", 0),
        "failed": last.get("failed", []),
        "duration": last.get("duration", 0),
        "checks": checks,
        "history": history,
        "rework": rework,
        "tests": _parse_test_count((ART / "acceptance_final.log").read_text(encoding="utf-8")
                                   if (ART / "acceptance_final.log").exists() else ""),
    }


def _parse_test_count(log: str) -> int:
    m = re.search(r"Ran (\d+) tests", log)
    return int(m.group(1)) if m else 0


def docs_list() -> List[Dict[str, str]]:
    out = []
    for p in sorted(DOCS.glob("*.md")) + [ROOT / "README.md"]:
        out.append({"name": p.name, "path": str(p.relative_to(ROOT)).replace("\\", "/"),
                    "size": p.stat().st_size})
    return out


def build_overview() -> Dict[str, Any]:
    return {
        "system": {
            "name": "CryptoQuant Sim", "version": "1.0.0",
            "mode": "BACKTEST / PAPER SIGNAL-ONLY",
            "safety": "零真实下单 · 无账户 · 无密钥 · 只读行情 GET",
            "runtime": "Python 3.10+ 标准库，零第三方依赖",
            "fidelity": "BAR_APPROX (next-open + bps 滑点钳制在 high/low 内)",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
        "strategies": list_strategies(),
        "runs": list_runs(),
        "acceptance": acceptance_summary(),
        "datasources": DATA_SOURCES,
        "quality_rules": QUALITY_RULES,
        "cost_schema": COST_SCHEMA,
        "intervals": list(INTERVAL_MS),
        "docs": docs_list(),
        "safety_violations": len(scan_repo()),
        # Prefer a verified real-data run so the console never opens on a
        # synthetic-data chart when real history is available.
        "default_run": "real_bt" if _safe_run("real_bt") else "backtest",
    }


def build_bootstrap() -> Dict[str, Any]:
    """Full first-paint payload: works even when opened as a plain file:// page."""
    o = build_overview()
    o["result"] = slim_run(o["default_run"])
    o["doc_contents"] = {}
    for d in o["docs"]:
        p = ROOT / d["path"]
        if p.exists() and p.stat().st_size < 200_000:
            o["doc_contents"][d["name"]] = p.read_text(encoding="utf-8")
    o["report_path"] = o["default_run"] + "/report.html"
    # Embed the generated HTML manual so the "操作手册" button also works in
    # the offline file:// snapshot (there is no server route to fetch from).
    manual = ART / "lab_manual.html"
    o["manual_html"] = manual.read_text(encoding="utf-8") if manual.exists() else ""
    return o


def render_page(bootstrap: Dict[str, Any]) -> str:
    tpl = TPL.read_text(encoding="utf-8")
    payload = json.dumps(bootstrap, ensure_ascii=False, default=str).replace("</", "<\\/")
    return tpl.replace("__BOOTSTRAP_JSON__", payload)


def build_backtest_command(body: Dict[str, Any], run_id: str) -> tuple:
    """Pure, testable mapping from a lab form payload to a CLI command.

    Keeping this out of the HTTP handler lets the acceptance suite verify that
    every parameter / coefficient reaches the backtester without starting a
    server or issuing any network request.
    """
    strategy = str(body.get("strategy") or "ema_trend")
    portfolio = str(body.get("portfolio") or "").strip()
    for nm in [x.strip() for x in portfolio.split(",") if x.strip()] + [strategy]:
        if nm and nm not in STRATEGIES:
            return [], f"unknown strategy: {nm}"
    try:
        bars = int(body.get("bars") or 2000)
    except (TypeError, ValueError):
        bars = 2000
    bars = max(100, min(bars, 50000))
    interval = str(body.get("interval") or "15m")
    if interval not in INTERVAL_MS:
        return [], f"unsupported interval: {interval}"

    cmd = [sys.executable, "-m", "quantbt.cli", "backtest",
           "--config", "config/backtest.example.json", "--bars", str(bars),
           "--interval", interval, "--strategy", strategy]
    symbols = body.get("symbols") or []
    if isinstance(symbols, list) and symbols:
        clean = [str(s).strip() for s in symbols if str(s).strip()]
        if clean:
            cmd += ["--symbols", ",".join(clean)]

    params = body.get("params")
    if params is not None:
        if not isinstance(params, dict):
            return [], "params must be an object"
        cmd += ["--params", json.dumps(params, ensure_ascii=False,
                                       separators=(",", ":"))]

    cost = body.get("cost") or {}
    if not isinstance(cost, dict):
        return [], "cost must be an object"
    for key, (flag, caster) in COST_FLAGS.items():
        if key not in cost or cost[key] is None:
            continue
        try:
            value = caster(cost[key])
        except (TypeError, ValueError):
            return [], f"invalid cost.{key}"
        if caster is float and not (0 <= value <= 1e9):
            return [], f"cost.{key} out of range"
        cmd += [flag, str(value)]
    if cost.get("allow_short"):
        cmd.append("--allow-short")

    data_path = str(body.get("data_path") or "").strip()
    if data_path:
        dp = (ROOT / data_path).resolve()
        if ROOT.resolve() not in dp.parents or not dp.exists():
            return [], "data path must be an existing file inside the project"
        cmd += ["--data-path", data_path]
    if portfolio:
        cmd += ["--portfolio", portfolio]
        rule = str(body.get("portfolio_rule") or "mean")
        if rule in ("mean", "vote"):
            cmd += ["--portfolio-rule", rule]
    grid = body.get("grid")
    if grid:
        if not isinstance(grid, dict):
            return [], "grid must be an object"
        cmd += ["--grid", json.dumps(grid, ensure_ascii=False,
                                     separators=(",", ":")), "--run-grid"]
    if body.get("walk_forward"):
        cmd.append("--walk-forward")
    if body.get("cost_stress"):
        cmd.append("--cost-stress")
    cmd += ["-o", f"artifacts/{run_id}"]
    return cmd, ""


class Handler(BaseHTTPRequestHandler):
    server_version = "CryptoQuantConsole/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[console] " + (fmt % args) + "\n")

    def _send(self, body: bytes, ctype: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json_out(self, obj: Any, code: int = 200) -> None:
        self._send(json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json", code)

    def do_GET(self) -> None:
        u = urlparse(self.path)
        q = parse_qs(u.query)
        path = u.path
        if path in ("/", "/index.html"):
            self._send(render_page(build_bootstrap()).encode("utf-8"), "text/html")
            return
        if path == "/api/overview":
            self._json_out(build_overview())
            return
        if path == "/api/result":
            run = (q.get("run") or ["backtest"])[0]
            data = slim_run(run)
            self._json_out(data or {"error": "run not found"}, 404 if not data else 200)
            return
        if path == "/api/runs":
            self._json_out({"runs": list_runs()})
            return
        if path == "/api/acceptance":
            self._json_out(acceptance_summary())
            return
        if path == "/api/datasources":
            self._json_out({"sources": DATA_SOURCES, "rules": QUALITY_RULES})
            return
        if path == "/api/schema":
            self._json_out({"strategies": list_strategies(),
                            "cost": COST_SCHEMA, "intervals": list(INTERVAL_MS),
                            "run": RUN_DOCS})
            return
        if path == "/api/docs":
            name = (q.get("name") or [""])[0]
            if not re.fullmatch(r"[A-Za-z0-9_.-]+\.md", name):
                self._json_out({"error": "bad doc name"}, 400)
                return
            p = DOCS / name
            if name == "README.md":
                p = ROOT / name
            self._send(p.read_text(encoding="utf-8").encode("utf-8") if p.exists() else b"not found",
                       "text/plain", 200 if p.exists() else 404)
            return
        if path == "/report":
            run = (q.get("run") or ["backtest"])[0]
            p = _safe_run(run)
            if not p:
                self._send(b"run not found", "text/plain", 404)
                return
            rp = p.parent / "report.html"
            self._send(rp.read_bytes() if rp.exists() else b"no report.html",
                       "text/html", 200 if rp.exists() else 404)
            return
        self._send(b"not found", "text/plain", 404)

    def _bad(self, message: str) -> bool:
        self._json_out({"error": message}, 400)
        return False

    def do_POST(self) -> None:
        u = urlparse(self.path)
        if u.path != "/api/backtest":
            self._json_out({"error": "unknown endpoint"}, 404)
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except (ValueError, UnicodeDecodeError) as exc:
            self._json_out({"error": f"bad request: {exc}"}, 400)
            return
        if not isinstance(body, dict):
            self._bad("body must be an object")
            return
        run_id = "lab_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        cmd, err = build_backtest_command(body, run_id)
        if err:
            self._bad(err)
            return
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                                  text=True, encoding="utf-8", errors="replace",
                                  timeout=240)
            log = (proc.stdout or "") + (proc.stderr or "")
            ok = proc.returncode == 0
        except subprocess.TimeoutExpired:
            log, ok = "backtest timed out after 240s", False
        elapsed = round(time.perf_counter() - t0, 2)
        result = slim_run(run_id) if ok else None
        self._json_out({
            "ok": ok, "run": run_id, "command": " ".join(cmd),
            "elapsed": elapsed, "log": log[-4000:],
            "summary": (result or {}).get("summary"),
            "metrics": (result or {}).get("metrics"),
            "research": (result or {}).get("research", {}),
            "label": str(body.get("label") or ""),
        })


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CryptoQuant Sim local console")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--build-static", action="store_true",
                    help="write a standalone artifacts/console.html and exit")
    args = ap.parse_args(argv)
    if not TPL.exists():
        print(f"missing template: {TPL}")
        return 1
    STATIC_OUT.parent.mkdir(parents=True, exist_ok=True)
    STATIC_OUT.write_text(render_page(build_bootstrap()), encoding="utf-8")
    print(f"standalone snapshot -> {STATIC_OUT}")
    if args.build_static:
        return 0
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"console ready at http://127.0.0.1:{args.port}/  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
