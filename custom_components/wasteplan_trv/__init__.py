"""Wasteplan TRV integration."""
from __future__ import annotations

from datetime import date, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
  CoordinatorEntity,
  DataUpdateCoordinator,
  UpdateFailed,
)
from homeassistant.util import dt as dt_util

from .api import (
  Pickup,
  TRVApiClient,
  TRVApiClientError,
  waste_type_key,
)
from .const import (
  ATTRIBUTION,
  DOMAIN,
  LOCATION_API,
  LOCATION_API_VERSION,
  LOCATION_ID,
  LOCATION_NAME,
  LOGGER,
)

PLATFORMS: list[Platform] = [
  Platform.CALENDAR,
  Platform.SENSOR,
]

STORAGE_VERSION = 1
# TRV only lists upcoming pickups, so keep past ones ourselves for this long.
HISTORY_DAYS = 90


def _storage_key(entry: ConfigEntry) -> str:
  """Return the storage key for an entry's cached calendar."""
  return f"{DOMAIN}.{entry.entry_id}"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
  """Set up this integration using UI."""
  client = TRVApiClient(session=async_get_clientsession(hass))
  if entry.data.get(LOCATION_API) != LOCATION_API_VERSION:
    await _async_migrate_location(hass, entry, client)

  coordinator = TRVDataUpdateCoordinator(hass=hass, entry=entry, client=client)

  await coordinator.async_config_entry_first_refresh()

  hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
  await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

  return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
  """Handle removal of an entry."""
  if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
    hass.data[DOMAIN].pop(entry.entry_id)
  return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
  """Delete the cached calendar when the entry is removed."""
  await Store(hass, STORAGE_VERSION, _storage_key(entry)).async_remove()
  ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))


def _issue_id(entry: ConfigEntry) -> str:
  return f"location_not_found_{entry.entry_id}"


def _normalize_address(address: str) -> str:
  return " ".join(address.split()).casefold()


# Sensor TRV's old API created for the notice it put in a waste type name in December 2026.
_OBSOLETE_SENSOR_SUFFIXES = ("_matavfall_obs_ny_app_se_trv_no",)


async def _async_migrate_location(
  hass: HomeAssistant, entry: ConfigEntry, client: TRVApiClient
) -> None:
  """Look up the entry's location ID on the current TRV API, keeping its entities.

  TRV's trv/v1 API uses different location IDs from wasteplan/v2, so find the stored
  address again and move the entities and device over to the new ID.
  """
  address: str = entry.data[LOCATION_NAME]
  try:
    locations = await client.async_lookup_address(address)
  except TRVApiClientError as exception:
    raise ConfigEntryNotReady(f"Could not look up {address} on TRV: {exception}") from exception

  matches = [
    location_id
    for location_id, name in locations.items()
    if _normalize_address(name) == _normalize_address(address)
  ]
  if len(matches) != 1:
    ir.async_create_issue(
      hass,
      DOMAIN,
      _issue_id(entry),
      is_fixable=False,
      severity=ir.IssueSeverity.ERROR,
      translation_key="location_not_found",
      translation_placeholders={"address": address},
    )
    raise ConfigEntryError(
      f"TRV has moved to a new API and {address} could not be matched to one location there; "
      "remove and add the integration again"
    )

  old_id: str = entry.data[LOCATION_ID]
  new_id = matches[0]
  LOGGER.info("Moving %s from TRV location %s to %s", address, old_id, new_id)

  entity_registry = er.async_get(hass)
  for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
    if entity.unique_id.endswith(_OBSOLETE_SENSOR_SUFFIXES):
      entity_registry.async_remove(entity.entity_id)

  @callback
  def _new_unique_id(entity: er.RegistryEntry) -> dict[str, str] | None:
    if entity.unique_id == old_id or entity.unique_id.startswith(f"{old_id}_"):
      return {"new_unique_id": new_id + entity.unique_id[len(old_id):]}
    return None

  await er.async_migrate_entries(hass, entry.entry_id, _new_unique_id)

  device_registry = dr.async_get(hass)
  for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
    if (DOMAIN, old_id) in device.identifiers:
      device_registry.async_update_device(
        device.id, new_identifiers=device.identifiers - {(DOMAIN, old_id)} | {(DOMAIN, new_id)}
      )

  hass.config_entries.async_update_entry(
    entry, data={**entry.data, LOCATION_ID: new_id, LOCATION_API: LOCATION_API_VERSION}
  )
  ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))


