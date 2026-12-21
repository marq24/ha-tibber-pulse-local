import asyncio
import logging
from typing import Any

import probatio


from aiohttp import ClientError
from homeassistant import config_entries, data_entry_flow
from homeassistant.config_entries import ConfigFlowResult, SOURCE_RECONFIGURE
from homeassistant.const import (
    CONF_ID,
    CONF_HOST,
    CONF_NAME,
    CONF_SCAN_INTERVAL,
    CONF_API_TOKEN,
    CONF_PASSWORD,
    CONF_MODE,
    CONF_DEVICE_ID,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector
from homeassistant.util import slugify

from . import TibberLocalDataUpdateCoordinator
from .const import (
    DOMAIN,
    DEFAULT_NAME,
    DEFAULT_HOST,
    DEFAULT_API_TOKEN,
    DEFAULT_PWD,
    DEFAULT_USE_POLLING,
    DEFAULT_WRITE_CONSOLE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_NODE_NUMBER,
    DEFAULT_BATTERY_TYPE,
    ENUM_BATTERY_TYPES,
    ENUM_IMPLEMENTATIONS,
    #MODE_TIBBER_PARSER,
    CONF_NODE_NUMBER,
    CONF_BATTERY_TYPE,
    CONF_IGNORE_READING_ERRORS,
    CONF_USE_POLLING,
    CONF_WRITE_CONSOLE,
    CONF_OBIS_CODES,
    CONFIG_VERSION,
    CONFIG_MINOR_VERSION,
    OBIS_DATA_KEY,
    UNKNOWN_SERIAL
)
from .tibber_client import TibberLocalBridge

_LOGGER = logging.getLogger(__name__)


@staticmethod
def tibber_local_entries(hass: HomeAssistant):
    conf_hosts = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        a_host = entry.data[CONF_HOST]
        a_node = entry.data[CONF_NODE_NUMBER]

        if hasattr(entry, 'options'):
            if CONF_HOST in entry.options:
                a_host = entry.options[CONF_HOST]
            if CONF_NODE_NUMBER in entry.options:
                a_node = entry.options[CONF_NODE_NUMBER]

        conf_hosts.append(f"{a_node}@@{a_host}")
    return conf_hosts


@staticmethod
def _host_in_configuration_exists(a_host: str, a_node, hass: HomeAssistant) -> bool:
    if f"{a_node}@@{a_host}" in tibber_local_entries(hass):
        return True
    return False

def _config_title_exists(a_title: str, hass: HomeAssistant) -> bool:
    return slugify(a_title) in [slugify(a_entry.title) for a_entry in hass.config_entries.async_entries(DOMAIN)]

class TibberLocalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = CONFIG_VERSION
    MINOR_VERSION = CONFIG_MINOR_VERSION

    def __init__(self):
        self._errors = {}
        self._default_name = DEFAULT_NAME
        self._default_host = DEFAULT_HOST
        self._default_api_token = DEFAULT_API_TOKEN
        self._default_pwd = DEFAULT_PWD
        self._default_use_polling = DEFAULT_USE_POLLING
        self._default_write_console = DEFAULT_WRITE_CONSOLE
        self._default_scan_interval = DEFAULT_SCAN_INTERVAL
        self._default_node_number = DEFAULT_NODE_NUMBER
        self._default_battery_type = DEFAULT_BATTERY_TYPE
        self._default_ignore_errors = False
        self._default_obis_codes = None
        self._node_number = None
        self._node_device_id = None

    async def _test_connection_tibber_local(self, host, api_token, pwd, node_num):
        self._errors = {}
        self._node_device_id = None
        self._node_number = None
        try:
            a_session = async_get_clientsession(self.hass)
            bridge = TibberLocalBridge(host=host, api_token=api_token, pwd=pwd, websession=a_session, node_num=node_num)
            try:
                # we MUST init the device_id
                a_status, a_resp_info = await bridge.get_eui_for_node()
                if a_status == 401:
                    self._errors[CONF_API_TOKEN] = "login_failed"
                    self._errors[CONF_PASSWORD] = "login_failed"
                    return False

                elif a_status != 200:
                    # all other issues here...
                    self._errors[CONF_HOST] = "unknown_device"
                    return False

                # a_status == 200, so we have a valid device_id and node_num
                if a_resp_info == "OK":
                    # check if we have started with a node_num of -1 (auto-detect) - if so, then we must
                    # set the node_num to the one that has been detected by the bridge
                    _LOGGER.debug(f"_test_connection_tibber_local(): Found device_id: {bridge.node_device_id} for node: {bridge.node_number}")
                    self._node_number = bridge.node_number
                    self._node_device_id = bridge.node_device_id

                    # if we started th initial bridge in 'autodetect' mode...
                    if (int(node_num) == -1) and (int(node_num) != int(self._node_number)):
                        # we need to reinit the bridge with the correct node_num and device_id, since
                        # we might have started with a node_num of -1 (auto-detect)
                        bridge = TibberLocalBridge(host=host, api_token=api_token, pwd=pwd, websession=a_session, node_num=self._node_number)
                        bridge.node_device_id = self._node_device_id

                    # # we might want to check, if "mode" is still required... of if the
                    # # 'meter_parser' module is installed, then this is obsolete since
                    # # the FW will decode the meter readings for us!
                    # await bridge.check_and_apply_fw_version()
                    # if "?kind=reading&node" in bridge.url_ws:
                    #     self._con_mode = MODE_TIBBER_PARSER
                    # else:
                    await bridge.detect_com_mode()
                    if bridge._com_mode in ENUM_IMPLEMENTATIONS:
                        self._con_mode = bridge._com_mode
                        return await self._test_data_available(bridge, host)
                    else:
                        self._errors[CONF_HOST] = "unknown_mode"
                else:
                    self._errors[CONF_HOST] = "unknown_device"

            except ValueError as val_err:
                self._errors[CONF_HOST] = "unknown_mode"
                _LOGGER.warning(f"_test_connection_tibber_local(): ValueError: {val_err}")

        except (OSError, ClientError, asyncio.TimeoutError) as exc:
            self._errors[CONF_HOST] = "cannot_connect"
            _LOGGER.warning(f"_test_connection_tibber_local(): Could not connect to local Tibber Pulse Bridge at {host}, check host/ip address\n{type(exc).__name__} -> {exc}")
        return False

    async def _test_data_available(self, bridge: TibberLocalBridge, host: str) -> bool:
        try:
            await bridge.update_and_log()

            # unfortunately, there is no other parser than the TibberLocalDataUpdateCoordinator,
            # so we must create a dummy one here, to be able to parse the serial data/number
            # from the found smart-meter
            coordinator = TibberLocalDataUpdateCoordinator(self.hass, None)

            if len(bridge._obis_values.keys()) > 0:
                coordinator.data = {OBIS_DATA_KEY: bridge._obis_values}
                self._serial = coordinator.serial if coordinator.serial != UNKNOWN_SERIAL else self._node_device_id
                _LOGGER.info(f"_test_data_available(): Successfully connect to local Tibber Pulse Bridge at {host} - found serial: {self._serial}")
                if self._default_obis_codes is None:
                    self._default_obis_codes = list(bridge._obis_values.keys())
                return True
            else:
                await asyncio.sleep(2)
                await bridge.update_and_log()
                if len(bridge._obis_values.keys()) > 0:
                    coordinator.data = {OBIS_DATA_KEY: bridge._obis_values}
                    self._serial = coordinator.serial if coordinator.serial != UNKNOWN_SERIAL else self._node_device_id
                    _LOGGER.info(f"_test_data_available(): Successfully connect to local Tibber Pulse Bridge at {host} - found serial: {self._serial}")
                    if self._default_obis_codes is None:
                        self._default_obis_codes = list(bridge._obis_values.keys())
                    return True
                else:
                    _LOGGER.warning(f"_test_data_available(): No data from Tibber Pulse Bridge at {host}")
                    self._errors[CONF_HOST] = "no_data"
                    return False

        except (OSError, ClientError, asyncio.TimeoutError) as exc:
            self._errors[CONF_HOST] = "cannot_connect"
            _LOGGER.warning(f"_test_data_available(): Could not read data from local Tibber Pulse Bridge at {host}, check host/ip address\n{type(exc).__name__} -> {exc}")
        return False

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry_data = self._get_reconfigure_entry().data
        self._default_name = entry_data.get(CONF_NAME, DEFAULT_NAME)
        self._default_host = entry_data.get(CONF_HOST, DEFAULT_HOST)
        self._default_api_token = entry_data.get(CONF_API_TOKEN, DEFAULT_API_TOKEN)
        self._default_pwd = entry_data.get(CONF_PASSWORD, DEFAULT_PWD)
        self._default_use_polling = entry_data.get(CONF_USE_POLLING, DEFAULT_USE_POLLING)
        self._default_write_console = entry_data.get(CONF_WRITE_CONSOLE, DEFAULT_WRITE_CONSOLE)
        self._default_scan_interval = entry_data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        self._default_node_number = entry_data.get(CONF_NODE_NUMBER, DEFAULT_NODE_NUMBER)
        self._default_battery_type = entry_data.get(CONF_BATTERY_TYPE, DEFAULT_BATTERY_TYPE)
        self._default_ignore_errors = entry_data.get(CONF_IGNORE_READING_ERRORS, False)
        self._default_obis_codes = entry_data.get(CONF_OBIS_CODES, None)
        return await self.async_step_user()

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        self._errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].lower()
            # make sure we just handle host/ip's - removing http/https
            if host.startswith("http://"):
                host = host.replace("http://", "")
            if host.startswith('https://'):
                host = host.replace("https://", "")

            name = user_input[CONF_NAME]
            api_token = user_input.get(CONF_API_TOKEN, None)
            pwd = user_input.get(CONF_PASSWORD, None)
            use_polling = user_input[CONF_USE_POLLING]
            write_console = user_input[CONF_WRITE_CONSOLE]
            scan = user_input[CONF_SCAN_INTERVAL]
            node_num = int(user_input[CONF_NODE_NUMBER])
            battery_type = user_input.get(CONF_BATTERY_TYPE, DEFAULT_BATTERY_TYPE)
            ignore_errors = user_input[CONF_IGNORE_READING_ERRORS]

            if self.source != SOURCE_RECONFIGURE:
                if _config_title_exists(name, self.hass):
                    self._errors[CONF_NAME] = "already_configured"
                    raise data_entry_flow.AbortFlow("already_configured")
                elif _host_in_configuration_exists(host, node_num, self.hass):
                    self._errors[CONF_HOST] = "already_configured"
                    self._errors[CONF_NODE_NUMBER] = "already_configured"
                    raise data_entry_flow.AbortFlow("already_configured")

            # we need a PWD or an API_TOKEN
            if (api_token is None or len(api_token) == 0) and (pwd is None or len(pwd) == 0):
                #self._errors["base"] = "missing_credentials"
                self._errors[CONF_API_TOKEN] = "missing_credentials_api"
                self._errors[CONF_PASSWORD] = "missing_credentials_pwd"
            else:
                if await self._test_connection_tibber_local(host, api_token, pwd, node_num):
                    a_data = {CONF_NAME: name,
                              CONF_HOST: host,
                              CONF_API_TOKEN: api_token,
                              CONF_PASSWORD: pwd,
                              CONF_USE_POLLING: use_polling,
                              CONF_WRITE_CONSOLE: write_console,
                              CONF_SCAN_INTERVAL: scan,
                              CONF_NODE_NUMBER: self._node_number,
                              CONF_BATTERY_TYPE: battery_type,
                              CONF_IGNORE_READING_ERRORS: ignore_errors,
                              CONF_ID: self._serial,
                              CONF_DEVICE_ID: self._node_device_id,
                              CONF_MODE: self._con_mode}

                    # just store again the obis codes (that have been previously available in the config_entry)
                    if self._default_obis_codes is not None:
                        a_data[CONF_OBIS_CODES] = self._default_obis_codes

                    self._abort_if_unique_id_configured()
                    if self.source == SOURCE_RECONFIGURE:
                        return self.async_update_reload_and_abort(entry=self._get_reconfigure_entry(), data=a_data)
                    else:
                        return self.async_create_entry(title=name, data=a_data)
                else:
                    if self._node_device_id is not None:
                        _LOGGER.error(f"async_step_user(): Could not successfully read data from your Tibber Pulse Bridge at '{host}'. The specified host is fine - but the Integration could not detect the protocol - please enable the debug log to receive more details.")
                    else:
                        _LOGGER.error(f"async_step_user(): Could not connect to Tibber Pulse Bridge at '{host}', check host ip address")
        else:
            user_input = {CONF_NAME: self._default_name,
                          CONF_HOST: self._default_host,
                          CONF_API_TOKEN: self._default_api_token,
                          CONF_PASSWORD: self._default_pwd,
                          CONF_USE_POLLING: self._default_use_polling,
                          CONF_WRITE_CONSOLE: self._default_write_console,
                          CONF_SCAN_INTERVAL: self._default_scan_interval,
                          CONF_NODE_NUMBER: str(int(self._default_node_number)),
                          CONF_BATTERY_TYPE: self._default_battery_type,
                          CONF_IGNORE_READING_ERRORS: self._default_ignore_errors}

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema({
                    probatio.Required(CONF_NAME):
                        selector.TextSelector(),
                    probatio.Required(CONF_HOST):
                        selector.TextSelector(),
                    probatio.Optional(CONF_API_TOKEN):
                        selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
                    probatio.Optional(CONF_PASSWORD):
                        selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
                    probatio.Required(CONF_WRITE_CONSOLE):
                        selector.BooleanSelector(),
                    probatio.Required(CONF_USE_POLLING):
                        selector.BooleanSelector(),
                    probatio.Required(CONF_SCAN_INTERVAL):
                        selector.NumberSelector(selector.NumberSelectorConfig(
                            step=1,
                            min=1,
                            unit_of_measurement=UnitOfTime.SECONDS,
                            mode=selector.NumberSelectorMode.BOX)),
                    probatio.Required(CONF_NODE_NUMBER):
                        selector.SelectSelector(selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(value=str(-1), label="Autodetect"),
                                *[
                                    selector.SelectOptionDict(value=str(i), label=f"Node {i}")
                                    for i in range(1, 26)
                                ],
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN)),
                    probatio.Required(CONF_BATTERY_TYPE):
                        selector.SelectSelector(selector.SelectSelectorConfig(
                            options=ENUM_BATTERY_TYPES,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                            translation_key=CONF_BATTERY_TYPE)),
                    probatio.Required(CONF_IGNORE_READING_ERRORS):
                        selector.BooleanSelector(),
                }),
                user_input,
            ),
            description_placeholders={"repo": "https://github.com/marq24/ha-tibber-pulse-local"},
            last_step=True,
            errors=self._errors,
        )