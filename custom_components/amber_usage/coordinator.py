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
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_API_TOKEN,
    UnitOfEnergy,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .api import AmberApiClient, AmberApiError, AmberAuthError
from .const import (
    BACKFILL_DAYS,
    CHUNK_DAYS,
    CONF_LOCAL_ENERGY,
    CONF_NMI,
    CONF_PRICE,
    CONF_SITE_ID,
    DOMAIN,
    LOGGER,
    MAX_ESTIMATE_HOURS,
    REFRESH_DAYS,
)
from .usage import (
    CHANNELS,
    HourTotal,
    StatRow,
    aggregate_hourly,
    estimate_hours,
    price_factor,
    running_sums,
)

type AmberUsageConfigEntry = ConfigEntry[AmberUsageCoordinator]

CHANNEL_NAMES = {
    "general": "general",
    "controlled_load": "controlled load",
    "feed_in": "feed-in",
}
# The channel a local whole-house meter stands in for.
ESTIMATED_CHANNEL = "general"
STORAGE_VERSION = 1
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class UsageSummary:
    """What the last update found."""

    latest_data: datetime | None
    """End of the most recent hour of metered data from Amber."""

    estimated_to: datetime | None
    """End of the most recent hour filled in with an estimate, if any."""


def statistic_ids(site_id: str, channel: str) -> tuple[str, str]:
    """Return the energy and cost statistic ids for a channel of a site."""
    site = re.sub(r"[^0-9a-z]+", "_", site_id.lower()).strip("_")
    return (
        f"{DOMAIN}:{site}_{channel}_energy",
        f"{DOMAIN}:{site}_{channel}_cost",
    )


