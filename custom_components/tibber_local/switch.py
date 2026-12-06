"""Bridge LED as a Home Assistant light.

The Tibber Pulse bridge exposes its LED only through hidden parameters that can be changed via the
(undocumented) bridge console:

    led_color_ondemand (32)  TRUE  = show 'bespoke_led_color'
                             FALSE = show the firmware status color   -> effect "status"
    bespoke_led_color  (31)  "r,g,b" - "0,0,0" switches the LED off
    led_bright         (18)  inverse divisor: 1 = brightest, 8 = default, 255 = (almost) off

Changes are applied live by the bridge, but they are only visible while the bridge has an active MQTT
(cloud) connection - without one the firmware runs its offline animation and ignores the LED params.
Changes are written to flash ('param_store') debounced, so they survive a bridge reboot.
"""
import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from . import TibberLocalDataUpdateCoordinator
from .const import (
    DOMAIN,
    CONSOLE_PARAM_BRIGHT,
    CONSOLE_PARAM_COLOR,
    CONSOLE_PARAM_USECUSTOMCOLOR,
    CONSOLE_STORE_DELAY_SECONDS, CONSOLE_PARAM_WEBSERVER,
)
from .tibber_client import TibberConsoleError

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities):
    coordinator: TibberLocalDataUpdateCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    if not coordinator.buildin_webserver_toggle:
        _LOGGER.debug(f"Bridge BuildIn WebServer must be ON - no switch added")
        return

    a_switch = TibberBridgeWebServerSwitch(coordinator)
    try:
        await a_switch.status_read(rethrow_on_error=True)
    except TibberConsoleError as err:
        _LOGGER.warning(f"bridge LED: initial read failed - entity will be created anyway: {err}")

    except (ClientError, TimeoutError) as err:
        _LOGGER.warning(f"bridge LED: bridge console not reachable - entity will be created anyway: {err}")

    async_add_entities([a_switch], update_before_add=False)

class TibberBridgeWebServerSwitch(RestoreEntity, SwitchEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "buildin_webserver"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False

    def __init__(self, coordinator: TibberLocalDataUpdateCoordinator):
        self.coordinator = coordinator
        self.bridge = coordinator.bridge

        if coordinator.use_conf_entry_title_in_ids:
            self._attr_unique_id = f"{DOMAIN}.{coordinator.config_entry.title}_{self._attr_translation_key}".lower()
        else:
            self._attr_unique_id = f"tibber_local_uid_{coordinator.device_id}_{self._attr_translation_key}".lower()

        self._attr_is_on: bool = None
        self._cancel_store = None

    @property
    def device_info(self) -> dict:
        return self.coordinator.get_device_info()

    # ------------------------------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------------------------------
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

    async def async_will_remove_from_hass(self) -> None:
        # do not lose a pending flash write when HA stops or the integration is reloaded
        if self._cancel_store is not None:
            self._cancel_store()
            self._cancel_store = None
            await self._async_store()

   # ------------------------------------------------------------------------------------------
    # commands
    # ------------------------------------------------------------------------------------------
    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            await self.bridge.console_param_set(CONSOLE_PARAM_WEBSERVER, "TRUE")
            self._attr_is_on = True
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not switch off the bridge LED: {err}") from err

        self.async_write_ha_state()
        self._schedule_store()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            await self.bridge.console_param_set(CONSOLE_PARAM_WEBSERVER, "FALSE")
            self._attr_is_on = False
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not switch off the bridge LED: {err}") from err

        self.async_write_ha_state()
        self._schedule_store()

    # ------------------------------------------------------------------------------------------
    # internal OPs...
    # ------------------------------------------------------------------------------------------
    async def status_read(self, rethrow_on_error: bool = False) -> dict:
        self._attr_available = True
        try:
            self._attr_is_on = (await self.bridge.console_param_get(CONSOLE_PARAM_WEBSERVER)).lower() == "true"

        except BaseException as err:
            _LOGGER.info(f"led_read(): bridge LED could not read state from bridge console: {type(err).__name__} - {err}")
            self._attr_available = False
            self._attr_is_on = None
            if rethrow_on_error:
                raise

        finally:
            pass

    # ------------------------------------------------------------------------------------------
    # persist to flash (debounced)
    # ------------------------------------------------------------------------------------------
    @callback
    def _schedule_store(self) -> None:
        if self._cancel_store is not None:
            self._cancel_store()
        self._cancel_store = async_call_later(self.hass, CONSOLE_STORE_DELAY_SECONDS, self._async_store_later)

    async def _async_store_later(self, _now) -> None:
        self._cancel_store = None
        await self._async_store()

    async def _async_store(self) -> None:
        try:
            await self.bridge.console_param_store()
            _LOGGER.debug("switch._async_store(): Settings stored in bridge flash")
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            _LOGGER.warning(f"switch._async_store(): Could not store settings in bridge flash: {err}")
