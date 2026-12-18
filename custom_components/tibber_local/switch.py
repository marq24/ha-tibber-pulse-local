import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, Platform, STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import slugify

from . import TibberLocalDataUpdateCoordinator, TibberLocalConsoleEntity
from .const import DOMAIN, CONSOLE_PARAM_WEBSERVER, BRIDGE_WEBSERVER_KEY
from .entity import CustomFriendlyNameEntity
from .tibber_client import TibberConsoleError

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities):
    coordinator: TibberLocalDataUpdateCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    # the 'local connection' switch is available for every node (config entry)
    async_add_entities([TibberLocalConnectionSwitch(coordinator)], update_before_add=False)

    if BRIDGE_WEBSERVER_KEY in hass.data[DOMAIN]:
        _LOGGER.debug(f"Bridge BuildIn WebServer toggle already added for another node")
        return

    if not coordinator.support_buildin_webserver_toggle:
        _LOGGER.debug(f"Bridge BuildIn WebServer toggle must be ON - no switch added")
        return

    a_switch = TibberBridgeWebServerSwitch(coordinator)
    try:
        await a_switch.status_read(rethrow_on_error=True)
    except TibberConsoleError as err:
        _LOGGER.warning(f"Bridge BuildIn WebServer: read failed - entity will be created anyway: {err}")

    except (ClientError, TimeoutError) as err:
        _LOGGER.warning(f"Bridge BuildIn WebServer: console not reachable - entity will be created anyway: {err}")

    async_add_entities([a_switch], update_before_add=False)
    hass.data[DOMAIN][BRIDGE_WEBSERVER_KEY] = config_entry.entry_id


class TibberBridgeWebServerSwitch(TibberLocalConsoleEntity, RestoreEntity, SwitchEntity):
    _attr_translation_key = "buildin_webserver"

    def __init__(self, coordinator: TibberLocalDataUpdateCoordinator):
        super().__init__(coordinator)
        self._attr_is_on: bool = None

   # ------------------------------------------------------------------------------------------
    # commands
    # ------------------------------------------------------------------------------------------
    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            await self.bridge.console_param_set(CONSOLE_PARAM_WEBSERVER, "TRUE")
            self._attr_is_on = True
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not switch on the bridge BuildIn WebServer: {err}") from err

        self.async_write_ha_state()
        self._schedule_store()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            await self.bridge.console_param_set(CONSOLE_PARAM_WEBSERVER, "FALSE")
            self._attr_is_on = False
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not switch off the bridge BuildIn WebServer: {err}") from err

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
            _LOGGER.info(f"status_read(): Bridge BuildIn WebServer could not read state from bridge console: {type(err).__name__} - {err}")
            self._attr_available = False
            self._attr_is_on = None
            if rethrow_on_error:
                raise

        finally:
            pass

class TibberLocalConnectionSwitch(CustomFriendlyNameEntity, RestoreEntity, SwitchEntity):
    """Pause/resume the complete local communication with the bridge (websocket AND http polling).

    While the switch is OFF, no data is requested from the bridge and all data entities of this node are
    'unavailable'. This can be used to reduce the data volume when the bridge is connected via a metered
    connection (e.g. LTE) and the local data is not required all the time. The state is restored after a
    restart of Home Assistant.
    """
    _attr_has_entity_name = True
    _attr_translation_key = "local_connection"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: TibberLocalDataUpdateCoordinator):
        super().__init__(coordinator)
        self.entity_id = f"{Platform.SWITCH}.{slugify(coordinator._config_entry.title)}_{self._attr_translation_key}".lower()

    @property
    def device_info(self) -> dict:
        return self.coordinator.get_device_info()

    @property
    def unique_id(self):
        """Return a unique ID to use for this entity."""
        if self.coordinator.use_conf_entry_title_in_ids:
            return f"{DOMAIN}.{self.coordinator.config_entry.title}_{self._attr_translation_key}".lower()
        else:
            return f"tibber_local_uid_{self.coordinator.device_id}_{self._attr_translation_key}".lower()

    @property
    def available(self) -> bool:
        # the switch must be always usable - even if the bridge is (currently) not reachable
        return True

    @property
    def is_on(self) -> bool:
        return not self.coordinator.paused

    @property
    def icon(self) -> str:
        return "mdi:lan-connect" if self.is_on else "mdi:lan-disconnect"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state == STATE_OFF:
            _LOGGER.info(f"local connection: restoring paused state")
            await self.coordinator.async_set_paused(True)
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_paused(False)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_paused(True)
        self.async_write_ha_state()
