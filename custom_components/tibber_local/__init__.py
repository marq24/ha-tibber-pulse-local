import asyncio
import logging
import time as time_module
from datetime import timedelta
from numbers import Number
from typing import Final, Any

from aiohttp import ClientConnectionError, ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_ID,
    CONF_HOST,
    CONF_SCAN_INTERVAL,
    CONF_API_TOKEN,
    CONF_PASSWORD,
    CONF_MODE,
    CONF_DEVICE_ID,
    EVENT_HOMEASSISTANT_STARTED,
    Platform,
    EntityCategory,
)
from homeassistant.core import HomeAssistant, CoreState, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry, device_registry as device_reg
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.event import async_track_time_interval, async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
try:
    from homeassistant.helpers.typing import Undefined as HA_UNDEFINED  # type: ignore[attr-defined]
except ImportError:
    from homeassistant.helpers.typing import UNDEFINED as HA_UNDEFINED
#from homeassistant.util import slugify


from smllib.sml import ObisCode

from .const import (
    DOMAIN,
    MANUFACTURE,

    CONF_NODE_NUMBER,
    CONF_BATTERY_TYPE,
    CONF_USE_POLLING,
    CONF_WRITE_CONSOLE,
    CONF_IGNORE_READING_ERRORS,

    DEFAULT_USE_POLLING,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_BATTERY_TYPE,
    MODE_3_SML_1_04,

    CONFIG_VERSION,
    CONFIG_MINOR_VERSION,

    OBIS_DATA_KEY,
    NODES_KEY,
    METRICS_KEY,
    INTERNAL,
    INTERNAL_UPDATING,
    NODE_METRICS_CLASSIC,
    NODE_METRIC_PREFIX,
    NODE_METRIC_MAP_CLASSIC,
    HUB_METRICS_CLASSIC,
    HUB_METRIC_PREFIX,
    SensorTag,
    UNKNOWN_SERIAL,

    BATTERY_VOLTAGE_NODE_KEY,
    NODE_METRICS_2026_09,
    IR_METRICS_2026_09,
    HUB_METRICS_2026_09,
    CLASSIC_HUB_METRIC_MAP,
    BATTERY_PROFILES,
    BATTERY_PROFILE_KEY_CURVE,
    BATTERY_PROFILE_KEY_LOW_THRESHOLD,
    BATTERY_LEVEL_ESTIMATED,
    BATTERY_LOW_TIMEOUT,
    EVENT_BATTERY_LOW,
    CONSOLE_STORE_DELAY_SECONDS,

    BRIDGE_LIGHT_KEY,
    BRIDGE_WEBSERVER_KEY,
)
from .entity import CustomFriendlyNameEntity
from .tibber_client import TibberLocalBridge, gen_log_list, TibberConsoleError

_LOGGER = logging.getLogger(__name__)

PLATFORMS: Final = [Platform.BINARY_SENSOR, Platform.SWITCH, Platform.LIGHT, Platform.SENSOR]
WEBSOCKET_WATCHDOG_INTERVAL: Final = timedelta(seconds=64)
MASKED_KEYS: Final = ("host", "password", "api_token")

def mask_map(d: dict) -> dict:
    # returns a copy - so we will never modify the data of the config_entry itself
    return {k: mask_map(v) if isinstance(v, dict) else ("<MASKED>" if k.lower() in MASKED_KEYS else v)
            for k, v in d.items()}

