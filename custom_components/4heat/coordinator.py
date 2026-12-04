"""DataUpdateCoordinator for the 4heat Wi-Fi module.

Notes on the module (tested on a Fogo Montanha Square D pellet insert):
- the module's local server saturates easily: only one TCP exchange is made at a
  time (shared lock between polling and commands), with bulk polling on a
  10-minute interval while off and a 20-second interval otherwise;
- every socket call runs in the executor (no blocking I/O in the event loop);
- the room setpoint is reported as J30138 and can be written with the same frame
  shape as the ON/OFF commands: ["SEC","1","J30138000000000020"] -> 20 °C;
- when the stove loses its wireless room probe it falls back to its internal probe
  and reports wrong values (e.g. room 29 °C, setpoint 38 °C). This is detected on
  the setpoint (out of range, or a jump without a write from HA) and the last
  trusted setpoint / room values are kept until the probe is back.
"""
import asyncio
from asyncio import sleep
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
import logging
from threading import Lock

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .boiler import (
    BOILER_MAXIMUM_IDS, BOILER_MINIMUM_IDS, BOILER_TARGET_MAX_ID, BOILER_TARGET_MIN_ID,
    BOILER_TARGET_RANGE,
    COMBUSTION_POWER_VALUES, combustion_power_option, whole_value,
)
from .const import (
    DOMAIN, SOCKET_TIMEOUT, POLL_EXCHANGE_TIMEOUT, COMMAND_EXCHANGE_TIMEOUT,
    DATA_QUERY,
    RESULT_ERROR, CONF_MODE, CONF_BOILER_CONTROLS, DEFAULT_BOILER_CONTROLS,
    MODES, MODE_NAMES, MODE_TYPE, ERROR_TYPE,
    SETPOINT_ID, ROOM_TEMP_ID, BOILER_TARGET_ID, POWER_TYPE,
)
from .transport import command_exchange, exchange, is_reading_token, reply_tokens

_LOGGER = logging.getLogger(__name__)

ACTIVE_POLL_INTERVAL = timedelta(seconds=20)
OFF_POLL_INTERVAL = timedelta(minutes=10)
FAILURES_BEFORE_UNAVAILABLE = 3      # keep last data for a couple of missed polls
CONFIRM_DELAY = 25                   # s, re-read after a command
SETTINGS_READBACK_DELAY = 1.5
BOILER_DIAL_DEBOUNCE = 2
# Leave room for Home Assistant's refresh debounce and the socket exchange.
CONTROL_CONFIRM_TIMEOUT = CONFIRM_DELAY + 2 * SOCKET_TIMEOUT + 5
SETPOINT_RANGE = (5, 30)             # °C, outside = internal probe fallback
SETPOINT_JUMP = 5                    # °C, jump without a write = probe lost

_CONTROL_NOTICES = {
    POWER_TYPE: ("combustion_power", "Combustion Power"),
    BOILER_TARGET_ID: ("boiler_target", "Boiler Target"),
    MODE_TYPE: ("stove_power", "Power ON/OFF"),
    ERROR_TYPE: ("clear_error", "Clear Error"),
}


@dataclass
class _ControlConfirmation:
    """A requested change that has not been confirmed by a poll."""

    value: int
    readback_due: bool = False
    startup_acknowledged: bool = False
    cancel_callbacks: tuple[Callable[[], None], ...] = ()


@dataclass
class _BoilerDialRequest:
    """A dial value waiting for the user to finish adjusting it."""

    value: int


def _reported_control_value(control_id: str, reading) -> int | None:
    """Normalize a fresh reading to the value shown by the corresponding control."""
    value, marker = reading
    if control_id == POWER_TYPE:
        option = combustion_power_option(value)
        return COMBUSTION_POWER_VALUES[option] if marker == "B" and option is not None else None
    if control_id == BOILER_TARGET_ID:
        return value if marker == "B" else None
    if control_id == MODE_TYPE:
        return int(value not in (0, 7, 8, 9)) if value in MODE_NAMES else None
    return int(value != 0) if control_id == ERROR_TYPE and value >= 0 else None


