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
import re
import math
from typing import Any

from aiohttp import ClientError
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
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
    CONSOLE_STORE_DELAY_SECONDS,
)
from .tibber_client import TibberConsoleError

_LOGGER = logging.getLogger(__name__)

EFFECT_STATUS = "status"
EFFECT_CUSTOM = "custom"
DEFAULT_COLOR = (255, 255, 255)
ATTR_LAST_COLOR = "last_color"


def device_to_ha(value: int) -> int:
    """Convert bridge brightness (1-255) to HA brightness (1-255)."""
    value = max(1, min(255, value))
    return max(1, round(255 * (1 - math.log(value) / math.log(255))))

def ha_to_device(value: int) -> int:
    """Convert HA brightness (1-255) to bridge brightness (1-255)."""
    value = max(1, min(255, value))
    return max(1, round(255 ** (1 - value / 255)))


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities):
    coordinator: TibberLocalDataUpdateCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    # the LED belongs to the bridge, not to a node - if multiple nodes are configured (one config
    # entry per node) we only create the LED once (for node 1)
    if "light_added" in hass.data[DOMAIN]:
        _LOGGER.debug(f"bridge LED: skipped since it's already added for another node")
        return

    a_light = TibberBridgeLedLight(coordinator)
    try:
        await a_light.led_read(rethrow_on_error=True)
    except TibberConsoleError as err:
        if err.code == "0x2":
            _LOGGER.info(f"bridge LED: not supported by this bridge firmware ({err})")
            return
        _LOGGER.warning(f"bridge LED: initial read failed - entity will be created anyway: {err}")

    except (ClientError, TimeoutError) as err:
        _LOGGER.warning(f"bridge LED: bridge console not reachable - entity will be created anyway: {err}")

    async_add_entities([a_light], update_before_add=False)
    hass.data[DOMAIN]["light_added"]  = True

