"""Minimal async client for the parts of the Amber Electric API this integration uses."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import aiohttp

from .const import API_BASE_URL, REQUEST_TIMEOUT


class AmberApiError(Exception):
    """The Amber API could not be reached or returned an error."""


class AmberAuthError(AmberApiError):
    """The Amber API rejected the API token."""


class AmberApiClient:
    """Read sites and metered usage from the Amber Electric API."""

    def __init__(self, session: aiohttp.ClientSession, token: str) -> None:
        """Initialise the client."""
        self._session = session
        self._token = token

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        try:
            async with self._session.get(
                f"{API_BASE_URL}{path}",
                params=params,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/json",
                },
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                if response.status in (401, 403):
                    raise AmberAuthError(f"Amber rejected the API token ({response.status})")
                if response.status >= 400:
                    raise AmberApiError(f"Amber API returned HTTP {response.status} for {path}")
                return await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise AmberApiError(f"Error talking to the Amber API: {err}") from err

    async def async_get_sites(self) -> list[dict[str, Any]]:
        """Return the sites the token can read."""
        return await self._get("/sites")

    async def async_get_usage(
        self, site_id: str, start_date: date, end_date: date
    ) -> list[dict[str, Any]]:
        """Return metered usage intervals between two dates (inclusive)."""
        return await self._get(
            f"/sites/{site_id}/usage",
            {"startDate": start_date.isoformat(), "endDate": end_date.isoformat()},
        )
