# -*- coding: utf-8 -*-
import pytest
from QGISRed.ui.digitaltwin import demand_sectors_data as ds_data

ANSWER = "OK\nsummary\t1\t1\t0\t2\nsector\tS1\tValid\t10\t9\t1\t12.5\nsector\tZ1\tZ\t4\t3\t1\t0.05"


def test_the_options_carry_the_z_limit_with_a_dot_decimal():
    assert ds_data.build_options(0.25) == "zLimit=0.25"
    assert ds_data.build_options(1) == "zLimit=1.0"


def test_an_answer_becomes_a_summary_and_one_row_per_sector():
    result = ds_data.parse_identification(ANSWER)

    assert result["summary"] == {
        ds_data.VALID: 1, ds_data.Z: 1, ds_data.UNCONTROLLED: 0, "ignoredMeters": 2, "state": ds_data.NO_SECTORS}
    assert result["sectors"] == [
        {"id": "S1", "kind": "Valid", "nodes": 10, "links": 9, "meters": 1, "demand": 12.5, "averageDemand": 12.5,
         "connections": 0, "frontierMeters": [], "levelMeters": [], "supplies": []},
        {"id": "Z1", "kind": "Z", "nodes": 4, "links": 3, "meters": 1, "demand": 0.05, "averageDemand": 0.05,
         "connections": 0, "frontierMeters": [], "levelMeters": [], "supplies": []},
    ]


def test_the_properties_of_a_sector_are_read_when_the_answer_carries_them():
    answer = "OK\nsector\tS1\tValid\t10\t9\t2\t12.5\t10.25\t7\tM1,M2\tL1\tT1,R1"

    [sector] = ds_data.parse_identification(answer)["sectors"]

    assert sector["averageDemand"] == 10.25
    assert sector["connections"] == 7
    assert sector["frontierMeters"] == ["M1", "M2"]
    assert sector["levelMeters"] == ["L1"]
    assert sector["supplies"] == ["T1", "R1"]


def test_the_discarded_meters_are_read_with_their_cause():
    answer = "OK\nmeter\tM5\tNotOverElement\nmeter\tM2\tInactive\nmeter\t\tInactive\nmeter\tM9"

    assert ds_data.parse_identification(answer)["discardedMeters"] == [
        {"id": "M5", "reason": "NotOverElement"}, {"id": "M2", "reason": "Inactive"}]


def test_an_error_answer_is_not_an_identification():
    assert ds_data.parse_identification("Error: no folder") is None
    assert ds_data.parse_identification("") is None
    assert ds_data.error_message("Error: no folder") == "no folder"


def test_unreadable_rows_are_skipped():
    result = ds_data.parse_identification("OK\nsector\tS1\tValid\tx\t9\t1\t12.5\nsector\tS2\tValid\t5\t4\t1\t3\n\n")

    assert [sector["id"] for sector in result["sectors"]] == ["S2"]


def test_the_sectors_can_be_created_only_when_one_is_not_uncontrolled():
    uncontrolled = ds_data.parse_identification("OK\nsummary\t0\t0\t1\t0\nsector\tU1\tUncontrolled\t5\t4\t0\t3")

    assert ds_data.can_create(ds_data.parse_identification(ANSWER))
    assert not ds_data.can_create(uncontrolled)
    assert not ds_data.can_create(None)


def test_only_flow_counter_and_level_meters_delimit_sectors():
    assert ds_data.has_sector_meters(["Manometer", "Flowmeter"])
    assert ds_data.has_sector_meters([" levelsensor "])
    assert not ds_data.has_sector_meters(["Manometer", None, ""])
    assert not ds_data.has_sector_meters([])


def test_the_themes_are_the_six_written_by_the_dll():
    assert ds_data.SECTORIZATION == "DemandSectors"
    assert sorted(ds_data.THEMES) == ["Frontiers", "Links", "MultiLinks", "MultiNodes", "Nodes", "Polygons"]


def _answer_with_state(state):
    return "\n".join(["OK", "\t".join(["summary", "1", "0", "0", "0", str(state)]),
                      "\t".join(["sector", "S1", "Valid", "10", "9", "1", "12.5"])])


