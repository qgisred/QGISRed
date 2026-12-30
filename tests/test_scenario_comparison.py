# -*- coding: utf-8 -*-
import os

from QGISRed.tools.utils import qgisred_scenario_comparison as comparison


def write(folder, name, text="x"):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as file:
        file.write(text)


def test_nothing_is_taken_when_no_comparison_waits(tmp_path):
    write(str(tmp_path), "net_ScenarioComparison_Links.shp", "old")

    assert not comparison.hasPending(str(tmp_path))
    assert not comparison.takePending(str(tmp_path))
    assert os.listdir(str(tmp_path)) == ["net_ScenarioComparison_Links.shp"]


def test_the_comparison_that_waits_replaces_the_previous_one(tmp_path):
    folder = str(tmp_path)
    write(folder, "net_ScenarioComparison_Links.shp", "old")
    write(folder, "net_ScenarioComparison_Links.qix", "old index")
    pending = os.path.join(folder, comparison.PENDING)
    write(pending, "net_ScenarioComparison_Links.shp", "new")
    write(pending, "net_ScenarioComparison.txt", "Root\nSummer\n")

    assert comparison.hasPending(folder)
    assert comparison.takePending(folder)

    assert sorted(os.listdir(folder)) == ["net_ScenarioComparison.txt", "net_ScenarioComparison_Links.shp"]
    with open(comparison.layerPath(folder, "net", "Links")) as file:
        assert file.read() == "new"
    assert comparison.scenarioNames(folder, "net") == ("Root", "Summer")


def test_the_names_are_empty_when_they_are_not_told(tmp_path):
    assert comparison.scenarioNames(str(tmp_path), "net") == ("", "")


def test_a_case_expression_gives_each_value_and_a_default():
    expression = comparison.caseExpression("ElemType", {"Tank": "'square'", "Meter": "'pentagon'"}, "'circle'")

    assert expression == "CASE WHEN \"ElemType\" = 'Tank' THEN 'square' WHEN \"ElemType\" = 'Meter' THEN 'pentagon' ELSE 'circle' END"
    assert comparison.caseExpression("ElemType", {}, "1.1") == "1.1"


def test_the_map_tip_names_the_element_and_lists_what_changes():
    tip = comparison.mapTip({"Pipe": "Tubería"}, {"Change": "Modificado"}, "Trazado modificado")

    assert "WHEN \"ElemType\" = 'Pipe' THEN 'Tubería'" in tip
    assert "WHEN \"ChangeType\" = 'Change' THEN 'Modificado'" in tip
    assert "[% \"ElemID\" %]" in tip
    assert "'Trazado modificado'" in tip


def test_a_quote_in_a_translation_does_not_break_the_expression():
    assert comparison.quoted("vanne d'isolement") == "'vanne d''isolement'"
