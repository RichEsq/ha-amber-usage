"""Turn Amber usage intervals into hourly totals and running sums.

This module has no Home Assistant imports so it can be tested on its own.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

# Amber channel type -> the name used in statistic ids.
CHANNELS: dict[str, str] = {
    "general": "general",
    "controlledLoad": "controlled_load",
    "feedIn": "feed_in",
}


@dataclass(frozen=True)
class HourTotal:
    """Energy and money for one clock hour on one channel.

    For the feed-in channel, kwh is energy exported and cost is the amount
    earned (both positive in the normal case).
    """

    start: datetime
    kwh: float
    cost: float


@dataclass(frozen=True)
class StatRow:
    """One hourly statistics row: the hour's value and the running total."""

    start: datetime
    state: float
    sum: float


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def aggregate_hourly(intervals: Iterable[dict[str, Any]]) -> dict[str, list[HourTotal]]:
    """Group 5- or 30-minute usage intervals into complete clock hours per channel.

    Amber reports cost in cents including GST; totals are returned in dollars.
    Hours that are not fully covered by intervals are left out, so a partly
    published hour is never stored as if it were complete.
    """
    seen: set[tuple[str, str, datetime]] = set()
    # (channel, hour start) -> [kwh, cents, minutes]
    buckets: dict[tuple[str, datetime], list[float]] = {}

    for interval in intervals:
        channel = CHANNELS.get(interval.get("channelType", ""))
        if channel is None:
            continue
        try:
            duration = int(interval["duration"])
            # startTime carries a one-second offset, so derive the true start.
            start = _parse_time(interval["endTime"]) - timedelta(minutes=duration)
            kwh = float(interval["kwh"])
            cents = float(interval["cost"])
        except (KeyError, TypeError, ValueError):
            continue

        key = (channel, str(interval.get("channelIdentifier", "")), start)
        if key in seen:
            continue
        seen.add(key)

        if channel == "feed_in":
            # Exports are reported as negative kWh with a negative cost.
            kwh, cents = -kwh, -cents

        hour = start.replace(minute=0, second=0, microsecond=0)
        bucket = buckets.setdefault((channel, hour), [0.0, 0.0, 0.0])
        bucket[0] += kwh
        bucket[1] += cents
        bucket[2] += duration

    # Several meter registers can share a channel type; each contributes 60 minutes.
    registers: dict[str, set[str]] = {}
    for channel, identifier, _ in seen:
        registers.setdefault(channel, set()).add(identifier)

    result: dict[str, list[HourTotal]] = {}
    for (channel, hour), (kwh, cents, minutes) in sorted(buckets.items()):
        if minutes < 60 * len(registers[channel]):
            continue
        result.setdefault(channel, []).append(HourTotal(hour, kwh, cents / 100))
    return result


def running_sums(
    hours: Iterable[HourTotal], base_kwh: float, base_cost: float
) -> tuple[list[StatRow], list[StatRow]]:
    """Return energy and cost rows whose sums continue from the given baselines."""
    energy: list[StatRow] = []
    cost: list[StatRow] = []
    kwh_sum, cost_sum = base_kwh, base_cost
    for hour in hours:
        kwh_sum += hour.kwh
        cost_sum += hour.cost
        energy.append(StatRow(hour.start, hour.kwh, kwh_sum))
        cost.append(StatRow(hour.start, hour.cost, cost_sum))
    return energy, cost


def price_factor(unit: str | None) -> float:
    """Return what to multiply a price sensor's value by to get currency per kWh.

    Understands prices per Wh, kWh or MWh, and prices quoted in cents
    ("c/kWh", "¢/kWh"). Anything else is taken to be currency per kWh.
    """
    if not unit or "/" not in unit:
        return 1.0
    money, _, energy = unit.partition("/")
    factor = {"wh": 1000.0, "kwh": 1.0, "mwh": 0.001}.get(energy.strip().lower(), 1.0)
    if money.strip().lower() in ("c", "¢", "cent", "cents"):
        factor /= 100
    return factor


def estimate_hours(
    energy: dict[datetime, float | None],
    prices: dict[datetime, float | None],
    start: datetime,
    end: datetime,
) -> list[HourTotal]:
    """Estimate usage and cost for the hours from start up to, not including, end.

    energy holds the kWh a local meter recorded in each hour and prices the
    average price (currency per kWh) in each hour. An hour with no price uses
    the most recent earlier price. The estimate stops at the first hour the
    local meter has no reading for, so there are never holes in it.
    """
    hours: list[HourTotal] = []
    price: float | None = None
    for earlier in sorted(p for p in prices if p < start):
        if prices[earlier] is not None:
            price = prices[earlier]
    hour = start
    while hour < end:
        kwh = energy.get(hour)
        if kwh is None:
            break
        if prices.get(hour) is not None:
            price = prices[hour]
        if price is None:
            break
        kwh = max(kwh, 0.0)
        hours.append(HourTotal(hour, kwh, kwh * price))
        hour += timedelta(hours=1)
    return hours