def test_the_state_of_the_written_sectors_comes_in_the_summary():
    current = ds_data.parse_identification(_answer_with_state(0))
    outdated = ds_data.parse_identification(_answer_with_state(1))

    assert not ds_data.is_outdated(current) and ds_data.has_written_sectors(current)
    assert ds_data.is_outdated(outdated) and ds_data.has_written_sectors(outdated)
    assert not ds_data.has_written_sectors(ds_data.parse_identification(ANSWER))
    assert not ds_data.is_outdated(None)


def test_an_unknown_state_is_taken_as_no_written_sectors():
    result = ds_data.parse_identification(_answer_with_state(7))

    assert result["summary"]["state"] == ds_data.NO_SECTORS


def test_only_the_edited_ids_are_pending_renames():
    original = {0: "SD1", 1: "SD2", 2: "SD3"}

    assert ds_data.pending_renames(original, {0: "SD1", 1: " North ", 2: "SD3"}) == {"SD2": "North"}
    assert ds_data.pending_renames(original, {}) == {}
    assert ds_data.pending_renames(original, {0: ""}) == {"SD1": ""}


def test_the_renames_travel_as_one_old_and_new_id_per_line():
    assert ds_data.renames_text({"SD1": "North", "SD2": "South"}) == "SD1\tNorth\nSD2\tSouth"


def test_renames_are_refused_when_an_id_is_empty_long_repeated_or_has_forbidden_characters():
    existing = ["SD1", "SD2"]

    assert ds_data.rename_problem({"SD1": "North"}, existing) is None
    assert ds_data.rename_problem({"SD1": "sd1"}, existing) is None
    assert ds_data.rename_problem({"SD1": "SD2", "SD2": "SD1"}, existing) is None
    assert ds_data.rename_problem({"SD1": "  "}, existing) == "empty"
    assert ds_data.rename_problem({"SD1": "A" * 32}, existing) == "tooLong"
    assert ds_data.rename_problem({"SD1": "A*B"}, existing) == "characters"
    assert ds_data.rename_problem({"SD1": "sd2"}, existing) == "exists"
    assert ds_data.rename_problem({"SD1": "X", "SD2": "x"}, existing) == "exists"


def test_every_theme_has_a_short_legend_name():
    from QGISRed.tools.utils.qgisred_identifier_utils import QGISRedIdentifierUtils

    names = QGISRedIdentifierUtils().identifierToLegendName

    assert all(names["qgisred_demandsectors_" + theme.lower()].startswith("DemSec_") for theme in ds_data.THEMES)


@pytest.mark.parametrize("value, field, expected", [
    ("Undeclared", 'CASE WHEN "SectorID" IS NULL THEN \'Undeclared\' END', "Undeclared"),
    ("FRONTIER", 'CASE WHEN "SectorID" IS NULL THEN \'Undeclared\' END', "Frontier"),
    ("OPEN", 'upper(trim("Status"))', "Open"),
    ("CLOSED", 'upper(trim("Status"))', "Closed"),
    ("IGNORE", 'upper(trim("Status"))', "Ignored"),
])
def test_the_special_classes_of_the_sector_themes_have_a_label(monkeypatch, value, field, expected):
    from QGISRed.tools.utils import qgisred_styling_utils as styling

    monkeypatch.setattr(styling.QCoreApplication, "translate", lambda context, message: message)

    assert styling.QGISRedStylingUtils()._translateCategoryLabel(value, field) == expected


def test_a_value_named_like_a_special_class_is_left_alone_on_other_layers(monkeypatch):
    from QGISRed.tools.utils import qgisred_styling_utils as styling

    monkeypatch.setattr(styling.QCoreApplication, "translate", lambda context, message: "X" + message)
    utils = styling.QGISRedStylingUtils()

    assert utils._translateCategoryLabel("OPEN", "Status") == "OPEN"
    assert utils._translateCategoryLabel("Undeclared", "Material") == "Undeclared"
