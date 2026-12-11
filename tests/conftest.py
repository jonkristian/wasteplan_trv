"""Fixtures for Wasteplan TRV tests."""
from unittest.mock import AsyncMock, patch

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
  """Let Home Assistant load custom_components/ in every test."""
  yield


@pytest.fixture
def mock_pickups():
  """Patch the TRV calendar call; set .return_value or .side_effect in the test."""
  with patch(
    "custom_components.wasteplan_trv.api.TRVApiClient.async_get_pickups",
    new_callable=AsyncMock,
  ) as mock:
    yield mock
