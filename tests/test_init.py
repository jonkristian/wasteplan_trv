"""Tests for pickup history, the offline cache, sensors and the calendar."""
from datetime import date, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.wasteplan_trv import HISTORY_DAYS, TRVDataUpdateCoordinator
from custom_components.wasteplan_trv.api import Pickup, TRVApiClientCommunicationError, waste_type_key
from custom_components.wasteplan_trv.const import (
  CALENDAR_NAME,
  DOMAIN,
  LOCATION_API,
  LOCATION_API_VERSION,
  LOCATION_ID,
  LOCATION_NAME,
)

TODAY = date(2026, 12, 8)
NOON = "2026-12-08 12:00:00+01:00"


def _p(day: date, waste_type: str) -> Pickup:
  return Pickup(day, waste_type, waste_type_key(waste_type))


def _entry() -> MockConfigEntry:
  return MockConfigEntry(
    domain=DOMAIN,
    title="Testveien 1",
    data={
      CALENDAR_NAME: "Tommeplan",
      LOCATION_NAME: "Testveien 1",
      LOCATION_ID: "loc-1",
      LOCATION_API: LOCATION_API_VERSION,
    },
  )


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
  entry = _entry()
  entry.add_to_hass(hass)
  assert await hass.config_entries.async_setup(entry.entry_id)
  await hass.async_block_till_done()
  return entry


def _coordinator(hass, entry) -> TRVDataUpdateCoordinator:
  return hass.data[DOMAIN][entry.entry_id]


async def _refresh(hass, entry) -> None:
  await _coordinator(hass, entry).async_refresh()
  await hass.async_block_till_done()


async def test_sensors_and_same_day_pickups(hass, freezer, mock_pickups):
  """One sensor per waste type; two pickups on the same day both show up."""
  await hass.config.async_set_time_zone("Europe/Oslo")
  freezer.move_to(NOON)
  mock_pickups.return_value = [
    _p(TODAY + timedelta(days=1), "Matavfall"),
    _p(TODAY + timedelta(days=1), "Plastemballasje"),
    _p(TODAY + timedelta(days=8), "Matavfall"),
  ]
  await _setup(hass)

  mat = hass.states.get("sensor.trondheim_renholdsverk_tommeplan_matavfall")
  plast = hass.states.get("sensor.trondheim_renholdsverk_tommeplan_plastemballasje")
  assert mat.state == plast.state == "2026-12-09"
  assert mat.attributes["days_until"] == 1
  assert mat.attributes["last_pickup"] is None
  assert plast.attributes["icon"] == "mdi:recycle"

  start = dt_util.start_of_local_day(TODAY + timedelta(days=1))
  result = await hass.services.async_call(
    "calendar", "get_events",
    {"entity_id": "calendar.trondheim_renholdsverk_tommeplan", "start_date_time": start, "end_date_time": start + timedelta(days=1)},
    blocking=True, return_response=True,
  )
  assert sorted(e["summary"] for e in result["calendar.trondheim_renholdsverk_tommeplan"]["events"]) == ["Matavfall", "Plastemballasje"]


async def test_past_pickups_are_kept(hass, freezer, mock_pickups):
  """Once a pickup drops off TRV's list it stays in the calendar and sensors (#18)."""
  await hass.config.async_set_time_zone("Europe/Oslo")
  freezer.move_to(NOON)
  mock_pickups.return_value = [_p(TODAY, "Restavfall"), _p(TODAY + timedelta(days=14), "Restavfall")]
  entry = await _setup(hass)

  freezer.move_to("2026-12-10 12:00:00+01:00")
  mock_pickups.return_value = [_p(TODAY + timedelta(days=14), "Restavfall")]
  await _refresh(hass, entry)

  assert _coordinator(hass, entry).data == [
    _p(TODAY, "Restavfall"), _p(TODAY + timedelta(days=14), "Restavfall"),
  ]
  state = hass.states.get("sensor.trondheim_renholdsverk_tommeplan_restavfall")
  assert state.state == "2026-12-22"
  assert state.attributes["last_pickup"] == "2026-12-08"
  assert state.attributes["days_since"] == 2
  assert state.attributes["days_until"] == 12

  # Past pickups go once they are older than the history window.
  freezer.move_to(dt_util.now() + timedelta(days=HISTORY_DAYS))
  mock_pickups.return_value = []
  await _refresh(hass, entry)
  assert _coordinator(hass, entry).data == [_p(TODAY + timedelta(days=14), "Restavfall")]


