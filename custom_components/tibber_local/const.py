from dataclasses import dataclass
from typing import Final, Callable

from homeassistant.components.binary_sensor import BinarySensorEntityDescription

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfElectricPotential,
    UnitOfElectricCurrent,
    UnitOfFrequency,
    UnitOfEnergy,
    UnitOfPower,
    DEGREE,
    EntityCategory,
    UnitOfTemperature,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfTime,
    PERCENTAGE,
)

DOMAIN: Final = "tibber_local"
MANUFACTURE: Final = "Tibber"
DEFAULT_NAME: Final = "ltibber"
DEFAULT_HOST: Final = "tibber-bridge"
DEFAULT_PWD: Final = ""
DEFAULT_API_TOKEN: Final = ""
DEFAULT_USE_POLLING: Final = False
DEFAULT_WRITE_CONSOLE: Final = False
DEFAULT_SCAN_INTERVAL: Final = 10

CONFIG_VERSION: Final = 2
CONFIG_MINOR_VERSION: Final = 2

CONF_NODE_NUMBER: Final = "node_num"
CONF_BATTERY_TYPE: Final = "battery_type"
CONF_USE_POLLING: Final = "use_polling"
CONF_OBIS_CODES: Final = "obis_codes"
CONF_WRITE_CONSOLE: Final = "write_console"
CONF_IGNORE_READING_ERRORS: Final = "ignore_errors"
DEFAULT_NODE_NUMBER: Final = -1

MODE_UNKNOWN: Final = -1
MODE_0_AutoScanMode: Final = 0
MODE_1_IEC_62056_21: Final = 1
MODE_2_Logarex: Final = 2
MODE_3_SML_1_04: Final = 3
MODE_10_ImpressionsAmbient : Final= 10
MODE_11_ImpressionsIR: Final = 11
MODE_99_PLAINTEXT: Final = 99
#MODE_TIBBER_PARSER: Final = 9999

ENUM_MODES: Final = [
    MODE_0_AutoScanMode,
    MODE_1_IEC_62056_21,
    MODE_2_Logarex,
    MODE_3_SML_1_04,
    MODE_10_ImpressionsAmbient,
    MODE_11_ImpressionsIR,
    #MODE_TIBBER_PARSER,
]

ENUM_IMPLEMENTATIONS: Final = [MODE_3_SML_1_04, MODE_10_ImpressionsAmbient, MODE_99_PLAINTEXT]#, MODE_TIBBER_PARSER]

BRIDGE_LIGHT_KEY: Final = "bridge_led_key"
BRIDGE_WEBSERVER_KEY: Final = "bridge_webserver_key"

OBIS_DATA_KEY: Final = "obis_data"
METRICS_KEY: Final = "metrics"
NODES_KEY: Final = "nodes"
INTERNAL: Final = "internal"
INTERNAL_UPDATING: Final = "updating"

UNKNOWN_SERIAL: Final = "UNKNOWN_SERIAL"

DEFAULT_OBIS_CODES: Final = ["0100010800ff", "0100100700ff"]

OBIS_KEY_ALIASES: Final = {
    "0100100700ff": ["0100010700ff", "01000107ffff", "0100020700ff", "01000f0700ff"],
    "0100240700ff": ["0100150700ff", "01001507ffff", "0100160700ff", "0100230700ff"],
    "0100380700ff": ["0100290700ff", "01002907ffff", "01002a0700ff", "0100370700ff"],
    "01004c0700ff": ["01003d0700ff", "01003d07ffff", "01003e0700ff", "01004b0700ff"],
}

BATTERY_VOLTAGE_NODE_KEY: Final = "node_battery_voltage"

NODE_METRICS_CLASSIC: Final = "node_status"
HUB_METRICS_CLASSIC: Final = "hub_attachments"
NODE_METRIC_PREFIX: Final = "node_"
HUB_METRIC_PREFIX: Final = "hub_"

