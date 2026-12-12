"""Fetch metered usage from Amber and store it as long-term statistics."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_TOKEN, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .api import AmberApiClient, AmberApiError, AmberAuthError
from .const import (
    BACKFILL_DAYS,
    CHUNK_DAYS,
    CONF_NMI,
    CONF_SITE_ID,
    DOMAIN,
    LOGGER,
    REFRESH_DAYS,
    UPDATE_INTERVAL,
)
from .usage import CHANNELS, StatRow, aggregate_hourly, running_sums

type AmberUsageConfigEntry = ConfigEntry[AmberUsageCoordinator]

CHANNEL_NAMES = {
    "general": "general",
    "controlled_load": "controlled load",
    "feed_in": "feed-in",
}


@dataclass(frozen=True)
class UsageSummary:
    """What the last update found."""

    latest_data: datetime | None
    """End of the most recent complete hour of metered data stored."""


def statistic_ids(site_id: str, channel: str) -> tuple[str, str]:
    """Return the energy and cost statistic ids for a channel of a site."""
    site = re.sub(r"[^0-9a-z]+", "_", site_id.lower()).strip("_")
    return (
        f"{DOMAIN}:{site}_{channel}_energy",
        f"{DOMAIN}:{site}_{channel}_cost",
    )


class AmberUsageCoordinator(DataUpdateCoordinator[UsageSummary]):
    """Periodically import Amber's metered usage into statistics."""

    config_entry: AmberUsageConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AmberUsageConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.site_id: str = entry.data[CONF_SITE_ID]
        self.nmi: str = entry.data.get(CONF_NMI) or self.site_id
        self.api = AmberApiClient(
            async_get_clientsession(hass), entry.data[CONF_API_TOKEN]
        )

    async def _async_update_data(self) -> UsageSummary:
        today = dt_util.now().date()
        recorder = get_instance(self.hass)

        last_start = await recorder.async_add_executor_job(self._last_stored_start)
        if last_start is None:
            start_date = today - timedelta(days=BACKFILL_DAYS)
        else:
            start_date = max(
                dt_util.as_local(last_start).date() - timedelta(days=REFRESH_DAYS),
                today - timedelta(days=BACKFILL_DAYS),
            )

        try:
            intervals = await self._async_fetch(start_date, today)
        except AmberAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AmberApiError as err:
            raise UpdateFailed(str(err)) from err

        latest = last_start + timedelta(hours=1) if last_start else None
        for channel, hours in aggregate_hourly(intervals).items():
            energy_id, cost_id = statistic_ids(self.site_id, channel)
            first = hours[0].start
            base_kwh, base_cost = await recorder.async_add_executor_job(
                self._baselines, energy_id, cost_id, first
            )
            energy_rows, cost_rows = running_sums(hours, base_kwh, base_cost)
            self._store(channel, energy_id, cost_id, energy_rows, cost_rows)
            LOGGER.debug(
                "Stored %s hours of %s usage from %s", len(hours), channel, first
            )
            if channel == "general":
                latest = hours[-1].start + timedelta(hours=1)

        return UsageSummary(latest_data=latest)

    async def _async_fetch(self, start: date, end: date) -> list[dict[str, Any]]:
        """Read usage for a date range, a few days per request."""
        intervals: list[dict[str, Any]] = []
        chunk_start = start
        while chunk_start <= end:
            chunk_end = min(chunk_start + timedelta(days=CHUNK_DAYS - 1), end)
            intervals.extend(
                await self.api.async_get_usage(self.site_id, chunk_start, chunk_end)
            )
            chunk_start = chunk_end + timedelta(days=1)
        return intervals

    def _last_stored_start(self) -> datetime | None:
        """Return the start of the newest stored hour on any channel."""
        newest: float | None = None
        for channel in CHANNELS.values():
            energy_id, _ = statistic_ids(self.site_id, channel)
            last = get_last_statistics(self.hass, 1, energy_id, False, set())
            if last and (newest is None or last[energy_id][0]["start"] > newest):
                newest = last[energy_id][0]["start"]
        return dt_util.utc_from_timestamp(newest) if newest is not None else None

    def _baselines(
        self, energy_id: str, cost_id: str, first: datetime
    ) -> tuple[float, float]:
        """Return the running totals to continue from, just before an hour."""
        return (
            self._sum_before(energy_id, first),
            self._sum_before(cost_id, first),
        )

    def _sum_before(self, statistic_id: str, first: datetime) -> float:
        """Return the sum of the newest row that starts before the given hour."""
        rows = statistics_during_period(
            self.hass,
            first - timedelta(hours=1),
            first,
            {statistic_id},
            "hour",
            None,
            {"sum"},
        ).get(statistic_id)
        if rows:
            return rows[-1].get("sum") or 0.0
        # No row for the hour immediately before: fall back to the newest row,
        # provided it is older than the hours about to be written.
        last = get_last_statistics(self.hass, 1, statistic_id, False, {"sum"})
        if last and last[statistic_id][0]["start"] < first.timestamp():
            return last[statistic_id][0].get("sum") or 0.0
        return 0.0

    def _store(
        self,
        channel: str,
        energy_id: str,
        cost_id: str,
        energy_rows: list[StatRow],
        cost_rows: list[StatRow],
    ) -> None:
        label = f"Amber {self.nmi} {CHANNEL_NAMES[channel]}"
        money = "earnings" if channel == "feed_in" else "cost"
        async_add_external_statistics(
            self.hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"{label} energy",
                source=DOMAIN,
                statistic_id=energy_id,
                unit_class=EnergyConverter.UNIT_CLASS,
                unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            ),
            [StatisticData(start=r.start, state=r.state, sum=r.sum) for r in energy_rows],
        )
        async_add_external_statistics(
            self.hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"{label} {money}",
                source=DOMAIN,
                statistic_id=cost_id,
                unit_class=None,
                unit_of_measurement=self.hass.config.currency,
            ),
            [StatisticData(start=r.start, state=r.state, sum=r.sum) for r in cost_rows],
        )
