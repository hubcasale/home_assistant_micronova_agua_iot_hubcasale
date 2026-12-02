"""Registers that local transports can read but cloud register maps lack.

The cloud register map of a stove only lists the registers the vendor app
uses. Some stoves expose more useful values in RAM, such as the state of the
pellet level sensor. The local transports (MQTT and Bluetooth) read the
offsets listed in the register map, so adding a register to the map is enough
to read it. Cloud reads use a server defined buffer and never return these
offsets, so the overrides are only applied by the local transports.

Overrides are keyed by the id of the cloud register map and are only added
when the map does not already define the register.
"""

from __future__ import annotations

import copy
from typing import Any

REGISTER_OVERRIDES: dict[str, dict[str, dict[str, Any]]] = {
    # Bronpi "BRONPI PLUS RADIO" (tested on a Neva insert with a Navel 2.0
    # module). RAM offset 159 holds the capacitive pellet level sensor state:
    # around 220 while pellets cover the sensor, 8 once the level drops below
    # it. The remote then shows "DEPOSITO VAZIO" ("tank empty") while the
    # stove keeps burning the reserve.
    "B89772DB-3E76-4A4F-B03C-A1626EA1B49E": {
        "ris_pellet_ris_get": {
            "reg_key": "ris_pellet_ris_get",
            "reg_type": "GET",
            "offset": 159,
            "mask": 255,
            "formula": "IF(#<37,1,0)",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 255,
        },
    },
    # Nobis Polygon (Navel 2.0 module, map B2C8...). EEPROM byte 33130 holds the
    # season chosen on the stove display: 1 = summer, 0 = winter. Found by
    # reading the EEPROM over Bluetooth in summer, winter and summer again: it
    # is the only byte that follows the season (the three-way valve register
    # follows it too, but it is only an effect). Writable only through the Season select.
    "B2C86BA3-3747-4E71-A1F5-10D1D6390788": {
        "season_get": {
            "reg_key": "season_get",
            "reg_type": "GET",
            "offset": 33130,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 1,
            # Lowercase slugs on purpose: Home Assistant translates the state of
            # an enum sensor / select through entity.<platform>.season.state.<slug>.
            "enc_val": [
                {"value": 1, "lang": "ENG", "description": "summer"},
                {"value": 0, "lang": "ENG", "description": "winter"},
                {"value": 1, "lang": "ITA", "description": "summer"},
                {"value": 0, "lang": "ITA", "description": "winter"},
            ],
        },
        # The same byte as a writable register (the Season select). Writing
        # goes through the EEPROM write budget like every other offset >= 32768.
        "season_set": {
            "reg_key": "season_set",
            "reg_type": "SET",
            "offset": 33130,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 1,
            # Lowercase slugs on purpose: Home Assistant translates the state of
            # an enum sensor / select through entity.<platform>.season.state.<slug>.
            "enc_val": [
                {"value": 1, "lang": "ENG", "description": "summer"},
                {"value": 0, "lang": "ENG", "description": "winter"},
                {"value": 1, "lang": "ITA", "description": "summer"},
                {"value": 0, "lang": "ITA", "description": "winter"},
            ],
        },
        # Restart delta of the technical water storage (installer parameter
        # PRT 87 "Delta acc. h2o tecnica"): with scheme 03 the stove leaves
        # ECO STOP when the top puffer probe (PUF.H) drops this many degrees
        # below the puffer setpoint. The installer parameters PRT 79..88 are
        # EEPROM bytes 32908 + 2 * (n - 79), checked against the display (PRT
        # 82..88 = 65, 10, 5, 60, 5, 10, 45) and against changes made on it
        # (PRT 87 10 -> 15, PRT 88 45 -> 40). Byte 33154, read here before, is
        # the Comfort Clima restart delta, which scheme 03 ignores. The writable
        # twin is puffer_restart_delta_set below.
        "puffer_restart_delta_get": {
            "reg_key": "puffer_restart_delta_get",
            "reg_type": "GET",
            "offset": 32924,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 255,
        },
        # Low threshold of the technical water storage (installer parameter
        # PRT 88 "Pedesoglia h2o tecnica"): with scheme 03 the stove also
        # leaves ECO STOP when the bottom puffer probe (PUF.L) drops to this
        # temperature, whatever the setpoint. EEPROM byte 32926 (writable twin:
        # puffer_low_threshold_set below).
        "puffer_low_threshold_get": {
            "reg_key": "puffer_low_threshold_get",
            "reg_type": "GET",
            "offset": 32926,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 255,
        },
        # The same three installer parameters as writable numbers, for the
        # Home Hubcasale preferences: PRT 86 «Delta acc. h2o sani» (restart
        # when S. BOILER drops this much below the boiler setpoint), PRT 87 and
        # PRT 88 above. The limits are the ones of these numbers, not of the
        # display (a value the display refuses is silently ignored by the
        # stove, as 25 for the Comfort delta). Every write is an EEPROM write
        # and goes through the daily EEPROM write budget.
        "dhw_restart_delta_set": {
            "reg_key": "dhw_restart_delta_set",
            "reg_type": "SET",
            "offset": 32922,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 2,
            "set_max": 15,
        },
        "puffer_restart_delta_set": {
            "reg_key": "puffer_restart_delta_set",
            "reg_type": "SET",
            "offset": 32924,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 5,
            "set_max": 20,
        },
        "puffer_low_threshold_set": {
            "reg_key": "puffer_low_threshold_set",
            "reg_type": "SET",
            "offset": 32926,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 30,
            "set_max": 55,
        },
        # Alarm reset (the "Reset Alarm" button). The Nobis map has no reset
        # register. On other Micronova maps (for example Jolly Mec) the reset is
        # a write of 0 to the offset of the stove state, enabled only while the
        # state is "alarm" or "alarm memory". The Nobis state is RAM offset 8,
        # with 10 = ALLARME and 11 = MEM.ALM (the values of alarms_enable).
        "allarm_reset_get": {
            "reg_key": "allarm_reset_get",
            "reg_type": "GET",
            "offset": 8,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 11,
        },
        "allarm_reset_enable": {
            "reg_key": "allarm_reset_enable",
            "reg_type": "ENABLE",
            "offset": 8,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 11,
            "enable_val": [{"value": 10}, {"value": 11}],
        },
        "allarm_reset_set": {
            "reg_key": "allarm_reset_set",
            "reg_type": "SET",
            "offset": 8,
            "mask": 255,
            "formula": "#",
            "formula_inverse": "#",
            "is_hex": False,
            "is_word": False,
            "set_min": 0,
            "set_max": 11,
        },
    },
}


def override_offsets(id_registers_map: Any) -> list[int]:
    """Offsets of the overrides of a map, to read apart from the stove buffers.

    The Bluetooth buffers only hold the offsets of the vendor app, so the
    override offsets they do not contain are read with an explicit request.
    """
    overrides = REGISTER_OVERRIDES.get(str(id_registers_map).upper(), {})
    return sorted({int(register["offset"]) for register in overrides.values()})


def apply_register_overrides(
    id_registers_map: Any, register_map: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Return the register map with the overrides for its map id added.

    Registers already present in the map are never replaced.
    """
    overrides = REGISTER_OVERRIDES.get(str(id_registers_map).upper())
    if not overrides or register_map is None:
        return register_map

    merged = dict(register_map)
    for key, register in overrides.items():
        if key not in merged:
            merged[key] = copy.deepcopy(register)
    return merged