NODE_METRIC_MAP_CLASSIC: Final = {
    BATTERY_VOLTAGE_NODE_KEY: ["battery_voltage", "node_battery_voltage"],
    "node_temperature": ["temperature", "node_temperature"],
    "node_avg_rssi": ["avg_rssi", "node_avg_rssi"],
    "node_avg_lqi": ["avg_lqi", "node_avg_lqi"],
    "node_radio_tx_power": ["radio_tx_power"],
    "node_uptime_ms": ["node_uptime","node_uptime_ms"],
    "node_meter_msg_count_sent": ["meter_msg_count_sent"],
    "node_meter_pkg_count_sent": ["meter_pkg_count_sent"],
    "node_time_in_em0_ms": ["time_in_em0_ms"],
    "node_time_in_em1_ms": ["time_in_em1_ms"],
    "node_time_in_em2_ms": ["time_in_em2_ms"],
    "node_acmp_rx_autolevel_9600": ["acmp_rx_autolevel_9600"],
    "node_invalid_meter_readings_count": ["invalid_meter_readings_count"],
}

NODE_METRICS_2026_09: Final = "node"
IR_METRICS_2026_09: Final = "ir"
HUB_METRICS_2026_09: Final = "hub"

BATTERY_LEVEL_ESTIMATED: Final = "battery_estimated"
BATTERY_TYPE_ALKALINE: Final = "alkaline_aa"
BATTERY_TYPE_LITHIUM: Final = "lithium_aa"
BATTERY_TYPE_NIMH: Final = "nimh_aa"
DEFAULT_BATTERY_TYPE: Final = BATTERY_TYPE_ALKALINE
ENUM_BATTERY_TYPES: Final = [
    BATTERY_TYPE_ALKALINE,
    BATTERY_TYPE_LITHIUM,
    BATTERY_TYPE_NIMH,
]

# PURLY GUESSED VALUES!! (kept as default Alkaline AA reference)
BATTERY_MAX_VOLTS: Final = 3.2
BATTERY_MIN_VOLTS: Final = 2.4

BATTERY_LOW_THRESHOLD: Final = 2.5         # min voltage...
BATTERY_LOW_TIMEOUT: Final = 2 * 60 * 60   # 2 hours - we will not notify again if the battery is still low and the timer is running
EVENT_BATTERY_LOW: Final = "tibber_local_battery_low"

BATTERY_PROFILE_KEY_CURVE: Final = "curve"
BATTERY_PROFILE_KEY_LOW_THRESHOLD: Final = "low_threshold"

# Piecewise-linear discharge curves (pack voltage -> %) and low-battery thresholds per chemistry
BATTERY_PROFILES: Final = {
    BATTERY_TYPE_ALKALINE: {
        BATTERY_PROFILE_KEY_CURVE: ((3.2, 100), (2.4, 0)),
        BATTERY_PROFILE_KEY_LOW_THRESHOLD: 2.5,
    },
    BATTERY_TYPE_LITHIUM: {
        BATTERY_PROFILE_KEY_CURVE: ((3.496, 100), (3.400, 20), (3.280, 8), (3.160, 0)),
        BATTERY_PROFILE_KEY_LOW_THRESHOLD: 3.28,
    },
    BATTERY_TYPE_NIMH: {
        BATTERY_PROFILE_KEY_CURVE: ((2.70, 100), (2.50, 80), (2.35, 20), (2.10, 0)),
        BATTERY_PROFILE_KEY_LOW_THRESHOLD: 2.20,
    },
}

# the content of the classic metrics node
# "hub_attachments": {
#     "signature": 12,
#     "meter_pkg_count_recv": 132,
#     "meter_reading_count_recv": 96,
#     "meter_corrupt_reading_count_recv": 4,
#     "compression_error_readings_count": 4,
#     "node_version": "1235-57a088d2"
# }
# the content of the new FW metrics node
# "hub": {
#     "meter_pkg_count_received": 5763,
#     "meter_msg_count_received": 1798,
#     "meter_pkg_count_received_delta": 309,
#     "meter_msg_count_received_delta": 95,
#     "meter_corrupt_reading_count_received_delta": 0
# }
# mapping from the classic 'hub_attachments' keys to the new 'hub' keys
CLASSIC_HUB_METRIC_MAP: Final = {
    "meter_pkg_count_recv":             "meter_pkg_count_received",
    "meter_reading_count_recv":         "meter_msg_count_received",
    "meter_corrupt_reading_count_recv": "meter_corrupt_reading_count_received_delta",
#    "compression_error_readings_count": "",
}

