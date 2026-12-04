"""Import exchange-official historical klines into a quantbt-compatible CSV.

Downloads public monthly archives from Binance's market-data archive, verifies
each archive against its published SHA-256 checksum, and converts the raw
12-column kline rows into the CSV contract understood by CSVFeed.

This is an OFFLINE import tool: it performs plain GET requests for public
history files only. No account, no credentials, no signing, no trading paths.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

ARCHIVE_HOST = "https://data.binance.vision"
ARCHIVE_ROOT = "/data/spot/monthly/klines"
INTERVAL_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
    "30m": 1_800_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000,
}
OUT_HEADER = ["symbol", "open_time", "close_time", "open", "high", "low",
              "close", "volume", "is_closed", "synthetic", "source"]


def to_millis(v: int) -> int:
    """Archive files mix seconds / milliseconds / microseconds / nanoseconds.

    Real example: BTCUSDT-15m-2025-01.zip uses 1735689600000000 (microseconds),
    while older files use millisecond epochs. Normalising is mandatory: feeding
    microseconds into a millisecond pipeline silently drops every single bar.
    """
    a = abs(int(v))
    if a >= 10 ** 17:
        return int(v) // 1_000_000       # nanoseconds -> ms
    if a >= 10 ** 14:
        return int(v) // 1_000          # microseconds -> ms
    if a >= 10 ** 11:
        return int(v)                   # already milliseconds
    return int(v) * 1000                # seconds -> ms


def log(msg: str) -> None:
    print(msg, flush=True)


def _get(url: str, timeout: int = 30) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


def month_range(spec: str) -> List[str]:
    """Expand '2025-01:2025-03' or a single '2025-01' into YYYY-MM strings."""
    if ":" not in spec:
        return [spec]
    a, b = spec.split(":", 1)
    y1, m1 = (int(x) for x in a.split("-"))
    y2, m2 = (int(x) for x in b.split("-"))
    out: List[str] = []
    y, m = y1, m1
    while (y, m) <= (y2, m2) and len(out) < 240:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def verify_checksum(blob: bytes, checksum_text: str, label: str) -> str:
    """CHECKSUM files contain '<sha256>  <filename>'."""
    expected = checksum_text.strip().split()[0].lower()
    actual = hashlib.sha256(blob).hexdigest().lower()
    if expected != actual:
        raise RuntimeError(f"checksum mismatch for {label}: expected {expected}, got {actual}")
    return actual


def pair_from_exchange(exc_symbol: str) -> str:
    s = exc_symbol.upper()
    for quote in ("USDT", "USDC", "BUSD", "USD", "EUR", "BTC"):
        if s.endswith(quote) and len(s) > len(quote):
            return s[:-len(quote)] + "/" + quote
    return s


def fetch_month(exc_symbol: str, interval: str, month: str,
                timeout: int) -> Tuple[List[List[str]], str, str]:
    stem = f"{exc_symbol}-{interval}-{month}"
    base = f"{ARCHIVE_HOST}{ARCHIVE_ROOT}/{exc_symbol}/{interval}/{stem}"
    blob = _get(base + ".zip", timeout)
    digest = verify_checksum(blob, _get(base + ".zip.CHECKSUM", timeout).decode("utf-8"), stem)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        name = next((n for n in zf.namelist() if n.lower().endswith(".csv")), None)
        if not name:
            raise RuntimeError(f"no CSV inside archive {stem}")
        rows = [r for r in csv.reader(io.TextIOWrapper(zf.open(name), encoding="utf-8")) if r]
    return rows, digest, stem


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import verified exchange klines into CSV")
    ap.add_argument("--symbol", default="BTCUSDT", help="exchange symbol, e.g. BTCUSDT / ETHUSDT")
    ap.add_argument("--interval", default="15m", choices=sorted(INTERVAL_MS))
    ap.add_argument("--months", default="2025-01:2025-03", help="YYYY-MM or YYYY-MM:YYYY-MM")
    ap.add_argument("--out", default="", help="output CSV (default data/real/<SYMBOL>_<interval>.csv)")
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true", help="only print the URLs that would be fetched")
    args = ap.parse_args(argv)

    root = Path(__file__).resolve().parents[1]
    out = Path(args.out) if args.out else root / "data" / "real" / f"{args.symbol}_{args.interval}.csv"
    months = month_range(args.months)
    exc = args.symbol.upper().replace("/", "")
    pair = pair_from_exchange(exc)
    step = INTERVAL_MS[args.interval]

    if args.dry_run:
        for mo in months:
            stem = f"{exc}-{args.interval}-{mo}"
            log(f"{ARCHIVE_HOST}{ARCHIVE_ROOT}/{exc}/{args.interval}/{stem}.zip")
        return 0

    all_rows: List[Tuple[List[str], str]] = []
    provenance: List[Dict[str, str]] = []
    for mo in months:
        stem = f"{exc}-{args.interval}-{mo}"
        try:
            rows, digest, _ = fetch_month(exc, args.interval, mo, args.timeout)
        except Exception as exc_info:  # noqa: BLE001 - report and continue to next month
            log(f"[WARN] {mo}: {exc_info}")
            continue
        all_rows.extend((r, stem) for r in rows)
        provenance.append({"month": mo, "file": stem + ".zip", "sha256": digest,
                           "rows": str(len(rows))})
        log(f"[OK] {mo}: {len(rows)} rows, sha256={digest[:16]}...")

    if not all_rows:
        log("[FAIL] no data downloaded. Check network access and the month range.")
        return 1

    seen: Dict[int, List[str]] = {}
    bad = 0
    units = set()
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    for r, stem in all_rows:
        if len(r) < 7:
            bad += 1
            continue
        try:
            raw_ot, raw_ct = int(r[0]), int(r[6])
            ot, ct = to_millis(raw_ot), to_millis(raw_ct)
            o, h, l, c, v = (float(r[i]) for i in range(1, 6))
        except (ValueError, TypeError):
            bad += 1
            continue
        a = abs(raw_ot)
        units.add("ns" if a >= 10 ** 17 else "us" if a >= 10 ** 14 else "ms" if a >= 10 ** 11 else "s")
        if not (h >= max(o, c) and l <= min(o, c) and l > 0 and v >= 0):
            bad += 1
            continue
        if ct >= now_ms:
            continue  # never import an unfinished candle
        seen[ot] = [pair, str(ot), str(ct), r[1], r[2], r[3], r[4], r[5],
                    "1", "0", "binance-vision:" + stem]
    if bad and len(all_rows) and bad == len(all_rows):
        log("[FAIL] every row was rejected; check the archive's column layout")

    stamps = sorted(seen)
    gaps = sum(1 for a, b in zip(stamps, stamps[1:]) if b - a != step)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(OUT_HEADER)
        for ts in stamps:
            w.writerow(seen[ts])

    manifest = out.with_suffix(".manifest.json")
    manifest.write_text(json.dumps({
        "source": "binance-public-archive", "symbol": pair, "exchange_symbol": exc,
        "interval": args.interval, "months": months, "provenance": provenance,
        "rows": len(stamps), "rejected_rows": bad, "missing_bars_estimated": gaps,
        "timestamp_units_detected": sorted(units), "timestamp_output_unit": "milliseconds",
        "first_open_time": stamps[0] if stamps else None,
        "last_open_time": stamps[-1] if stamps else None,
        "timezone": "UTC", "imported_at_utc": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"[DONE] {out} | rows={len(stamps)} rejected={bad} gaps={gaps}")
    log(f"[DONE] provenance manifest: {manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
