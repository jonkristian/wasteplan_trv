"""Tests for the trv/v1 API client and moving entries over from wasteplan/v2."""
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wasteplan_trv.api import (
  API_BASE_URL,
  Pickup,
  TRVApiClient,
  TRVApiClientCommunicationError,
)
from custom_components.wasteplan_trv.const import (
  CALENDAR_NAME,
  DOMAIN,
  LOCATION_API,
  LOCATION_API_VERSION,
  LOCATION_ID,
  LOCATION_NAME,
)

OLD_ID = "19253e25-1b3e-46e5-b0db-8b7bd9609de1"
NEW_ID = "1def0f8b-d729-46b6-89a3-77e10bc7eba9"

# Trimmed from a real trv/v1/tommeplan response.
TOMMEPLAN = {
  "status": "ok",
  "id": NEW_ID,
  "name": "Testveien 1",
  "months": [
    {
      "key": "2027-01",
      "collections": [
        {
          "date": "2027-01-18",
          "fractions": [
            {"key": "papp-og-papir", "label": "Papp og papir"},
            {"key": "matavfall", "label": "Matavfall"},
          ],
        },
        {
          "date": "2027-01-04",
          "fractions": [{"key": "glass-og-metallemballasje", "label": "Glass- og metallemballasje"}],
        },
      ],
    }
  ],
  "hasMore": False,
  "pending": False,
}


async def test_get_pickups(hass: HomeAssistant, aioclient_mock):
  """Collections become pickups with slugged keys, sorted by day."""
  aioclient_mock.get(f"{API_BASE_URL}/tommeplan/{NEW_ID}", json=TOMMEPLAN)
  client = TRVApiClient(async_get_clientsession(hass))
  assert await client.async_get_pickups(NEW_ID) == [
    Pickup(date(2027, 1, 4), "Glass- og metallemballasje", "glass_og_metallemballasje"),
    Pickup(date(2027, 1, 18), "Papp og papir", "papp_og_papir"),
    Pickup(date(2027, 1, 18), "Matavfall", "matavfall"),
  ]


async def test_get_pickups_unknown_location(hass: HomeAssistant, aioclient_mock):
  """An ID TRV does not know (such as an old wasteplan/v2 one) is an error."""
  aioclient_mock.get(
    f"{API_BASE_URL}/tommeplan/{OLD_ID}",
    status=404,
    json={"status": "not_found", "id": OLD_ID, "months": []},
  )
  client = TRVApiClient(async_get_clientsession(hass))
  with pytest.raises(TRVApiClientCommunicationError, match="404"):
    await client.async_get_pickups(OLD_ID)


async def test_lookup_address(hass: HomeAssistant, aioclient_mock):
  """Address search returns location ID to address."""
  aioclient_mock.get(
    f"{API_BASE_URL}/adresse-sok",
    params={"s": "Testveien 1"},
    json=[{"id": NEW_ID, "adresse": "Testveien 1"}],
  )
  client = TRVApiClient(async_get_clientsession(hass))
  assert await client.async_lookup_address("Testveien 1") == {NEW_ID: "Testveien 1"}


def _old_entry() -> MockConfigEntry:
  """An entry created by 2.x, holding a wasteplan/v2 location ID."""
  return MockConfigEntry(
    domain=DOMAIN,
    title="Testveien 1",
    data={CALENDAR_NAME: "Tommeplan", LOCATION_NAME: "Testveien 1", LOCATION_ID: OLD_ID},
  )


@pytest.fixture
def mock_lookup():
  with patch(
    "custom_components.wasteplan_trv.api.TRVApiClient.async_lookup_address",
    new_callable=AsyncMock,
  ) as mock:
    yield mock


async def test_migrates_old_location(hass: HomeAssistant, mock_lookup, mock_pickups):
  """A 2.x entry gets its new ID, and its entities keep their entity IDs."""
  entry = _old_entry()
  entry.add_to_hass(hass)
  entity_registry = er.async_get(hass)
  device_registry = dr.async_get(hass)
  device = device_registry.async_get_or_create(
    config_entry_id=entry.entry_id, identifiers={(DOMAIN, OLD_ID)}
  )
  calendar = entity_registry.async_get_or_create(
    "calendar", DOMAIN, OLD_ID, config_entry=entry, suggested_object_id="avfall"
  )
  sensor = entity_registry.async_get_or_create(
    "sensor", DOMAIN, f"{OLD_ID}_papp_og_papir", config_entry=entry,
    suggested_object_id="avfall_papp_og_papir",
  )
  notice = entity_registry.async_get_or_create(
    "sensor", DOMAIN, f"{OLD_ID}_matavfall_obs_ny_app_se_trv_no", config_entry=entry,
  )

  mock_lookup.return_value = {"other-id": "Testveien 1 A", NEW_ID: "testveien  1"}
  mock_pickups.return_value = [Pickup(date(2027, 1, 18), "Papp og papir", "papp_og_papir")]
  assert await hass.config_entries.async_setup(entry.entry_id)
  await hass.async_block_till_done()

  assert entry.data[LOCATION_ID] == NEW_ID
  assert entry.data[LOCATION_API] == LOCATION_API_VERSION
  mock_pickups.assert_called_with(NEW_ID)

  assert entity_registry.async_get(calendar.entity_id).unique_id == NEW_ID
  assert entity_registry.async_get(sensor.entity_id).unique_id == f"{NEW_ID}_papp_og_papir"
  assert entity_registry.async_get(notice.entity_id) is None
  assert hass.states.get("sensor.avfall_papp_og_papir").state == "2027-01-18"
  assert device_registry.async_get(device.id).identifiers == {(DOMAIN, NEW_ID)}

  # Later setups do not look the address up again.
  mock_lookup.reset_mock()
  assert await hass.config_entries.async_reload(entry.entry_id)
  mock_lookup.assert_not_called()


async def test_migration_without_match(hass: HomeAssistant, mock_lookup, mock_pickups):
  """If the address cannot be matched, setup fails and a repair issue explains why."""
  entry = _old_entry()
  entry.add_to_hass(hass)
  mock_lookup.return_value = {"other-id": "Testveien 1 A"}
  assert not await hass.config_entries.async_setup(entry.entry_id)
  assert entry.state is ConfigEntryState.SETUP_ERROR
  assert entry.data[LOCATION_ID] == OLD_ID
  assert ir.async_get(hass).async_get_issue(DOMAIN, f"location_not_found_{entry.entry_id}")


async def test_migration_retries_when_trv_is_down(hass: HomeAssistant, mock_lookup, mock_pickups):
  """A failed lookup is retried rather than treated as a missing address."""
  entry = _old_entry()
  entry.add_to_hass(hass)
  mock_lookup.side_effect = TRVApiClientCommunicationError("Timeout fetching data from TRV")
  assert not await hass.config_entries.async_setup(entry.entry_id)
  assert entry.state is ConfigEntryState.SETUP_RETRY
