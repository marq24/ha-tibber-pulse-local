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
from datetime import timedelta
from typing import Any

from aiohttp import ClientError
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    EFFECT_OFF,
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
    LED_PARAM_BRIGHT,
    LED_PARAM_COLOR,
    LED_PARAM_ONDEMAND,
    LED_STORE_DELAY_SECONDS,
)
from .tibber_client import TibberConsoleError

_LOGGER = logging.getLogger(__name__)

# the LED state is read from the bridge console - once per minute is more than enough
SCAN_INTERVAL = timedelta(seconds=60)
PARALLEL_UPDATES = 1

EFFECT_STATUS = "status"
DEFAULT_COLOR = (255, 255, 255)
ATTR_LAST_COLOR = "last_color"


def ha_brightness_to_divisor(brightness: int) -> int:
    return max(1, min(255, round(255 / max(1, brightness))))


def divisor_to_ha_brightness(divisor: int) -> int:
    return max(1, min(255, round(255 / max(1, divisor))))


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities):
    coordinator: TibberLocalDataUpdateCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    # the LED belongs to the bridge, not to a node - if multiple nodes are configured (one config
    # entry per node) we only create the LED once (for node 1)
    if coordinator.node_num != 1:
        _LOGGER.debug(f"bridge LED: skipped for node {coordinator.node_num} (only created for node 1)")
        return

    try:
        await coordinator.bridge.led_read()
    except TibberConsoleError as err:
        if err.code == "0x2":
            _LOGGER.info(f"bridge LED: not supported by this bridge firmware ({err})")
            return
        _LOGGER.warning(f"bridge LED: initial read failed - entity will be created anyway: {err}")
    except (ClientError, TimeoutError) as err:
        _LOGGER.warning(f"bridge LED: bridge console not reachable - entity will be created anyway: {err}")

    async_add_entities([TibberBridgeLedLight(coordinator)], update_before_add=True)


class TibberBridgeLedLight(RestoreEntity, LightEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "bridge_led"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = [EFFECT_OFF, EFFECT_STATUS]
    _attr_should_poll = True

    def __init__(self, coordinator: TibberLocalDataUpdateCoordinator):
        self.coordinator = coordinator
        self.bridge = coordinator.bridge

        if coordinator.use_conf_entry_title_in_ids:
            self._attr_unique_id = f"{DOMAIN}.{coordinator.config_entry.title}_bridge_led".lower()
        else:
            self._attr_unique_id = f"tibber_local_uid_{coordinator.device_id}_bridge_led".lower()

        # current bridge state (None = not read yet)
        self._ondemand: bool | None = None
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

    async def async_update(self) -> None:
        try:
            state = await self.bridge.led_read()
        except (TibberConsoleError, ClientError, TimeoutError, ValueError) as err:
            if self._attr_available:
                _LOGGER.warning(f"bridge LED: could not read state: {err}")
            self._attr_available = False
            return

        self._attr_available = True
        self._ondemand = state["ondemand"]
        self._color = state["color"]
        self._divisor = state["bright"]
        self._mqtt_connected = state["mqtt_connected"]
        if self._ondemand and self._color != (0, 0, 0):
            self._last_color = self._color

    # ------------------------------------------------------------------------------------------
    # state
    # ------------------------------------------------------------------------------------------
    @property
    def is_on(self) -> bool | None:
        if self._ondemand is None:
            return None
        # in status mode the firmware controls the LED - for HA it's "on"
        return (not self._ondemand) or self._color != (0, 0, 0)

    @property
    def color_mode(self) -> ColorMode:
        # the status color can only be dimmed, not colored
        return ColorMode.RGB if self._ondemand else ColorMode.BRIGHTNESS

    @property
    def effect(self) -> str | None:
        if self._ondemand is None:
            return None
        return EFFECT_OFF if self._ondemand else EFFECT_STATUS

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        if self._ondemand and self._color is not None and self._color != (0, 0, 0):
            return self._color
        return self._last_color

    @property
    def brightness(self) -> int | None:
        return divisor_to_ha_brightness(self._divisor) if self._divisor is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_LAST_COLOR: list(self._last_color),
            "led_bright_divisor": self._divisor,
            # LED params only have a visible effect while this is true
            "bridge_mqtt_connected": self._mqtt_connected,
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
                divisor = ha_brightness_to_divisor(brightness)
                if divisor != self._divisor:
                    await self.bridge.console_param_set(LED_PARAM_BRIGHT, str(divisor))
                    self._divisor = divisor

            # status mode is requested explicitly - or kept when only the brightness changes
            want_status = rgb is None and (effect == EFFECT_STATUS or (effect is None and self._ondemand is False))
            if want_status:
                if self._ondemand is not False:
                    await self.bridge.console_param_set(LED_PARAM_ONDEMAND, "FALSE")
                    self._ondemand = False
            else:
                if rgb is not None:
                    color = tuple(int(c) for c in rgb)
                elif self._ondemand and self._color not in (None, (0, 0, 0)):
                    color = self._color
                else:
                    color = self._last_color
                if color == (0, 0, 0):
                    color = DEFAULT_COLOR

                # set the color first, then switch to custom mode - avoids a flash of the old color
                if color != self._color:
                    await self.bridge.console_param_set(LED_PARAM_COLOR, ",".join(str(c) for c in color))
                    self._color = color
                if self._ondemand is not True:
                    await self.bridge.console_param_set(LED_PARAM_ONDEMAND, "TRUE")
                    self._ondemand = True
                self._last_color = color
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not set the bridge LED: {err}") from err
        finally:
            self.async_write_ha_state()

        self._schedule_store()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            if self._ondemand and self._color not in (None, (0, 0, 0)):
                self._last_color = self._color
            if self._color != (0, 0, 0):
                await self.bridge.console_param_set(LED_PARAM_COLOR, "0,0,0")
                self._color = (0, 0, 0)
            if self._ondemand is not True:
                await self.bridge.console_param_set(LED_PARAM_ONDEMAND, "TRUE")
                self._ondemand = True
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not switch off the bridge LED: {err}") from err
        finally:
            self.async_write_ha_state()

        self._schedule_store()

    # ------------------------------------------------------------------------------------------
    # persist to flash (debounced)
    # ------------------------------------------------------------------------------------------
    @callback
    def _schedule_store(self) -> None:
        if self._cancel_store is not None:
            self._cancel_store()
        self._cancel_store = async_call_later(self.hass, LED_STORE_DELAY_SECONDS, self._async_store_later)

    async def _async_store_later(self, _now) -> None:
        self._cancel_store = None
        await self._async_store()

    async def _async_store(self) -> None:
        try:
            await self.bridge.console_param_store()
            _LOGGER.debug("bridge LED: settings stored in bridge flash")
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            _LOGGER.warning(f"bridge LED: could not store settings in bridge flash: {err}")
