"""Data package."""
from .base import BarView, DataFeed, DataFeedError, VisibilityError
from .validate import validate_bars
from .csv_feed import CSVFeed
from .synthetic import SyntheticFeed
from .binance import ALLOWED_HOSTS, ALLOWED_PATHS, BinancePublicFeed, ReadOnlyHTTP


def build_feed(cfg):
    """Factory: cfg['data']['source'] -> DataFeed instance."""
    d = cfg["data"]
    src = d["source"]
    if src == "csv":
        return CSVFeed(d["path"])
    if src == "synthetic":
        return SyntheticFeed(d)
    if src == "binance":
        return BinancePublicFeed(d)
    raise DataFeedError(f"unknown data source: {src!r}")


__all__ = [
    "BarView", "DataFeed", "DataFeedError", "VisibilityError", "validate_bars",
    "CSVFeed", "SyntheticFeed", "BinancePublicFeed", "ReadOnlyHTTP",
    "ALLOWED_HOSTS", "ALLOWED_PATHS", "build_feed",
]
