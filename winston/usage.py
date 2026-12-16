"""Keeps a local record of Claude API usage and estimates what it cost.

The figures are estimates from published list prices; web search fees are not included.
The Claude Console (platform.claude.com) is the authority on what you were billed.
"""
from __future__ import annotations

import datetime
import json
import threading

from .config import ROOT

LOG_PATH = ROOT / "usage.jsonl"
_lock = threading.Lock()

# US dollars per million tokens: (input, output, cache read). Cache writes cost 1.25x input.
_PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
}
_FAST_MULTIPLIER = 2.0


def cost_of(model: str, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int,
            fast: bool = False) -> float | None:
    """Estimated dollars for one API call, or None for a model with no known price."""
    price = next((p for name, p in sorted(_PRICES.items(), key=lambda kv: -len(kv[0])) if model.startswith(name)), None)
    if price is None:
        return None
    p_in, p_out, p_read = price
    dollars = (input_tokens * p_in + output_tokens * p_out + cache_read * p_read + cache_write * p_in * 1.25) / 1e6
    return dollars * (_FAST_MULTIPLIER if fast else 1.0)


def record(model: str, usage, fast: bool = False) -> None:
    """Append one API call to the log. `usage` is the SDK's usage object."""
    entry = {
        "time": datetime.datetime.now().isoformat(timespec="seconds"),
        "model": model,
        "fast": fast,
        "input": usage.input_tokens or 0,
        "output": usage.output_tokens or 0,
        "cache_read": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "cache_write": getattr(usage, "cache_creation_input_tokens", 0) or 0,
    }
    entry["cost"] = cost_of(entry["model"], entry["input"], entry["output"], entry["cache_read"],
                            entry["cache_write"], fast)
    with _lock, LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def _entries() -> list[dict]:
    if not LOG_PATH.exists():
        return []
    entries = []
    for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # a half-written line from a crash
    return entries


def daily(days: int = 14, now: datetime.datetime | None = None) -> list[dict]:
    """Estimated cost and request count for each of the last `days` days, oldest first."""
    today = (now or datetime.datetime.now()).date()
    span = [today - datetime.timedelta(days=n) for n in range(days - 1, -1, -1)]
    rows = {day: {"day": day.isoformat(), "label": f"{day:%b} {day.day}", "short": str(day.day), "cost": 0.0, "calls": 0}
            for day in span}
    for entry in _entries():
        try:
            row = rows.get(datetime.datetime.fromisoformat(entry["time"]).date())
        except (KeyError, ValueError):
            continue
        if row is not None:
            row["calls"] += 1
            row["cost"] += entry.get("cost") or 0.0
    return list(rows.values())


def summary(now: datetime.datetime | None = None) -> dict[str, dict]:
    """Totals for today, the last 7 days, and all time, plus a per-model breakdown."""
    now = now or datetime.datetime.now()
    periods = {
        "Today": now.replace(hour=0, minute=0, second=0, microsecond=0),
        "Last 7 days": now - datetime.timedelta(days=7),
        "All time": datetime.datetime.min,
    }
    blank = lambda: {"calls": 0, "input": 0, "output": 0, "cost": 0.0, "unpriced": 0}  # noqa: E731
    totals = {name: blank() for name in periods}
    models: dict[str, dict] = {}
    for entry in _entries():
        try:
            when = datetime.datetime.fromisoformat(entry["time"])
        except (KeyError, ValueError):
            continue
        tokens_in = entry.get("input", 0) + entry.get("cache_read", 0) + entry.get("cache_write", 0)
        buckets = [totals[name] for name, since in periods.items() if when >= since]
        buckets.append(models.setdefault(entry.get("model", "unknown"), blank()))
        for bucket in buckets:
            bucket["calls"] += 1
            bucket["input"] += tokens_in
            bucket["output"] += entry.get("output", 0)
            if entry.get("cost") is None:
                bucket["unpriced"] += 1
            else:
                bucket["cost"] += entry["cost"]
    return {"periods": totals, "models": models}