async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry):
    if config_entry.version < 2:
        if config_entry.data is not None and len(config_entry.data) > 0:
            _LOGGER.debug(f"async_migrate_entry(): Migrating configuration from version {config_entry.version}.{config_entry.minor_version}")
            if config_entry.options is not None and len(config_entry.options):
                new_data = {**config_entry.data, **config_entry.options}
            else:
                new_data = config_entry.data
            hass.config_entries.async_update_entry(config_entry, data=new_data, options={}, version=2, minor_version=0)
            _LOGGER.debug(f"async_migrate_entry(): Migration to configuration version {config_entry.version}.{config_entry.minor_version} successful")

    if config_entry.version == 2 and config_entry.minor_version == 0:
        # update from 2.0 to 2.1 [ensure that all unique_id's are lower case!]
        _LOGGER.info(f"async_migrate_entry(): Migration: from v{config_entry.version}.{config_entry.minor_version} to v{CONFIG_VERSION}.{CONFIG_MINOR_VERSION}")
        registry = entity_registry.async_get(hass)

        # 1'st run - ensure that all 'unique_id' are lower case...
        entities = entity_registry.async_entries_for_config_entry(registry, config_entry.entry_id)
        for a_entity in entities:
            if a_entity.unique_id != a_entity.unique_id.lower():
                new_unique_id = a_entity.unique_id.lower()
                _LOGGER.info(f"async_migrate_entry(): Entity ID: {a_entity.entity_id}, Unique ID: {a_entity.unique_id} updated!")
                for already_existing_entity in entities:
                    if already_existing_entity.unique_id == new_unique_id:
                        _LOGGER.info(f"async_migrate_entry(): Entity ID: {a_entity.entity_id}, Unique ID: {new_unique_id} already exists! - Will PURGE previous {already_existing_entity.entity_id}")
                        registry.async_remove(already_existing_entity.entity_id)

                registry.async_update_entity(a_entity.entity_id, new_unique_id=new_unique_id)

        # 2'nd run - add the DOMAIN...
        entities = entity_registry.async_entries_for_config_entry(registry, config_entry.entry_id)
        prefix = f"{DOMAIN.lower()}.".lower()
        for a_entity in entities:
            if not a_entity.unique_id.startswith(prefix):
                new_unique_id = f"{DOMAIN}.{a_entity.unique_id}".lower()
                _LOGGER.debug(f"async_migrate_entry(): Entity ID: {a_entity.entity_id}, Unique ID: {a_entity.unique_id} will be updated!")
                registry.async_update_entity(a_entity.entity_id, new_unique_id=new_unique_id)

        hass.config_entries.async_update_entry(config_entry, version=CONFIG_VERSION, minor_version=CONFIG_MINOR_VERSION)
        _LOGGER.info(f"async_migrate_entry(): Migration to configuration version {config_entry.version}.{config_entry.minor_version} successful")

    # unique_id migration...
    if config_entry.version == 2 and config_entry.minor_version == 1:
        # first thing we must to is we must check if there is a device_id available.
        if CONF_DEVICE_ID in config_entry.data and config_entry.data.get(CONF_DEVICE_ID, None) is not None:
            # ONLY if the config entry has a device_id we will migrate the entry to 2.2
            device_id = config_entry.data.get(CONF_DEVICE_ID, None)
            if device_id is None:
                # skipping the migration... (hopefully we will be called again???)
                _LOGGER.info(f"async_migrate_entry(): device_id is None for config entry {config_entry.entry_id} - can not migrate entry yet!")
                return True

            _LOGGER.info(f"async_migrate_entry(): Migrating configuration from version {config_entry.version}.{config_entry.minor_version}")

            registry = entity_registry.async_get(hass)
            entities = entity_registry.async_entries_for_config_entry(registry, config_entry.entry_id)

            # the current (aka OLD) unique_id impl:
            # return f"{DOMAIN}.{self._title}_{self.entity_description.key}".lower()
            old_uuid_prefix = f"{DOMAIN}.{config_entry.title}_".lower()
            for a_entity in entities:
                if a_entity.unique_id.startswith(old_uuid_prefix):

                    # 1. we have to get the raw entity key
                    tag_key = a_entity.unique_id.removeprefix(old_uuid_prefix)
                    # generate the new uid
                    new_unique_id = f"tibber_local_uid_{device_id}_{tag_key}".lower()
                    if a_entity.unique_id != new_unique_id:
                        _LOGGER.info(f"Will update Entity ID: {a_entity.entity_id}, Unique ID: {a_entity.unique_id} to {new_unique_id}")

                        # this is here just as fallback (should not happen at all)...
                        for already_existing_entity in entities:
                            if already_existing_entity.unique_id == new_unique_id:
                                _LOGGER.info(f"Entity ID: {a_entity.entity_id}, Unique ID: {new_unique_id} already exists! - Will PURGE previous {already_existing_entity.entity_id}")
                                registry.async_remove(already_existing_entity.entity_id)

                        # finally saving the new unique_id to the entity registry...
                        registry.async_update_entity(a_entity.entity_id, new_unique_id=new_unique_id)

            # finally PURGING all existing devices of the config Entry - since we will now use the device_id as identifier!
            try:
                a_device_reg = device_reg.async_get(hass)
                if a_device_reg is not None:
                    all_devices = device_reg.async_entries_for_config_entry(a_device_reg, config_entry.entry_id)
                    for a_device in all_devices:
                        _LOGGER.debug(f"async_migrate_entry(): PURGING device: {a_device.id}")
                        a_device_reg.async_remove_device(device_id=a_device.id)
            except BaseException as ex:
                _LOGGER.warning(f"async_migrate_entry(): failed: {type(ex).__name__} - {ex}")

            hass.config_entries.async_update_entry(config_entry, version=CONFIG_VERSION, minor_version=CONFIG_MINOR_VERSION)
            _LOGGER.info(f"async_migrate_entry(): Migration to configuration version {config_entry.version}.{config_entry.minor_version} successful")

    return True

async def async_setup(hass: HomeAssistant, config: dict):
    return True

async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry):
    _LOGGER.info(f"async_setup_entry(): Starting TibberLocal - ConfigEntry: {mask_map(dict(config_entry.as_dict()))}")

    if DOMAIN not in hass.data:
        value = "UNKNOWN"
        hass.data.setdefault(DOMAIN, {"manifest_version": value})

    # if polling is NOT enabled - we will use of the websocket implementation...
    use_websocket = not config_entry.data.get(CONF_USE_POLLING, DEFAULT_USE_POLLING)
    coordinator = TibberLocalDataUpdateCoordinator(hass, config_entry)
    init_succeeded = await coordinator.init_on_load(use_websocket)
    _LOGGER.info(f"async_setup_entry(): TibberLocal - init_succeeded: {init_succeeded}")

    if not init_succeeded: #or coordinator.data is None:
        raise ConfigEntryNotReady
    else:
        hass.data[DOMAIN][config_entry.entry_id] = coordinator
        await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)

        if use_websocket:
            # ws watchdog...
            if hass.state is CoreState.running:
                await coordinator.start_watchdog()
            else:
                hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, coordinator.start_watchdog)

        _LOGGER.info(f"async_setup_entry(): integration setup complete for {config_entry.entry_id}")
        return True