def _format_control_value(control_id: str, value: int) -> str:
    if control_id == POWER_TYPE:
        return combustion_power_option(value) or str(value)
    if control_id == BOILER_TARGET_ID:
        return f"{value} °C"
    if control_id == MODE_TYPE:
        return "On" if value else "Off"
    return "Active error" if value else "No active error"


class FourHeatDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching 4heat data."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        config: dict,
        options: dict,
        id: str,
        config_entry: ConfigEntry | None = None,
    ):
        """Initialize global 4heat data updater."""
        self._host = config[CONF_HOST]
        self._mode = False
        self._lock = asyncio.Lock()
        self._socket_lock = Lock()
        self._unsub_poll: Callable[[], None] | None = None
        self._confirm_unsub = None
        self._confirmations: dict[str, _ControlConfirmation] = {}
        self._boiler_dial_request: _BoilerDialRequest | None = None
        self._retired = False
        self.boiler_controls = options.get(CONF_BOILER_CONTROLS, DEFAULT_BOILER_CONTROLS)
        self.swiches = [MODE_TYPE]
        self.stove_id = id

        if CONF_MODE in config:
            self._mode = config[CONF_MODE]

        if self._mode == False:
            self._on_cmd = MODES[0][0]
            self._off_cmd = MODES[0][1]
            self._unblock_cmd = MODES[0][2]
            self.swiches.append(ERROR_TYPE)
        else:
            self._on_cmd = MODES[1][0]
            self._off_cmd = MODES[1][1]
            self._unblock_cmd = MODES[1][2]

        self.model = "Basic"
        self.serial_number = "1"
        self.last_successful_data = None
        self._fresh_readings = {}
        self.failures = 0
        self.last_ok = None
        self.last_write = None
        self.setpoint_id = SETPOINT_ID
        self.probe_lost = False
        self.probe_lost_since = None
        self._trusted = {}

        super().__init__(
            hass, _LOGGER, config_entry=config_entry, name=DOMAIN,
            update_interval=ACTIVE_POLL_INTERVAL,
        )

    def stove_device_info(self, title: str):
        """Use the same device identity for readings, switches, and controls."""
        return {
            "identifiers": {(DOMAIN, self.serial_number)},
            "name": title,
            "manufacturer": "4Heat",
            "model": self.model,
        }

    # ------------------------------------------------------------------ network
    def _exchange(self, payload: bytes, exchange_timeout: float | None = None) -> str:
        """One TCP request/response with the module (runs in the executor)."""
        # The worker may finish after its awaiting task is cancelled. Hold the
        # socket lock here until the actual connection has been closed.
        with self._socket_lock:
            if self._retired:
                raise OSError("The 4Heat connection is no longer active")
            if exchange_timeout is None:
                return command_exchange(self._host, payload)
            return exchange(self._host, payload, exchange_timeout=exchange_timeout)

    async def _send(self, payload: bytes, label: str) -> bool:
        """Send a command, serialized with polling."""
        if payload is None:
            return False
        async with self._lock:
            if self._retired:
                return False
            return await self._send_locked(payload, label)

    async def _send_locked(self, payload: bytes, label: str, *, check_reply=False) -> bool:
        """Send a frame while the caller holds the exchange lock."""
        try:
            async with asyncio.timeout(COMMAND_EXCHANGE_TIMEOUT + 5):
                answer = await self.hass.async_add_executor_job(self._exchange, payload)
        except Exception as ex:  # noqa: BLE001
            _LOGGER.error("4heat: %s failed: %s", label, ex)
            return False

        _LOGGER.debug("4heat %s -> %s", label, answer)
        if check_reply and reply_tokens(answer)[0] in ("", RESULT_ERROR):
            _LOGGER.warning("4heat: %s received an empty or rejected reply", label)
            return False
        return True

    # ------------------------------------------------------------------ polling
    @callback
    def _schedule_refresh(self) -> None:
        """Keep a fixed polling cadence independent of response time."""
        if self._unsub_poll is None and not self._retired and not (
            self.config_entry and self.config_entry.pref_disable_polling
        ):
            self._unsub_poll = async_track_time_interval(
                self.hass, self._async_poll_tick, self.update_interval, cancel_on_shutdown=True,
            )

    @callback
    def _unschedule_refresh(self) -> None:
        if self._unsub_poll is not None:
            self._unsub_poll()
            self._unsub_poll = None
        super()._unschedule_refresh()

    async def _async_poll_tick(self, _now) -> None:
        if self._unsub_poll is not None and not self.hass.is_stopping and not self._lock.locked():
            await self.async_refresh()

    def _update_poll_interval(self, fresh_readings: dict) -> None:
        """Switch the timer only when a response actually reports a new cadence."""
        mode = fresh_readings.get(MODE_TYPE)
        if mode is None or mode[1] not in ("I", "J"):
            return
        interval = OFF_POLL_INTERVAL if mode[0] == 0 else ACTIVE_POLL_INTERVAL
        if interval == self.update_interval:
            return
        self.update_interval = interval
        if self._unsub_poll is not None:
            self._unsub_poll()
            self._unsub_poll = None
            self._schedule_refresh()

    async def _async_update_data(self) -> dict:
        """Fetch data from 4heat."""

        def _read_current_reply() -> dict:
            items = reply_tokens(self._exchange(DATA_QUERY, POLL_EXCHANGE_TIMEOUT))
            if not items or items[0] == "":
                raise UpdateFailed("Empty answer from the 4heat module")
            if items[0] == RESULT_ERROR:
                raise UpdateFailed("The 4Heat module rejected the SEL request")
            readings = {
                item[1:6]: [int(item[7:]), item[0]]
                for item in items[2:]
                if is_reading_token(item)
            }
            if not readings:
                raise UpdateFailed("No usable readings from the 4Heat module")
            return readings

        if self._lock.locked():
            # A poll or command is already in progress.
            if self.last_successful_data is None:
                raise UpdateFailed("4heat exchange already in progress")
            return self.last_successful_data

        due = set()
        try:
            async with self._lock:
                due = {
                    control_id for control_id, pending in self._confirmations.items()
                    if pending.readback_due
                }
                async with asyncio.timeout(SOCKET_TIMEOUT + 5):
                    fresh_readings = await self.hass.async_add_executor_job(_read_current_reply)
                self._fresh_readings = fresh_readings
        except Exception as err:  # noqa: BLE001
            for control_id in due:
                self._finish_control_confirmation(control_id)
            self._fresh_readings = {}
            self.failures += 1
            if self.last_successful_data is None or self.failures >= FAILURES_BEFORE_UNAVAILABLE:
                self.last_successful_data = None
                raise UpdateFailed(f"4heat module unreachable: {err}") from err
            _LOGGER.debug("4heat: poll failed (%s), keeping last data", err)
            return self.last_successful_data

        data = {**(self.data or {}), **fresh_readings}
        self._check_room_probe(data)
        self.last_successful_data = data
        self.failures = 0
        self.last_ok = dt_util.now()
        self._update_poll_interval(fresh_readings)
        self._apply_control_readings(fresh_readings, due)
        return data

    def _apply_control_readings(self, fresh_readings: dict, due: set[str]) -> None:
        for control_id, pending in list(self._confirmations.items()):
            reading = fresh_readings.get(control_id)
            if pending.startup_acknowledged and reading is not None and reading[0] in MODE_NAMES:
                pending.startup_acknowledged = False
            actual = None if reading is None else _reported_control_value(control_id, reading)
            if actual == pending.value:
                self._finish_control_confirmation(control_id)
            elif control_id in due:
                self._finish_control_confirmation(control_id)
                if actual is not None:
                    requested = _format_control_value(control_id, pending.value)
                    reported = _format_control_value(control_id, actual)
                    self._notify_control(
                        control_id,
                        f"Requested **{requested}**, but the stove reports **{reported}**. "
                        "The control has been updated to match the stove.",
                    )

    def _check_room_probe(self, data: dict) -> None:
        """Detect the internal probe fallback and keep trusted values meanwhile."""
        sp = data.get(self.setpoint_id)
        if not sp:
            return
        trusted_sp = self._trusted.get(self.setpoint_id)
        written = self.last_write is not None and sp[0] == self.last_write.get("value")
        lost = not (SETPOINT_RANGE[0] <= sp[0] <= SETPOINT_RANGE[1]) or (
            trusted_sp is not None and not written and abs(sp[0] - trusted_sp[0]) >= SETPOINT_JUMP
        )
        if lost:
            if not self.probe_lost:
                self.probe_lost_since = dt_util.now()
                _LOGGER.warning(
                    "4heat: room probe lost (setpoint read %s, room %s), keeping last trusted values",
                    sp[0], (data.get(ROOM_TEMP_ID) or [None])[0],
                )
            self.probe_lost = True
            for key in (self.setpoint_id, ROOM_TEMP_ID):
                if key in self._trusted:
                    data[key] = list(self._trusted[key])
        else:
            if self.probe_lost:
                _LOGGER.info("4heat: room probe back")
            self.probe_lost = False
            self.probe_lost_since = None
            for key in (self.setpoint_id, ROOM_TEMP_ID):
                if key in data:
                    self._trusted[key] = list(data[key])

    def _schedule_confirm(self) -> None:
        """Re-read the stove a little after a command instead of immediately."""
        if self._retired:
            return
        if self._confirm_unsub:
            self._confirm_unsub()

        async def _later(_now):
            self._confirm_unsub = None
            await self.async_request_refresh()

        self._confirm_unsub = async_call_later(self.hass, CONFIRM_DELAY, _later)

    def assumed_control_value(self, control_id: str) -> int | None:
        """Return a provisional value for a control, never for a sensor."""
        pending = self._confirmations.get(control_id)
        return pending.value if pending is not None else None

    @property
    def startup_acknowledged(self) -> bool:
        """Whether the State sensor should show Check Up until a fresh report."""
        pending = self._confirmations.get(MODE_TYPE)
        return pending is not None and pending.startup_acknowledged

    def _assume_control_value(self, control_id: str, value: int) -> _ControlConfirmation:
        """Publish the requested control state separately from the reported snapshot."""
        self._finish_control_confirmation(control_id)
        pending = _ControlConfirmation(value)
        self._confirmations[control_id] = pending
        self.async_update_listeners()
        return pending

    def _schedule_control_readback(self, control_id: str, pending: _ControlConfirmation) -> None:
        delay = (
            SETTINGS_READBACK_DELAY
            if control_id in (BOILER_TARGET_ID, POWER_TYPE)
            else CONFIRM_DELAY
        )

        async def _check(_now):
            if self._confirmations.get(control_id) is pending:
                pending.readback_due = True
                await self.async_request_refresh()

        async def _expire(_now):
            if self._confirmations.get(control_id) is pending:
                self._finish_control_confirmation(control_id)
                self.async_update_listeners()

        pending.cancel_callbacks = (
            async_call_later(self.hass, delay, _check),
            async_call_later(self.hass, CONTROL_CONFIRM_TIMEOUT, _expire),
        )

    def _notice_id(self, control_id: str) -> str:
        return f"{DOMAIN}_{self.stove_id}_{_CONTROL_NOTICES[control_id][0]}"

    def _notify_control(self, control_id: str, message: str) -> None:
        name = self.config_entry.title if self.config_entry else "4Heat"
        persistent_notification.async_create(
            self.hass,
            message,
            title=f"{name} — {_CONTROL_NOTICES[control_id][1]}",
            notification_id=self._notice_id(control_id),
        )

    def _finish_control_confirmation(self, control_id: str) -> None:
        if (pending := self._confirmations.pop(control_id, None)) is None:
            return
        for cancel in pending.cancel_callbacks:
            cancel()

    async def async_shutdown(self) -> None:
        """Cancel this stove's delayed command refresh before retiring it."""
        self._retired = True
        self._unschedule_refresh()
        self._boiler_dial_request = None
        if self._confirm_unsub:
            self._confirm_unsub()
            self._confirm_unsub = None
        for control_id in list(self._confirmations):
            self._finish_control_confirmation(control_id)
        await super().async_shutdown()
        if self._socket_lock.locked():
            await self.hass.async_add_executor_job(self._wait_for_socket_close)

    def _wait_for_socket_close(self) -> None:
        # A reload must not start a new coordinator while this socket is open.
        with self._socket_lock:
            pass

    # ------------------------------------------------------------------ commands
    async def async_turn_on(self) -> bool:
        async with self._lock:
            mode = (self.data or {}).get(MODE_TYPE)
            return await self._async_send_control_locked(
                self._on_cmd, "ON", MODE_TYPE, 1, starting_from_off=mode is not None and mode[0] == 0,
            )

    async def async_turn_off(self) -> bool:
        async with self._lock:
            return await self._async_send_control_locked(self._off_cmd, "OFF", MODE_TYPE, 0)

    async def async_unblock(self) -> bool:
        if self._unblock_cmd is None:
            raise ServiceValidationError("Clearing errors is not supported in legacy command mode.")
        async with self._lock:
            return await self._async_send_control_locked(self._unblock_cmd, "UNBLOCK", ERROR_TYPE, 0)

    async def _async_send_control_locked(
        self, payload: bytes, label: str, control_id: str, value: int,
        *, starting_from_off: bool = False,
    ) -> bool:
        if self._retired:
            raise HomeAssistantError("The 4Heat connection is no longer active.")
        pending = self._confirmations.get(control_id)
        if (
            control_id in (BOILER_TARGET_ID, POWER_TYPE)
            and pending is not None
            and pending.value == value
        ):
            return True
        pending = self._assume_control_value(control_id, value)
        try:
            ok = await self._send_locked(payload, label, check_reply=True)
            if ok and starting_from_off and not self._retired:
                pending.startup_acknowledged = True
                self.async_update_listeners()
            return ok
        finally:
            if not self._retired:
                self._schedule_control_readback(control_id, pending)

    async def async_set_value(self, id, value) -> bool:
        payload = f'["SEC","1","B{id}{str(int(value)).zfill(12)}"]'.encode()
        ok = await self._send(payload, f"B{id}={value}")
        if ok and self.data is not None and id in self.data:
            self.data[id] = [int(value), self.data[id][1]]
            self.async_set_updated_data(self.data)
        self._schedule_confirm()
        return ok

    @property
    def boiler_target_value(self) -> int | None:
        """Return the provisional or reported boiler target for the dial."""
        if self._boiler_dial_request is not None:
            return self._boiler_dial_request.value
        if (assumed := self.assumed_control_value(BOILER_TARGET_ID)) is not None:
            return assumed
        reading = (self.data or {}).get(BOILER_TARGET_ID)
        return reading[0] if reading is not None else None

    @property
    def boiler_target_range(self) -> tuple[int, int] | None:
        """Return the range only if a boiler target write is currently eligible."""
        if not self.boiler_controls or self._retired:
            return None
        target = self._fresh_readings.get(BOILER_TARGET_ID)
        if target is None:
            state = self._fresh_readings.get(MODE_TYPE)
            if state is None or state[0] != 0:
                return None
            target = (self.data or {}).get(BOILER_TARGET_ID)
        if target is not None and target[1] != "B":
            return None
        return self.boiler_target_limits

    @property
    def boiler_target_limits(self) -> tuple[int, int] | None:
        """Read the gauge limits, falling back to legacy limits if absent."""
        low, high = BOILER_TARGET_RANGE
        minimum = self._fresh_readings.get(BOILER_TARGET_MIN_ID)
        if minimum and minimum[1] == "B" and minimum[0] > 0:
            low = minimum[0]
        else:
            for reading_id in BOILER_MINIMUM_IDS:
                reading = self._fresh_readings.get(reading_id)
                if reading and reading[0] > 0:
                    low = max(low, reading[0])
        maximum = self._fresh_readings.get(BOILER_TARGET_MAX_ID)
        if maximum and maximum[1] == "B" and maximum[0] > 0:
            high = maximum[0]
        else:
            for reading_id in BOILER_MAXIMUM_IDS:
                reading = self._fresh_readings.get(reading_id)
                if reading and reading[0] > 0:
                    high = min(high, reading[0])
        return (low, high) if low <= high else None

    @property
    def can_set_combustion_power(self) -> bool:
        """Whether the latest exchange reported a writable power setting."""
        reading = self._fresh_readings.get(POWER_TYPE)
        return (
            self.boiler_controls and not self._retired
            and reading is not None and reading[1] == "B"
        )

    async def async_set_boiler_target(self, value) -> None:
        """Write a supported boiler target without changing the stove's power state."""
        await self._async_set_boiler_control(BOILER_TARGET_ID, value)

    async def async_adjust_boiler_dial(self, value) -> None:
        """Publish the dial's latest adjustment and send it after input settles."""
        request = _BoilerDialRequest(self._boiler_target_wire_value(value))
        self._boiler_dial_request = request
        self.async_update_listeners()
        try:
            await sleep(BOILER_DIAL_DEBOUNCE)
            await self._async_set_boiler_control(BOILER_TARGET_ID, request.value, dial_request=request)
        finally:
            if self._boiler_dial_request is request:
                self._boiler_dial_request = None
                if self.boiler_target_value != request.value:
                    self.async_update_listeners()

    async def async_set_combustion_power(self, value) -> None:
        """Write a supported power level; accept either numeric Auto code as input."""
        await self._async_set_boiler_control(POWER_TYPE, value)

    def _boiler_target_wire_value(self, value) -> int:
        limits = self.boiler_target_range
        if limits is None:
            raise ServiceValidationError("The boiler water target is not writable right now.")
        low, high = limits
        wire_value = whole_value(value, low, high)
        if wire_value is None:
            raise ServiceValidationError(f"Enter a whole-degree boiler target from {low} to {high} °C.")
        return wire_value

    async def _async_set_boiler_control(
        self, reading_id: str, value, *, dial_request: _BoilerDialRequest | None = None,
    ) -> None:
        """Recheck the current reply under lock, then request eventual readback."""
        async with self._lock:
            if reading_id == BOILER_TARGET_ID:
                if dial_request is not None and self._boiler_dial_request is not dial_request:
                    return
                wire_value = self._boiler_target_wire_value(value)
                pending = self.assumed_control_value(BOILER_TARGET_ID)
                if dial_request is not None:
                    reported = (self.data or {}).get(BOILER_TARGET_ID)
                    if pending is None and reported is not None and reported[0] == wire_value:
                        return
                elif self._boiler_dial_request is not None:
                    self._boiler_dial_request = None
                    if pending == wire_value:
                        self.async_update_listeners()
            else:
                if not self.can_set_combustion_power:
                    raise ServiceValidationError("Combustion power is not writable right now.")
                option = combustion_power_option(whole_value(value, 1, 7))
                if option is None:
                    raise ServiceValidationError("Choose combustion power level 1 through 5 or Auto.")
                wire_value = COMBUSTION_POWER_VALUES[option]

            setting = f"B{reading_id}{wire_value:012d}"
            await self._async_send_control_locked(
                f'["SEC","1","{setting}"]'.encode(), setting, reading_id, wire_value,
            )

    async def async_set_j(self, id, value) -> bool:
        """Write a value reported with the 'J' marker (e.g. room setpoint J30138)."""
        value = int(value)
        payload = f'["SEC","1","J{id}{str(value).zfill(12)}"]'.encode()
        ok = await self._send(payload, f"J{id}={value}")
        if ok:
            self.last_write = {"id": id, "value": value}
            if self.data is not None:
                self.data[id] = [value, "J"]
                self.async_set_updated_data(self.data)
        self._schedule_confirm()
        return ok

    async def async_set_setpoint(self, value) -> bool:
        low, high = SETPOINT_RANGE
        return await self.async_set_j(self.setpoint_id, max(low, min(high, int(round(float(value))))))