CONSOLE_PARAM_BRIGHT: Final         = 18 # led_bright: inverse divisor, 1 = brightest, 8 = default, 255 = darkest
CONSOLE_PARAM_COLOR: Final          = 31 # bespoke_led_color: "r,g,b"
CONSOLE_PARAM_USECUSTOMCOLOR: Final = 32 # led_color_ondemand: TRUE = bespoke color, FALSE = firmware status color

CONSOLE_PARAM_WEBSERVER: Final      = 39 # webserver_force_enable
# the console client refuses every other parameter (so secrets like certificates/keys are never read)
CONSOLE_ALLOWED_PARAMS: Final = {CONSOLE_PARAM_BRIGHT, CONSOLE_PARAM_COLOR, CONSOLE_PARAM_USECUSTOMCOLOR, CONSOLE_PARAM_WEBSERVER}
CONSOLE_STORE_DELAY_SECONDS: Final = 30 # 120 # debounce 'param_store' (flash write) after LED changes

# app_params:
# ---------------------------------------------------
# 51 mqtt_watchdog_timeout_s               : 43200
# 96 ota_enable_mods                       : true (Enable OTA for loadable modules named in the manifest)

# iot_hub_events_params:
# ---------------------------------------------------
# 46 enable_hub_events                     : true

# bridge_led_params:
# ---------------------------------------------------
# 18 led_bright                            : 8
# 31 bespoke_led_color                     : '0,255,255' 9 bytes.
# 32 led_color_ondemand                    : false

# efr_params:
# ---------------------------------------------------
# 16 ota_enable_hub                        : true (Enable OTA for efr32 hub chip.)
# 17 ota_enable_node                       : true (Enable OTA for efr32 node chips.)
# 19 warp_log_forward_log_tag              : false (Treat node remote log tags as local log tags)
# 20 wire_log_forward_log_tag              : false (Treat hub remote log tags as local log tags)
# 28 efr_watchdog_timeout_s                : 60 (Timeout for EFR32 hub watchdog to trigger.)
# 29 ota_enable_node_auto_distribute       : true (Automatically distribute new OTA to all nodes.)
# 35 node_timeout_ms                       : 120000 (Timeout for node to respond before is going to be set to offline.)
# 79 efr_enable_channel_migration          : true (Enable channel migration on EFR32 hub.)
# 80 efr_clamp_pf_error_bits_ignore        : 16 (Ignore specific clamp error bits related to power factor validation. (bitmask of METER_CLAMP_ERROR_BIT_* bits))
# 81 mains_adc_history_size                : 0 (Depth of the mains-sense ADC history ring. 0 disables mains ADC storage. Resized at runtime.)

# ota_coordinator_params:
# ---------------------------------------------------
# 13 ota_poll_int_ms                       : 3600000 (Poll interval for checking for new firmware updates from server)
# 14 ota_enable                            : true (Enable OTA updates polling)
# 24 update_url                            : 'https://tibber-xxxxxxxxxxx.amazonaws.com' truncated 88 bytes. (URL to fetch firmware updates from)
# 30 ota_update_int_ms                     : 60000 (Interval for re/trying to update firmware)
# 15 ota_enable_esp32                      : true (Enable OTA for main esp32 chip)
# 45 esp32_ota_req_kb                      : 0 (Partial HTTP download chunk size in KB (0 = disabled))

# pairing_params:
# ---------------------------------------------------
# 3  ap_force                              : false
# 4  power_cycles                          : 0

# webserver_params:
# ---------------------------------------------------
# 33 webserver_password                    : '********' (Password for local webserver)
# 39 webserver_force_enable                : true (Force enable webserver, outside of service mode)
# 53 webserver_keep_alive_enable           : true (Enable keep alive for webserver)

# webapp_params:
# ---------------------------------------------------
# 21 ota_enable_hub_web                    : true (Enable OTA updates for the webapp)

# iot_metrics_params:
# ---------------------------------------------------
# 34 send_metrics_time_period              : 120000000

# cli_params:
# ---------------------------------------------------
# 50 smart_cli_mode                        : false (Enable smart CLI mode for terminal (Up/Down arrow for history, Tab for completion))

