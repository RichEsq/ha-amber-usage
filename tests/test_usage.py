"""Tests for the interval aggregation, which needs no Home Assistant."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from custom_components.amber_usage.usage import HourTotal, aggregate_hourly, running_sums

from .conftest import make_intervals

DAY = date(2026, 12, 1)


def test_half_hours_become_hours_in_dollars() -> None:
    hours = aggregate_hourly(make_intervals(DAY, DAY))["general"]
    assert len(hours) == 24
    # NEM midnight is 14:00 UTC the day before.
    assert hours[0].start == datetime(2026, 11, 30, 14, tzinfo=timezone.utc)
    assert hours[0].kwh == pytest.approx(1.0)
    assert hours[0].cost == pytest.approx(0.20)


def test_five_minute_intervals() -> None:
    hours = aggregate_hourly(make_intervals(DAY, DAY, minutes=5, kwh=0.1, cents=2))["general"]
    assert len(hours) == 24
    assert hours[5].kwh == pytest.approx(1.2)
    assert hours[5].cost == pytest.approx(0.24)


def test_incomplete_hour_is_left_out() -> None:
    intervals = make_intervals(DAY, DAY)[:-1]
    assert len(aggregate_hourly(intervals)["general"]) == 23


def test_duplicates_are_counted_once() -> None:
    intervals = make_intervals(DAY, DAY)
    hours = aggregate_hourly(intervals + intervals)["general"]
    assert sum(h.kwh for h in hours) == pytest.approx(24.0)


def test_two_registers_on_one_channel_are_added() -> None:
    intervals = make_intervals(DAY, DAY) + make_intervals(DAY, DAY, identifier="E2")
    hours = aggregate_hourly(intervals)["general"]
    assert len(hours) == 24
    assert hours[0].kwh == pytest.approx(2.0)


def test_feed_in_is_made_positive() -> None:
    intervals = make_intervals(DAY, DAY, channel="feedIn", kwh=-0.5, cents=-3)
    hours = aggregate_hourly(intervals)["feed_in"]
    assert hours[0].kwh == pytest.approx(1.0)
    assert hours[0].cost == pytest.approx(0.06)


def test_negative_price_reduces_cost() -> None:
    hours = aggregate_hourly(make_intervals(DAY, DAY, cents=-5))["general"]
    assert hours[0].cost == pytest.approx(-0.10)


def test_unknown_channels_and_bad_rows_are_ignored() -> None:
    intervals = make_intervals(DAY, DAY, channel="mystery") + [{"channelType": "general"}]
    assert aggregate_hourly(intervals) == {}


def test_running_sums_continue_from_baseline() -> None:
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    hours = [HourTotal(start.replace(hour=h), 1.5, 0.3) for h in range(3)]
    energy, cost = running_sums(hours, 100.0, 20.0)
    assert [row.sum for row in energy] == pytest.approx([101.5, 103.0, 104.5])
    assert [row.sum for row in cost] == pytest.approx([20.3, 20.6, 20.9])
    assert energy[0].state == pytest.approx(1.5)
