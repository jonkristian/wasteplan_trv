"""Next-pickup sensors for Wasteplan TRV, one per waste type."""
from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import TRVDataUpdateCoordinator, TRVEntity
from .const import CALENDAR_NAME, DOMAIN, LOCATION_ID

# Icons for the waste types TRV uses, by key; anything else gets the default.
WASTE_ICONS = {
  "matavfall": "mdi:food-apple-outline",
  "restavfall": "mdi:trash-can-outline",
  "papp_og_papir": "mdi:package-variant",
  "plastemballasje": "mdi:recycle",
  "glass_og_metallemballasje": "mdi:bottle-wine-outline",
}
DEFAULT_ICON = "mdi:delete-empty"


async def async_setup_entry(
  hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
  """Set up a next-pickup sensor for every waste type in the calendar."""
  coordinator: TRVDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
  known: set[str] = set()

  @callback
  def _add_new_waste_types() -> None:
    # Name each sensor after the latest label TRV uses for its key.
    labels = {pickup.key: pickup.waste_type for pickup in coordinator.data}
    if new := labels.keys() - known:
      known.update(new)
      async_add_entities(
        TRVNextPickupSensor(coordinator, entry, key, labels[key]) for key in sorted(new)
      )

  _add_new_waste_types()
  entry.async_on_unload(coordinator.async_add_listener(_add_new_waste_types))


class TRVNextPickupSensor(TRVEntity, SensorEntity):
  """The date of the next pickup of one waste type."""

  _attr_device_class = SensorDeviceClass.DATE

  def __init__(
    self,
    coordinator: TRVDataUpdateCoordinator,
    entry: ConfigEntry,
    key: str,
    waste_type: str,
  ) -> None:
    """Initialize the sensor."""
    super().__init__(coordinator, entry)
    self._key = key
    self._waste_type = waste_type
    # Same suffix as before 3.0, when it was the slug of the label.
    self._attr_unique_id = f"{entry.data[LOCATION_ID]}_{key}"
    self._attr_name = f"{entry.data[CALENDAR_NAME]} {waste_type}"
    self._attr_icon = WASTE_ICONS.get(key, DEFAULT_ICON)

  async def async_added_to_hass(self) -> None:
    """Refresh just after midnight so the date and countdown roll over."""
    await super().async_added_to_hass()
    self.async_on_remove(
      async_track_time_change(
        self.hass, self._async_midnight, hour=0, minute=0, second=1
      )
    )

  @callback
  def _async_midnight(self, _now: Any) -> None:
    self.async_write_ha_state()

  def _pickups(self) -> list[date]:
    return [
      pickup.day for pickup in self.coordinator.data if pickup.key == self._key
    ]

  @property
  def native_value(self) -> date | None:
    """Return the next pickup day, today included."""
    today = dt_util.now().date()
    return next((day for day in self._pickups() if day >= today), None)

  @property
  def extra_state_attributes(self) -> dict[str, Any]:
    """Return the countdown and the most recent pickup."""
    today = dt_util.now().date()
    past = [day for day in self._pickups() if day < today]
    upcoming = self.native_value
    return {
      "waste_type": self._waste_type,
      "days_until": (upcoming - today).days if upcoming else None,
      "last_pickup": past[-1].isoformat() if past else None,
      "days_since": (today - past[-1]).days if past else None,
    }