# log_syslog_params:
# ---------------------------------------------------
# 52 syslog_server                       * : 'xxx.xxx.xxx.xxx:5514' 18 bytes. (Syslog server address:port. Empty to disable.)

# power_on_params:
# ---------------------------------------------------
# 36 factory_reset_charge_upper            : 65535
# 37 factory_reset_charge_lower            : 500

# network_params:
# ---------------------------------------------------
# 1  ssid                                * : 'xxxxxxxxxxxxxxx' y bytes.
# 2  psk                                 * : '********'
# 22 hostname                              : 'Bridgee2aa2c40' 14 bytes.
# 25 ap_ssid                               : 'Tibber Bridge' 13 bytes.
# 26 ap_password                           : 'xxxx-xxxx' 9 bytes.
# 27 ap_channel                            : 6

# mqtt_params:
# ---------------------------------------------------
# 5  ca_cert                             * : '\n-----BEGIN CERTIFICATE-----\nMII...' truncated 1733 bytes.
# 6  certificate                         * : '-----BEGIN CERTIFICATE-----\nMII...' truncated 1220 bytes.
# 7  private_key                         * : '********'
# 8  mqtt_url                            * : 'xxxxxxxxxxxxxxxxxxxxxx.amazonaws.com' 42 bytes.
# 9  mqtt_topic                          * : '$aws/rules/ingest_tibber_bridge_data/tibber-bridge' truncated 91 bytes.
# 10 mqtt_topic_sub                      * : 'tibber-bridge/XXXXXXXXXXXXXXXXXXXXXX' truncated 54 bytes.
# 11 mqtt_port                             : '' 0 bytes.
# 12 mqtt_valid                          * : true
# 42 mqtt_client_id                        : 'xxxxxxxxxxxx' 12 bytes.
# 78 unpair_detect_threshold               : 10


@dataclass(frozen=True)
class SensorTag:
    key: str
    section: str
    divide_by_1000: bool = False
    aliases: list[str] | None = None
    #should_add: Callable | None = None

@dataclass(frozen=True)
class ExtSensorEntityDescription(SensorEntityDescription):
    tag: SensorTag | None = None

    @classmethod
    def from_tag(cls, tag: SensorTag, **kwargs):
        return cls(key=f"{tag.key}_in_k" if tag.divide_by_1000 else tag.key, tag=tag, **kwargs)

@dataclass(frozen=True)
class ExtBinarySensorEntityDescription(BinarySensorEntityDescription):
    tag: SensorTag | None = None
    icon_off: str | None = None

    @classmethod
    def from_tag(cls, tag: SensorTag, **kwargs):
        return cls(key=f"{tag.key}_in_k" if tag.divide_by_1000 else tag.key, tag=tag, **kwargs)


