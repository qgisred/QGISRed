# -*- coding: utf-8 -*-
"""Tests for unit-extraction logic in QGISRedFieldUtils.

All QGIS dependencies are mocked via conftest.py.  QgsProject.instance()
is patched per-test to simulate different project settings (flow units,
concentration units, etc.) without requiring a running QGIS instance.
"""
import os
import pytest
from unittest.mock import MagicMock, patch

from QGISRed.tools.utils.qgisred_field_utils import QGISRedFieldUtils, resolve_layer_id, normalize_element
from QGISRed.tools.utils.qgisred_field_utils import QGISRedFieldUtils, resolve_layer_id


# ---------------------------------------------------------------------------
# Helper: build a minimal mock for QgsProject.instance().readEntry()
# ---------------------------------------------------------------------------
def _make_project(flow_unit="LPS", concentration_units="mg/L", quality_model="Chemical"):
    """Return a mock QgsProject that answers readEntry for the keys we care about."""
    proj = MagicMock()

    def read_entry(section, key, default=""):
        if section == "QGISRed" and key == "project_units":
            return flow_unit, True
        if section == "QGISRed" and key == "project_concentrationunits":
            return concentration_units, True
        if section == "QGISRed" and key == "project_qualitymodel":
            return quality_model, True
        return default, False

    proj.readEntry.side_effect = read_entry
    return proj


# ---------------------------------------------------------------------------
# Fixture: fresh FieldUtils instance (cache cleared before each test)
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def clear_cache():
    """Ensure the unit-definitions cache is cleared between tests."""
    QGISRedFieldUtils._unit_definitions = None
    yield
    QGISRedFieldUtils._unit_definitions = None


@pytest.fixture
def fu():
    with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
        MockProj.instance.return_value = _make_project("LPS")
        instance = QGISRedFieldUtils()
    return instance


# ---------------------------------------------------------------------------
# resolve_layer_id  (module-level helper)
# ---------------------------------------------------------------------------
class TestResolveLayerId:
    def test_known_layer_returns_tuple(self, fu):
        assert resolve_layer_id("qgisred_query_pipes_length") == ("Pipes", "Length")

    def test_known_result_layer(self, fu):
        assert resolve_layer_id("qgisred_results_node_pressure") == ("Nodes", "Pressure")

    def test_unknown_layer_returns_none(self, fu):
        assert resolve_layer_id("qgisred_query_unknown") is None

    def test_empty_string_returns_none(self, fu):
        assert resolve_layer_id("") is None


# ---------------------------------------------------------------------------
# plain_unit_abbr  (module-level helper, no project needed)
# ---------------------------------------------------------------------------
class TestPlainUnitAbbr:
    @pytest.mark.parametrize("abbr, expected", [
        ("m3", "m3"),            # plain spelling
        ("m^3", "m3"),           # as the CSV writes it
        ("m³", "m3"),            # as _formatExponents renders it
        ("ft^3", "ft3"),
        ("s/m^(1/3)", "s/m1/3"),  # parenthesised exponent, CSV form
        ("s/m¹ᐟ³", "s/m1/3"),     # same, rendered form
        ("mm^2/100", "mm2/100"),  # the 100 is a plain number, not an exponent
        ("MG", "MG"),            # nothing to strip
        ("", ""),
        (None, ""),
    ])
    def test_collapses_every_exponent_spelling(self, abbr, expected):
        from QGISRed.tools.utils.qgisred_field_utils import plain_unit_abbr

        assert plain_unit_abbr(abbr) == expected

    def test_csv_and_rendered_forms_always_agree(self, fu):
        """Every abbreviation in the CSV keys the same before and after formatting."""
        from QGISRed.tools.utils.qgisred_field_utils import plain_unit_abbr

        rows = fu.loadUnitDefinitions().get("rows", [])
        checked = 0
        for row in rows:
            for raw in (row["si_abbr"], row["us_abbr"]):
                if not raw or "See " in raw:
                    continue
                assert plain_unit_abbr(raw) == plain_unit_abbr(fu._formatExponents(raw)), raw
                checked += 1
        assert checked, "no literal abbreviations found in the units CSV"


