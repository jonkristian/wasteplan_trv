"""Constants for Wasteplan TRV integration."""
from logging import Logger, getLogger

LOGGER: Logger = getLogger(__package__)

NAME = "Wasteplan TRV"
DOMAIN = "wasteplan_trv"
ATTRIBUTION = "Data provided by Trondheim Renholdsverk"

CALENDAR_NAME = "calendar_name"
LOCATION_NAME = "address"
LOCATION_ID = "location"

# Which TRV API the entry's location ID belongs to. Entries made before trv/v1 have no
# value and get their ID looked up again from the address at setup.
LOCATION_API = "location_api"
LOCATION_API_VERSION = "trv/v1"