SENSOR_TYPES = [

    # Zählerstand Total
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010800ff", section=OBIS_DATA_KEY),
        name="Import total",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    # Zählerstand Tarif 1
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010801ff", section=OBIS_DATA_KEY),
        name="Import tariff 1",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    # Zählerstand Tarif 2
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010802ff", section=OBIS_DATA_KEY),
        name="Import tariff 2",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    # Zählerstand Tarif 3
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010803ff", section=OBIS_DATA_KEY),
        name="Import tariff 3",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    # Zählerstand Tarif 4
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010804ff", section=OBIS_DATA_KEY),
        name="Import tariff 4",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    # Wirkenergie Total
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020800ff", section=OBIS_DATA_KEY),
        name="Export total",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020801ff", section=OBIS_DATA_KEY),
        name="Export tariff 1",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020802ff", section=OBIS_DATA_KEY),
        name="Export tariff 2",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020803ff", section=OBIS_DATA_KEY),
        name="Export tariff 3",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020804ff", section=OBIS_DATA_KEY),
        name="Export tariff 4",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010800ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Import total (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010801ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Import tariff 1 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010802ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Import tariff 2 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010803ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Import tariff 3 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100010804ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Import tariff 4 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-import-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020800ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Export total (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020801ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Export tariff 1 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020802ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Export tariff 2 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020803ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Export tariff 3 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100020804ff", section=OBIS_DATA_KEY, divide_by_1000=True),
        name="Export tariff 4 (kWh)",
        suggested_display_precision=5,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        icon="mdi:home-export-outline",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
    ),
    # aktuelle Wirkleistung
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(
            key="0100100700ff",
            section=OBIS_DATA_KEY,
            aliases=OBIS_KEY_ALIASES.get("0100100700ff"),
        ),
        name="Power (actual)",
        native_unit_of_measurement=UnitOfPower.WATT,
        icon="mdi:meter-electric",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Wirkleistung L1
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(
            key="0100240700ff",
            section=OBIS_DATA_KEY,
            aliases=OBIS_KEY_ALIASES.get("0100240700ff"),
        ),
        name="Power L1",
        native_unit_of_measurement=UnitOfPower.WATT,
        icon="mdi:meter-electric",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Wirkleistung L2
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(
            key="0100380700ff",
            section=OBIS_DATA_KEY,
            aliases=OBIS_KEY_ALIASES.get("0100380700ff"),
        ),
        name="Power L2",
        native_unit_of_measurement=UnitOfPower.WATT,
        icon="mdi:meter-electric",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Wirkleistung L3
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(
            key="01004c0700ff",
            section=OBIS_DATA_KEY,
            aliases=OBIS_KEY_ALIASES.get("01004c0700ff"),
        ),
        name="Power L3",
        native_unit_of_measurement=UnitOfPower.WATT,
        icon="mdi:meter-electric",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),

    # Spannung L1
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100200700ff", section=OBIS_DATA_KEY),
        name="Potential L1",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        icon="mdi:lightning-bolt",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Spannung L2
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100340700ff", section=OBIS_DATA_KEY),
        name="Potential L2",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        icon="mdi:lightning-bolt",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Spannung L3
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100480700ff", section=OBIS_DATA_KEY),
        name="Potential L3",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        icon="mdi:lightning-bolt",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),

    # Strom L1
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="01001f0700ff", section=OBIS_DATA_KEY),
        name="Current L1",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        icon="mdi:current-ac",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Strom L2
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100330700ff", section=OBIS_DATA_KEY),
        name="Current L2",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        icon="mdi:current-ac",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Strom L3
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100470700ff", section=OBIS_DATA_KEY),
        name="Current L3",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        icon="mdi:current-ac",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
    ),

    # Netz Frequenz
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="01000e0700ff", section=OBIS_DATA_KEY),
        name="Net frequency",
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        icon="mdi:sine-wave",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
    ),

    # Phasenabweichung Spannungen L1/L2
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100510701ff", section=OBIS_DATA_KEY),
        name="Potential Phase deviation L1/L2",
        suggested_display_precision=1,
        native_unit_of_measurement=DEGREE,
        icon="mdi:sine-wave",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Phasenabweichung Spannungen L1/L3
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100510702ff", section=OBIS_DATA_KEY),
        name="Potential Phase deviation L1/L3",
        suggested_display_precision=1,
        native_unit_of_measurement=DEGREE,
        icon="mdi:sine-wave",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),

    # Phasenabweichung Strom/Spannung L1
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="0100510704ff", section=OBIS_DATA_KEY),
        name="Current/Potential L1 Phase deviation",
        suggested_display_precision=1,
        native_unit_of_measurement=DEGREE,
        icon="mdi:sine-wave",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Phasenabweichung Strom/Spannung L2
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="010051070fff", section=OBIS_DATA_KEY),
        name="Current/Potential L2 Phase deviation",
        suggested_display_precision=1,
        native_unit_of_measurement=DEGREE,
        icon="mdi:sine-wave",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Phasenabweichung Strom/Spannung L3
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="010051071aff", section=OBIS_DATA_KEY),
        name="Current/Potential L3 Phase deviation",
        suggested_display_precision=1,
        native_unit_of_measurement=DEGREE,
        icon="mdi:sine-wave",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
    ),

    # node-status data
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key=BATTERY_VOLTAGE_NODE_KEY, section=METRICS_KEY),
        name=BATTERY_VOLTAGE_NODE_KEY,
        suggested_display_precision=3,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        icon="mdi:battery",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_temperature", section=METRICS_KEY),
        name="node_temperature",
        suggested_display_precision=2,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        icon="mdi:thermometer",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_avg_rssi", section=METRICS_KEY),
        name="node_avg_rssi",
        suggested_display_precision=3,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        icon="mdi:wifi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_avg_lqi", section=METRICS_KEY),
        name="node_avg_lqi",
        suggested_display_precision=3,
        icon="mdi:wifi-strength-4",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_radio_tx_power", section=METRICS_KEY),
        name="node_radio_tx_power",
        suggested_display_precision=3,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        icon="mdi:lightning-bolt-circle",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_uptime_ms", section=METRICS_KEY),
        name="node_uptime_ms",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_meter_msg_count_sent", section=METRICS_KEY),
        name="node_meter_msg_count_sent",
        suggested_display_precision=0,
        icon="mdi:counter",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_meter_pkg_count_sent", section=METRICS_KEY),
        name="node_meter_pkg_count_sent",
        suggested_display_precision=0,
        icon="mdi:counter",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_time_in_em0_ms", section=METRICS_KEY),
        name="node_time_in_em0_ms",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_time_in_em1_ms", section=METRICS_KEY),
        name="node_time_in_em1_ms",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_time_in_em2_ms", section=METRICS_KEY),
        name="node_time_in_em2_ms",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_acmp_rx_autolevel_9600", section=METRICS_KEY),
        name="node_acmp_rx_autolevel_9600",
        suggested_display_precision=3,
        icon="mdi:sine-wave",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="node_invalid_meter_readings_count", section=METRICS_KEY),
        name="node_invalid_meter_readings_count",
        suggested_display_precision=0,
        icon="mdi:counter",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="hub_meter_pkg_count_recv", section=METRICS_KEY),
        name="hub_meter_pkg_count_recv",
        suggested_display_precision=0,
        icon="mdi:counter",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="hub_meter_reading_count_recv", section=METRICS_KEY),
        name="hub_meter_reading_count_recv",
        suggested_display_precision=0,
        icon="mdi:counter",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="hub_meter_corrupt_reading_count_recv", section=METRICS_KEY),
        name="hub_meter_corrupt_reading_count_recv",
        suggested_display_precision=0,
        icon="mdi:counter",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="hub_compression_error_readings_count", section=METRICS_KEY),
        name="hub_compression_error_readings_count",
        suggested_display_precision=0,
        icon="mdi:counter",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),

    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key=BATTERY_LEVEL_ESTIMATED, section=METRICS_KEY),
        name="estimated_battery",
        suggested_display_precision=0,
        icon="mdi:battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="last_seen_ms", section=NODES_KEY),
        name="last_seen_ms",
        suggested_display_precision=0,
        icon="mdi:clock-check-outline",
        device_class=None,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="last_data_ms", section=NODES_KEY),
        name="last_data_ms",
        suggested_display_precision=0,
        icon="mdi:database-check-outline",
        device_class=None,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="average_rssi", section=NODES_KEY),
        name="average_rssi",
        suggested_display_precision=0,
        icon="mdi:signal-variant",
        device_class=None,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="pdr", section=NODES_KEY),
        name="pdr",
        suggested_display_precision=0,
        icon="mdi:signal",
        device_class=None,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False
    ),
    ExtSensorEntityDescription.from_tag(
        tag=SensorTag(key="lqi", section=NODES_KEY),
        name="lqi",
        suggested_display_precision=0,
        icon="mdi:broadcast",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False
    ),
]

BINARY_SENSOR_TYPES = [
    ExtBinarySensorEntityDescription.from_tag(
        tag=SensorTag(key="available", section=NODES_KEY),
        name="available",
        icon="mdi:lan-connect",
        icon_off="mdi:lan-disconnect",
        entity_category=EntityCategory.DIAGNOSTIC
    ),
    ExtBinarySensorEntityDescription.from_tag(
        tag=SensorTag(key=INTERNAL_UPDATING, section=INTERNAL),
        name=INTERNAL_UPDATING,
        icon="mdi:check-circle-outline",
        icon_off="mdi:alert-circle-outline",
        entity_category=EntityCategory.DIAGNOSTIC
    ),
]
