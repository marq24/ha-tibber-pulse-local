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
DEFAULT_USE_POLLING: Final = False
DEFAULT_SCAN_INTERVAL: Final = 10

CONFIG_VERSION: Final = 2
CONFIG_MINOR_VERSION: Final = 2

CONF_NODE_NUMBER: Final = "node_num"
CONF_USE_POLLING: Final = "use_polling"
CONF_OBIS_CODES: Final = "obis_codes"
CONF_IGNORE_READING_ERRORS: Final = "ignore_errors"
DEFAULT_NODE_NUMBER: Final = 1

MODE_UNKNOWN: Final = -1
MODE_0_AutoScanMode: Final = 0
MODE_1_IEC_62056_21: Final = 1
MODE_2_Logarex: Final = 2
MODE_3_SML_1_04: Final = 3
MODE_10_ImpressionsAmbient : Final= 10
MODE_11_ImpressionsIR: Final = 11
MODE_99_PLAINTEXT: Final = 99
ENUM_MODES: Final = [
    MODE_0_AutoScanMode,
    MODE_1_IEC_62056_21,
    MODE_2_Logarex,
    MODE_3_SML_1_04,
    MODE_10_ImpressionsAmbient,
    MODE_11_ImpressionsIR
]

ENUM_IMPLEMENTATIONS: Final = [MODE_3_SML_1_04, MODE_10_ImpressionsAmbient, MODE_99_PLAINTEXT]

OBIS_DATA_KEY: Final = "obis_data"
METRICS_KEY: Final = "metrics"
NODES_KEY: Final = "nodes"
INTERNAL: Final = "internal"
INTERNAL_UPDATING: Final = "updating"

# Bridge LED (set via the undocumented bridge console 'POST /console.json'). The LED parameters
# only have a visible effect while the bridge has an active MQTT (cloud) connection - without one
# the firmware shows its offline animation.
LED_PARAM_BRIGHT: Final = 18        # led_bright: inverse divisor, 1 = brightest, 8 = default, 255 = darkest
LED_PARAM_COLOR: Final = 31         # bespoke_led_color: "r,g,b"
LED_PARAM_ONDEMAND: Final = 32      # led_color_ondemand: TRUE = bespoke color, FALSE = firmware status color
# the console client refuses every other parameter (so secrets like certificates/keys are never read)
CONSOLE_ALLOWED_PARAMS: Final = {LED_PARAM_BRIGHT, LED_PARAM_COLOR, LED_PARAM_ONDEMAND}
LED_STORE_DELAY_SECONDS: Final = 30 # debounce 'param_store' (flash write) after LED changes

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
# PURLY GUESSED VALUES!!
BATTERY_MAX_VOLTS: Final = 3.2
BATTERY_MIN_VOLTS: Final = 2.4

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