class TRVDataUpdateCoordinator(DataUpdateCoordinator[list[Pickup]]):
  """Class to manage fetching data from the API."""

  def __init__(
    self,
    hass: HomeAssistant,
    entry: ConfigEntry,
    client: TRVApiClient,
  ) -> None:
    """Initialize."""
    super().__init__(
      hass=hass,
      logger=LOGGER,
      config_entry=entry,
      name=DOMAIN,
      update_interval=timedelta(hours=5),
    )
    self.client = client
    self.location_id: str = entry.data[LOCATION_ID]
    self._store: Store[list[dict[str, str]]] = Store(hass, STORAGE_VERSION, _storage_key(entry))
    self._using_cache = False

  async def _async_update_data(self) -> list[Pickup]:
    """Fetch the pickup calendar, falling back to the last known one while TRV is down."""
    known = self.data if self.data is not None else await self._async_load_cache()
    try:
      fetched = await self.client.async_get_pickups(self.location_id)
    except TRVApiClientError as exception:
      if known is None:
        raise UpdateFailed(str(exception)) from exception
      if not self._using_cache:
        LOGGER.warning("TRV is unavailable, showing the last known calendar: %s", exception)
        self._using_cache = True
      return self._prune(known)

    if self._using_cache:
      LOGGER.info("TRV is available again")
      self._using_cache = False

    # Past pickups come from what we already had, upcoming ones from TRV.
    today = dt_util.now().date()
    past = {pickup for pickup in known or [] if pickup.day < today}
    pickups = self._prune(sorted(past | set(fetched)))
    if pickups != self.data:
      await self._store.async_save(
        [
          {"day": pickup.day.isoformat(), "waste_type": pickup.waste_type, "key": pickup.key}
          for pickup in pickups
        ]
      )
    return pickups

  @staticmethod
  def _prune(pickups: list[Pickup]) -> list[Pickup]:
    """Drop pickups older than the history window."""
    oldest = dt_util.now().date() - timedelta(days=HISTORY_DAYS)
    return [pickup for pickup in pickups if pickup.day >= oldest]

  async def _async_load_cache(self) -> list[Pickup] | None:
    """Load the last known calendar from disk."""
    if (data := await self._store.async_load()) is None:
      return None
    try:
      # Caches written before 3.0 have no key; the label's slug matches TRV's key.
      return [
        Pickup(
          date.fromisoformat(item["day"]),
          item["waste_type"],
          item.get("key") or waste_type_key(item["waste_type"]),
        )
        for item in data
      ]
    except (KeyError, TypeError, ValueError):
      LOGGER.warning("Ignoring unreadable calendar cache")
      return None


class TRVEntity(CoordinatorEntity[TRVDataUpdateCoordinator]):
  """Representation of a Wasteplan entity."""

  _attr_attribution = ATTRIBUTION

  def __init__(
    self,
    coordinator: TRVDataUpdateCoordinator,
    entry: ConfigEntry,
  ) -> None:
    """Initialize Wasteplan entity."""
    super().__init__(coordinator=coordinator)
    self._attr_device_info = DeviceInfo(
      identifiers={(DOMAIN, str(entry.data[LOCATION_ID]))},
      entry_type=DeviceEntryType.SERVICE,
      configuration_url="https://github.com/jonkristian/wasteplan_trv",
      manufacturer="Trondheim Renholdsverk",
      name="Trondheim Renholdsverk",
    )