async def test_history_survives_restart(hass, hass_storage, freezer, mock_pickups):
  """History saved by an earlier run is merged with fresh data at startup."""
  await hass.config.async_set_time_zone("Europe/Oslo")
  freezer.move_to(NOON)
  entry = _entry()
  hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
    "version": 1, "key": f"{DOMAIN}.{entry.entry_id}",
    "data": [{"day": "2026-12-01", "waste_type": "Matavfall"}, {"day": "2026-12-09", "waste_type": "Matavfall"}],
  }
  mock_pickups.return_value = [_p(TODAY + timedelta(days=2), "Matavfall")]
  entry.add_to_hass(hass)
  assert await hass.config_entries.async_setup(entry.entry_id)
  await hass.async_block_till_done()

  # The past pickup is kept; the stale future one (rescheduled by TRV) is not.
  assert _coordinator(hass, entry).data == [
    _p(date(2026, 12, 1), "Matavfall"), _p(date(2026, 12, 10), "Matavfall"),
  ]
  assert hass.states.get("sensor.trondheim_renholdsverk_tommeplan_matavfall").attributes["days_since"] == 7


async def test_cache_used_when_trv_is_down(hass, hass_storage, freezer, mock_pickups):
  """If TRV fails at startup, the stored calendar is used instead."""
  await hass.config.async_set_time_zone("Europe/Oslo")
  freezer.move_to(NOON)
  entry = _entry()
  hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
    "version": 1, "key": f"{DOMAIN}.{entry.entry_id}",
    "data": [{"day": "2026-12-11", "waste_type": "Matavfall"}],
  }
  mock_pickups.side_effect = TRVApiClientCommunicationError("TRV returned HTTP 500")
  entry.add_to_hass(hass)
  assert await hass.config_entries.async_setup(entry.entry_id)
  await hass.async_block_till_done()
  assert hass.states.get("sensor.trondheim_renholdsverk_tommeplan_matavfall").state == "2026-12-11"
  assert hass.states.get("calendar.trondheim_renholdsverk_tommeplan").state == "off"


async def test_new_waste_type_adds_sensor(hass, freezer, mock_pickups):
  """A waste type that shows up later gets its own sensor without a reload."""
  await hass.config.async_set_time_zone("Europe/Oslo")
  freezer.move_to(NOON)
  mock_pickups.return_value = [_p(TODAY + timedelta(days=1), "Matavfall")]
  entry = await _setup(hass)
  assert hass.states.get("sensor.trondheim_renholdsverk_tommeplan_papp_og_papir") is None

  mock_pickups.return_value.append(_p(TODAY + timedelta(days=3), "Papp og papir"))
  await _refresh(hass, entry)
  assert hass.states.get("sensor.trondheim_renholdsverk_tommeplan_papp_og_papir").state == "2026-12-11"


async def test_sensor_rolls_over_at_midnight(hass, freezer, mock_pickups):
  """The countdown updates at midnight even without a coordinator refresh."""
  await hass.config.async_set_time_zone("Europe/Oslo")
  freezer.move_to(NOON)
  mock_pickups.return_value = [_p(TODAY + timedelta(days=2), "Matavfall")]
  await _setup(hass)
  assert hass.states.get("sensor.trondheim_renholdsverk_tommeplan_matavfall").attributes["days_until"] == 2

  freezer.move_to("2026-12-09 00:00:01+01:00")
  async_fire_time_changed(hass)
  await hass.async_block_till_done()
  assert hass.states.get("sensor.trondheim_renholdsverk_tommeplan_matavfall").attributes["days_until"] == 1
