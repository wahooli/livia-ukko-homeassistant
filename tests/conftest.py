"""Fixtures with a simulated dock."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Generator
from typing import Any
from unittest.mock import patch

from bleak.backends.device import BLEDevice
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.bluetooth import inject_bluetooth_service_info

from custom_components.livia_ukko.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.helpers.service_info.bluetooth import BluetoothServiceInfo
from homeassistant.loader import BluetoothMatcher, async_get_bluetooth

from .dock import ADDRESS, SimulatedDock

SERVICE_INFO = BluetoothServiceInfo(
    name="BBQB1",
    address=ADDRESS,
    rssi=-60,
    manufacturer_data={0x0059: bytes.fromhex("0101112233440509")},
    service_data={},
    service_uuids=["0000ffe0-0000-1000-8000-00805f9b34fb"],
    source="local",
)

type Advertise = Callable[[], None]


async def wait_until(condition: Callable[[], bool]) -> None:
    """Wait for the task that keeps the connection, which never ends."""
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0)


async def settle() -> None:
    """Let all commands be sent, which does not take any time in the tests."""
    for _ in range(50):
        await asyncio.sleep(0)


@pytest.fixture(autouse=True)
def only_this_integration() -> Generator[None]:
    """Do not discover integrations of other devices, which are not installed.

    The dock uses a company identifier that SwitchBot looks for, too.
    """

    async def get_bluetooth(hass: HomeAssistant) -> list[BluetoothMatcher]:
        return [
            matcher
            for matcher in await async_get_bluetooth(hass)
            if matcher["domain"] == DOMAIN
        ]

    with patch("homeassistant.components.bluetooth.async_get_bluetooth", get_bluetooth):
        yield


@pytest.fixture
def dock() -> Generator[SimulatedDock]:
    """Connect to a simulated dock, without any delays."""
    simulated = SimulatedDock()

    async def connect(
        _client_class: type,
        _device: BLEDevice,
        _name: str,
        on_disconnected: Callable[[Any], None],
        **_kwargs: Any,
    ) -> SimulatedDock:
        simulated.connect(on_disconnected)
        return simulated

    with (
        patch("custom_components.livia_ukko.device.establish_connection", connect),
        patch("custom_components.livia_ukko.device.RETRY_DELAYS", (0,)),
        patch("custom_components.livia_ukko.session.SUBSCRIBE_DELAY", 0),
        patch("custom_components.livia_ukko.session.COMMAND_DELAY", 0),
    ):
        yield simulated


@pytest.fixture
def advertise(hass: HomeAssistant, enable_bluetooth: None) -> Advertise:
    """Return a function that lets the dock advertise once."""
    return lambda: inject_bluetooth_service_info(hass, SERVICE_INFO)


@pytest.fixture
async def entry(
    hass: HomeAssistant, dock: SimulatedDock, enable_bluetooth: None
) -> AsyncGenerator[MockConfigEntry]:
    """Set up the integration, while the dock is switched off."""
    config_entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_ADDRESS: ADDRESS}, unique_id=ADDRESS
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    yield config_entry
    if config_entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(config_entry.entry_id)
