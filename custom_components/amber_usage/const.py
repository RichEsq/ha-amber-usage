"""Constants for the Amber Electric Usage integration."""

from datetime import timedelta
import logging
from typing import Final

DOMAIN: Final = "amber_usage"
LOGGER = logging.getLogger(__package__)

CONF_SITE_ID: Final = "site_id"
CONF_NMI: Final = "nmi"

API_BASE_URL: Final = "https://api.amber.com.au/v1"
API_TOKEN_URL: Final = "https://app.amber.com.au/developers"
REQUEST_TIMEOUT: Final = 30

# Amber's usage endpoint serves at most 90 days of history.
BACKFILL_DAYS: Final = 90
# Days re-read before the last stored hour on every update, so that readings
# Amber first published as estimates are replaced once they become billable.
REFRESH_DAYS: Final = 3
# Days requested per API call.
CHUNK_DAYS: Final = 7

UPDATE_INTERVAL: Final = timedelta(hours=3)