class AmberUsageCoordinator(DataUpdateCoordinator[UsageSummary]):
    """Import Amber's metered usage into statistics.

    Refreshes are requested once an hour by the integration's setup; there is
    no polling interval of its own.
    """

    config_entry: AmberUsageConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AmberUsageConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(hass, LOGGER, config_entry=entry, name=DOMAIN)
        self.site_id: str = entry.data[CONF_SITE_ID]
        self.nmi: str = entry.data.get(CONF_NMI) or self.site_id
        self.api = AmberApiClient(
            async_get_clientsession(hass), entry.data[CONF_API_TOKEN]
        )
        self._local_energy: str | None = entry.options.get(CONF_LOCAL_ENERGY)
        self._price: str | None = entry.options.get(CONF_PRICE)
        # Remembers, per channel, the last hour that came from Amber. Hours
        # stored after it are estimates that still need replacing.
        self._store: Store[dict[str, float]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._last_metered: dict[str, float] | None = None

    async def _async_update_data(self) -> UsageSummary:
        recorder = get_instance(self.hass)
        if self._last_metered is None:
            self._last_metered = await self._store.async_load() or {}
            if not self._last_metered:
                # First run of this version: everything stored so far is metered.
                self._last_metered = await recorder.async_add_executor_job(
                    self._stored_starts
                )

        today = dt_util.now().date()
        earliest = today - timedelta(days=BACKFILL_DAYS)
        if self._last_metered:
            newest = dt_util.utc_from_timestamp(max(self._last_metered.values()))
            start_date = max(
                dt_util.as_local(newest).date() - timedelta(days=REFRESH_DAYS),
                earliest,
            )
        else:
            start_date = earliest

        try:
            intervals = await self._async_fetch(start_date, today)
        except AmberAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AmberApiError as err:
            raise UpdateFailed(str(err)) from err

        metered = aggregate_hourly(intervals)
        for channel, hours in metered.items():
            self._last_metered[channel] = max(
                hours[-1].start.timestamp(), self._last_metered.get(channel, 0.0)
            )

        # Hours after the last metered one: estimated from the local meter when
        # one is configured, otherwise whatever is already stored there, so the
        # running totals stay continuous in either case.
        tails: dict[str, list[HourTotal]] = {}
        estimated_to: datetime | None = None
        for channel, last in self._last_metered.items():
            after = dt_util.utc_from_timestamp(last) + HOUR
            if channel == ESTIMATED_CHANNEL and self._local_energy and self._price:
                tail = await recorder.async_add_executor_job(self._estimate, after)
                if tail:
                    estimated_to = tail[-1].start + HOUR
            else:
                tail = []
            if not tail:
                tail = await recorder.async_add_executor_job(
                    self._stored_after, channel, after
                )
            if tail:
                tails[channel] = tail

        for channel in sorted(set(metered) | set(tails)):
            hours = metered.get(channel, []) + tails.get(channel, [])
            energy_id, cost_id = statistic_ids(self.site_id, channel)
            base_kwh, base_cost = await recorder.async_add_executor_job(
                self._baselines, energy_id, cost_id, hours[0].start
            )
            energy_rows, cost_rows = running_sums(hours, base_kwh, base_cost)
            self._store_rows(channel, energy_id, cost_id, energy_rows, cost_rows)
            LOGGER.debug(
                "Stored %s metered and %s later hours of %s usage from %s",
                len(metered.get(channel, [])),
                len(tails.get(channel, [])),
                channel,
                hours[0].start,
            )

        await self._store.async_save(self._last_metered)

        last_general = self._last_metered.get(ESTIMATED_CHANNEL)
        return UsageSummary(
            latest_data=(
                dt_util.utc_from_timestamp(last_general) + HOUR
                if last_general is not None
                else None
            ),
            estimated_to=estimated_to,
        )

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

    def _stored_starts(self) -> dict[str, float]:
        """Return the start of the newest stored hour of each channel."""
        starts: dict[str, float] = {}
        for channel in CHANNELS.values():
            energy_id, _ = statistic_ids(self.site_id, channel)
            last = get_last_statistics(self.hass, 1, energy_id, False, set())
            if last:
                starts[channel] = last[energy_id][0]["start"]
        return starts

    def _estimate(self, after: datetime) -> list[HourTotal]:
        """Estimate the complete hours from one hour up to now from the local meter."""
        assert self._local_energy and self._price
        end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        start = max(after, end - MAX_ESTIMATE_HOURS * HOUR)
        if start >= end:
            return []
        rows = statistics_during_period(
            self.hass,
            start - HOUR,
            end,
            {self._local_energy, self._price},
            "hour",
            {"energy": UnitOfEnergy.KILO_WATT_HOUR},
            {"change", "mean"},
        )
        state = self.hass.states.get(self._price)
        factor = price_factor(
            state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
        )
        energy = {
            dt_util.utc_from_timestamp(row["start"]): row.get("change")
            for row in rows.get(self._local_energy, [])
        }
        prices = {
            dt_util.utc_from_timestamp(row["start"]): (
                row["mean"] * factor if row.get("mean") is not None else None
            )
            for row in rows.get(self._price, [])
        }
        return estimate_hours(energy, prices, start, end)

    def _stored_after(self, channel: str, after: datetime) -> list[HourTotal]:
        """Return the hours already stored from a given hour onwards."""
        energy_id, cost_id = statistic_ids(self.site_id, channel)
        rows = statistics_during_period(
            self.hass, after, None, {energy_id, cost_id}, "hour", None, {"state"}
        )
        costs = {row["start"]: row.get("state") for row in rows.get(cost_id, [])}
        return [
            HourTotal(
                dt_util.utc_from_timestamp(row["start"]),
                row.get("state") or 0.0,
                costs.get(row["start"]) or 0.0,
            )
            for row in rows.get(energy_id, [])
        ]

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
            self.hass, first - HOUR, first, {statistic_id}, "hour", None, {"sum"}
        ).get(statistic_id)
        if rows:
            return rows[-1].get("sum") or 0.0
        # No row for the hour immediately before: fall back to the newest row,
        # provided it is older than the hours about to be written.
        last = get_last_statistics(self.hass, 1, statistic_id, False, {"sum"})
        if last and last[statistic_id][0]["start"] < first.timestamp():
            return last[statistic_id][0].get("sum") or 0.0
        return 0.0

    def _store_rows(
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
