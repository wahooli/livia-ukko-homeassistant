"""Tests of the config flow."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.bluetooth import inject_bluetooth_service_info

from custom_components.livia_ukko.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.bluetooth import BluetoothServiceInfo

from .conftest import SERVICE_INFO
from .dock import ADDRESS

OTHER_DEVICE = BluetoothServiceInfo(
    name="Something else",
    address="AA:BB:CC:DD:EE:02",
    rssi=-60,
    manufacturer_data={},
    service_data={},
    service_uuids=[],
    source="local",
)

TITLE = "Livia Ukko LV129B (EE:01)"


@pytest.fixture(autouse=True)
def setup_entry(enable_bluetooth: None) -> Generator[AsyncMock]:
    """Do not connect to the dock."""
    with (
        patch(
            "custom_components.livia_ukko.async_setup_entry", return_value=True
        ) as mock,
        patch("custom_components.livia_ukko.async_unload_entry", return_value=True),
        patch("homeassistant.components.bluetooth.async_request_active_scan"),
    ):
        yield mock


async def test_discovered(hass: HomeAssistant, setup_entry: AsyncMock) -> None:
    """Test that the dock is discovered by its name."""
    inject_bluetooth_service_info(hass, OTHER_DEVICE)
    inject_bluetooth_service_info(hass, SERVICE_INFO)
    await hass.async_block_till_done(wait_background_tasks=True)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert len(flows) == 1
    assert flows[0]["step_id"] == "confirm"

    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TITLE
    assert result["data"] == {CONF_ADDRESS: ADDRESS}
    assert result["result"].unique_id == ADDRESS
    assert len(setup_entry.mock_calls) == 1


async def test_selected_by_the_user(hass: HomeAssistant) -> None:
    """Test adding the integration by hand."""
    inject_bluetooth_service_info(hass, OTHER_DEVICE)
    inject_bluetooth_service_info(hass, SERVICE_INFO)
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TITLE
    assert result["data"] == {CONF_ADDRESS: ADDRESS}
    assert result["result"].unique_id == ADDRESS


async def test_no_devices(hass: HomeAssistant) -> None:
    """Test that a dock that is already set up is not offered again."""
    MockConfigEntry(
        domain=DOMAIN, data={CONF_ADDRESS: ADDRESS}, unique_id=ADDRESS
    ).add_to_hass(hass)
    inject_bluetooth_service_info(hass, OTHER_DEVICE)
    inject_bluetooth_service_info(hass, SERVICE_INFO)
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"