async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry):
    _LOGGER.debug(f"async_unload_entry(): called for entry: {config_entry.entry_id}")
    unload_ok = await hass.config_entries.async_unload_platforms(config_entry, PLATFORMS)
    if unload_ok:
        if DOMAIN in hass.data and config_entry.entry_id in hass.data[DOMAIN]:
            coordinator = hass.data[DOMAIN][config_entry.entry_id]
            await coordinator.bridge.ws_console_close_and_prepare_to_terminate()
            await coordinator.bridge.ws_close_and_prepare_to_terminate()
            coordinator.stop_watchdog()
            hass.data[DOMAIN].pop(config_entry.entry_id)

            # check if the current removed config_entry has added
            # the WebServer toggle or the LED light
            if hass.data[DOMAIN].get(BRIDGE_WEBSERVER_KEY, 'no-id') == config_entry.entry_id:
                hass.data[DOMAIN].pop(BRIDGE_WEBSERVER_KEY)

            if hass.data[DOMAIN].get(BRIDGE_LIGHT_KEY, 'no-id') == config_entry.entry_id:
                hass.data[DOMAIN].pop(BRIDGE_LIGHT_KEY)

    return unload_ok


class TibberLocalDataUpdateCoordinator(DataUpdateCoordinator):

    def __init__(self, hass: HomeAssistant, config_entry):
        if config_entry is None:
            _LOGGER.info(f"TibberLocalDataUpdateCoordinator(): created - just to parse the serial number...")
            super().__init__(hass, _LOGGER, name=DOMAIN)
        else:
            self._host = config_entry.data[CONF_HOST]
            the_pwd = config_entry.data.get(CONF_PASSWORD, None)
            the_token = config_entry.data.get(CONF_API_TOKEN, None)
            if the_token is None and the_pwd is None:
                raise ConfigEntryNotReady("ConfigEntry require a API-Token or the bridge admin password")

            # support for systems where node != 1
            self.node_num = int(config_entry.data.get(CONF_NODE_NUMBER, 1))

            # that's our old entity unique_id prefix
            self.use_conf_entry_title_in_ids = True
            # we need the device_id to use if for the websocket... (and our new UUIDs are
            # device_id dependant)
            self.device_id = config_entry.data.get(CONF_DEVICE_ID, None)
            if self.device_id:
                _LOGGER.debug(f"init(): We have a device ID!!! {self.device_id}")
                if config_entry.version >= 2 and config_entry.minor_version >= 2:
                    _LOGGER.debug(f"init(): and it's config_entry 2.2 or later so we don't use the config_entry title unique_id and device identifier")
                    self.use_conf_entry_title_in_ids = False

            # ignore parse errors is only in the OPTIONS (not part of the initial setup)
            ignore_parse_errors = bool(config_entry.data.get(CONF_IGNORE_READING_ERRORS, False))

            self.allow_console_writes = bool(config_entry.data.get(CONF_WRITE_CONSOLE, False))

            # when the console can be accessed and if there i a working API-Token we
            # can add a toggle for the build-in WebServer - allow to toggle it OFF
            self.support_buildin_webserver_toggle = False
            if the_token is not None and len(the_token) > 0 and self.allow_console_writes:
                self.support_buildin_webserver_toggle = True

            # the communication_mode is not "adjustable" via the options - it will be only set during the
            # initial configuration phase - so we read it from the config_entry.data ONLY!
            com_mode = int(config_entry.data.get(CONF_MODE, MODE_3_SML_1_04))

            self.bridge = TibberLocalBridge(host=self._host, api_token=the_token, pwd=the_pwd,
                                            websession=async_get_clientsession(hass), node_num=self.node_num,
                                            com_mode=com_mode, options={"ignore_parse_errors": ignore_parse_errors,
                                                                        "allow_console_writes": self.allow_console_writes},
                                            coordinator=self)

            self.name = config_entry.title
            self._watchdog = None
            self._a_task = None

            # when paused (via the 'local connection' switch) we do not communicate with the
            # bridge at all (no websocket, no http polling) - all data entities are 'unavailable'
            self.paused = False

            self._use_websocket_in_config = not config_entry.data.get(CONF_USE_POLLING, DEFAULT_USE_POLLING)
            self._device_info = None
            self._device_info_model_raw = None
            self._update_device_registry_is_running = False
            self._device_registry_update_timer = None

            # for our internal battery monitor - we will use a timer to avoid multiple notifications in a short time
            battery_type = config_entry.data.get(CONF_BATTERY_TYPE, DEFAULT_BATTERY_TYPE)
            battery_profile = BATTERY_PROFILES.get(battery_type, BATTERY_PROFILES[DEFAULT_BATTERY_TYPE])
            self._battery_curve = battery_profile[BATTERY_PROFILE_KEY_CURVE]
            self._battery_low_threshold: float = battery_profile[BATTERY_PROFILE_KEY_LOW_THRESHOLD]
            self._battery_low_timer: asyncio.TimerHandle | None = None
            self._battery_low_notified = False
            self._battery_voltage: float | None = None

            self._integration_update_interval_in_seconds = int(config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
            super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=self._integration_update_interval_in_seconds))

    @callback
    def schedule_device_registry_update(self, delay: float = 5) -> None:
        if self._device_registry_update_timer is not None:
            return
        if self._update_device_registry_is_running:
            return
        self._device_registry_update_timer = async_call_later(self.hass, delay, self.call_later_update_device_registry)

    async def call_later_update_device_registry(self, now:Any):
        if not self._update_device_registry_is_running:
            self._update_device_registry_is_running = True
            try:
                if self._device_info is None:
                    _LOGGER.info(f"call_later_update_device_registry(): skipping cause _device_info is None")
                    return

                _LOGGER.info(f"call_later_update_device_registry(): called with '{now}'")
                if self._use_websocket_in_config:
                    if self.hass is not None:
                        a_device_reg = device_reg.async_get(self.hass)
                        if a_device_reg is not None:
                            if hasattr(a_device_reg, "async_get_device_by_identifier"):
                                device = a_device_reg.async_get_device_by_identifier(identifier=next(iter(self._device_info["identifiers"])), config_entry_id=self.config_entry.entry_id)
                            else:
                                device = a_device_reg.async_get_device(identifiers=self._device_info["identifiers"])
                            if device:
                                _LOGGER.info(f"call_later_update_device_registry(): device registry update triggered for device {device.name}")
                                if self.bridge.ws_connected and self.bridge.ws_check_last_update():
                                    f_model = f"{self._device_info_model_raw} ✅"
                                else:
                                    f_model = f"{self._device_info_model_raw} ⛔"

                                a_device_reg.async_update_device(
                                    device.id,
                                    model=f_model
                                )
            except BaseException as ex:
                _LOGGER.warning(f"call_later_update_device_registry(): failed: {type(ex).__name__} - {ex}")

            finally:
                self._device_registry_update_timer = None
                self._update_device_registry_is_running = False

    # Callable[[Event], Any]
    # def __call__(self, evt: Event) -> bool:
    #    # just as testing the 'event.async_track_entity_registry_updated_event'
    #    _LOGGER.warning(str(evt))
    #    return True

    def get_device_info(self):
        if self._device_info is None:
            if self._use_websocket_in_config:
                used_protocol = "WebSocket"
                a_name = "Tibber Pulse+Bridge [local push]"
            else:
                used_protocol = "HTTP REST"
                a_name = "Tibber Pulse+Bridge [local poll]"

            self._device_info_model_raw = f"Tibber Pulse+Bridge {used_protocol}"
            self._device_info =  {
                "identifiers": {(DOMAIN, self._host, (self.config_entry.title if self.use_conf_entry_title_in_ids else self.device_id))},
                "name": a_name,
                "model": f"{self._device_info_model_raw}",
                "sw_version": f"{self.config_entry.data.get(CONF_ID, '-unknown-')}",
                "manufacturer": MANUFACTURE,
            }
        return self._device_info

    async def start_watchdog(self, event=None):
        """Start websocket watchdog."""
        await self._async_watchdog_check()
        self._watchdog = async_track_time_interval(self.hass, self._async_watchdog_check, WEBSOCKET_WATCHDOG_INTERVAL)

    def stop_watchdog(self):
        try:
            if hasattr(self, "_watchdog") and self._watchdog is not None:
                self._watchdog()
                self._watchdog = None
                self.schedule_device_registry_update(5)
        except BaseException as ex:
            _LOGGER.info(f"stop_watchdog(): failed to stop watchdog: {type(ex).__name__} - {ex}")

        try:
            if hasattr(self, "_battery_low_timer") and self._battery_low_timer is not None:
                    self._async_stop_battery_monitor()
        except BaseException as ex:
            _LOGGER.info(f"stop_watchdog(): failed to stop battery monitor: {type(ex).__name__} - {ex}")

    def _check_for_ws_task_and_cancel_if_running(self):
        if self._a_task is not None and not self._a_task.done():
            _LOGGER.debug(f"_check_for_ws_task_and_cancel_if_running(): Watchdog: websocket connect task is still running - canceling it...")
            try:
                canceled = self._a_task.cancel()
                _LOGGER.debug(f"_check_for_ws_task_and_cancel_if_running(): Watchdog: websocket connect task was CANCELED? {canceled}")
            except BaseException as ex:
                _LOGGER.info(f"_check_for_ws_task_and_cancel_if_running(): Watchdog: websocket connect task cancel failed: {type(ex).__name__} - {ex}")

            self._a_task = None

    async def async_set_paused(self, paused: bool) -> None:
        """Pause or resume the complete local communication with the bridge (websocket AND http polling)."""
        if self.paused == paused:
            return

        self.paused = paused
        if paused:
            _LOGGER.info(f"async_set_paused(): local communication with the bridge PAUSED")
            # the watchdog stays registered - it simply does nothing while we are paused
            self._check_for_ws_task_and_cancel_if_running()
            await self.bridge.ws_close_and_prepare_to_terminate()
            # let all entities know, that they are 'unavailable' now
            self.async_update_listeners()
        else:
            _LOGGER.info(f"async_set_paused(): local communication with the bridge RESUMED")
            if self._use_websocket_in_config:
                # reconnect the websocket right away (and do not wait for the next watchdog interval)
                await self._async_watchdog_check()
            # fetch the current data (the websocket might need some seconds to deliver data)
            await self.async_request_refresh()

    async def _async_watchdog_check(self, *_):
        """Reconnect the websocket if it fails."""
        if self.paused:
            _LOGGER.debug(f"_async_watchdog_check(): Watchdog: skipped, since local communication is paused")
            return

        if not self.bridge.ws_supported:
            _LOGGER.info(f"_async_watchdog_check(): Watchdog: terminated, cause bridge reported 'ws_supported' = false")
            self.stop_watchdog()
        else:
            if not self.bridge.ws_connected:
                self._check_for_ws_task_and_cancel_if_running()
                _LOGGER.info(f"_async_watchdog_check(): Watchdog: websocket connect required")
                self._a_task = self.config_entry.async_create_background_task(self.hass, self.bridge.ws_connect(), "ws_connection")
                if self._a_task is not None:
                    _LOGGER.debug(f"_async_watchdog_check(): Watchdog: task created {self._a_task.get_coro()}")
                    # since the new tibber FW websocket is so flaky, we must have implemented
                    # a check, if aiohttp client is supported, we must extend the delay from 10 to
                    # 25 seconds in order to be sure, that our tests have passed...
                    self.schedule_device_registry_update(25)
            else:
                _LOGGER.debug(f"_async_watchdog_check(): Watchdog: websocket is connected")
                if not self.bridge.ws_check_last_update():
                    self._check_for_ws_task_and_cancel_if_running()
                    self.schedule_device_registry_update(5)

    async def init_on_load(self, use_websocket: bool = False):
        if self.device_id is not None and len(str(self.device_id)) > 0:
            _LOGGER.debug(f"init_on_load(): using device_id: {self.device_id} for node: {self.node_num} from config_entry")
            self.bridge.node_device_id = self.device_id
        else:
            try:
                await self.bridge.get_eui_for_node()
                _LOGGER.debug(f"init_on_load(): using device_id: {self.bridge.node_device_id} for node: {self.node_num} from 'get_eui_for_node()'")

                if self.bridge.node_device_id is not None and len(str(self.bridge.node_device_id)) > 0:
                    # ok we store the 'node_device_id' in the config_entry
                    if CONF_DEVICE_ID not in self.config_entry.data:
                        _LOGGER.info(f"init_on_load(): storing node_device_id: {self.bridge.node_device_id} in config_entry for later USE")
                        new_config_entry_data = {**self.config_entry.data, **{CONF_DEVICE_ID: self.bridge.node_device_id}}
                        self.hass.config_entries.async_update_entry(self.config_entry, data=new_config_entry_data)

            except BaseException as exception:
                _LOGGER.warning(f"init_on_load(): (self.bridge.get_eui_for_node) caused {exception}")

        # we must check if the new FW is active (and we must use the adjusted URLs
        _LOGGER.debug(f"init_on_load(): check the working URLs")
        if not await self.bridge.check_and_apply_fw_version():
            return False

        bridge_data = self.bridge._obis_values
        if bridge_data is None or len(bridge_data) == 0:
            _LOGGER.info(f"init_on_load(): fetch initial data...")
            try:
                await self.bridge.update()
                bridge_data = self.bridge._obis_values

                # make sure that the data coordinator has also the data...
                self.async_set_updated_data({
                    OBIS_DATA_KEY: self.bridge._obis_values,
                    NODES_KEY: self.bridge._nodes_data,
                    METRICS_KEY: self.bridge._metrics_data,
                    INTERNAL: {INTERNAL_UPDATING: await self.bridge.is_datastream_alive()}
                })

            except BaseException as exception:
                _LOGGER.warning(f"init_on_load(): caused {type(exception).__name__} - {exception}")

        if _LOGGER.isEnabledFor(logging.INFO):
            _LOGGER.info(f"init_on_load(): after init - found OBIS entries: '{gen_log_list(bridge_data)}'")

        # was the init successful ?!
        if use_websocket:
            return self.bridge.node_device_id is not None
        else:
            return len(bridge_data.keys()) > 0

    async def _async_update_data(self):
        try:
            # while paused, we must not request any data from the bridge
            should_call_update = not self.paused
            if should_call_update and self._use_websocket_in_config:
                max_data_age_in_seconds = min(int(self._integration_update_interval_in_seconds * 1.5), 60)
                if await self.bridge.is_datastream_alive(delay=max_data_age_in_seconds):
                    _LOGGER.debug(f"_async_update_data(): called - skipped [datastream is alive [not older then {max_data_age_in_seconds} sec - configured interval is: {self._integration_update_interval_in_seconds} sec]")
                    should_call_update = False
                else:
                    last_ws_notify_delta_in_seconds = int((time_module.time() - self.bridge._ws_LAST_NEW_DATA_NOTIFY))
                    if last_ws_notify_delta_in_seconds < max_data_age_in_seconds:
                        _LOGGER.debug(f"_async_update_data(): called - skipped [last ws data read was {last_ws_notify_delta_in_seconds} sec ago - configured interval is: {self._integration_update_interval_in_seconds} sec]")
                        should_call_update = False
                    else:
                        # right now the websocket is not deliver any data - must check later how to solve this...
                        _LOGGER.info(f"_async_update_data(): called - websocket did not provide new data [last ws data read was {last_ws_notify_delta_in_seconds} sec ago - configured interval is: {self._integration_update_interval_in_seconds} sec]")

            if should_call_update:
                _LOGGER.debug(f"_async_update_data(): will call self.bridge.update()")
                await self.bridge.update()

            # we always return a DICT of the current data in the bridge objects...
            return {
                OBIS_DATA_KEY: self.bridge._obis_values,
                NODES_KEY: self.bridge._nodes_data,
                METRICS_KEY: self.bridge._metrics_data,
                INTERNAL: {INTERNAL_UPDATING: await self.bridge.is_datastream_alive()}
            }

        except UpdateFailed as exception:
            _LOGGER.warning(f"_async_update_data(): UpdateFailed: {type(exception).__name__} - {exception}")
            raise UpdateFailed() from exception
        except ClientConnectionError as exception:
            _LOGGER.warning(f"_async_update_data(): UpdateFailed cause of ClientConnectionError: {type(exception).__name__} - {exception}")
            raise UpdateFailed() from exception
        except Exception as other:
            _LOGGER.warning(f"_async_update_data(): UpdateFailed unexpected: {type(other).__name__} - {other}")
            raise UpdateFailed() from other

    # obis: https://www.promotic.eu/en/pmdoc/Subsystems/Comm/PmDrivers/PmIEC62056/IEC62056_OBIS.htm
    # units: https://github.com/spacemanspiff2007/SmlLib/blob/master/src/smllib/const.py
    # https://onemeter.com/docs/device/obis/

    # <obis: 010060320101, value: XYZ>
    # <obis: 0100600100ff, value: 0a123b4c567890d12e34>
    # <obis: 0100010800ff, status: 1861892, unit: 30, scaler: -1, value: 36061128>
    # <obis: 0100020800ff, unit: 30, scaler: -1, value: 86194714>
    # <obis: 0100100700ff, unit: 27, scaler: 0, value: -49>
    # <obis: 0100240700ff, unit: 27, scaler: 0, value: 511>
    # <obis: 0100380700ff, unit: 27, scaler: 0, value: -415>
    # <obis: 01004c0700ff, unit: 27, scaler: 0, value: -146>
    # <obis: 0100200700ff, unit: 35, scaler: -1, value: 2390>
    # <obis: 0100340700ff, unit: 35, scaler: -1, value: 2394>
    # <obis: 0100480700ff, unit: 35, scaler: -1, value: 2397>
    # <obis: 01001f0700ff, unit: 33, scaler: -2, value: 215>
    # <obis: 0100330700ff, unit: 33, scaler: -2, value: 170>
    # <obis: 0100470700ff, unit: 33, scaler: -2, value: 67>
    # <obis: 0100510701ff, unit: 8, scaler: -1, value: 2390>
    # <obis: 0100510702ff, unit: 8, scaler: -1, value: 1204>
    # <obis: 0100510704ff, unit: 8, scaler: -1, value: 8>
    # <obis: 010051070fff, unit: 8, scaler: -1, value: 1779>
    # <obis: 010051071aff, unit: 8, scaler: -1, value: 1856>
    # <obis: 01000e0700ff, unit: 44, scaler: -1, value: 500>
    # <obis: 010000020000, value: 01>
    # <obis: 0100605a0201, value: 123a4567>

    @property
    def serial(self) -> str:  # XYZ-123a4567
        meter_name = self._get_string_internal("010060320101")
        meter_id_new = self._get_string_internal("0100605a0201")
        meter_id_old = self._get_string_internal("0100600100ff")

        if meter_name is not None:
            if meter_id_new is not None:
                return f"{meter_name}-{meter_id_new}"
            elif meter_id_old is not None:
                return f"{meter_name}-{meter_id_old}"
            else:
                return f"{meter_name}"

        elif meter_id_old is not None:
            return f"{meter_id_old}"
        elif meter_id_new is not None:
            return f"{meter_id_new}"
        else:
            return UNKNOWN_SERIAL

    def _get_node_value_internal(self, sensor_key: str):
        if self.data is None:
            return None
        # getting the data...
        meta_dict = self.data.get(NODES_KEY, {})
        if meta_dict is not None and len(meta_dict) > 0:
            if sensor_key in meta_dict:
                return meta_dict[sensor_key]
        return None

    def _get_metric_value_internal(self, sensor_key: str, meta_dict: dict = None):
        if meta_dict is None:
            if self.data is None:
                return None
            meta_dict = self.data.get(METRICS_KEY, {})

        # getting the data...
        if meta_dict is not None and len(meta_dict) > 0:
            use_classic_keys = NODE_METRICS_CLASSIC in meta_dict or HUB_METRICS_CLASSIC in meta_dict
            if use_classic_keys:
                node_status = meta_dict.get(NODE_METRICS_CLASSIC, {})
                hub_attachments = meta_dict.get(HUB_METRICS_CLASSIC, {})
            else:
                # joining the ir with the node status (to get the map of our classic keys)
                node_status = meta_dict.get(IR_METRICS_2026_09, {}) | meta_dict.get(NODE_METRICS_2026_09, {})
                hub_attachments = meta_dict.get(HUB_METRICS_2026_09, {})

            # returning the main metric sensor data...
            if sensor_key in NODE_METRIC_MAP_CLASSIC:
                for mapped_metric_key in NODE_METRIC_MAP_CLASSIC.get(sensor_key, []):
                    if mapped_metric_key in node_status:
                        return node_status.get(mapped_metric_key)

            if sensor_key.startswith(HUB_METRIC_PREFIX):
                classic_hub_key = sensor_key.removeprefix(HUB_METRIC_PREFIX)
                if use_classic_keys:
                    if classic_hub_key in hub_attachments:
                        return hub_attachments.get(classic_hub_key)
                else:
                    # we must map the classic 'hub_attachments' keys to the new 'hub' keys
                    if classic_hub_key in CLASSIC_HUB_METRIC_MAP:
                        new_hub_key = CLASSIC_HUB_METRIC_MAP.get(classic_hub_key)
                        if new_hub_key in hub_attachments:
                            return hub_attachments.get(new_hub_key)

        return None

    def _get_numeric_value_internal(self, key: str|list, divisor: int = 1) -> float | int | None:
        if isinstance(key, list):
            for a_key in key:
                val = self._get_numeric_value_internal(a_key, divisor)
                if val is not None:
                    return val
            return None

        if self.data is not None:
            obis_values = self.data.get(OBIS_DATA_KEY, {})
            if key in obis_values:
                a_obis_obj = obis_values.get(key)
                if isinstance(a_obis_obj.value, Number):
                    if hasattr(a_obis_obj, 'scaler'):
                        try:
                            return a_obis_obj.value * 10 ** int(a_obis_obj.scaler) / divisor
                        except (TypeError, ValueError):
                            _LOGGER.info(f"_get_numeric_value_internal(): could not convert scaler to int for key {key} - {a_obis_obj}")
                            return None
                    else:
                        return a_obis_obj.value / divisor

        return None

    def _get_string_internal(self, sensor_key: str) -> str | None:
        if self.data is not None:
            obis_values = self.data.get(OBIS_DATA_KEY, {})
            if sensor_key in obis_values:
                return obis_values.get(sensor_key).value

        return None

    def get_sensor_value(self, tag:SensorTag):
        if tag is None:
            return None

        if tag.section == NODES_KEY:
            return self._get_node_value_internal(tag.key)

        if tag.section == METRICS_KEY:
            if tag.key == BATTERY_LEVEL_ESTIMATED:
                # special handling for self-calculated battery level ESTIMATE
                bat_volts = self._get_metric_value_internal(BATTERY_VOLTAGE_NODE_KEY)
                if bat_volts and isinstance(bat_volts, Number):
                    return self._estimate_battery_pct(float(bat_volts), self._battery_curve)
            else:
                return self._get_metric_value_internal(tag.key)

        if tag.section == OBIS_DATA_KEY:
            obis_candidates = [tag.key]
            if tag.aliases is not None and len(tag.aliases) > 0:
                obis_candidates.extend(tag.aliases)

            a_divisor = 1000 if tag.divide_by_1000 else 1
            numeric_value = self._get_numeric_value_internal(obis_candidates, divisor=a_divisor)
            if numeric_value is not None:
                return numeric_value

            return self._get_string_internal(tag.key)

        if tag.section == INTERNAL:
            internal_dict = self.data.get(INTERNAL, {})
            if tag.key in internal_dict:
                return internal_dict[tag.key]
            else:
                _LOGGER.info(f"get_sensor_value() could not find '{tag.key}' in INTERNAL: {internal_dict}")
        return None

    def on_bridge_meta_data(self, meta_data: dict | None) -> None:
        """Update the battery voltage for monitoring."""
        if meta_data is not None:
            voltage = self._get_metric_value_internal(BATTERY_VOLTAGE_NODE_KEY, meta_dict=meta_data)
            if voltage is not None:
                self.hass.loop.call_soon_threadsafe(self._async_check_battery_voltage, voltage)

    @staticmethod
    def _estimate_battery_pct(voltage: float, curve: tuple[tuple[float, int], ...]) -> int:
        if voltage >= curve[0][0]:
            return curve[0][1]
        if voltage <= curve[-1][0]:
            return curve[-1][1]

        for (v_hi, pct_hi), (v_lo, pct_lo) in zip(curve, curve[1:]):
            if voltage >= v_lo:
                ratio = (voltage - v_lo) / (v_hi - v_lo)
                return round(pct_lo + ratio * (pct_hi - pct_lo))

        return curve[-1][1]

    @callback
    def _async_check_battery_voltage(self, voltage: float | None) -> None:
        """Monitor battery voltage and schedule a low-battery event."""
        if voltage is None:
            self._async_reset_battery_monitor()
            return

        # only track the voltage if available...
        self._battery_voltage = voltage

        # Battery recovered
        if voltage >= self._battery_low_threshold:
            self._async_reset_battery_monitor()
            return

        # Already notified during this low-battery episode
        if self._battery_low_notified:
            _LOGGER.debug(f"_async_check_battery_voltage(): voltage '{voltage}' is below threshold '{self._battery_low_threshold}' - already notified during this low-battery episode")
            return

        # Timer already running
        if self._battery_low_timer is not None:
            _LOGGER.debug(f"_async_check_battery_voltage(): voltage '{voltage}' is below threshold '{self._battery_low_threshold}' - timer already running")
            return

        # Start monitoring
        self._battery_low_timer = self.hass.loop.call_later(BATTERY_LOW_TIMEOUT, self._async_battery_timer_expired)
        _LOGGER.debug(f"_async_check_battery_voltage(): voltage '{voltage}' is below threshold '{self._battery_low_threshold}' - starting timer for {BATTERY_LOW_TIMEOUT} seconds")

    @callback
    def _async_battery_timer_expired(self) -> None:
        """Fire an event if the battery is still low."""

        self._battery_low_timer = None
        voltage = self._battery_voltage

        if voltage is None or voltage >= self._battery_low_threshold:
            _LOGGER.debug(f"_async_battery_timer_expired(): voltage '{voltage}' is above threshold '{self._battery_low_threshold}' - not firing event")
            return

        self._battery_low_notified = True
        self.hass.bus.async_fire(
            EVENT_BATTERY_LOW,
            {
                "entry_id": self.config_entry.entry_id,
                "config_entry_id": self.config_entry.entry_id,
                "voltage": voltage,
                "threshold": self._battery_low_threshold,
                "duration": BATTERY_LOW_TIMEOUT,
            },
        )
        _LOGGER.debug(f"_async_battery_timer_expired(): voltage '{voltage}' -> event fired")

    @callback
    def _async_reset_battery_monitor(self) -> None:
        """Reset battery monitoring."""
        if self._battery_low_timer is not None:
            self._battery_low_timer.cancel()
            self._battery_low_timer = None
            _LOGGER.debug(f"_async_reset_battery_monitor(): voltage '{self._battery_voltage}' is above threshold '{self._battery_low_threshold}' - resetting battery monitor")

        self._battery_low_notified = False

    @callback
    def _async_stop_battery_monitor(self) -> None:
        """Stop battery monitoring during coordinator shutdown."""
        self._async_reset_battery_monitor()
        self._battery_voltage = None


