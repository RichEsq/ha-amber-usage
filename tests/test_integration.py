"""Tests that run the integration inside Home Assistant with a real recorder."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.amber_usage.const import CONF_NMI, CONF_SITE_ID, DOMAIN
from custom_components.amber_usage.coordinator import statistic_ids

from .conftest import SITE, SITE_ID, make_intervals

SITES_URL = "https://api.amber.com.au/v1/sites"
USAGE_URL = f"https://api.amber.com.au/v1/sites/{SITE_ID}/usage"
ENERGY_ID, COST_ID = statistic_ids(SITE_ID, "general")
NOW = datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc)
# Amber has published everything up to and including this NEM day.
PUBLISHED = date(2026, 12, 12)
EPOCH = datetime(2020, 1, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
async def auto_setup(recorder_mock, enable_custom_integrations, hass: HomeAssistant):
    """Start the recorder, allow the custom integration, and use Sydney time."""
    await hass.config.async_set_time_zone("Australia/Sydney")


def mock_usage(aioclient_mock: AiohttpClientMocker, requests: list, **kwargs) -> None:
    """Answer usage requests with generated intervals for the dates asked for."""

    async def respond(method, url, data):
        start = date.fromisoformat(url.query["startDate"])
        end = date.fromisoformat(url.query["endDate"])
        requests.append((start, end))
        return AiohttpClientMockResponse(
            method, url, json=make_intervals(start, end, not_after=PUBLISHED, **kwargs)
        )

    aioclient_mock.clear_requests()
    aioclient_mock.get(USAGE_URL, side_effect=respond)


def entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=SITE_ID,
        data={CONF_API_TOKEN: "psk_test", CONF_SITE_ID: SITE_ID, CONF_NMI: SITE["nmi"]},
    )


async def stored(hass: HomeAssistant, statistic_id: str) -> list:
    await async_wait_recording_done(hass)
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, EPOCH, None, {statistic_id}, "hour", None, {"sum", "state"}
    )
    return rows.get(statistic_id, [])


async def test_config_flow_single_site(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    freezer.move_to(NOW)
    aioclient_mock.get(SITES_URL, json=[SITE, {**SITE, "id": "old", "status": "closed"}])
    aioclient_mock.get(USAGE_URL, json=[])

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: " psk_test "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_API_TOKEN: "psk_test",
        CONF_SITE_ID: SITE_ID,
        CONF_NMI: "4100000000",
    }
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == "Bearer psk_test"


async def test_config_flow_rejected_token(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(SITES_URL, status=403)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "bad"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_API_TOKEN: "invalid_api_token"}


async def test_config_flow_several_sites(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    freezer.move_to(NOW)
    other = {**SITE, "id": "01OTHER", "nmi": "4100000001"}
    aioclient_mock.get(SITES_URL, json=[other, SITE])
    aioclient_mock.get(USAGE_URL, json=[])
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "psk_test"}
    )
    assert result["step_id"] == "site"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SITE_ID: SITE_ID}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_SITE_ID] == SITE_ID


async def test_first_run_backfills_ninety_days(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    freezer.move_to(NOW)
    requests: list = []
    mock_usage(aioclient_mock, requests)
    config_entry = entry()
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    # 02:00 UTC is 13:00 on 13 December in Sydney.
    assert requests[0][0] == date(2026, 12, 13) - timedelta(days=90)
    assert requests[-1][1] == date(2026, 12, 13)
    assert all((end - start).days <= 6 for start, end in requests)

    energy = await stored(hass, ENERGY_ID)
    cost = await stored(hass, COST_ID)
    days = (PUBLISHED - requests[0][0]).days + 1
    assert len(energy) == len(cost) == days * 24
    assert energy[0]["sum"] == pytest.approx(1.0)
    assert energy[-1]["sum"] == pytest.approx(days * 24.0)
    assert cost[-1]["sum"] == pytest.approx(days * 24 * 0.20)
    assert cost[-1]["state"] == pytest.approx(0.20)

    state = hass.states.get("sensor.amber_usage_4100000000_latest_usage_data")
    # The last published NEM day ends at 14:00 UTC.
    assert state.state == "2026-12-12T14:00:00+00:00"


async def test_later_run_rereads_recent_days_without_double_counting(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    freezer.move_to(NOW)
    requests: list = []
    mock_usage(aioclient_mock, requests)
    config_entry = entry()
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    before = await stored(hass, ENERGY_ID)

    # Amber revises the recent days: usage doubles in everything it re-serves.
    requests.clear()
    mock_usage(aioclient_mock, requests, kwh=1.0, cents=20.0)
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    after = await stored(hass, ENERGY_ID)

    # The last stored hour starts at midnight on the 13th in Sydney; three days
    # earlier is the 10th.
    assert requests[0][0] == date(2026, 12, 10)
    assert len(after) == len(before)
    reread = 3 * 24  # NEM days 10 to 12 December
    untouched = len(before) - reread
    assert after[untouched - 1]["sum"] == pytest.approx(before[untouched - 1]["sum"])
    assert after[untouched]["sum"] == pytest.approx(before[untouched - 1]["sum"] + 2.0)
    assert after[-1]["sum"] == pytest.approx(untouched * 1.0 + reread * 2.0)


async def test_history_stored_beforehand_is_continued(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    freezer.move_to(NOW)
    first_day = date(2026, 12, 13) - timedelta(days=90)
    # The hour immediately before the first hour the API will return.
    seeded_hour = datetime(first_day.year, first_day.month, first_day.day, 13, tzinfo=timezone.utc) - timedelta(days=1)
    async_add_external_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": "Seeded",
            "source": DOMAIN,
            "statistic_id": ENERGY_ID,
            "unit_class": "energy",
            "unit_of_measurement": "kWh",
        },
        [{"start": seeded_hour, "state": 5.0, "sum": 500.0}],
    )
    await async_wait_recording_done(hass)

    requests: list = []
    mock_usage(aioclient_mock, requests)
    config_entry = entry()
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    energy = await stored(hass, ENERGY_ID)
    assert energy[0]["sum"] == pytest.approx(500.0)
    assert energy[1]["sum"] == pytest.approx(501.0)
    cost = await stored(hass, COST_ID)
    assert cost[0]["sum"] == pytest.approx(0.20)


async def test_rejected_token_starts_reauth(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    freezer.move_to(NOW)
    aioclient_mock.get(USAGE_URL, status=403)
    config_entry = entry()
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]

    aioclient_mock.clear_requests()
    aioclient_mock.get(SITES_URL, json=[SITE])
    aioclient_mock.get(USAGE_URL, json=[])
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_API_TOKEN: "psk_new"}
    )
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_API_TOKEN] == "psk_new"


async def test_api_outage_retries_setup(
    recorder_mock, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    freezer.move_to(NOW)
    aioclient_mock.get(USAGE_URL, status=500)
    config_entry = entry()
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
