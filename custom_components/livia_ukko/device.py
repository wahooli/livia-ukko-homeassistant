"""Keeps the connection to the dock, its settings and its alarm."""

import asyncio
from dataclasses import asdict, dataclass, replace
from datetime import datetime
import logging
from time import monotonic
from typing import Any

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store

from . import protocol
from .alarm import AlarmEvent, CookAlarm
from .const import DOMAIN
from .protocol import BatteryLevels, Temperatures
from .session import REQUIRED_CHARACTERISTICS, DockError, DockSession

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1

CONNECT_ATTEMPTS = 2
DISCONNECT_TIMEOUT = 10.0
# Before connecting again, after no failure, one failure, two failures in a row, ...
RETRY_DELAYS = (2.0, 5.0, 15.0, 30.0, 60.0)
INTERRUPTED_DELAY = 30.0
# Without exclusive control, how long the dock is free for other apps after a reading
READ_INTERVAL = 60.0
# How long that reading is valid, which allows for one that is missed
UNAVAILABLE_DELAY = 150.0

type LiviaUkkoConfigEntry = ConfigEntry[LiviaUkkoDevice]


@dataclass(frozen=True, slots=True)
class Settings:
    """What the user can change. The dock does not report any of it."""

    celsius: bool
    target: float = 70.0
    # Has no effect without exclusive control
    alarm: bool = False
    buzzer: bool = True
    # 0 to not repeat
    repeat_minutes: int = 5
    # Off to only connect for a reading from time to time. Then, other apps can connect
    # in between, and set the target. The dock only accepts one connection.
    exclusive: bool = True


def settings_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the storage of the settings of a config entry."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


