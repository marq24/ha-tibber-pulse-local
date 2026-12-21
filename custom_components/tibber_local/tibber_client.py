import asyncio
import json
import logging
import random
import re
import time as time_module
import base64
import aiohttp
from asyncio import CancelledError
from numbers import Number
from typing import Final, Any
from aiohttp import ClientConnectionError, ClientResponseError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from smllib import SmlStreamReader
from smllib.const import UNITS
from smllib.errors import CrcError, SmlLibException
from smllib.sml import SmlListEntry, ObisCode

from .const import (
    ENUM_MODES,
    MODE_UNKNOWN,
    MODE_0_AutoScanMode,
    MODE_1_IEC_62056_21,
    MODE_2_Logarex,
    MODE_3_SML_1_04,
    MODE_10_ImpressionsAmbient,
    MODE_99_PLAINTEXT,
    ENUM_IMPLEMENTATIONS,
    OBIS_DATA_KEY,
    NODES_KEY,
    METRICS_KEY,
    INTERNAL,
    INTERNAL_UPDATING,
    CONSOLE_ALLOWED_PARAMS,
    #MODE_TIBBER_PARSER
)

_LOGGER = logging.getLogger(__name__)

MIN_RETRY_DELAY: Final = 2.5#0.2
MAX_RETRY_DELAY: Final = 10 #1.2

# 'UNITS' maps the sml unit-code to its name - here we need the opposite direction [some names are used by
# multiple codes - like 'm³' - so we build it reversed: the first (lowest) code wins, as it did before]
UNIT_CODE_BY_NAME: Final = {a_name: a_code for a_code, a_name in reversed(UNITS.items())}

# the new ws console will contain ANSI color codes...
_ANSI_COLOR_RE: Final = re.compile(r"\x1b\[[0-9;]*m")

def gen_log_list(obis_values:dict)-> list:
    a_list = []
    try:
        for a_obis in obis_values.values():
            a_list.append(format_entry_short(a_obis))
    except BaseException:
        pass
    return a_list

def format_entry_short(entry: SmlListEntry) -> str:
    try:
        value = entry.get_value()
        if entry.unit:
            unit = UNITS.get(entry.unit, f' ?:{entry.unit}')
            return f'{entry.obis.obis_short} ({entry.obis}): {value}{unit}'
        return f'{entry.obis.obis_short} ({entry.obis}): {value}'
    except Exception:
        return 'A_ERROR_OBIS_SHORT'

def find_unit_int_from_string(unit_str: str) -> int | None:
    return UNIT_CODE_BY_NAME.get(unit_str)

def clean_host(host_input):
        # Ensure it looks like a URL so urlparse can handle it
        if "://" not in host_input:
            host_input = "http://" + host_input

        from urllib.parse import urlparse
        parsed = urlparse(host_input)
        # .hostname returns just the IP/Domain (strips port and path)
        # .netloc returns IP/Domain + port (e.g., 192.168.1.50:8080)
        if parsed.port is not None and parsed.port != 80:
            return f"{parsed.hostname}:{parsed.port}"
        else:
            return parsed.hostname


class TibberConsoleError(Exception):
    """A bridge console command did not succeed. code '0x1' = invalid value, '0x2' = unknown parameter."""
    def __init__(self, cmd: str, code: str | None, detail: str | None = None):
        self.cmd = cmd
        self.code = code
        super().__init__(f"console command '{cmd}' failed: {detail or ('error code ' + code if code else 'unknown error')}")


