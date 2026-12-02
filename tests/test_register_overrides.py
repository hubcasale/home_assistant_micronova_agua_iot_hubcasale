"""Test the register overrides applied by the local transports."""

from tests.helpers import load_component_module

overrides_module = load_component_module("register_overrides")
apply_register_overrides = overrides_module.apply_register_overrides

BRONPI_MAP_ID = "B89772DB-3E76-4A4F-B03C-A1626EA1B49E"


class TestApplyRegisterOverrides:
    def test_adds_pellet_sensor_for_bronpi_map(self):
        register_map = {"status_get": {"offset": 33}}

        result = apply_register_overrides(BRONPI_MAP_ID, register_map)

        assert result["status_get"] == {"offset": 33}
        assert result["ris_pellet_ris_get"]["offset"] == 159
        assert result["ris_pellet_ris_get"]["formula"] == "IF(#<37,1,0)"

    def test_map_id_match_is_case_insensitive(self):
        result = apply_register_overrides(BRONPI_MAP_ID.lower(), {})

        assert "ris_pellet_ris_get" in result

    def test_does_not_modify_input_map(self):
        register_map = {"status_get": {"offset": 33}}

        apply_register_overrides(BRONPI_MAP_ID, register_map)

        assert register_map == {"status_get": {"offset": 33}}

    def test_keeps_register_already_in_map(self):
        existing = {"offset": 42, "formula": "#"}
        register_map = {"ris_pellet_ris_get": existing}

        result = apply_register_overrides(BRONPI_MAP_ID, register_map)

        assert result["ris_pellet_ris_get"] is existing

    def test_other_map_is_unchanged(self):
        register_map = {"status_get": {"offset": 33}}

        assert apply_register_overrides(5, register_map) is register_map

    def test_missing_map_is_unchanged(self):
        assert apply_register_overrides(BRONPI_MAP_ID, None) is None

    def test_returned_registers_are_copies(self):
        first = apply_register_overrides(BRONPI_MAP_ID, {})
        first["ris_pellet_ris_get"]["offset"] = 1

        second = apply_register_overrides(BRONPI_MAP_ID, {})

        assert second["ris_pellet_ris_get"]["offset"] == 159


NOBIS_MAP_ID = "B2C86BA3-3747-4E71-A1F5-10D1D6390788"


class TestSeasonRegister:
    def test_adds_season_register_for_nobis_map(self):
        result = apply_register_overrides(NOBIS_MAP_ID, {"status_get": {"offset": 33}})

        season = result["season_get"]
        assert season["offset"] == 33130
        assert season["mask"] == 255
        assert {
            (e["lang"], e["value"]): e["description"] for e in season["enc_val"]
        } == {
            ("ENG", 1): "summer",
            ("ENG", 0): "winter",
            ("ITA", 1): "summer",
            ("ITA", 0): "winter",
        }

    def test_override_offsets_lists_the_extra_offsets(self):
        assert overrides_module.override_offsets(NOBIS_MAP_ID.lower()) == [
            8,
            32922,
            32924,
            32926,
            33130,
        ]
        assert overrides_module.override_offsets("unknown") == []

    def test_season_value_description(self, devices_from_fixtures):
        device = devices_from_fixtures["go_heat"]
        register_map = apply_register_overrides(NOBIS_MAP_ID, {})
        device._Device__register_map_dict = register_map
        device.apply_raw_data({33130: 1})
        assert device.get_register_value_description("season_get", "ENG") == "summer"
        device.apply_raw_data({33130: 0})
        assert device.get_register_value_description("season_get", "ITA") == "winter"

    def test_season_set_is_a_writable_register_on_the_same_offset(self):
        result = apply_register_overrides(NOBIS_MAP_ID, {})

        assert result["season_set"]["reg_type"] == "SET"
        assert result["season_set"]["offset"] == result["season_get"]["offset"]
        assert (result["season_set"]["set_min"], result["season_set"]["set_max"]) == (
            0,
            1,
        )


class TestAlarmResetRegister:
    def test_reset_writes_the_state_offset(self):
        result = apply_register_overrides(NOBIS_MAP_ID, {})

        assert result["allarm_reset_set"]["reg_type"] == "SET"
        assert result["allarm_reset_set"]["offset"] == 8
        assert result["allarm_reset_enable"]["reg_type"] == "ENABLE"
        assert [e["value"] for e in result["allarm_reset_enable"]["enable_val"]] == [
            10,
            11,
        ]

    def test_reset_is_enabled_only_in_alarm_states(self, devices_from_fixtures):
        device = devices_from_fixtures["go_heat"]
        device._Device__register_map_dict = apply_register_overrides(NOBIS_MAP_ID, {})
        for state, enabled in (
            (11, True),
            (10, True),
            (0, False),
            (5, False),
            (7, False),
        ):
            device.apply_raw_data({8: state})
            assert device.get_register_enabled("allarm_reset_set") is enabled
            assert device.get_register_value("allarm_reset_set") == state


class TestRestartDeltaRegister:
    def test_adds_read_only_restart_delta_for_nobis_map(self):
        result = apply_register_overrides(NOBIS_MAP_ID, {})

        delta = result["puffer_restart_delta_get"]
        assert delta["offset"] == 32924
        assert delta["reg_type"] == "GET"
        low = result["puffer_low_threshold_get"]
        assert low["offset"] == 32926
        assert low["reg_type"] == "GET"
        # the writable twins are separate SET registers on the same offsets
        assert result["puffer_restart_delta_set"]["offset"] == 32924
        assert result["puffer_low_threshold_set"]["offset"] == 32926

    def test_installer_parameters_are_writable_numbers(self):
        result = apply_register_overrides(NOBIS_MAP_ID, {})

        for key, offset, low, high in (
            ("dhw_restart_delta_set", 32922, 2, 15),
            ("puffer_restart_delta_set", 32924, 5, 20),
            ("puffer_low_threshold_set", 32926, 30, 55),
        ):
            register = result[key]
            assert register["reg_type"] == "SET"
            assert register["offset"] == offset
            assert (register["set_min"], register["set_max"]) == (low, high)

    def test_installer_numbers_have_descriptions_and_translations(self):
        import json
        from pathlib import Path

        from custom_components.aguaiot_hubcasale.const import NUMBERS

        keys = {n.key for n in NUMBERS}
        assert {
            "dhw_restart_delta_set",
            "puffer_restart_delta_set",
            "puffer_low_threshold_set",
        } <= keys
        base = Path(__file__).parent.parent / "custom_components/aguaiot_hubcasale"
        for name in ("strings.json", "translations/en.json", "translations/it.json"):
            numbers = json.loads((base / name).read_text())["entity"]["number"]
            for slug in (
                "dhw_restart_delta",
                "puffer_restart_delta",
                "puffer_low_threshold",
            ):
                assert slug in numbers

    def test_restart_delta_is_not_added_to_other_maps(self):
        other = apply_register_overrides(BRONPI_MAP_ID, {})
        assert "puffer_restart_delta_get" not in other
        assert "puffer_low_threshold_get" not in other