# ---------------------------------------------------------------------------
# _resolveAbbr  (pure logic, no project needed)
# ---------------------------------------------------------------------------
class TestResolveAbbr:
    def test_plain_abbr_unchanged(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu._resolveAbbr("m/s") == "m/s"

    def test_empty_abbr(self, fu):
        assert fu._resolveAbbr("") == ""

    def test_none_abbr(self, fu):
        assert fu._resolveAbbr(None) is None

    def test_same_as_flow_lps(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu._resolveAbbr("See FlowUnits") == "lps"

    def test_same_as_flow_lpm(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPM")
            assert fu._resolveAbbr("See FlowUnits") == "lpm"

    def test_same_as_flow_gpm(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu._resolveAbbr("See FlowUnits") == "gpm"

    def test_same_as_flow_cms(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("CMS")
            assert fu._resolveAbbr("See FlowUnits") == "cms"

    def test_same_as_pressure_si(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu._resolveAbbr("See PressUnits") == "m"

    def test_same_as_pressure_us(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu._resolveAbbr("See PressUnits") == "psi"

    def test_same_as_mass_mg(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(concentration_units="mg/l")
            assert fu._resolveAbbr("See MassUnits/L") == "mg/L"

    def test_same_as_mass_ug(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(concentration_units="ug/L")
            assert fu._resolveAbbr("See MassUnits/L") == "µg/L"

    def test_same_as_mass_per_day(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(concentration_units="mg/L")
            assert fu._resolveAbbr("See MassUnits/L/day") == "mg/L/day"

    def test_same_as_mass_per_min(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(concentration_units="mg/L")
            assert fu._resolveAbbr("See MassUnits/min") == "mg/min"

    def test_composite_flow_and_pressure(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu._resolveAbbr("See FlowUnits/sqr(See PressUnits)") == "lps/√m"

    def test_composite_flow_and_pressure_us(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu._resolveAbbr("See FlowUnits/sqr(See PressUnits)") == "gpm/√psi"

    def test_sqr_replaced_with_sqrt_symbol(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu._resolveAbbr("sqr(m)") == "√m"

    def test_sqr_not_in_abbr_unchanged(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu._resolveAbbr("m/s") == "m/s"


# ---------------------------------------------------------------------------
# _getFlowFieldAbbr
# ---------------------------------------------------------------------------
class TestGetFlowFieldAbbr:
    @pytest.mark.parametrize("unit_code,expected_abbr", [
        ("LPS",  "lps"),
        ("LPM",  "lpm"),
        ("MLD",  "mld"),
        ("CMS",  "cms"),
        ("CMH",  "cmh"),
        ("CMD",  "cmd"),
        ("CFS",  "cfs"),
        ("GPM",  "gpm"),
        ("MGD",  "mgd"),
        ("IMGD", "imgd"),
        ("AFD",  "afd"),
    ])
    def test_all_flow_units(self, fu, unit_code, expected_abbr):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(unit_code)
            assert fu._getFlowFieldAbbr() == expected_abbr


# ---------------------------------------------------------------------------
# _getPressureFieldAbbr
# ---------------------------------------------------------------------------
class TestGetPressureFieldAbbr:
    def test_si_returns_m(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu._getPressureFieldAbbr() == "m"

    def test_us_returns_psi(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu._getPressureFieldAbbr() == "psi"


# ---------------------------------------------------------------------------
# Volume units  (Global/VolumeUnits, reached through the 'See VolumeUnits' token)
# ---------------------------------------------------------------------------
class TestVolumeUnits:
    @pytest.mark.parametrize("unit_code, expected_abbr", [
        ("LPS", "m^3"),    # SI project; raw CSV spelling, superscripts are applied later
        ("CMH", "m^3"),
        ("GPM", "MG"),     # US project: mega gallons
        ("MGD", "MG"),
        ("IMGD", "IMG"),   # imperial project: imperial mega gallons
    ])
    def test_get_volume_abbr(self, fu, unit_code, expected_abbr):
        """Raw CSV value: it is substituted into the abbreviation before formatting."""
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(unit_code)
            assert fu._getVolumeAbbr() == expected_abbr

    @pytest.mark.parametrize("unit_code, expected_condition", [
        ("LPS", "SI"),
        ("CMH", "SI"),
        ("GPM", "US"),
        ("MGD", "US"),
        ("IMGD", "IMGD"),
    ])
    def test_get_volume_units_condition(self, fu, unit_code, expected_condition):
        """Public CSV key: numeric volume conversions elsewhere are selected by it."""
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(unit_code)
            assert fu.getVolumeUnitsCondition() == expected_condition

    def test_resolve_abbr_expands_token(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu._resolveAbbr("See VolumeUnits") == "MG"

    @pytest.mark.parametrize("unit_code, expected_abbr, expected_decimals", [
        ("LPS", "m³", 0),
        ("GPM", "MG", 2),
        ("IMGD", "IMG", 2),
    ])
    def test_node_volume_takes_unit_and_decimals_from_global_row(
        self, fu, unit_code, expected_abbr, expected_decimals
    ):
        """Nodes/Volume (simulated tank volume) delegates to the project volume units."""
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(unit_code)
            assert fu.getUnitAbbreviation("Nodes", "Volume") == expected_abbr
            assert fu.getDecimals("Nodes", "Volume") == expected_decimals

    def test_node_volume_resolves_to_the_global_row(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            row = fu._resolveRow("Nodes", "Volume")
            assert row["element"] == "Global"
            assert row["us_name"] == "mega gallons"

    def test_node_volume_keeps_its_property_name(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu.getProperty("Nodes", "Volume", translate=False) == "Tank volume"

    @pytest.mark.parametrize("unit_code, expected_abbr", [("LPS", "m³"), ("GPM", "ft³")])
    def test_tank_min_volume_keeps_its_own_unit(self, fu, unit_code, expected_abbr):
        """Tanks/MinVolume is an input in m³/ft³ and must not follow VolumeUnits."""
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(unit_code)
            assert fu.getUnitAbbreviation("Tanks", "MinVolume") == expected_abbr
            assert fu.getDecimals("Tanks", "MinVolume") == 1


# ---------------------------------------------------------------------------
# Small flow units  (Global/SmallDemandUnits, reached through the 'See SmallDemandUnits' token)
# ---------------------------------------------------------------------------
class TestSmallFlowUnits:
    @pytest.mark.parametrize("element, unit_code, expected_abbr, expected_decimals", [
        ("Service Connection", "LPS", "lps", 4),
        ("Service Connection", "GPM", "gpm", 3),
        ("Consumptions", "CMH", "cmh", 4),
        ("Demand Links", "MGD", "mgd", 6),
    ])
    def test_single_consumption_flows_take_the_small_flow_row_of_the_project_unit(
        self, fu, element, unit_code, expected_abbr, expected_decimals
    ):
        """A dwelling can use less than 0.01 l/s, so these flows keep more decimals than the global flow."""
        field = "QLoad" if element == "Demand Links" else "BaseDem"
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(unit_code)
            assert fu.getUnitAbbreviation(element, field) == expected_abbr
            assert fu.getDecimals(element, field) == expected_decimals


# ---------------------------------------------------------------------------
# _getMassAbbr
# ---------------------------------------------------------------------------
class TestGetMassAbbr:
    def test_mg(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(concentration_units="mg/L")
            assert fu._getMassAbbr() == "mg"

    def test_ug(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(concentration_units="ug/L")
            assert fu._getMassAbbr() == "µg"

    def test_uses_si_abbr_for_si_project(self, fu):
        fake_row = {"si_abbr": "mg_si", "us_abbr": "mg_us", "condition_value": "mg/L"}
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L")
            with patch.object(fu, "_getRowByCondition", return_value=fake_row):
                assert fu._getMassAbbr() == "mg_si"

    def test_uses_us_abbr_for_us_project(self, fu):
        fake_row = {"si_abbr": "mg_si", "us_abbr": "mg_us", "condition_value": "mg/L"}
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM", "mg/L")
            with patch.object(fu, "_getRowByCondition", return_value=fake_row):
                assert fu._getMassAbbr() == "mg_us"

    def test_unknown_concentration_returns_empty(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project(concentration_units="unknown/L")
            assert fu._getMassAbbr() == ""


# ---------------------------------------------------------------------------
# CSV loading: loadUnitDefinitions + _getFirstRow + _getRowByCondition
# ---------------------------------------------------------------------------
class TestCsvLoading:
    def test_csv_loads_rows(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            defs = fu.loadUnitDefinitions()
            assert len(defs["rows"]) > 0

    def test_pipes_length_si(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            row = fu._getFirstRow("Pipes", "Length")
            assert row["si_abbr"] == "m"
            assert row["us_abbr"] == "ft"
            assert row["si_dec"] == 2

    def test_wall_coeff_condition_0(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            row = fu._getRowByCondition("Pipes", "WallCoeff", "0")
            assert "See MassUnits" in row["si_abbr"]

    def test_wall_coeff_condition_1(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            row = fu._getRowByCondition("Pipes", "WallCoeff", "1")
            assert row["si_abbr"] == "1/day"

    def test_valve_setting_fcv(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            row = fu._getRowByCondition("Valves", "Setting", "FCV")
            assert row["si_abbr"] == "See FlowUnits"

    def test_nodes_pressure_condition_kpa(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            row = fu._getRowByCondition("Global", "PressUnits", "KPA")
            assert row["si_abbr"] == "kPa"

    def test_unknown_condition_falls_back_to_first_row(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            row = fu._getRowByCondition("Pipes", "Length", "nonexistent")
            assert row["si_abbr"] == "m"

    def test_pretty_names_loaded(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            defs = fu.loadUnitDefinitions()
            assert "Pipes" in defs["prettyNames"]
            assert defs["prettyNames"]["Pipes"]["Length"] == "Length"

    def test_per_layer_id_fields_are_identifiers(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            defs = fu.loadUnitDefinitions()
            assert defs["prettyNames"]["Pipes"]["PipeID"] == "Identifier"
            assert defs["prettyNames"]["MultipleDemands"]["DemandID"] == "Identifier"
            assert defs["prettyNames"]["Sources"]["SourceID"] == "Identifier"
            assert defs["prettyNames"]["IsolationValves"]["IsoValveID"] == "Identifier"
            assert fu.getProperty("Junctions", "JunctionID", translate=False) == "Identifier"

    def test_renamed_fields_keep_pretty_names(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            assert fu.getProperty("Pumps", "PumpCurvID", translate=False) == "Pump curve"
            assert fu.getProperty("Pumps", "IdHFCurve", translate=False) == "Pump curve"
            assert fu.getProperty("Valves", "ValveType", translate=False) == "Valve type"
            assert fu.getProperty("Tanks", "VolCurveID", translate=False) == "Volume curve"

    def test_cache_reused(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            defs1 = fu.loadUnitDefinitions()
            defs2 = fu.loadUnitDefinitions()
            assert defs1 is defs2


class TestGetPluralProperty:
    def test_mapped_names_pluralize(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj, \
                patch("QGISRed.tools.utils.qgisred_field_utils.QCoreApplication") as MockCore:
            MockProj.instance.return_value = _make_project()
            MockCore.translate.side_effect = lambda context, text: text
            assert fu.getPluralProperty("Pipes", "Length") == "Lengths"
            assert fu.getPluralProperty("Pipes", "Diameter") == "Diameters"
            assert fu.getPluralProperty("Links", "Velocity") == "Velocities"
            assert fu.getPluralProperty("Pumps", "IdHFCurve") == "Pump curves"

    def test_unmapped_name_falls_back_to_singular(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj, \
                patch("QGISRed.tools.utils.qgisred_field_utils.QCoreApplication") as MockCore:
            MockProj.instance.return_value = _make_project()
            MockCore.translate.side_effect = lambda context, text: text
            assert fu.getPluralProperty("Pipes", "NoSuchField") == "NoSuchField"


@pytest.fixture
def titleCaseCsv(tmp_path, monkeypatch):
    """The CSV as the dependencies installer shipped it before the sentence case change."""
    import QGISRed.tools.utils.qgisred_field_utils as fieldUtilsModule
    source = os.path.join(fieldUtilsModule._plugin_root(), "defaults", "qgisred_properties_units_decimals.csv")
    rows = open(source, encoding="utf-8").read()
    for current, previous in (("Pump curve", "Pump Curve"), ("Unit headloss", "Unit HeadLoss"), (",Headloss,", ",HeadLoss,")):
        rows = rows.replace(current, previous)
    (tmp_path / "defaults").mkdir()
    (tmp_path / "defaults" / "qgisred_properties_units_decimals.csv").write_text(rows, encoding="utf-8")
    monkeypatch.setattr(fieldUtilsModule, "_plugin_root", lambda: str(tmp_path))


class TestInstalledCsvWithTitleCaseNames:
    def _translatedAsIs(self):
        return patch("QGISRed.tools.utils.qgisred_field_utils.QCoreApplication",
                     **{"translate.side_effect": lambda context, text: text})

    @pytest.mark.parametrize("element, fieldName, expected", [
        ("Pumps", "IdHFCurve", "Pump curve"), ("Links", "UnitHdLoss", "Unit headloss"), ("Links", "HeadLoss", "Headloss"),
    ])
    def test_the_names_match_the_current_translation_keys(self, fu, titleCaseCsv, element, fieldName, expected):
        assert fu.getProperty(element, fieldName, translate=False) == expected

    def test_the_names_still_pluralize(self, fu, titleCaseCsv):
        with self._translatedAsIs():
            assert fu.getPluralProperty("Pumps", "IdHFCurve") == "Pump curves"

    def test_one_word_identifiers_are_left_alone(self, fu, titleCaseCsv):
        assert fu.getProperty("Meters", "IsActive", translate=False) == "IsActive"


class TestGetFieldRawName:
    def test_the_current_name_resolves_to_its_field(self, fu):
        assert fu.getFieldRawName("Valves", "Valve type") in ("Type", "ValveType")

    def test_a_name_exported_before_the_sentence_case_change_still_resolves(self, fu):
        assert fu.getFieldRawName("Valves", "Valve Type") in ("Type", "ValveType")
        assert fu.getFieldRawName("Links", "Unit HeadLoss") == "UnitHdLoss"

    def test_an_unknown_name_is_returned_unchanged(self, fu):
        assert fu.getFieldRawName("Valves", "No Such Property") == "No Such Property"


# ---------------------------------------------------------------------------
# Main public API: getUnitAbbreviation
# ---------------------------------------------------------------------------


class TestGetUnitAbbreviation:
    # Via resolve_layer_id (replaces old getUnitAbbreviationForLayer)
    def test_pipes_length_si_via_layer_id(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            el, field = resolve_layer_id("qgisred_query_pipes_length")
            assert fu.getUnitAbbreviation(el, field) == "m"

    def test_pipes_length_us_via_layer_id(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            el, field = resolve_layer_id("qgisred_query_pipes_length")
            assert fu.getUnitAbbreviation(el, field) == "ft"

    # Direct (element, fieldName) calls — result properties
    def test_flow_lps(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getUnitAbbreviation("Links", "Flow") == "lps"

    def test_flow_gpm(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu.getUnitAbbreviation("Links", "Flow") == "gpm"

    def test_flow_mld(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("MLD")
            assert fu.getUnitAbbreviation("Links", "Flow") == "mld"

    def test_velocity_si(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getUnitAbbreviation("Links", "Velocity") == "m/s"

    def test_velocity_us(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu.getUnitAbbreviation("Links", "Velocity") == "ft/s"

    def test_pressure_si(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getUnitAbbreviation("Nodes", "Pressure") == "m"

    def test_pressure_us(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu.getUnitAbbreviation("Nodes", "Pressure") == "psi"

    def test_demand_resolves_same_as_flow(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPM")
            assert fu.getUnitAbbreviation("Nodes", "Demand") == "lpm"

    def test_unknown_field_returns_empty(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            assert fu.getUnitAbbreviation("Nodes", "Unknown") == ""

    # Callers must normalise singular names via normalize_element() first
    def test_singular_node_normalised(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getUnitAbbreviation(normalize_element("Node"), "Pressure") == "m"

    def test_singular_link_normalised(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getUnitAbbreviation(normalize_element("Link"), "Flow") == "lps"

    # Callers must normalise QGIS layer identifiers via normalize_element() first
    def test_qgis_identifier_normalised(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getUnitAbbreviation(normalize_element("qgisred_pipes"), "Length") == "m"


# ---------------------------------------------------------------------------
# Main public API: getDecimals
# ---------------------------------------------------------------------------
class TestGetDecimals:
    def test_flow_uses_project_flow_unit_decimals(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPM")
            assert fu.getDecimals("Link", "Flow") == 1

    def test_demand_uses_project_flow_unit_decimals(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            assert fu.getDecimals("Node", "Demand") == 1

    def test_pressure_uses_project_pressure_decimals(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getDecimals("Node", "Pressure") == 2

    def test_quality_uses_quality_model_decimals(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Trace")
            assert fu.getDecimals(normalize_element("Node"), "Quality") == 1

    def test_unknown_property_returns_default(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            assert fu.getDecimals("Node", "Unknown", default=4) == 4

    def test_pipes_diameter_si(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            assert fu.getDecimals("Pipes", "Diameter") == 1


class TestGetDecimalsChosenByTheUser:
    """The project's default values table replaces the decimals of the CSV row it names."""

    @staticmethod
    def _decimals(fu, chosen, element, field, flow="LPS", **kwargs):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj, \
                patch("QGISRed.tools.utils.qgisred_field_utils.decimalOverrides", return_value=chosen):
            MockProj.instance.return_value = _make_project(flow)
            return fu.getDecimals(element, field, **kwargs)

    def test_a_chosen_value_replaces_the_csv(self, fu):
        assert self._decimals(fu, {"Pipes|Diameter|Diameter||SI": 3}, "Pipes", "Diameter") == 3

    def test_the_other_unit_system_keeps_the_csv(self, fu):
        assert self._decimals(fu, {"Pipes|Diameter|Diameter||US": 5}, "Pipes", "Diameter") == 1

    def test_flow_decimals_belong_to_the_flow_unit(self, fu):
        chosen = {"Global|FlowUnits|FlowUnits|LPS|SI": 4}
        assert self._decimals(fu, chosen, "Links", "Flow", flow="LPS") == 4
        assert self._decimals(fu, chosen, "Links", "Flow", flow="LPM") == 1

    def test_node_demand_and_link_flow_are_chosen_apart(self, fu):
        chosen = {"Global|DemandUnits|DemandUnits|LPS|SI": 5}
        assert self._decimals(fu, chosen, "Nodes", "Demand") == 5
        assert self._decimals(fu, chosen, "Links", "Flow") == 2

    def test_small_flows_take_their_own_row(self, fu):
        assert self._decimals(fu, {"Global|SmallDemandUnits|SmallDemandUnits|LPS|SI": 6}, "Consumptions", "BaseDem") == 6

    def test_the_roughness_of_the_formula_is_the_chosen_row(self, fu):
        chosen = {"Pipes|RoughCoeff|Roughness coeff|D-W|SI": 5}
        with patch("QGISRed.tools.utils.qgisred_field_utils.QGISRedProjectUtils.getHeadlossFormula", return_value="D-W"):
            assert self._decimals(fu, chosen, "Pipes", "RoughCoeff", conditionFeature="D-W") == 5

    def test_nothing_chosen_keeps_the_csv(self, fu):
        assert self._decimals(fu, {}, "Pipes", "Diameter") == 1


class TestDecimalOverridesTable:
    def test_a_project_without_table_has_no_overrides(self, tmp_path):
        from QGISRed.tools.utils.qgisred_decimal_overrides import decimalOverrides
        assert decimalOverrides(str(tmp_path / "missing_DefaultValues.dbf")) == {}

    def test_the_key_is_the_csv_row_and_the_unit_system(self):
        from QGISRed.tools.utils.qgisred_decimal_overrides import decimalKey
        assert decimalKey("Pipes", "RoughCoeff", "Roughness coeff", "D-W", "SI") == "Pipes|RoughCoeff|Roughness coeff|D-W|SI"


# ---------------------------------------------------------------------------
# Quality model-aware unit resolution
# ---------------------------------------------------------------------------
class TestQualityModel:
    def test_result_quality_chemical_returns_mass_abbr(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Chemical")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == "mg/L"

    def test_result_quality_trace_returns_percent(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Trace")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == "%"

    def test_result_quality_age_returns_hr(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Age")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == "hr"

    def test_result_quality_none_returns_empty(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "None")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == ""

    def test_result_quality_custom_model_treated_as_chemical(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Chlorine")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == "mg/L"

    def test_result_quality_links_chemical(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Chemical")
            assert fu.getUnitAbbreviation("Links", "Quality") == "mg/L"

    def test_ini_quality_chemical_returns_mass_abbr(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Chemical")
            assert fu.getUnitAbbreviation("Junctions", "IniQuality") == "mg/L"

    def test_ini_quality_trace_returns_empty(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Trace")
            assert fu.getUnitAbbreviation("Junctions", "IniQuality") == ""

    def test_ini_quality_age_returns_empty(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Age")
            assert fu.getUnitAbbreviation("Junctions", "IniQuality") == ""

    def test_ini_quality_none_returns_empty(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "None")
            assert fu.getUnitAbbreviation("Junctions", "IniQuality") == ""

    def test_get_unit_abbreviation_quality_chemical(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Chemical")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == "mg/L"

    def test_get_unit_abbreviation_quality_trace(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Trace")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == "%"

    def test_get_unit_abbreviation_quality_age(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS", "mg/L", "Age")
            assert fu.getUnitAbbreviation("Nodes", "Quality") == "hr"


# ---------------------------------------------------------------------------
# _getCurrencyAbbr
# ---------------------------------------------------------------------------
class TestGetCurrencyAbbr:
    def test_uses_si_abbr_for_si_project(self, fu):
        fake_row = {"si_abbr": "$_si", "us_abbr": "$_us"}
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("LPS")
            with patch.object(fu, "_getFirstRow", return_value=fake_row):
                assert fu._getCurrencyAbbr() == "$_si"

    def test_uses_us_abbr_for_us_project(self, fu):
        fake_row = {"si_abbr": "$_si", "us_abbr": "$_us"}
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project("GPM")
            with patch.object(fu, "_getFirstRow", return_value=fake_row):
                assert fu._getCurrencyAbbr() == "$_us"

    def test_no_row_returns_empty(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            with patch.object(fu, "_getFirstRow", return_value={}):
                assert fu._getCurrencyAbbr() == ""


# ---------------------------------------------------------------------------
# getIdFieldName (per-layer identifier field resolution on a layer)
# ---------------------------------------------------------------------------
class _StubField:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class _StubFields:
    def __init__(self, names):
        self._names = list(names)

    def __iter__(self):
        return iter(_StubField(n) for n in self._names)

    def indexFromName(self, name):
        return self._names.index(name) if name in self._names else -1


class _StubLayer:
    def __init__(self, identifier, fieldNames):
        self._identifier = identifier
        self._fields = _StubFields(fieldNames)

    def fields(self):
        return self._fields

    def customProperty(self, key, default=None):
        return self._identifier if key == "qgisred_identifier" else default


class TestGetIdFieldName:
    def test_new_format_layer_returns_per_layer_field(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            layer = _StubLayer("qgisred_pipes", ["PipeID", "Length", "Diameter"])
            assert fu.getIdFieldName(layer) == "PipeID"

    def test_truncated_dbf_names_resolve(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            assert fu.getIdFieldName(_StubLayer("qgisred_reservoirs", ["ReservID", "TotalHead"])) == "ReservID"
            assert fu.getIdFieldName(_StubLayer("qgisred_serviceconnections", ["ConnectID", "Length"])) == "ConnectID"
            assert fu.getIdFieldName(_StubLayer("qgisred_isolationvalves", ["IsoValveID", "Diameter"])) == "IsoValveID"

    def test_legacy_layer_returns_id(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            layer = _StubLayer("qgisred_pipes", ["Id", "Length", "Diameter"])
            assert fu.getIdFieldName(layer) == "Id"

    def test_layer_without_id_field_defaults_to_id(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            layer = _StubLayer("qgisred_demands", ["BaseDem", "IdDemPatt", "Descrip"])
            assert fu.getIdFieldName(layer) == "Id"

    def test_layer_without_identifier_property_falls_back_to_id(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            layer = _StubLayer(None, ["Id", "Length"])
            assert fu.getIdFieldName(layer) == "Id"

    def test_result_layers_use_nodeid_and_linkid(self, fu):
        # Result layers carry a variable-dependent identifier, so the NodeID/LinkID
        # columns must be detected from the fields alone.
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            node = _StubLayer("qgisred_node_pressure", ["NodeID", "NodeType", "Pressure"])
            link = _StubLayer("qgisred_link_flow", ["LinkID", "LinkType", "Flow"])
            assert fu.getIdFieldName(node) == "NodeID"
            assert fu.getIdFieldName(link) == "LinkID"

    def test_result_layers_simulated_before_the_rename_still_use_id(self, fu):
        with patch("QGISRed.tools.utils.qgisred_project_utils.QgsProject") as MockProj:
            MockProj.instance.return_value = _make_project()
            node = _StubLayer("qgisred_node_pressure", ["Id", "Type", "Pressure"])
            assert fu.getIdFieldName(node) == "Id"


class TestGetTypeFieldName:
    def test_prefers_the_new_type_columns(self, fu):
        assert fu.getTypeFieldName(_StubLayer("qgisred_node", ["NodeID", "NodeType"])) == "NodeType"
        assert fu.getTypeFieldName(_StubLayer("qgisred_link", ["LinkID", "LinkType"])) == "LinkType"

    def test_falls_back_to_the_legacy_type_column(self, fu):
        assert fu.getTypeFieldName(_StubLayer("qgisred_node", ["Id", "Type"])) == "Type"

    def test_returns_default_when_there_is_no_type_column(self, fu):
        assert fu.getTypeFieldName(_StubLayer("qgisred_node", ["Id", "Pressure"])) is None
        assert fu.getTypeFieldName(_StubLayer("qgisred_node", ["Id"]), default="Type") == "Type"
