"""Constants for the Amber Electric Usage integration."""

import logging
from typing import Final

DOMAIN: Final = "amber_usage"
LOGGER = logging.getLogger(__package__)

CONF_SITE_ID: Final = "site_id"
CONF_NMI: Final = "nmi"
# Optional: a local meter and a price sensor used to estimate the hours Amber
# has not published yet.
CONF_LOCAL_ENERGY: Final = "local_energy_entity"
CONF_PRICE: Final = "price_entity"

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
# Hours of estimates kept at most, if Amber stops publishing for a long time.
MAX_ESTIMATE_HOURS: Final = 7 * 24
# Minute past each hour at which usage is refreshed. Home Assistant compiles the
# previous hour's statistics just after the hour, so this follows shortly after.
UPDATE_MINUTE: Final = 4
