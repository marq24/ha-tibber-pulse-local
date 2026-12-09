"""Workaround for the DZG firmware bug in the active power value (OBIS 1-0:16.7.0*255).

Some DZG meters (e.g. DVS74/DWS74) encode positive active power with 1-3 data bytes, but mark the
value as *signed* integer (SML type 0x5N) - without the leading 0x00 byte that would be required.
So once the highest bit is set, every standard compliant SML parser (incl. smllib) reads a negative
value, e.g. 'ae fe' -> -207.38 W instead of 447.98 W (scaler -2).

Real negative values (feed-in) are always sent with 4 data bytes (e.g. '55 ff fe 13 93'), so they
are not touched by this workaround.

The same approach is used by libsml (https://github.com/jmberg/libsml/commit/81c4026) and was
described for smllib in https://github.com/spacemanspiff2007/SmlLib/issues/3. Since smllib does
not keep the length of the decoded integer, the value is re-read from the raw frame bytes.
The workaround is only applied when the meter identifies itself as DZG (serial number 1-0:96.1.0*255
starts with 0a 01 'D' 'Z' 'G' 00).
"""
from typing import Optional

from smllib.sml_frame import SmlFrame

OBIS_SERIAL_BYTES = bytes.fromhex("77070100600100ff")
OBIS_ACTIVE_POWER_BYTES = bytes.fromhex("77070100100700ff")
OBIS_ACTIVE_POWER = "0100100700ff"
DZG_SERIAL_START = bytes.fromhex("0a01445a4700")


def is_dzg_meter(frame: SmlFrame) -> bool:
    buf = bytes(frame.bytes)
    pos = buf.find(OBIS_SERIAL_BYTES)
    return pos >= 0 and DZG_SERIAL_START in buf[pos:pos + 40]


def _skip_field(frame: SmlFrame, pos: int) -> int:
    """Return the position after the field at 'pos' - lists (like valTime: 72 62 01 62 00) incl. their content."""
    snippet = frame.get_value(pos)
    pos = frame.next_pos
    if isinstance(snippet.value, list):
        for _ in snippet.value:
            pos = _skip_field(frame, pos)
    return pos


def get_dzg_active_power_raw_value(frame: SmlFrame) -> Optional[int]:
    """Return the corrected (unscaled) active power value - or None when there is nothing to correct."""
    if not is_dzg_meter(frame):
        return None

    pos = bytes(frame.bytes).find(OBIS_ACTIVE_POWER_BYTES)
    if pos < 0:
        return None

    # SML_ListEntry: objName, status, valTime, unit, scaler, value, valueSignature
    pos = pos + 1
    for _ in range(5):
        pos = _skip_field(frame, pos)

    raw = bytes(frame.get_value(pos).msg)
    type_length, data = raw[0], raw[1:]
    if type_length & 0xF0 == 0x50 and 1 <= len(data) <= 3 and data[0] & 0x80:
        return int.from_bytes(data, byteorder="big", signed=False)
    return None