class LiviaUkkoDevice:
    """A dock, which is switched off most of the time.

    Connects whenever the dock is seen. With exclusive control, it stays connected until
    the dock is gone.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        store: Store[dict[str, Any]],
        settings: Settings,
    ) -> None:
        """Create the device. Call async_start() to connect."""
        self.hass = hass
        self.address = address
        self.settings = settings
        self.connected = False
        # Whether the temperatures and battery levels are recent
        self.available = False
        self.temperatures: Temperatures | None = None
        self.battery_levels: BatteryLevels | None = None
        # Whether the connection was lost while waiting for the target
        self.alarm_interrupted = False
        self.alarm = CookAlarm()

        self._store = store
        self._listeners: set[CALLBACK_TYPE] = set()
        self._task: asyncio.Task[None] | None = None
        self._session: DockSession | None = None
        self._ble_device: BLEDevice | None = None
        self._advertised = asyncio.Event()
        # Ends the time between two readings
        self._wake = asyncio.Event()
        # Whether the alarm was turned off without a connection
        self._clear_target = False
        # Whether the target was reached since the last connection
        self._target_reached = False
        self._cancel_interrupted: CALLBACK_TYPE | None = None
        self._cancel_unavailable: CALLBACK_TYPE | None = None
        self._cancel_advertisements: CALLBACK_TYPE | None = None
        self._configure_alarm()

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call the listener on every change. Returns a function to remove it."""
        self._listeners.add(listener)

        @callback
        def remove() -> None:
            self._listeners.discard(listener)

        return remove

    @callback
    def async_start(self) -> None:
        """Connect as soon as the dock is seen."""
        if self._task is not None:
            return
        self._advertised.clear()
        # Also called with the last advertisement, if the dock is already known
        self._cancel_advertisements = bluetooth.async_register_callback(
            self.hass,
            self._async_on_advertisement,
            BluetoothCallbackMatcher(address=self.address, connectable=True),
            BluetoothScanningMode.ACTIVE,
        )
        self._task = self.hass.async_create_background_task(
            self._async_run(), f"{DOMAIN} {self.address}"
        )

    async def async_stop(self) -> None:
        """Disconnect, and stay disconnected."""
        if self._cancel_advertisements is not None:
            self._cancel_advertisements()
            self._cancel_advertisements = None
        if self._task is not None:
            task, self._task = self._task, None
            task.cancel()
            await asyncio.wait([task])
        # Not worth a warning, since the dock was disconnected on purpose
        self._clear_interrupted()
        self._set_unavailable()
        self._notify()

    async def async_update_settings(self, **changes: Any) -> None:
        """Change some settings, and bring the dock in line with them."""
        previous = self.settings
        self.settings = replace(previous, **changes)
        if self.settings == previous:
            return
        if previous.exclusive and not self.settings.exclusive:
            # The dock keeps its target and buzzer, which are left to other apps
            self._clear_target = False
            if self.alarm.silenced and previous.buzzer:
                # Silencing disabled the buzzer. From now on, the dock has to sound it
                # on its own once the target is reached again.
                self._send(protocol.set_buzzer(enabled=True), protocol.silence_buzzer())
        was_enabled = self.alarm.enabled
        self._configure_alarm()
        if self.settings.celsius != previous.celsius:
            self._send(protocol.set_display_unit(celsius=self.settings.celsius))
        if self.settings.exclusive:
            if (self.alarm.enabled or was_enabled) and (
                self.settings.target,
                self.settings.alarm,
                self.settings.buzzer,
                self.settings.exclusive,
            ) != (
                previous.target,
                previous.alarm,
                previous.buzzer,
                previous.exclusive,
            ):
                self._send_alarm()
            if not previous.exclusive:
                self._connect_now()
        self._notify()
        await self._store.async_save(asdict(self.settings))

    @callback
    def async_silence(self) -> None:
        """Silence the alarm, and keep the target."""
        if self.alarm.silence(monotonic()):
            if self.settings.buzzer:
                # While disconnected, this is done by on_ready(). The buzzer is also
                # disabled, since the dock would sound it again as soon as the
                # temperature varies around the target.
                self._send(
                    protocol.silence_buzzer(), protocol.set_buzzer(enabled=False)
                )
            self._notify()

    @callback
    def on_ready(self) -> None:
        """Handle that the dock is set up."""
        self._log_connection("Connected to")
        self.connected = True
        self.available = True
        self._target_reached = False
        self._clear_interrupted()
        self._clear_unavailable()
        self._wake.clear()
        # An alarm that was active or silenced before a reconnection stays that way.
        # Without one, the target of the dock is left alone, since another app can have
        # set it.
        if self.alarm.enabled or self._clear_target:
            self._send_alarm()
        self._clear_target = False
        self._notify()

    @callback
    def on_temperatures(self, temperatures: Temperatures) -> None:
        """Handle a reading."""
        if not self.connected:
            return
        previous, self.temperatures = self.temperatures, temperatures
        event = self.alarm.on_temperature(temperatures.internal, monotonic())
        if event is AlarmEvent.TARGET_REACHED:
            # The dock sounds its buzzer on its own
            self._target_reached = True
        elif event is AlarmEvent.REARMED or (
            event is AlarmEvent.REPEATED and self.settings.buzzer
        ):
            self._send_alarm()
        if event is not None or temperatures != previous:
            self._notify()
        if not self.settings.exclusive and self._session is not None:
            # After the commands that are already waiting
            self._session.close()

    @callback
    def on_battery_levels(self, levels: BatteryLevels) -> None:
        """Handle the battery levels."""
        if levels != self.battery_levels:
            self.battery_levels = levels
            self._notify()

    @callback
    def on_buzzer_silenced(self) -> None:
        """Handle the button of the dock."""
        # With the buzzer disabled, this can only be the reply to our own command
        if self.connected and self.settings.buzzer:
            self.async_silence()

    @callback
    def _async_on_advertisement(
        self, _service_info: BluetoothServiceInfoBleak, _change: BluetoothChange
    ) -> None:
        self._advertised.set()

    async def _async_run(self) -> None:
        failures = 0
        while True:
            _LOGGER.debug("Waiting until %s is seen", self.address)
            await self._advertised.wait()
            _LOGGER.debug("Connecting to %s", self.address)
            try:
                await self._async_connect()
                failures = 0
            except (BleakError, DockError, TimeoutError) as err:
                # Only the first one in a row, to not fill the log
                level = logging.DEBUG if failures else logging.WARNING
                _LOGGER.log(
                    level,
                    "Connection to %s failed, trying again: %s",
                    self.address,
                    str(err) or type(err).__name__,
                )
                failures += 1
            except Exception:
                # Without this task, the dock would never be connected again
                _LOGGER.exception("Unexpected error with %s", self.address)
                failures += 1
            if failures or (self.settings.exclusive and not self._wake.is_set()):
                self._forget_advertisement()
                await asyncio.sleep(RETRY_DELAYS[min(failures, len(RETRY_DELAYS) - 1)])
            else:
                try:
                    async with asyncio.timeout(READ_INTERVAL):
                        await self._wake.wait()
                except TimeoutError:
                    # Another app can have connected in the meantime
                    self._forget_advertisement()
                self._wake.clear()

    @callback
    def _forget_advertisement(self) -> None:
        # The advertisement of the dock never changes, and unchanged ones are not
        # reported. So this is needed to notice when the dock is back.
        bluetooth.async_clear_advertisement_history(self.hass, self.address)
        self._advertised.clear()

    async def _async_connect(self) -> None:
        """Connect to the dock, and return when the connection is lost."""
        ble_device = self._get_ble_device()
        if ble_device is None:
            return

        session: DockSession | None = None

        def on_disconnected(_client: BleakClientWithServiceCache) -> None:
            if session is not None:
                session.close()

        client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            self.address,
            on_disconnected,
            max_attempts=CONNECT_ATTEMPTS,
            ble_device_callback=lambda: self._get_ble_device() or ble_device,
        )
        try:
            if any(
                client.services.get_characteristic(uuid) is None
                for uuid in REQUIRED_CHARACTERISTICS
            ):
                # Can be outdated, so read them again the next time
                await client.clear_cache()
                raise DockError("Characteristics are missing")
            self._session = session = DockSession(client, self)
            await session.run(
                celsius=self.settings.celsius,
                keep_target=not self.alarm.enabled,
            )
        finally:
            self._session = None
            self._on_disconnected()
            try:
                async with asyncio.timeout(DISCONNECT_TIMEOUT):
                    await client.disconnect()
            except (BleakError, TimeoutError) as err:
                _LOGGER.debug("Disconnecting from %s failed: %r", self.address, err)

    def _get_ble_device(self) -> BLEDevice | None:
        # Through the adapter or proxy with the best signal
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is not None:
            self._ble_device = ble_device
        # Home Assistant does not know it after _forget_advertisement()
        return self._ble_device

    @callback
    def _on_disconnected(self) -> None:
        if not self.connected:
            return
        self._log_connection("Disconnected from")
        self.connected = False
        if not self.settings.exclusive:
            # Another app may take over the dock, which is not worth a warning
            self._cancel_unavailable = async_call_later(
                self.hass, UNAVAILABLE_DELAY, self._async_on_unavailable
            )
            return
        self._set_unavailable()
        # Switching the dock off once the food is done is not worth a warning
        if self.alarm.armed and not self._target_reached:
            self._cancel_interrupted = async_call_later(
                self.hass, INTERRUPTED_DELAY, self._async_on_interrupted
            )
        self._notify()

    @callback
    def _async_on_unavailable(self, _now: datetime) -> None:
        self._set_unavailable()
        self._notify()

    @callback
    def _set_unavailable(self) -> None:
        self._clear_unavailable()
        self.available = False
        self.temperatures = None
        self.battery_levels = None

    @callback
    def _clear_unavailable(self) -> None:
        if self._cancel_unavailable is not None:
            self._cancel_unavailable()
            self._cancel_unavailable = None

    @callback
    def _async_on_interrupted(self, _now: datetime) -> None:
        _LOGGER.warning(
            "Lost %s before the target was reached, its alarm is not monitored",
            self.address,
        )
        self._cancel_interrupted = None
        self.alarm_interrupted = True
        self._notify()

    @callback
    def _clear_interrupted(self) -> None:
        self.alarm_interrupted = False
        if self._cancel_interrupted is not None:
            self._cancel_interrupted()
            self._cancel_interrupted = None

    @callback
    def _configure_alarm(self) -> None:
        settings = self.settings
        if self.alarm.configure(
            settings.target if settings.alarm and settings.exclusive else None,
            settings.repeat_minutes * 60,
        ):
            self._target_reached = False
        if not self.alarm.enabled:
            self._clear_interrupted()

    @callback
    def _send_alarm(self) -> None:
        """Bring the dock in line with the state of the alarm.

        The dock keeps showing the target as long as the alarm is enabled. Without a
        connection, this is done by on_ready().
        """
        if not self._can_send:
            self._clear_target = not self.alarm.enabled
            return
        clear_target = protocol.clear_target(protocol.SLOT_INTERNAL)
        disable_buzzer = protocol.set_buzzer(enabled=False)
        if self.alarm.target is None:
            self._send(clear_target, disable_buzzer)
            return
        set_target = protocol.set_target(protocol.SLOT_INTERNAL, self.alarm.target)
        buzzer = self.settings.buzzer
        if self.alarm.armed or (self.alarm.active and buzzer):
            # Cleared first, to stop a buzzer that sounds for the previous target
            self._send(
                clear_target,
                disable_buzzer,
                set_target,
                protocol.set_buzzer(enabled=buzzer),
            )
        else:
            # Setting a target that is already reached can start the buzzer
            self._send(set_target, protocol.silence_buzzer(), disable_buzzer)

    @property
    def _can_send(self) -> bool:
        return self.connected and self._session is not None and not self._session.closed

    @callback
    def _send(self, *commands: bytes) -> None:
        if self._session is not None and self._can_send:
            self._session.send(*commands)
        else:
            self._connect_now()

    @callback
    def _connect_now(self) -> None:
        """Do not wait for the next reading.

        It can take a while until the dock is seen again. So this also does not wait for
        that if it was free a moment ago.
        """
        if self.available:
            self._advertised.set()
        self._wake.set()

    @callback
    def _log_connection(self, event: str) -> None:
        # Without exclusive control, this happens all the time
        level = logging.INFO if self.settings.exclusive else logging.DEBUG
        _LOGGER.log(level, "%s %s", event, self.address)

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()