class TibberLocalBridge:
    ONLY_DIGITS: re.Pattern = re.compile("^[0-9]+$")
    PLAIN_TEXT_LINE: re.Pattern = re.compile(r'(.*?)-(.*?):(.*?)\.(.*?)\.(.*?)(?:\*(.*?)|)\((.*?)\)')
    # matches OBIS codes with only one dot ('1-0:1.8(...)' or '1-0:1.8*255(...)') - the optional
    # '*f' part is kept in its own group, so the missing '.e' is inserted at the right position
    TWO_DIGIT_CODE_PATTERN: re.Pattern = re.compile(r'^([^.]*\.[^.]*?)(\*[^.(]*)?(\(.*$)')

    def obis_hex_from_parts(obis_src: list, do_log_output: bool) -> str | None:
        """Convert the regex parts 'a-b:c.d.e*f' into the 12 char hex OBIS code smllib expects."""
        try:
            values = [int(part) for part in obis_src[1:6]]
            values.append(int(obis_src[6]) if obis_src[6] else 255)

            # in Logarex we can receive 81.7.2255 instead of 81.7.2*255
            if values[4] > 255 and values[5] == 255:
                string_val_4 = str(values[4])
                # when the value[4] ends with '255'
                if string_val_4[-3:] == "255":
                    # strip the 255 (so a '12255' becomes just '12')
                    values[4] = int(string_val_4[:-3])

            # we might want to check, if any of the int values is larger than 255!
            if any(x > 255 for x in values):
                _LOGGER.info(f"obis_hex_from_parts(): the obis source: {obis_src} contains at least on value > 256, can not convert to hex representation")
                return None
            else:
                return bytes(values).hex()
        except (ValueError, TypeError) as e:
            if do_log_output:
                _LOGGER.warning(f"could not parse a value as int from list {obis_src} - ... - Exception: {e}")
            return None

    def check_first_six_parts_for_digits_or_last_is_none(parts: list[str]) -> bool:
        return (TibberLocalBridge.ONLY_DIGITS.match(parts[1]) is not None and
                TibberLocalBridge.ONLY_DIGITS.match(parts[2]) is not None and
                TibberLocalBridge.ONLY_DIGITS.match(parts[3]) is not None and
                TibberLocalBridge.ONLY_DIGITS.match(parts[4]) is not None and
                TibberLocalBridge.ONLY_DIGITS.match(parts[5]) is not None and
                (parts[6] is None or TibberLocalBridge.ONLY_DIGITS.match(parts[6]) is not None))

    def _ws_parse_header_string(payload_head):
        # Parse device and topic
        device = None
        topic = None
        try:
            header_str = payload_head.strip('<>')
            parts = header_str.split()
            for a_part in parts:
                if a_part.startswith('device:'):
                    device = a_part.split(':', 1)[1]
                elif a_part.startswith('topic:'):
                    topic = a_part.split(':', 1)[1]

            topic = topic.strip('"')
            device = device.lower()
            #_LOGGER.debug(f"ws_parse_header(): device: {device}, topic: {topic}")

        except (UnicodeDecodeError, ValueError) as e:
            _LOGGER.info(f"ws_parse_header_string(): Failed to parse string header: {e}")

        return (topic, device)

    def _ws_parse_header_bytes(sml_head: bytes):
        try:
            return TibberLocalBridge._ws_parse_header_string(sml_head.decode('ascii', errors='ignore'))
        except (UnicodeDecodeError, ValueError) as e:
            _LOGGER.info(f"_ws_parse_header_bytes(): Failed to parse bytes header: {e}")
        return (None, None)

    # _communication_mode 'MODE_3_SML_1_04' is the initially implemented mode (reading binary sml data)...
    # 'all' other modes have to be implemented... also it could be that the bridge does
    # not return a value for param_id=27
    def __init__(self, host, api_token, pwd, websession, node_num: int = 1, com_mode: int = MODE_3_SML_1_04,
                 options: dict = None, coordinator: DataUpdateCoordinator = None):
        self._use_classic = True

        if pwd is None and api_token is None:
            raise Exception('api_token AND pwd is None')

        if websession is not None:
            a_host = clean_host(host)
            self.web_session = websession
            if api_token is not None and len(api_token) > 0:
                self.REQ_HEADERS_BASIC_AUTH = {
                    "Authorization": f"Bearer {api_token}"
                }
                _LOGGER.info(f"restarting TibberLocalBridge integration with 'API-TOKEN' for host: '{a_host}' node: '{node_num}' com_mode: '{com_mode}' with options: {options}")
            else:
                enc = base64.b64encode(f"admin:{pwd}".encode('utf-8')).decode('utf-8')
                self.basic_auth_for_header = f"Basic {enc}"
                self.REQ_HEADERS_BASIC_AUTH = {
                    "Authorization": self.basic_auth_for_header
                }
                _LOGGER.info(f"restarting TibberLocalBridge integration with 'PASSWORD' for host: '{a_host}' node: '{node_num}' com_mode: '{com_mode}' with options: {options}")

            # the final URL's for data & metrics will be "auto-detected" via 'check_and_apply_fw_version'
            self.url_data = None
            self.url_metrics = None

            # the 'old' tibber pulse FW URLs...
            self.url_data_classic: Final = f"http://{a_host}/data.json?node_id={node_num}"
            self.url_metrics_classic: Final = f"http://{a_host}/metrics.json?node_id={node_num}"

            # the since FW '1794-03b6cbaf' URL's
            self.url_data_2026_09: Final = f"http://{a_host}/node_data.json?node_id={node_num}"
            self.url_metrics_2026_09: Final = f"http://{a_host}/node_metrics.json?node_id={node_num}"
            self.url_test: Final = f"http://{a_host}/test.json"
            self.url_status: Final = f"http://{a_host}/status.json"
            # only supported since FW 2062-0e596b9c
            self.url_modules: Final = f"http://{a_host}/modules.json"
            self._test_data = None

            # undocumented bridge console (used for the LED parameters)
            self.url_console: Final = f"http://{a_host}/console.json"
            self.url_console_ws: Final = f"ws://{a_host}/console_ws"

            # still existing also in new FW...
            self.url_mode: Final = f"http://{a_host}/node_params.json?node_id={node_num}"

            # we must fetch the bridge nodes configuration (from all nodes) and get the one,
            # that match the 'node_num' - since we need the 'eui'
            self.url_metadata: Final = f"http://{a_host}/nodes.json"
            self.node_number = node_num

            # websocket stuff...
            self.url_ws = f"ws://{a_host}/ws"
            self.url_ws_host: Final = a_host

        # The 'self.node_device_id' will be needed if multiple pulses are connected to the
        # bridge - and the websocket does not include the node_id (node nummer), instead
        # there is a '<device ...' header that must be used to identify the actual node.
        # The value will be init by calling 'get_eui_for_node()'
        self.node_device_id = None

        # When we support multiple pulse via one brigde, we need to handle multiple device
        # ids (that we collect) in the eui_list...
        self.node_eui_list = None

        self.ws_connected = False
        self.ws_supported = True
        self.ws_obj = None
        self.ws_reader = None
        self.ws_writer = None
        self._ws_LAST_UPDATE = 0
        self._ws_debounced_update_task: asyncio.Task | None = None
        self._ws_LAST_NEW_DATA_NOTIFY = 0

        self.ws_console_supported = False
        self._a_console_task = None
        self.ws_console_connected = False
        self._ws_console_obj = None
        self._ws_console_LAST_UPDATE = 0
        self._ws_console_msg_buffer_lock = asyncio.Lock()
        self._ws_console_msk_flush_task: asyncio.Task | None = None
        self._ws_console_msg_byte_buffer = bytearray()
        self._ws_console_pending_data = None

        self._com_mode = com_mode
        self.ignore_parse_errors = False
        self.allow_console_writes = False
        if options is not None:
            if "ignore_parse_errors" in options:
                self.ignore_parse_errors = options["ignore_parse_errors"]
            if "allow_console_writes" in options:
                self.allow_console_writes = options["allow_console_writes"]

        self._node_metrics_update_is_running = False
        self._LAST_NODE_METRICS_UPDATE = 0
        self.nodes_update_is_running = False
        self._LAST_NODES_UPDATE = 0
        self._metrics_data = {}
        self._nodes_data = {}
        self._obis_values = {}

        self._fallback_usage_counter = 0
        self._use_fallback_by_default = False
        if com_mode == MODE_3_SML_1_04:
            self.MAX_READ_RETRIES = 5
        else:
            self.MAX_READ_RETRIES = 1

        # main-data-change-observer...
        self._DATA_TRACKER_lock = asyncio.Lock()
        self._DATA_TRACKER = {}

        # the bridge is a small ESP32 - we never send console commands in parallel
        self._console_lock = asyncio.Lock()

        self._coordinator = coordinator

    async def _check_api_endpoint(self, url):
        try:
            async with self.web_session.get(url, headers=self.REQ_HEADERS_BASIC_AUTH, ssl=False, timeout=10.0) as response:
                if response.status < 400 or response.status in (401, 403):
                    _LOGGER.debug(f"_check_api_endpoint(): read endpoint {url} is up! Status: {response.status}")
                    try:
                        # for whatever reason the test.json endpoint is returning a plain-text that can't be read via
                        # 'response.json()'
                        resp_str = await response.text()
                        while len(resp_str) > 1 and resp_str[0] != '{':
                            resp_str = resp_str[1:]
                        while len(resp_str) > 1 and resp_str[-1] != '}':
                            resp_str = resp_str[:-1]
                        self._test_data = json.loads(resp_str)
                    except BaseException as exc:
                        _LOGGER.debug(f"_check_api_endpoint(): could not read test data {type(exc).__name__}: {exc}")
                    return True
                else:
                    _LOGGER.info(f"_check_api_endpoint(): NEW FW Endpoint {url} returned status: {response.status} - using CLASSIC")
                    return False
        except Exception as err:
            _LOGGER.warning(f"_check_api_endpoint(): Failed to reach API endpoint {url}: {err}")
            return False

    async def check_and_apply_fw_version(self):
        is_1794_or_higher = False
        is_2062_or_higher = False
        avail_modules = []
        # If we canÄt call/reach the test URL of the bridge then it's impossible
        # to detect the fw version - which makes it impossible to use the correct
        # URL's for the different data requests... so better to stop with the init!
        if not await self._check_api_endpoint(self.url_test):
            _LOGGER.info(f"check_and_apply_fw_version(): FAILED - integration init is not possible")
            return False
        if self._test_data is None:
            _LOGGER.info(f"check_and_apply_fw_version(): FAILED - 'self._test_data' is 'None' - integration init is not possible")
            return False

        if self._test_data is not None and "esp32_fw_v" in self._test_data:
            fw_version_str = self._test_data.get("esp32_fw_v")
            _LOGGER.debug(f"check_and_apply_fw_version(): extracted esp32 FW version: {fw_version_str} - {self._test_data}")
            try:
                fw_int_code = int(fw_version_str.split("-")[0])
                # the first fw we are aware of that use the new URLs is 1794-03b6cbaf
                if fw_int_code >= 1794:
                    is_1794_or_higher = True

                # with 2062-0e596b9c the bridge support
                # 1. console via websocket
                # 2. auth via an api-token!
                if fw_int_code >= 2062:
                    is_2062_or_higher = True

            except BaseException as exc:
                _LOGGER.debug(f"check_and_apply_fw_version() could not extract fw number from '{fw_version_str}' - {type(exc).__name__}: {exc}")

        # NO implementation of a working 'reading' parser...
        # if is_2062_or_higher:
        #     # we check the installed modules...
        #     self._test_data = None
        #     if await self._check_api_endpoint(self.url_modules):
        #         if self._test_data is not None and "modules" in self._test_data:
        #             for a_module in self._test_data["modules"]:
        #                 avail_modules.append(a_module.get("name", "UNKNOWN-MODULE"))
        #         if len(avail_modules) > 0:
        #             _LOGGER.debug(f"check_and_apply_fw_version(): found installed modules: {avail_modules}")
        #         else:
        #             _LOGGER.debug(f"check_and_apply_fw_version(): NO additional installed MODULES found")

        if is_1794_or_higher:
            # since fw1794 we have new URLs that we must use...
            self.url_data = self.url_data_2026_09
            self.url_metrics = self.url_metrics_2026_09
            # and we use the self implemented websocket...
            self._use_classic = False
            if is_2062_or_higher:
                # for 2026 we can use again the classic websocket impl...
                self._use_classic = True

                # but we can use a more specific ws URL
                # self.url_ws: Final = f"ws://{a_host}/ws?kind=raw,reading,ct&[node=1|euid=xxxxxxx]
                # &node=N should be useful for our parser when more than one node is connected, since
                # then the parsing for the euid should be obsolete (could same some cpu time)
                if "meter_parser" in avail_modules:
                    self.url_ws = f"{self.url_ws}?kind=reading&node={self.node_number}"
                else:
                    self.url_ws = f"{self.url_ws}?kind=raw&node={self.node_number}"

                # and the console will be reachable via an own WebSocket...
                self.ws_console_supported = True
                _LOGGER.debug(f"check_and_apply_fw_version(): RESULT using 2026_12-FW code")
            else:
                _LOGGER.debug(f"check_and_apply_fw_version(): RESULT using 2026_09-FW code")

        else:
            _LOGGER.debug(f"check_and_apply_fw_version(): RESULT using CLASSIC-FW code")
            self._use_classic = True
            self.url_data = self.url_data_classic
            self.url_metrics = self.url_metrics_classic

        return True

    async def get_eui_for_node(self) -> tuple[int, str]:
        # this must be called when we need a device_id... (when we receive data via websocket)
        self.node_eui_list = []
        try:
            auto_detect_node_number = False
            if self.node_number == -1:
                auto_detect_node_number = True

            async with self.web_session.get(self.url_metadata, headers=self.REQ_HEADERS_BASIC_AUTH, ssl=False, timeout=10.0) as res:
                try:
                    res.raise_for_status()
                    if res.status == 200:
                        json_resp = await res.json()
                        if auto_detect_node_number and isinstance(json_resp, list) and len(json_resp) == 1:
                            # in autodetect-mode, AND if we just have a single node in the response...
                            # then we simply process/take this first entry in the array...
                            a_node_obj = json_resp[0]

                            a_eui = a_node_obj.get("eui", None)
                            a_node_num = int(a_node_obj.get("node_id", -1))
                            if not a_eui or a_node_num == -1:
                                _LOGGER.warning(f"get_eui_for_node(): autodetect-mode found a node, but it does not contain a valid 'eui' or 'node_id': {a_node_obj}")
                                return 200, "ERR_NO-VALID-NODE-FOUND"

                            _LOGGER.debug(f"get_eui_for_node(): {a_node_obj} autodetect-mode found: 'node_id': {a_node_num} with eui: {a_eui}")
                            a_eui = a_eui.lower()
                            self.node_number = a_node_num
                            self.node_device_id = a_eui
                            self.node_eui_list.append(a_eui)
                            self._nodes_data = a_node_obj
                            self._LAST_NODES_UPDATE = time_module.time()
                        else:
                            if auto_detect_node_number:
                                _LOGGER.info(f"get_eui_for_node(): autodetect-mode found {len(json_resp)} nodes, but we can only handle 1 node - please set the 'node_id' in the config to the one you want to use: {json_resp}")
                                self.node_number = 1

                            for a_node_obj in json_resp:
                                a_eui = a_node_obj.get("eui", None)
                                if not a_eui:
                                    _LOGGER.warning(f"get_eui_for_node(): bridge does not provide a 'eui' from: {a_node_obj}")
                                    continue

                                a_eui = a_eui.lower()
                                self.node_eui_list.append(a_eui)

                                # have we already set our internal device id?
                                if self.node_device_id is not None:
                                    continue

                                if int(a_node_obj.get("node_id", -1)) == self.node_number:
                                    _LOGGER.debug(f"get_eui_for_node(): {a_node_obj} has the 'node_id' matching the one we are looking for: {self.node_number}")
                                    self.node_device_id = a_eui

                                    # storing the values for later use...
                                    self._nodes_data = a_node_obj
                                    self._LAST_NODES_UPDATE = time_module.time()

                        # final result handling...
                        if self.node_device_id is not None and len(self.node_eui_list) > 0:
                            return 200, "OK"
                        else:
                            return 200, "ERR_NO-VALID-NODE-FOUND"

                except Exception as exc:
                    if res.status == 401:
                        _LOGGER.warning(f"get_eui_for_node(): access to bridge failed with INNER exception: {type(exc).__name__} - {exc} - are you sure that you have provided the correct password for your bridge?", stack_info=True)
                        return res.status, "ERR_NOT-AUTHORIZED"
                    else:
                        _LOGGER.warning(f"get_eui_for_node(): access to bridge failed with INNER exception: {type(exc).__name__} - {exc}", stack_info=True)
                        return res.status, "ERR_OTHER-ERROR"
        except Exception as exc:
            _LOGGER.warning(f"get_eui_for_node(): access to bridge failed with OUTER exception: {type(exc).__name__} - {exc}", stack_info=True)
        return -1, "ERR_OTHER-ERROR"

    async def detect_com_mode(self):
        await self.detect_com_mode_from_node_param27()
        _LOGGER.debug(f"detect_com_mode(): after detect_com_mode_from_node_param27 mode is: {self._com_mode}")
        # if we can't read the mode from the properties (or the mode is not in the ENUM_MODES)
        # we want to check, if we can read plaintext?!
        if self._com_mode == MODE_UNKNOWN:
            await self._check_modes_internal(MODE_99_PLAINTEXT, MODE_3_SML_1_04)

        elif self._com_mode == MODE_0_AutoScanMode:
            await self._check_modes_internal(MODE_3_SML_1_04, MODE_99_PLAINTEXT)

        elif self._com_mode in [MODE_1_IEC_62056_21, MODE_2_Logarex]:
            # https://github.com/marq24/ha-tibber-pulse-local/issues/29
            # looks like we can parse 'IEC_62056_21' as plaintext?!

            # https://github.com/marq24/ha-tibber-pulse-local/issues/136
            # looks like we can parse 'Logarex' also as plaintext?!
            await self._check_modes_internal(MODE_99_PLAINTEXT, MODE_3_SML_1_04)

        # finally, raise value error if not implemented yet!
        if self._com_mode not in ENUM_IMPLEMENTATIONS:
            raise ValueError(f"NOT IMPLEMENTED yet! - Mode: {self._com_mode}")

    async def _check_modes_internal(self, mode_1: int, mode_2: int):
        _LOGGER.debug(f"detect_com_mode is {self._com_mode}: will try to read {mode_1}")
        await self.read_tibber_local(mode_1, retry_count=0, log_payload=True)
        if len(self._obis_values) > 0:
            self._com_mode = mode_1
            _LOGGER.debug(f"detect_com_mode(): 1 SUCCESS -> _com_mode: {self._com_mode}")
        else:
            if (mode_2 != -1):
                _LOGGER.debug(f"detect_com_mode(): 1 is {self._com_mode}: {mode_1} failed - will try to read {mode_2}")
                await self.read_tibber_local(mode_2, retry_count=0, log_payload=True)
                if len(self._obis_values) > 0:
                    self._com_mode = mode_2
                    _LOGGER.debug(f"detect_com_mode(): 2 SUCCESS -> _com_mode: {self._com_mode}")
                else:
                    _LOGGER.debug(f"detect_com_mode(): 2 is {self._com_mode}: {mode_1} failed and {mode_2} failed")
                    pass
            else:
                _LOGGER.debug(f"detect_com_mode(): 1 is {self._com_mode}: {mode_1} failed")

    async def detect_com_mode_from_node_param27(self):
        # {'param_id': 27, 'name': 'meter_mode', 'size': 1, 'type': 'uint8', 'help': '0:IEC 62056-21, 1:Count impressions', 'value': [3]}
        self._com_mode = MODE_UNKNOWN
        try:
            async with self.web_session.get(self.url_mode, headers=self.REQ_HEADERS_BASIC_AUTH, ssl=False, timeout=10.0) as res:
                try:
                    res.raise_for_status()
                    if res.status == 200:
                        json_resp = await res.json()
                        for a_parm_obj in json_resp:
                            if a_parm_obj is not None:
                                if a_parm_obj.get("param_id", -1) == 27 or a_parm_obj.get("name", "") == "meter_mode":
                                    if 'value' in a_parm_obj:
                                        self._com_mode = a_parm_obj['value'][0]
                                        # check for known modes in the UI (http://YOUR-IP-HERE/nodes/1/config)
                                        if self._com_mode not in ENUM_MODES:
                                            self._com_mode = MODE_UNKNOWN
                                        break
                except Exception as exc:
                    if res.status == 401:
                        _LOGGER.warning(f"detect_com_mode_from_node_param27(): access to bridge failed with INNER exception: {type(exc).__name__} - {exc} - are you sure that you have provided the correct password for your bridge?", stack_info=True)
                    elif res.status == 404:
                        _LOGGER.warning(f"detect_com_mode_from_node_param27(): access to bridge failed with INNER exception: {type(exc).__name__} - {exc} - are you sure that you have provided the correct node_id?", stack_info=True)
                    else:
                        _LOGGER.warning(f"detect_com_mode_from_node_param27(): access to bridge failed with INNER exception: {type(exc).__name__} - {exc}", stack_info=True)
        except Exception as exc:
            _LOGGER.warning(f"detect_com_mode_from_node_param27(): access to bridge failed with OUTER exception: {type(exc).__name__} - {exc}", stack_info=True)

    async def update(self):
        await self.read_tibber_local(mode=self._com_mode, retry_count=0)
        await self.updated_tibber_nodes_if_needed()
        await self.updated_tibber_nodes_metrics_if_needed()

    async def update_and_log(self):
        await self.read_tibber_local(mode=self._com_mode, retry_count=0, log_payload=True)

    async def read_tibber_local(self, mode: int, retry_count: int, log_payload: bool = False):
        if self.url_data is None:
            if not await self.check_and_apply_fw_version():
                return False

        _LOGGER.debug(f"read_tibber_local(): start[{retry_count}] - mode: {mode} request: {self.url_data}")
        # on init we wait up to 60 seconds till we get a reply from the bridge (when HA is starting, plenty of
        # requests are running...
        async with self.web_session.get(self.url_data, headers=self.REQ_HEADERS_BASIC_AUTH, ssl=False, timeout=60.0 if len(self._obis_values) == 0 else 10.0) as res:
            try:
                res.raise_for_status()
                if res.status == 200:
                    if mode == MODE_3_SML_1_04:
                        await self.mode_03_read_sml(await res.read(), retry_count, log_payload)

                    elif mode == MODE_10_ImpressionsAmbient:
                        await self.mode_10_read_json_impressions_ambient(await res.json(), retry_count, log_payload)

                    elif mode == MODE_99_PLAINTEXT:
                        plaintext_payload = await res.text(errors="ignore")
                        await self.mode_99_read_plaintext(plaintext_payload, retry_count, log_payload)

                    # elif mode == MODE_TIBBER_PARSER:
                    #     # how to fetch data from pulse?
                    #     json_dict = None
                    #     await self.mode_reading(json_dict, log_payload)

                    if _LOGGER.isEnabledFor(logging.DEBUG):
                        _LOGGER.debug(f"read_tibber_local: after[{retry_count}] read - found OBIS entries: '{gen_log_list(self._obis_values)}'")
                else:
                    if res is not None:
                        _LOGGER.warning(f"access to bridge failed with code {res.status} - res: {res}")
                    else:
                        _LOGGER.warning(f"access to bridge failed (UNKNOWN reason - 'res' is None)")

            except BaseException as exc:
                _LOGGER.warning(f"access to bridge failed with exception: {type(exc).__name__} - {exc}")

    def _verify_obis_reading(self, entry: SmlListEntry, new_ts):
        # the external caller is responsible for locking the _DATA_TRACKER, so we don't need to lock here
        # since the lockicg/unlocking while calling _verify_obis_reading() in loops is too expensive!
        try:
            if isinstance(entry.value, Number):
                new_val = float(entry.value)
                tracker_obj = self._DATA_TRACKER.get(entry.obis.obis_short)
                if tracker_obj is None:
                    self._DATA_TRACKER[entry.obis.obis_short] = {"value": new_val, "ts": new_ts}
                elif new_val != tracker_obj["value"]:
                    self._DATA_TRACKER[entry.obis.obis_short] = {"value": new_val, "ts": new_ts}

        except Exception as exc:
            _LOGGER.debug(f"_verify_obis_reading(): could not verify OBIS reading for entry: {entry} - Exception: {type(exc).__name__} - {exc}")

    async def is_datastream_alive(self, delay:int=1800) -> bool:
        # we consider the datastream alive, if we have received a new OBIS reading in the last 30 minutes
        async with self._DATA_TRACKER_lock:
            if len(self._DATA_TRACKER) == 0:
                return False

            now_ts = time_module.time()
            for a_tracker_obj in self._DATA_TRACKER.values():
                # so soon as one of the tracked obis values has changed in the past 30min...
                if (now_ts - a_tracker_obj["ts"]) < delay:
                    #_LOGGER.info(f"updated: {a_tracker_obj} - {self._DATA_TRACKER}")
                    return True

        return False

    async def _finalize_sml_list(self, a_sml_list:list[SmlListEntry]):
        if len(a_sml_list) > 0:
            self._obis_values = {}
            new_ts = time_module.time()
            async with self._DATA_TRACKER_lock:
                for entry in a_sml_list:
                    self._obis_values[entry.obis] = entry
                    # we keep track of the last read value for this OBIS code, so we can detect
                    # changes in the main-data-change-observer
                    self._verify_obis_reading(entry, new_ts)

            #_LOGGER.debug(f"{self._obis_values}")

    async def mode_99_read_plaintext(self, plaintext: str, retry_count: int, log_payload: bool):
        try:
            temp_obis_values = []
            if log_payload:
                _LOGGER.debug(f"mode_99_read_plaintext(): plaintext payload: {plaintext}")

            if '\r' not in plaintext:
                plaintext = plaintext.replace(' ', '\r')

            for a_line in plaintext.splitlines():
                try:
                    # a patch for invalid reading?!
                    # a_line = a_line.replace('."55*', '.255*')

                    # if there are not at least 2 dot's before the opening '(', we must insert a '.0' before
                    # the opening '(' [see issue #73]
                    a_line = TibberLocalBridge.TWO_DIGIT_CODE_PATTERN.sub(r'\1.0\2\3', a_line, count=1)

                    # it looks like that in the format 'IEC-62056-21' there are the '1-0:' is missing ?! [this is really
                    # a very DUMP implementation] - but we check, if the line has at least
                    # 1. '(' [value start]
                    # 2. ')' [value end]
                    # 3. '*' [the unit delimiter]
                    if len(a_line) >= 4 and a_line[1] != '-' and a_line[3] != ':' and '*' in a_line and '(' in a_line and ')' in a_line:
                        a_line = '1-0:' + a_line

                    # obis pattern is 'a-b:c.d.e*f' - 'parts[0]' is the text before the match, 'parts[1:7]' are
                    # the six obis values and 'parts[7]' is the value (including its optional unit)
                    parts = TibberLocalBridge.PLAIN_TEXT_LINE.split(a_line)
                    if len(parts) == 9:
                        if TibberLocalBridge.check_first_six_parts_for_digits_or_last_is_none(parts):
                            obis_hex = TibberLocalBridge.obis_hex_from_parts(parts, not self.ignore_parse_errors)
                            if obis_hex is None:
                                if not self.ignore_parse_errors:
                                    _LOGGER.debug(f"mode_99_read_plaintext(): ignore invalid code: {a_line}")
                                continue

                            value = parts[7]
                            unit = None
                            if '*' in value:
                                val_with_unit = value.split("*")
                                if '.' in val_with_unit[0]:
                                    value = float(val_with_unit[0])
                                else:
                                    value = int(val_with_unit[0])

                                # converting any "kilo" unit to base unit...
                                # so kWh will be converted to Wh - or kV will be V
                                if val_with_unit[1].lower()[0] == 'k':
                                    value = value * 1000
                                    val_with_unit[1] = val_with_unit[1][1:]

                                unit = find_unit_int_from_string(val_with_unit[1])

                            # creating finally the "right" object from the parsed information
                            entry = SmlListEntry()
                            entry.obis = ObisCode(obis_hex)
                            entry.value = value
                            entry.unit = unit
                            # our plaintext values are not scaled - but 'SmlListEntry.get_value()' requires the attribute
                            entry.scaler = 0
                            temp_obis_values.append(entry)
                        else:
                            if not self.ignore_parse_errors:
                                _LOGGER.debug(f"ignore none digits-only code: {a_line}")
                    else:
                        if parts[0] == '!':
                            break
                        elif len(parts[0]) > 0 and parts[0][0] != '/':
                            if not self.ignore_parse_errors:
                                _LOGGER.debug(f"mode_99_read_plaintext(): unknown entry: {parts[0]} (line: '{a_line}')")
                        # else:
                        #    print('ignore '+ parts[0])

                except Exception as e:
                    if not self.ignore_parse_errors:
                        _LOGGER.info(f"mode_99_read_plaintext(): {type(e).__name__} - {e}")

            await self._finalize_sml_list(temp_obis_values)

        except Exception as exc:
            if not self.ignore_parse_errors:
                _LOGGER.warning(f"Exception {exc} while process data - plaintext: {plaintext}")
            # check if we should retry...
            await self._check_for_retry_read(mode=MODE_99_PLAINTEXT, retry_count=retry_count)

    async def mode_10_read_json_impressions_ambient(self, data: dict, retry_count: int, log_payload: bool):
        # {"$type": "imp_data", "timestamp_ms": 2122625,"delta_ms": 9879,"kw":0.364409, "kwh": 0.0040}
        temp_obis_values = {}

        if log_payload:
            _LOGGER.debug(f"mode 10 payload: {data}")

        if isinstance(data, dict) and data.get("$type") == "imp_data":
            kw = data.get("kw")
            if kw is not None:
                # this is hardcoded '0100100700ff' (Wirkleistung) - but the value in kW... and the sensor
                # is in W - so we have to multiply it with 1000
                entry = SmlListEntry()
                entry.obis = ObisCode('0100100700ff')
                entry.unit = 27 # 27 is the unit: Watt
                entry.scaler = 0
                entry.value = kw * 1000
                temp_obis_values[entry.obis] = entry

            kwh = data.get("kwh")
            if kwh is not None:
                entry = SmlListEntry()
                entry.obis = ObisCode('0100010800ff')
                entry.unit = 30 # 30 is the unit: Wh
                entry.scaler = 0
                entry.value = kwh * 1000
                temp_obis_values[entry.obis] = entry
        else:
            _LOGGER.debug(f"mode_10_read_json_impressions_ambient(): unexpected payload: {data}")

        await self._finalize_sml_list(temp_obis_values)

    async def mode_03_read_sml(self, payload: bytes, retry_count: int, log_payload: bool):
        # for whatever reason, the data that can be read from the TibberPulse Webserver is
        # not always valid! [I guess there is an issue with an internal buffer in the webserver
        # implementation] - in any case, the bytes received contain sometimes invalid characters,
        # so the 'stream.get_frame()' method will not be able to parse the data...
        if log_payload:
            _LOGGER.debug(f"sml payload: {payload}")

        stream = SmlStreamReader()
        stream.add(payload)
        try:
            sml_frame = stream.get_frame()
            if sml_frame is None:
                if not self.ignore_parse_errors:
                    _LOGGER.info(f"Bytes missing - payload: {payload}")
                # check if we should retry...
                await self._check_for_retry_read(mode=MODE_3_SML_1_04, retry_count=retry_count)
            else:
                use_fallback_impl = self._use_fallback_by_default
                sml_list = None
                a_source_exc = None

                if not use_fallback_impl:
                    try:
                        # Shortcut to extract all values without parsing the whole frame
                        sml_list = sml_frame.get_obis()

                    except SmlLibException as source_exc:
                        use_fallback_impl = True
                        a_source_exc = source_exc

                        # if we have multiple times the same exception, we switch to the fallback implementation
                        self._fallback_usage_counter = self._fallback_usage_counter + 1
                        if self._fallback_usage_counter > 20:
                            self._use_fallback_by_default = True

                if use_fallback_impl:
                    # see issue https://github.com/marq24/ha-tibber-pulse-local/issues/64
                    # there exist some devices that can't be parsed via 'get_obis()'
                    # see also my issue @ https://github.com/spacemanspiff2007/SmlLib/issues/28
                    sml_list = []
                    for msg in sml_frame.parse_frame():
                        # we simply get through all message bodies and check if we can find the 'val_list' - if so
                        # we just add them to our result.
                        for val in getattr(msg.message_body, 'val_list', []):
                            sml_list.append(val)

                    if a_source_exc is not None and len(sml_list) == 0 and not self.ignore_parse_errors:
                        _LOGGER.debug(f"Exception {a_source_exc} while 'sml_frame.get_obis()' (frame parsing did not work either) - payload: {payload}")

                # if we have a list of SML entries, we can process them
                if sml_list is not None:
                    await self._finalize_sml_list(sml_list)

        except (CrcError, BaseException) as exc:
            if not self.ignore_parse_errors:
                if isinstance(exc, CrcError):
                    _LOGGER.info(f"CRC while parse data - payload: {payload}")
                else:
                    _LOGGER.warning(f"Exception {type(exc).__name__} - {exc} while parse data - payload: {payload}")

            # check, if we should retry...
            await self._check_for_retry_read(mode=MODE_3_SML_1_04, retry_count=retry_count)

    # async def mode_00_read_tibber_parsed(self, data: dict, log_payload: bool):
    #     # obj = {"eui": "xxxxxxxxxxxxx", "model": "xxxx", "decoded_as": "sml", "meter_id": "XXXXXXXXX",
    #     #        "meter_type": None, "version_id": None, "meter_brand": "XXX", "meter_time_ms": None,
    #     #        "p_import_w": 3172.000, "p_export_w": 0.000,
    #     #        "q_import_var": None, "q_export_var": None,
    #     #        "voltage_v": [None, None, None],
    #     #        "current_a": [None, None, None],
    #     #        "p_phase_w": [None, None, None],
    #     #        "frequency_hz": None,
    #     #        "e_import_wh": zzzzzz, "e_export_wh": zzzzzz,
    #     #        "eq_import_varh": None, "eq_export_varh": None,
    #     #        "flags": xx, "fixups_applied": 0, "data_interval_ms": 3000}
    #     if data is not None:
    #         if log_payload:
    #             _LOGGER.debug(f"mode_reading payload: {data}")
    #
    #         if self.node_device_id is not None and "eui" in data and (data.get("eui", "") != self.node_device_id):
    #             _LOGGER.debug(f"mode_reading(): eui mismatch! read: {data.get("eui", "")} but expected: {self.node_device_id}")
    #             return
    #
    #         def build_sml_list_entries(obj: dict[str, Any]) -> list[SmlListEntry]:
    #             """Generate list[SmlListEntry] from non-None fields using 12-char hex OBIS codes."""
    #             entries: list[SmlListEntry] = []
    #
    #             # (obj_key, 12-char hex obis, dlms_unit, scaler)
    #             # DLMS units: W = 27, Wh = 30, Hz = 44
    #             hex_mappings: list[tuple[str, str, int | None, int | None]] = [
    #                 ("p_import_w", "0100010700ff", 27, 0),
    #                 ("p_export_w", "0100020700ff", 27, 0),
    #                 ("e_import_wh", "0100010800ff", 30, -1),
    #                 ("e_export_wh", "0100020800ff", 30, -1),
    #                 ("frequency_hz", "01000e0700ff", 44, 0),
    #             ]
    #
    #             def _make_entry(obis_hex_str: str, value: Any, *, unit: int | None = None, scaler: int | None = None, status: int | None = None,) -> SmlListEntry:
    #                 entry = SmlListEntry()
    #                 entry.obis = ObisCode(obis_hex_str)
    #                 entry.status = status
    #                 entry.unit = unit
    #                 entry.scaler = scaler
    #                 entry.value = value
    #                 return entry
    #
    #             for key, obis_hex, unit, scaler in hex_mappings:
    #                 val = obj.get(key)
    #                 if val is not None:
    #                     stored_val = int(round(val)) if isinstance(val, float) and scaler == 0 else val
    #                     entries.append(_make_entry(obis_hex, stored_val, unit=unit, scaler=scaler))
    #
    #             # Per-phase L1 / L2 / L3 hex OBIS mappings (channel increments by 0x15 = 21 per phase)
    #             # Voltage: 0x20 (32), 0x35 (53), 0x4a (74) -> unit V = 35
    #             # Current: 0x1f (31), 0x34 (52), 0x49 (73) -> unit A = 33
    #             # Power:   0x15 (21), 0x2a (42), 0x3f (63) -> unit W = 27
    #             phase_specs = [
    #                 ("voltage_v", 0x20, 35),
    #                 ("current_a", 0x1F, 33),
    #                 ("p_phase_w", 0x15, 27),
    #             ]
    #             for field_name, base_hex_ch, unit in phase_specs:
    #                 for idx, phase_val in enumerate(obj.get(field_name) or []):
    #                     if phase_val is not None:
    #                         ch = base_hex_ch + idx * 0x15
    #                         obis_hex = f"0100{ch:02x}0700ff"
    #                         stored_val = int(round(phase_val)) if isinstance(phase_val, float) else phase_val
    #                         entries.append(_make_entry(obis_hex, stored_val, unit=unit, scaler=0))
    #
    #             return entries
    #
    #         await self._finalize_sml_list(build_sml_list_entries(data))

    async def _check_for_retry_read(self, mode: int, retry_count: int):
        if retry_count < self.MAX_READ_RETRIES:
            new_retry_count = retry_count + 1
            await asyncio.sleep(random.uniform(MIN_RETRY_DELAY, MAX_RETRY_DELAY))
            await self.read_tibber_local(mode=mode, retry_count=new_retry_count)

    async def updated_tibber_nodes_metrics_if_needed(self, log_payload: bool = False):
        if self._node_metrics_update_is_running:
            return

        # only request every 30 minutes (= 30 * 60sec) for new meta_data...
        to_wait_till = self._LAST_NODE_METRICS_UPDATE + 1800
        if to_wait_till > time_module.time():
            #_LOGGER.debug(f"updated_tibber_metrics_if_needed(): no update required [wait for: {round((to_wait_till - time_module.time())/60, 1)} min]")
            return

        self._node_metrics_update_is_running = True
        try:
            if self.url_metrics is None:
                if not await self.check_and_apply_fw_version():
                    return

            _LOGGER.debug(f"updated_tibber_nodes_metrics_if_needed(): request: {self.url_metrics}")
            async with self.web_session.get(self.url_metrics, headers=self.REQ_HEADERS_BASIC_AUTH, ssl=False, timeout=10.0) as res:
                res.raise_for_status()
                try:
                    self._metrics_data = await res.json()
                    if log_payload:
                        _LOGGER.debug(f"updated_tibber_nodes_metrics_if_needed(): metrics response: {self._metrics_data}")
                except BaseException as exc:
                    _LOGGER.warning(f"updated_tibber_nodes_metrics_if_needed(): failed to parse metrics JSON: {type(exc).__name__} - {exc}")

        except BaseException as exc:
            _LOGGER.warning(f"updated_tibber_nodes_metrics_if_needed(): access to bridge failed with exception: {type(exc).__name__} - {exc}")

        finally:
            if self._coordinator is not None:
                self._coordinator.on_bridge_meta_data(self._metrics_data)

            # we also mark failed attempts - so a bridge that does not provide any metrics will not be
            # requested with every update cycle
            self._LAST_NODE_METRICS_UPDATE = time_module.time()
            self._node_metrics_update_is_running = False

    async def updated_tibber_nodes_if_needed(self, log_payload: bool = False):
        if self.nodes_update_is_running:
            return

        # only request every 2 minutes (= 2 * 60sec) for new meta_data...
        to_wait_till = self._LAST_NODES_UPDATE + 120
        if to_wait_till > time_module.time():
            #_LOGGER.debug(f"updated_tibber_metrics_if_needed(): no update required [wait for: {round((to_wait_till - time_module.time())/60, 1)} min]")
            return

        self.nodes_update_is_running = True
        try:
            _LOGGER.debug(f"updated_tibber_nodes_if_needed(): request: {self.url_metadata}")
            async with self.web_session.get(self.url_metadata, headers=self.REQ_HEADERS_BASIC_AUTH, ssl=False, timeout=10.0) as res:
                res.raise_for_status()
                try:
                    json_resp = await res.json()
                    for a_node_obj in json_resp:
                        a_eui = a_node_obj.get("eui", None)
                        if a_eui and self.node_device_id == a_eui:
                            self._nodes_data = a_node_obj
                            break

                    if log_payload:
                        _LOGGER.debug(f"updated_tibber_nodes_if_needed(): metrics response: {self._nodes_data}")
                except BaseException as exc:
                    _LOGGER.warning(f"updated_tibber_nodes_if_needed(): failed to parse metrics JSON: {type(exc).__name__} - {exc}")

        except BaseException as exc:
            _LOGGER.warning(f"updated_tibber_nodes_if_needed(): access to bridge failed with exception: {type(exc).__name__} - {exc}")

        finally:
            # we also mark failed attempts - so a bridge that does not provide any metrics will not be
            # requested with every update cycle
            self._LAST_NODES_UPDATE = time_module.time()
            self.nodes_update_is_running = False

    async def _ws_handle_binary_message(self, binary_data) -> bool:
        if not isinstance(binary_data, (bytes, bytearray)) or len(binary_data) == 0:
            _LOGGER.debug(f"_ws_handle_binary_message(): WSMsgType.BINARY invalid payload type/len [type:{type(binary_data).__name__} len:{len(binary_data) if hasattr(binary_data, '__len__') else -1}]")
            return False

        separator_pos = binary_data.find(b'>')
        if separator_pos <= 0:
            _LOGGER.debug(f"_ws_handle_binary_message(): WSMsgType.BINARY invalid data (NO '>' FOUND) [len:{len(binary_data)}]")
            return False

        binary_head = binary_data[:separator_pos + 1]
        _LOGGER.debug(f"_ws_handle_binary_message(): WSMsgType.BINARY head: {binary_head}")
        topic, msg_for_device_id = TibberLocalBridge._ws_parse_header_bytes(binary_head)

        if self.node_device_id is not None and self.node_device_id != msg_for_device_id:
            _LOGGER.debug(f"_ws_handle_binary_message(): WSMsgType.BINARY device of node_num '{self.node_device_id}' not matching the device in the message {msg_for_device_id}")
            return False

        return await self._ws_dispatch_payload(
            source_type=aiohttp.WSMsgType.BINARY,
            topic=topic,
            body=binary_data[separator_pos + 1:],
            raw_payload=binary_data,
        )

    async def _ws_handle_text_message(self, msg) -> bool:
        # make sure we have a string text here - but to be honest, so far there has been no evidence
        # so far, that a TibberPuldeBridge would send `WSMsgType.TEXT` - so all this here is really
        # just a fallback...
        if hasattr(msg.data, "decode"):
            text_data = msg.data.decode('ascii', errors='ignore')
        elif isinstance(msg.data, str):
            text_data = msg.data
        else:
            text_data = str(msg.data)

        if not isinstance(text_data, str) or len(text_data) == 0:
            _LOGGER.debug(f"_ws_handle_text_message(): WSMsgType.TEXT invalid payload type/len [type:{type(text_data).__name__} len:{len(text_data) if hasattr(text_data, '__len__') else -1}]")
            return False

        separator_pos = text_data.find('>')
        if separator_pos <= 0:
            _LOGGER.debug(f"_ws_handle_text_message(): WSMsgType.TEXT invalid data (NO '>' FOUND) [len:{len(text_data)}]")
            return False

        text_head = text_data[:separator_pos + 1]
        #_LOGGER.debug(f"_ws_handle_text_message(): WSMsgType.TEXT head: {text_head}")
        topic, msg_for_device_id = TibberLocalBridge._ws_parse_header_string(text_head)

        if self.node_device_id is not None and self.node_device_id != msg_for_device_id:
            _LOGGER.debug(f"_ws_handle_text_message(): WSMsgType.TEXT device of node_num '{self.node_device_id}' not matching the device in the message {msg_for_device_id}")
            return False

        return await self._ws_dispatch_payload(
            source_type=msg.type,
            topic=topic,
            body=text_data[separator_pos + 1:],
            raw_payload=text_data,
        )

    async def _ws_dispatch_payload(self, source_type: aiohttp.WSMsgType, topic: str | None, body: bytes | str, raw_payload: bytes | str) -> bool:
        if topic is None:
            _LOGGER.warning(f"_ws_dispatch_payload(): {source_type.name} topic '{topic}'/mode_'{self._com_mode}' in: {raw_payload}")
            return False

        if source_type == aiohttp.WSMsgType.TEXT and "reading" == topic.lower() and isinstance(body, str):
            # looks like the new FW that also can return reading
            try:
                #await self.mode_00_read_tibber_parsed(json.loads(body), log_payload=False)
                _LOGGER.info(f"_ws_dispatch_payload(): {source_type.name} 'mode_00_read_tibber_parsed' not implemented YET")
                return True
            except Exception as e:
                _LOGGER.warning(f"_ws_dispatch_payload(): {source_type.name} 'mode_reading' caused {type(e).__name__} [{body}] {e}")
                return False

        if self._com_mode == MODE_3_SML_1_04 and source_type == aiohttp.WSMsgType.BINARY and "sml" in topic.lower():
            if not isinstance(body, bytes):
                _LOGGER.warning(f"_ws_dispatch_payload(): {source_type.name} expected bytes payload for MODE_3_SML_1_04 but got {type(body).__name__}")
                return False

            # no need to do anything with the body - to make the code more readable, we add the prefix 'binary_' to the variable name
            binary_body = body
            _LOGGER.debug(f"_ws_dispatch_payload(): {source_type.name} body '{topic}' [len:{len(binary_body)}]: {binary_body if len(binary_body) <= 15 else binary_body[:15]}...")
            try:
                await self.mode_03_read_sml(binary_body, retry_count=self.MAX_READ_RETRIES, log_payload=False)
                return True
            except Exception as e:
                _LOGGER.warning(f"_ws_dispatch_payload(): {source_type.name} 'mode_03_read_sml' caused {type(e).__name__} [{binary_body}] {e}")
                return False

        if self._com_mode == MODE_99_PLAINTEXT:
            # make sure that the text_body is really a string...
            text_body = body.decode('ascii', errors='ignore') if isinstance(body, bytes) else body
            _LOGGER.debug(f"_ws_dispatch_payload(): {source_type.name} body (as TEXT) '{topic}' [len:{len(text_body)}]: {text_body if len(text_body) <= 15 else text_body[:15]}...")

            try:
                await self.mode_99_read_plaintext(text_body, retry_count=self.MAX_READ_RETRIES, log_payload=False)
                return True
            except Exception as e:
                _LOGGER.warning(f"_ws_dispatch_payload(): {source_type.name} 'mode_99_read_plaintext' caused {type(e).__name__} [{text_body}] {e}")
                return False

        if self._com_mode == MODE_10_ImpressionsAmbient and source_type == aiohttp.WSMsgType.BINARY:
            json_body = body.decode('ascii', errors='ignore') if isinstance(body, bytes) else body
            _LOGGER.debug(f"_ws_dispatch_payload(): {source_type.name} body (as JSON) '{topic}' [len:{len(json_body)}]: {json_body if len(json_body) <= 15 else json_body[:15]}...")
            try:
                await self.mode_10_read_json_impressions_ambient(json.loads(json_body), retry_count=self.MAX_READ_RETRIES, log_payload=False)
                return True
            except Exception as e:
                _LOGGER.warning(f"_ws_dispatch_payload(): {source_type.name} 'mode_10_read_json_impressions_ambient' caused {type(e).__name__} [{json_body}] {e}")
                return False

        if source_type == aiohttp.WSMsgType.TEXT:
            _LOGGER.warning(f"_ws_dispatch_payload(): WSMsgType.TEXT 'UNHANDLED' topic '{topic}'/mode_'{self._com_mode}' in: {raw_payload}")
        else:
            _LOGGER.warning(f"_ws_dispatch_payload(): {source_type.name} topic '{topic}'/mode_'{self._com_mode}' in: {raw_payload}")
        return False


    @staticmethod
    def _console_check(cmd: str, output: str) -> str:
        if output is None:
            raise TibberConsoleError(cmd, "console_check was called with 'None'")

        if "executed successfully" in output:
            return output

        match = re.search(r"error code: (0x[0-9a-fA-F]+)", output)
        raise TibberConsoleError(cmd, match.group(1) if match else None)

    # ----------------------------------------------------------------------------------------------
    # Bridge console ('POST /console.json', multipart field 'cmd', plaintext answer).
    # ----------------------------------------------------------------------------------------------
    async def _console_via_post(self, cmd: str) -> str:
        with aiohttp.MultipartWriter("form-data") as mp_writer:
            part = mp_writer.append(cmd)
            part.set_content_disposition("form-data", name="cmd")

        async with self._console_lock:
            async with self.web_session.post(self.url_console, data=mp_writer, headers=self.REQ_HEADERS_BASIC_AUTH,
                                             ssl=False, timeout=aiohttp.ClientTimeout(total=10)) as response:
                response.raise_for_status()
                return await response.text()

    async def _console_via_ws(self, cmd: str):
        async with self._console_lock:
            if await self._check_console_ws_connection():
                if self._ws_console_obj is not None:
                    _data_ready = self._console_ws_reset_future()
                    await self._ws_console_obj.send_bytes(f"{cmd}\n".encode("ascii"))
                    try:
                        cmd_response = await asyncio.wait_for(asyncio.shield(_data_ready), timeout=3)
                        return cmd_response
                    except TimeoutError:
                        if not _data_ready.done():
                            _data_ready.cancel()
                        return None
            return None

    async def _console(self, cmd: str) -> str:
        if self.ws_console_supported:
            return await self._console_via_ws(cmd)
        else:
            # before esp32_fw_v 2062-0e596b9c we have a POST-based
            # console...
            return await self._console_via_post(cmd)

    async def console_param_get(self, param_id: int) -> str:
        if param_id not in CONSOLE_ALLOWED_PARAMS:
            raise ValueError(f"console_param_get(): parameter {param_id} is not allowed")

        cmd = f"param_get {param_id}"
        response = await self._console(cmd)

        if response is not None:
            if self.ws_console_supported:
                # expected: '<prompt> param_get 18\nled_bright (18):\n8\n<prompt>'
                match = re.search(rf"^\w+ \({param_id}\):\s*\n(.*?)\n\$", response, re.S | re.M)
            else:
                output = self._console_check(cmd, response)
                # expected: '<prompt> param_get 18\nled_bright (18):\n8\nCommand 'param_get 18' executed successfully'
                match = re.search(rf"^\w+ \({param_id}\):\s*\n(.*?)\n\s*Command '", output, re.S | re.M)

        if match is None:
            raise TibberConsoleError(cmd, None, "unexpected answer format")
        ret_val = match.group(1).strip()

        _LOGGER.debug(f"console_param_get(): {cmd} -> {ret_val}")
        return ret_val

    async def console_param_set(self, param_id: int, value: str):
        if self.allow_console_writes:
            if param_id not in CONSOLE_ALLOWED_PARAMS:
                raise ValueError(f"console_param_set(): parameter {param_id} is not allowed")

            value = str(value)
            if not re.fullmatch(r"[A-Za-z0-9,]+", value):
                raise ValueError(f"console_param_set(): invalid value '{value}'")

            cmd = f"param_set {param_id} {value}"
            response = await self._console(cmd)
            if self.ws_console_supported:
                # todo: check write result...
                pass
            else:
                self._console_check(cmd, response)
            _LOGGER.debug(f"console_param_set(): {cmd} - OK")
        else:
            _LOGGER.debug(f"console_param_set(): not allowed by config")

    async def console_param_store(self):
        if self.allow_console_writes:
            cmd = "param_store"
            response = await self._console(cmd)
            if self.ws_console_supported:
                # todo: check write result...
                pass
            else:
                self._console_check(cmd, response)
            _LOGGER.debug(f"console_param_store(): OK")
        else:
            _LOGGER.debug(f"console_param_store(): not allowed by config")


    # ----------------------------------------------------------------------------------------------
    # CONSOLE websocket implementation from here...
    # ----------------------------------------------------------------------------------------------
    def _console_ws_reset_future(self) -> asyncio.Future:
        # Cancel any prior unresolved future so an old waiter doesn't get stale data
        if self._ws_console_pending_data is not None and not self._ws_console_pending_data.done():
            self._ws_console_pending_data.cancel()

        self._ws_console_pending_data = asyncio.get_running_loop().create_future()
        return self._ws_console_pending_data

    def _console_ws_resolve_data(self, payload) -> None:
        if self._ws_console_pending_data is not None and not self._ws_console_pending_data.done():
            self._ws_console_pending_data.set_result(payload)

    async def _check_console_ws_connection(self):
        if self.ws_console_connected and self._ws_console_obj is not None:
            return True

        _LOGGER.debug(f"check_console_ws(): we need to connect to the console websocket...")
        if self._coordinator is not None:
            # we might/should/MUST move this to the _coordinator!
            self._a_console_task = self._coordinator._config_entry.async_create_background_task(self._coordinator.hass, self.ws_console_connect(), "ws_console_connection")
            _LOGGER.debug(f"check_console_ws(): started console ws task: {self._a_console_task}")

            if self._a_console_task is not None:
                _data_ready = self._console_ws_reset_future()
                try:
                    ws_connect_response = await asyncio.wait_for(asyncio.shield(_data_ready), timeout=5)
                except TimeoutError:
                    if not _data_ready.done():
                        _data_ready.cancel()
                    return False

                if ws_connect_response.strip() == "$":
                    _LOGGER.debug(f"check_console_ws(): we are connected...")
                    return True

        return False

    async def ws_console_connect(self):
        try:
            async with self.web_session.ws_connect(self.url_console_ws, headers=self.REQ_HEADERS_BASIC_AUTH, compress=0) as ws:
                self.ws_console_connected = True
                self._ws_console_obj = ws
                _LOGGER.info(f"ws_console_connect(): connected to websocket: {self.url_console_ws}")
                async for msg in ws:
                    self._ws_console_LAST_UPDATE = time_module.time()
                    if msg.type == aiohttp.WSMsgType.BINARY:
                        if isinstance(msg.data, (bytes, bytearray)) and len(msg.data) > 0:
                            async with self._ws_console_msg_buffer_lock:
                                #_LOGGER.warning("ws_console raw binary: %r (hex=%s)", msg.data, bytes(msg.data).hex())
                                self._ws_console_msg_byte_buffer.extend(msg.data)
                            await self._ws_console_schedule_flush(0.25)

                    elif msg.type == aiohttp.WSMsgType.TEXT:
                        _LOGGER.warning(f"ws_console_connect(): read TEXT data {msg.data}")
                    elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        _LOGGER.debug(f"ws_console_connect(): received: {msg}")
                        break

        except ClientResponseError as cre:
            if hasattr(cre, "status") and cre.status == 404:
                _LOGGER.info(f"ws_console_connect(): Could not connect to websocket at {self.url_console_ws} - [HTTP:404]")
                self.ws_console_supported = False
            else:
                _LOGGER.error(f"ws_console_connect(): Could not connect to websocket: {type(cre).__name__} - {cre}")
        except ClientConnectionError as err:
            _LOGGER.error(f"ws_console_connect(): Could not connect to websocket: {type(err).__name__} - {err}")
        except asyncio.TimeoutError as time_exc:
            _LOGGER.debug(f"ws_console_connect(): TimeoutError: No WebSocket message received within timeout period: {type(time_exc).__name__} - {time_exc}")
        except CancelledError as canceled:
            _LOGGER.debug(f"ws_console_connect(): Terminated? - {type(canceled).__name__} - {canceled}")
        except BaseException as x:
            _LOGGER.error(f"ws_console_connect(): !!! {type(x).__name__} - {x}")

        _LOGGER.debug(f"ws_console_connect(): -- END HAS REACHED --")
        try:
            await self.ws_console_close(ws)
        except UnboundLocalError as is_unbound:
            _LOGGER.debug(f"ws_console_connect(): skipping ws_close() (since ws is unbound)")
        except BaseException as e:
            _LOGGER.error(f"ws_console_connect(): Error while calling ws_close(): {type(e).__name__} - {e}")

        self.ws_console_connected = False
        self._ws_console_obj = None
        return None

    def _ws_console_cancel_flush_timer(self) -> None:
        if self._ws_console_msk_flush_task is not None and not self._ws_console_msk_flush_task.done():
            self._ws_console_msk_flush_task.cancel()
        self._ws_console_msk_flush_task = None

    async def _ws_console_schedule_flush(self, delay: float = 0.3) -> None:
        self._ws_console_cancel_flush_timer()
        self._ws_console_msk_flush_task = asyncio.create_task(self._ws_console_flush_after_delay(delay))

    async def _ws_console_flush_after_delay(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            await self._ws_console_flush_buffer()
        except CancelledError:
            # A newer binary message arrived before `delay` elapsed; timer was reset.
            raise

    async def _ws_console_flush_buffer(self) -> None:
        async with self._ws_console_msg_buffer_lock:
            if not self._ws_console_msg_byte_buffer:
                return

            complete_bytes = bytes(self._ws_console_msg_byte_buffer)
            self._ws_console_msg_byte_buffer.clear()
            self._ws_console_msk_flush_task = None

        decoded = complete_bytes.decode("utf-8", errors="ignore")
        # thanks a lot tibber, for including ASCII color codes in the ws responses...
        text_data = _ANSI_COLOR_RE.sub("", decoded)

        # finally notify the listener for our console command
        self._console_ws_resolve_data(text_data)
        _LOGGER.debug(f"_ws_console_flush_buffer(): (simplified output) {" ".join(text_data.split())}")

    async def ws_console_close(self, ws):
        """Close the WebSocket connection cleanly."""
        if self.ws_console_supported:
            _LOGGER.debug(f"ws_console_close(): called")
            self.ws_console_connected = False
            if ws is not None:
                try:
                    await ws.close()
                    _LOGGER.debug(f"ws_console_close(): connection closed successfully")
                except BaseException as e:
                    _LOGGER.info(f"ws_console_close(): Error closing WebSocket connection: {type(e).__name__} - {e}")
                finally:
                    ws = None
                    self._ws_console_obj = None
            else:
                _LOGGER.debug(f"ws_console_close(): No active WebSocket connection to close (ws is None)")

    async def ws_console_close_and_prepare_to_terminate(self):
        if self.ws_console_supported:
            try:
                if self._ws_console_obj is not None:
                    await self.ws_console_close(self._ws_console_obj)
                    await asyncio.sleep(1)
                    if not self.ws_console_connected and self._ws_console_obj is None:
                        _LOGGER.debug(f"ws_console_close_and_prepare_to_terminate(): completed! -- ALL iS FINE --")
                    else:
                        _LOGGER.debug(f"ws_console_close_and_prepare_to_terminate(): completed, but ws_console_connected: {self.ws_console_connected} | ws_console_obj: {self._ws_console_obj}")

            except UnboundLocalError as is_unbound:
                _LOGGER.debug(f"ws_console_close_and_prepare_to_terminate(): skipping (since ws is unbound) {type(is_unbound).__name__} - {is_unbound}")
            except BaseException as e:
                _LOGGER.error(f"ws_console_close_and_prepare_to_terminate(): Error: {type(e).__name__} - {e}")


    # ----------------------------------------------------------------------------------------------
    # websocket implementation from here...
    # ----------------------------------------------------------------------------------------------
    async def ws_connect(self):
        # make sure we have run the FW detection...
        if self.url_data is None:
            if not await self.check_and_apply_fw_version():
                return False

        # we should always try first, if the default WebSocket implementation will
        # work (could be that another FW update will bring that back to live) - and
        # then for sure the aiohttp lib implementation is way more robust than anything
        # marq24 had developed! - YES the additional check will take max 10 seconds!
        if self._use_classic or await self.ws_check_implementation():
            _LOGGER.info(f"ws_connect(): will start the classic websocket implementation")
            await self.ws_connect_classic()
        else:
            _LOGGER.info(f"ws_connect(): will start the self implemented websocket (plain reader/writer)")
            await self.ws_connect_2026_09()

    async def ws_check_implementation(self):
        could_read_message_with_aiohttp = False
        try:
            async with self.web_session.ws_connect(self.url_ws, headers=self.REQ_HEADERS_BASIC_AUTH, compress=0) as ws:
                _LOGGER.info(f"ws_check_implementation(): test aiohttp websocket with: {self.url_ws} (waiting max of 10 sec)")

                # Wait up to 10 seconds for the next message from the websocket
                msg = await asyncio.wait_for(ws.receive(timeout=10.0), timeout=10.5)
                if msg.type in [aiohttp.WSMsgType.BINARY, aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR]:
                    _LOGGER.debug(f"ws_check_implementation(): received: {msg} - all COOL - use real WebSocket implementation")
                    could_read_message_with_aiohttp = True

        except asyncio.TimeoutError as timeout:
            _LOGGER.info(f"ws_check_implementation(): Timeout! No message from ws via aiohttp in 10 sec :-/")
        except BaseException as x:
            _LOGGER.error(f"ws_check_implementation(): Exception {type(x).__name__} - {x}")

        finally:
            try:
                await self.ws_close(ws)
            except BaseException:
                #ignore any closing errors of our test...
                pass

        _LOGGER.debug(f"ws_check_implementation(): RESULT could_read_message_with_aiohttp ?: {could_read_message_with_aiohttp}")
        return could_read_message_with_aiohttp

    async def ws_connect_classic(self):
        try:
            async with self.web_session.ws_connect(self.url_ws, headers=self.REQ_HEADERS_BASIC_AUTH, compress=0) as ws:
                self.ws_connected = True
                self.ws_obj = ws
                _LOGGER.info(f"ws_connect_classic(): connected to websocket: {self.url_ws} - in COM MODE: {self._com_mode}")
                async for msg in ws:
                    self._ws_LAST_UPDATE = time_module.time()
                    new_data_arrived = False

                    # self._com_mode == MODE_3_SML_1_04
                    # self._com_mode == MODE_10_ImpressionsAmbient
                    # self._com_mode == MODE_99_PLAINTEXT

                    if msg.type == aiohttp.WSMsgType.BINARY:
                        try:
                            #_LOGGER.info(f"-> {msg.data}")
                            new_data_arrived = await self._ws_handle_binary_message(msg.data)
                        except Exception as e:
                            _LOGGER.debug(f"ws_connect_classic(): Could not read WSMsgType.BINARY from: {msg} - caused {type(e).__name__} {e}")

                    elif msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            new_data_arrived = await self._ws_handle_text_message(msg)
                        except Exception as e:
                            _LOGGER.debug(f"ws_connect_classic(): Could not read WSMsgType.TEXT from: {msg} - caused {type(e).__name__} {e}")

                    elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        _LOGGER.debug(f"ws_connect_classic(): received: {msg}")
                        break

                    # do we need to push new data event to the coordinator?
                    if new_data_arrived:
                        await self.updated_tibber_nodes_if_needed()
                        await self.updated_tibber_nodes_metrics_if_needed()
                        self._ws_notify_for_new_data()

        except ClientResponseError as cre:
            if hasattr(cre, "status") and cre.status == 404:
                _LOGGER.info(f"ws_connect_classic(): Could not connect to websocket at {self.url_ws} - [HTTP:404] - looks like bridge firmware update '1428-6debbaf6/795-379a5e21' not installed")
                self.ws_supported = False
            else:
                _LOGGER.error(f"ws_connect_classic(): Could not connect to websocket: {type(cre).__name__} - {cre}")
        except ClientConnectionError as err:
            _LOGGER.error(f"ws_connect_classic(): Could not connect to websocket: {type(err).__name__} - {err}")
        except asyncio.TimeoutError as time_exc:
            _LOGGER.debug(f"ws_connect_classic(): TimeoutError: No WebSocket message received within timeout period: {type(time_exc).__name__} - {time_exc}")
        except CancelledError as canceled:
            _LOGGER.debug(f"ws_connect_classic(): Terminated? - {type(canceled).__name__} - {canceled}")
        except BaseException as x:
            _LOGGER.error(f"ws_connect_classic(): !!! {type(x).__name__} - {x}")

        _LOGGER.debug(f"ws_connect_classic(): -- END HAS REACHED --")
        try:
            await self.ws_close(ws)
        except UnboundLocalError as is_unbound:
            _LOGGER.debug(f"ws_connect_classic(): skipping ws_close() (since ws is unbound)")
        except BaseException as e:
            _LOGGER.error(f"ws_connect_classic(): Error while calling ws_close(): {type(e).__name__} - {e}")

        self.ws_connected = False
        self.ws_obj = None
        return None

    async def ws_connect_2026_09(self):
        # We can't use a standard websocket lib here, since the Pulse sends always two bytes
        # b'\x02%' that can't be ready with aiohttp :-/
        self.ws_reader, self.ws_writer = await asyncio.open_connection(self.url_ws_host, 80)

        request = (
            f"GET /ws HTTP/1.1\r\n"
            f"Host: {self.url_ws_host}\r\n"
            f"Authorization: {self.basic_auth_for_header}\r\n"
            "\r\n"
        )
        self.ws_writer.write(request.encode("utf-8"))
        await self.ws_writer.drain()

        # # Consume HTTP handshake until double CRLF (prevents frame offset errors)
        # try:
        #     handshake = await self.ws_reader.readuntil(b"\r\n\r\n")
        #     _LOGGER.debug(f"Handshake response received:\n{handshake.decode(errors='ignore')}")
        # except (asyncio.IncompleteReadError, asyncio.LimitOverrunError) as err:
        #     _LOGGER.error(f"Failed to complete WS handshake: {err}")
        #     return

        self.ws_connected = True
        _LOGGER.debug(f"ws_connect_2026_09(): connected to websocket: {self.url_ws} in COM MODE: {self._com_mode}")

        # our data container
        message_buffer = bytearray()

        try:
            # Framing Loop using exact byte reading
            # https://www.rfc-editor.org/rfc/rfc6455.html#section-5.2
            # once again thanks @arrizer for your patience explaining a NOOB how all this is working!
            while True:
                # Read exactly the 2-byte WebSocket frame header
                header = await self.ws_reader.readexactly(2)
                byte1, byte2 = header[0], header[1]

                is_fin = bool(byte1 & 0x80)
                opcode = byte1 & 0x0F
                is_masked = bool(byte2 & 0x80)
                payload_len = byte2 & 0x7F

                # RFC 6455 extended payload length handling
                if payload_len >= 126:
                    bytes_to_read = 2
                    if payload_len == 127:
                        # RFC specifies an 8-byte (64-bit) length field for 127
                        bytes_to_read = 8
                    ext_bytes = await self.ws_reader.readexactly(bytes_to_read)
                    payload_len = int.from_bytes(ext_bytes, byteorder="big")

                # Read masking key if present
                mask_key = await self.ws_reader.readexactly(4) if is_masked else None

                # Read the frame payload
                payload = await self.ws_reader.readexactly(payload_len) if payload_len > 0 else b""
                #_LOGGER.debug(f"ws_connect_2026_09(): read {payload_len} bytes for frame {payload}")

                # Unmask payload if server set the mask bit
                if is_masked and payload:
                    payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

                # Handle control frames (Ping/Pong/Close) or accumulate data frames
                if opcode == 0x8:  # Connection Close
                    _LOGGER.info("ws_connect_2026_09(): Server sent close frame.")
                    break
                elif opcode == 0x9:  # Ping -> Respond with Pong (0xA)
                    pong_frame = bytes([0x8A, len(payload)]) + payload
                    self.ws_writer.write(pong_frame)
                    await self.ws_writer.drain()
                    continue
                elif opcode == 0xA:  # Pong
                    continue

                message_buffer.extend(payload)

                # If FIN bit is set, the full message has been received
                if is_fin:
                    await self.handle_buffer_2026_09(bytes(message_buffer))
                    message_buffer.clear()

        except asyncio.IncompleteReadError:
            _LOGGER.info("ws_connect_2026_09(): WebSocket connection closed cleanly by remote host.")
        except asyncio.CancelledError:
            _LOGGER.debug("ws_connect_2026_09(): WebSocket reader task cancelled.")
        except Exception as ex:
            _LOGGER.warning(f"ws_connect_2026_09(): Error parsing WebSocket stream: {type(ex).__name__}: {ex}")
        finally:
            self.ws_connected = False
            if self.ws_writer:
                self.ws_writer.close()
                await self.ws_writer.wait_closed()
                self.ws_writer = None
                self.ws_reader = None

    async def handle_buffer_2026_09(self, buffer):
        self._ws_LAST_UPDATE = time_module.time()
        new_data_arrived = False
        try:
            new_data_arrived = await self._ws_handle_binary_message(buffer)
        except Exception as e:
            _LOGGER.debug(f"ws_connect_2026_09(): Could not read {buffer} - caused {type(e).__name__} {e}")

        if new_data_arrived:
            await self.updated_tibber_nodes_if_needed()
            await self.updated_tibber_nodes_metrics_if_needed()
            self._ws_notify_for_new_data()

    def _ws_notify_for_new_data(self):
        if self._ws_debounced_update_task is not None and not self._ws_debounced_update_task.done():
            return
        else:
            self._ws_debounced_update_task = asyncio.create_task(self._ws_debounce_coordinator_update())

    async def _ws_debounce_coordinator_update(self):
        if self._coordinator is not None:
            elapsed = time_module.time() - self._ws_LAST_NEW_DATA_NOTIFY
            if elapsed < 1:
                sec_to_sleep = 1 - elapsed
                #_LOGGER.debug(f"_ws_debounce_coordinator_update(): sleeping for {sec_to_sleep} seconds before notifying for updated data")
                await asyncio.sleep(sec_to_sleep)

            # if _LOGGER.isEnabledFor(logging.DEBUG):
            #     _LOGGER.debug(f"_ws_debounce_coordinator_update(): {self.url_ws} received: {gen_log_list(self._obis_values)}")

            self._ws_LAST_NEW_DATA_NOTIFY = time_module.time()
            self._coordinator.async_set_updated_data({
                OBIS_DATA_KEY: self._obis_values,
                NODES_KEY: self._nodes_data,
                METRICS_KEY: self._metrics_data,
                INTERNAL: {INTERNAL_UPDATING: await self.is_datastream_alive()}
            })

    async def ws_close(self, ws):
        """Close the WebSocket connection cleanly."""
        _LOGGER.debug(f"ws_close(): called")
        self.ws_connected = False
        if ws is not None:
            try:
                await ws.close()
                _LOGGER.debug(f"ws_close(): connection closed successfully")
            except BaseException as e:
                _LOGGER.info(f"ws_close(): Error closing WebSocket connection: {type(e).__name__} - {e}")
            finally:
                ws = None
                self.ws_obj = None
        else:
            _LOGGER.debug(f"ws_close(): No active WebSocket connection to close (ws is None)")

        # we want to trigger the "ws-connection-state" update...
        if self._coordinator is not None:
            async_call_later(self._coordinator.hass, 5, self._coordinator.call_later_update_device_registry)

    async def ws_close_and_prepare_to_terminate(self):
        try:
            # a possibly scheduled coordinator update is not required any longer
            if self._ws_debounced_update_task is not None and not self._ws_debounced_update_task.done():
                self._ws_debounced_update_task.cancel()
            self._ws_debounced_update_task = None

            if self.ws_obj is not None:
                await self.ws_close(self.ws_obj)
                await asyncio.sleep(4)
                if not self.ws_connected and self.ws_obj is None:
                    _LOGGER.debug(f"ws_close_and_prepare_to_terminate(): completed! -- ALL iS FINE --")
                else:
                    _LOGGER.debug(f"ws_close_and_prepare_to_terminate(): completed, but ws_connected: {self.ws_connected} | ws_obj: {self.ws_obj}")

                # funny this code can close the websession... but this will bring HA into trouble,,,
                #await self.websession.connector.close()
                #self.websession.detach()
                #_LOGGER.debug(f"ws_close_and_prepare_to_terminate(): websession is detached!")

            if self.ws_reader is not None:
                # TODO MUST IMPLEMENT SOMETHING ?!
                pass

        except UnboundLocalError as is_unbound:
            _LOGGER.debug(f"ws_close_and_prepare_to_terminate(): skipping (since ws is unbound) {type(is_unbound).__name__} - {is_unbound}")
        except BaseException as e:
            _LOGGER.error(f"ws_close_and_prepare_to_terminate(): Error: {type(e).__name__} - {e}")

    def ws_check_last_update(self) -> bool:
        if self._ws_LAST_UPDATE + 50 > time_module.time():
            _LOGGER.debug(f"ws_check_last_update(): all good! [last update: {int(time_module.time()-self._ws_LAST_UPDATE)} sec ago]")
            return True
        else:
            _LOGGER.info(f"ws_check_last_update(): force reconnect...")
            return False