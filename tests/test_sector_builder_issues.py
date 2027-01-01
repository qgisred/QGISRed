# -*- coding: utf-8 -*-
"""The issues of a sector theme, as the DLL sends them: one per line, with the element each is about."""
import pytest


@pytest.fixture
def issues():
    # Imported here, not at module level: see the same note in test_auto_tree_info.py.
    from QGISRed.ui.tools import sector_builder_issues

    return sector_builder_issues


RESULT = (
    "Error^Issues^"
    "Error\tLink\tP1\tLa línea 'P1' no tiene sector.\n"
    "Warning\tSector\tA, B\tLos polígonos 'A' y 'B' se solapan.\n"
    "Information\tNone\t\tEl tema Links no tiene registros."
)


def test_every_line_is_an_issue_with_its_severity_element_ids_and_description(issues):
    assert issues.parseIssues(RESULT) == [
        {"severity": "Error", "element": "Link", "ids": ["P1"], "description": "La línea 'P1' no tiene sector."},
        {"severity": "Warning", "element": "Sector", "ids": ["A", "B"],
         "description": "Los polígonos 'A' y 'B' se solapan."},
        {"severity": "Information", "element": "", "ids": [], "description": "El tema Links no tiene registros."},
    ]


@pytest.mark.parametrize("result", [
    "Error^La sectorización 'Zonas' no existe.",
    "Success^Create^C:/project/Zones_Links.shp",
    "Success^Links|Nodes",
    "",
    None,
    {"success": False, "message": "boom"},
])
def test_a_plain_message_carries_no_issues(issues, result):
    assert issues.parseIssues(result) is None


def test_a_line_that_is_not_an_issue_is_left_out(issues):
    assert issues.parseIssues("Warning^Issues^Warning\tNode\tN1\tSuelto\nnot an issue") == [
        {"severity": "Warning", "element": "Node", "ids": ["N1"], "description": "Suelto"},
    ]


def test_an_unknown_severity_or_element_does_not_break_the_list(issues):
    assert issues.parseIssues("Error^Issues^Fatal\tPipe\tP1\tBoom") == [
        {"severity": "Information", "element": "", "ids": ["P1"], "description": "Boom"},
    ]


def test_the_issues_are_counted_by_severity(issues):
    assert issues.countBySeverity(issues.parseIssues(RESULT)) == {"Error": 1, "Warning": 1, "Information": 1}


def test_a_theme_with_only_notes_has_nothing_wrong(issues):
    assert issues.onlyInformation(issues.parseIssues("Success^Issues^Information\tNone\t\tSin incoherencias."))
    assert not issues.onlyInformation(issues.parseIssues(RESULT))


def test_the_filter_looks_for_every_id_in_every_field(issues):
    assert issues.idsFilter(("Sector1ID", "Sector2ID"), ["A", "O'Hara"]) == (
        "\"Sector1ID\" IN ('A', 'O''Hara') OR \"Sector2ID\" IN ('A', 'O''Hara')")