class TibberBridgeLedLight(RestoreEntity, LightEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "bridge_led"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = [EFFECT_CUSTOM, EFFECT_STATUS]
    _attr_should_poll = False

    def __init__(self, coordinator: TibberLocalDataUpdateCoordinator):
        self.coordinator = coordinator
        self.bridge = coordinator.bridge

        if coordinator.use_conf_entry_title_in_ids:
            self._attr_unique_id = f"{DOMAIN}.{coordinator.config_entry.title}_{self._attr_translation_key}".lower()
        else:
            self._attr_unique_id = f"tibber_local_uid_{coordinator.device_id}_{self._attr_translation_key}".lower()

        # current bridge state (None = not read yet)
        self._use_custom_color: bool | None = None
        self._color: tuple[int, int, int] | None = None
        self._divisor: int | None = None
        self._mqtt_connected: bool | None = None

        # the color to restore when the light is switched on again
        self._last_color: tuple[int, int, int] = DEFAULT_COLOR
        self._cancel_store = None

    @property
    def device_info(self) -> dict:
        return self.coordinator.get_device_info()

    # ------------------------------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------------------------------
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            last_color = last_state.attributes.get(ATTR_LAST_COLOR)
            if isinstance(last_color, (list, tuple)) and len(last_color) == 3:
                self._last_color = tuple(int(c) for c in last_color)

    async def async_will_remove_from_hass(self) -> None:
        # do not lose a pending flash write when HA stops or the integration is reloaded
        if self._cancel_store is not None:
            self._cancel_store()
            self._cancel_store = None
            await self._async_store()

    # ------------------------------------------------------------------------------------------
    # state
    # ------------------------------------------------------------------------------------------
    @property
    def is_on(self) -> bool | None:
        if self._use_custom_color is None:
            return None
        # in status mode the firmware controls the LED - for HA it's "on"
        return (not self._use_custom_color) or self._color != (0, 0, 0)

    @property
    def color_mode(self) -> ColorMode:
        # the status color can only be dimmed, not colored
        return ColorMode.RGB if self._use_custom_color else ColorMode.BRIGHTNESS

    @property
    def effect(self) -> str | None:
        if self._use_custom_color is None:
            return None
        return EFFECT_CUSTOM if self._use_custom_color else EFFECT_STATUS

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        if self._use_custom_color and self._color is not None and self._color != (0, 0, 0):
            return self._color
        return self._last_color

    @property
    def brightness(self) -> int | None:
        return device_to_ha(self._divisor) if self._divisor is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_LAST_COLOR: list(self._last_color),
            "internal_led_brightness": self._divisor,
            # LED params only have a visible effect while this is true
            "is_mqtt_connected": self._mqtt_connected,
        }

   # ------------------------------------------------------------------------------------------
    # commands
    # ------------------------------------------------------------------------------------------
    async def async_turn_on(self, **kwargs: Any) -> None:
        effect = kwargs.get(ATTR_EFFECT)
        rgb = kwargs.get(ATTR_RGB_COLOR)
        brightness = kwargs.get(ATTR_BRIGHTNESS)

        try:
            if brightness is not None:
                divisor = ha_to_device(brightness)
                if divisor != self._divisor:
                    await self.bridge.console_param_set(CONSOLE_PARAM_BRIGHT, str(divisor))
                    self._divisor = divisor

            # status mode is requested explicitly - or kept when only the brightness changes
            want_status = rgb is None and (effect == EFFECT_STATUS or (effect is None and self._use_custom_color is False))
            if want_status:
                if self._use_custom_color is not False:
                    await self.bridge.console_param_set(CONSOLE_PARAM_USECUSTOMCOLOR, "FALSE")
                    self._use_custom_color = False
            else:
                if rgb is not None:
                    color = tuple(int(c) for c in rgb)
                elif self._use_custom_color and self._color not in (None, (0, 0, 0)):
                    color = self._color
                else:
                    color = self._last_color
                if color == (0, 0, 0):
                    color = DEFAULT_COLOR

                # set the color first, then switch to custom mode - avoids a flash of the old color
                if color != self._color:
                    await self.bridge.console_param_set(CONSOLE_PARAM_COLOR, ",".join(str(c) for c in color))
                    self._color = color
                if self._use_custom_color is not True:
                    await self.bridge.console_param_set(CONSOLE_PARAM_USECUSTOMCOLOR, "TRUE")
                    self._use_custom_color = True
                self._last_color = color
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not set the bridge LED: {err}") from err

        self.async_write_ha_state()
        self._schedule_store()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            if self._use_custom_color and self._color not in (None, (0, 0, 0)):
                self._last_color = self._color
            if self._color != (0, 0, 0):
                await self.bridge.console_param_set(CONSOLE_PARAM_COLOR, "0,0,0")
                self._color = (0, 0, 0)
            if self._use_custom_color is not True:
                await self.bridge.console_param_set(CONSOLE_PARAM_USECUSTOMCOLOR, "TRUE")
                self._use_custom_color = True
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not switch off the bridge LED: {err}") from err

        self.async_write_ha_state()
        self._schedule_store()

    # ------------------------------------------------------------------------------------------
    # internal OPs...
    # ------------------------------------------------------------------------------------------
    async def console_mqtt_connected(self) -> bool | None:
        cmd = "mqtt"
        output = await self.bridge._console(cmd)
        if self.bridge.ws_console_supported:
            match = re.search(r"^connected:\s*(\S+)", output, re.M)
        else:
            output = self.bridge._console_check(cmd, output)
            match = re.search(r"mqtt\.connected:\s*(\w+)", output)
        return match.group(1).lower() == "true" if match else None

    async def led_read(self, rethrow_on_error: bool = False) -> dict:
        try:
            self._use_custom_color = (await self.bridge.console_param_get(CONSOLE_PARAM_USECUSTOMCOLOR)).lower() == "true"

            a_color = tuple(int(c) for c in (await self.bridge.console_param_get(CONSOLE_PARAM_COLOR)).split(","))
            if len(a_color) != 3:
                raise TibberConsoleError(f"param_get {CONSOLE_PARAM_COLOR}", None, f"unexpected color value: {a_color}")
            self._color = a_color

            self._divisor = int(await self.bridge.console_param_get(CONSOLE_PARAM_BRIGHT))

            try:
                self._mqtt_connected = await self.console_mqtt_connected()
                self._attr_available = self._mqtt_connected
            except TibberConsoleError:
                self._mqtt_connected = None
                self._attr_available = False

        except BaseException as err:
            _LOGGER.info(f"led_read(): bridge LED could not read state from bridge console: {type(err).__name__} - {err}")
            self._attr_available = False
            if rethrow_on_error:
                raise

        finally:
            if self._attr_available:
                # only enable the light entity if console-writes are allowed
                # since in any other case the entity does not make much sense...
                self._attr_available = self.bridge.allow_console_writes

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
            _LOGGER.debug("_async_store(): bridge LED: settings stored in bridge flash")
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            _LOGGER.warning(f"_async_store(): bridge LED: could not store settings in bridge flash: {err}")
