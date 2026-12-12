"""Shared test helpers."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

NEM = timezone(timedelta(hours=10))
SITE_ID = "01ABCDEFGHJKMNPQRSTVWXYZ00"
SITE = {"id": SITE_ID, "nmi": "4100000000", "status": "active", "intervalLength": 30}


def make_intervals(
    start: date,
    end: date,
    *,
    kwh: float = 0.5,
    cents: float = 10.0,
    channel: str = "general",
    identifier: str = "E1",
    minutes: int = 30,
    not_after: date | None = None,
) -> list[dict[str, Any]]:
    """Build usage intervals for whole NEM days, the way the Amber API returns them."""
    intervals = []
    day = start
    while day <= end and (not_after is None or day <= not_after):
        begin = datetime(day.year, day.month, day.day, tzinfo=NEM)
        for index in range(24 * 60 // minutes):
            interval_start = begin + timedelta(minutes=minutes * index)
            interval_end = interval_start + timedelta(minutes=minutes)
            intervals.append(
                {
                    "type": "Usage",
                    "duration": minutes,
                    "date": day.isoformat(),
                    "startTime": (interval_start + timedelta(seconds=1))
                    .astimezone(timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "endTime": interval_end.astimezone(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    "channelType": channel,
                    "channelIdentifier": identifier,
                    "kwh": kwh,
                    "cost": cents,
                    "perKwh": cents / kwh if kwh else 0,
                    "quality": "billable",
                }
            )
        day += timedelta(days=1)
    return intervals