class TibberLocalEntity(CustomFriendlyNameEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: TibberLocalDataUpdateCoordinator, description: EntityDescription) -> None:
        super().__init__(coordinator)
        if description.entity_category != EntityCategory.DIAGNOSTIC:
            self.obis = ObisCode(description.key)
        self.entity_description = description
        self._state = None

    @property
    def device_info(self) -> dict:
        # "hw_version": self.coordinator.config_entry.data.get(CONF_DEV_NAME, self.coordinator.config_entry.data.get(CONF_DEV_NAME)),
        return self.coordinator.get_device_info()

    @property
    def available(self):
        if self.coordinator.paused:
            return False

        super_val = self.coordinator.last_update_success and self.coordinator.data is not None and len(self.coordinator.data) > 0
        if super_val:
            if self.entity_description.tag.section == OBIS_DATA_KEY and len(self.coordinator.data.get(OBIS_DATA_KEY, {})) == 0:
                return False

            if self.entity_description.tag.section == NODES_KEY and len(self.coordinator.data.get(NODES_KEY, {})) == 0:
                return False

            if self.entity_description.tag.section == METRICS_KEY and len(self.coordinator.data.get(METRICS_KEY, {})) == 0:
                return False

        return super_val

    @property
    def unique_id(self):
        """Return a unique ID to use for this entity."""
        if self.coordinator.use_conf_entry_title_in_ids:
            return f"{DOMAIN}.{self.coordinator.config_entry.title}_{self.entity_description.key}".lower()
        else:
            return f"tibber_local_uid_{self.coordinator.device_id}_{self.entity_description.key}".lower()

    def _friendly_name_internal(self) -> str | None:
        """Return the friendly name.

        If has_entity_name is False, this returns self.name
        If has_entity_name is True, this returns device.name + self.name
        """
        name = self.name
        if name is HA_UNDEFINED:
            name = None

        if not self.has_entity_name or not (device_entry := self.device_entry):
            return name

        device_name = device_entry.name_by_user or device_entry.name
        if name is None and self.use_device_name:
            return device_name

        # check if there is a user specified entity name (overwritten)
        if registry_entry := self.registry_entry:
            if registry_entry.has_entity_name and registry_entry.name is not None:
                name = registry_entry.name

        if hasattr(self, "obis"):
            #name = f"{name} [{self.obis.obis_code}]"
            name = f"{name} [{self.obis.obis_short}]"

        return name


class TibberLocalConsoleEntity(CustomFriendlyNameEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False

    def __init__(self, coordinator: TibberLocalDataUpdateCoordinator):
        super().__init__(coordinator)
        self.coordinator = coordinator
        self.bridge = coordinator.bridge
        self._cancel_store = None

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

    # ------------------------------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------------------------------
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

    async def async_will_remove_from_hass(self) -> None:
        await super().async_will_remove_from_hass()
        # do not lose a pending flash write when HA stops or the integration is reloaded
        if self._cancel_store is not None:
            self._cancel_store()
            self._cancel_store = None
            await self._async_store()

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
            _LOGGER.debug(f"{self.platform.domain}._async_store(): Settings stored in bridge flash")
        except (TibberConsoleError, ClientError, TimeoutError) as err:
            _LOGGER.warning(f"{self.platform.domain}._async_store(): Could not store settings in bridge flash: {err}")