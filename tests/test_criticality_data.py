# -*- coding: utf-8 -*-
"""Criticality analysis: what the plugin derives from the files the DLL writes.

The files carry no color. The plugin works out which segments touch, gives neighbours
different colors and hands the result to the styles through a layer variable.
"""
import json
import os
import time

from QGISRed.tools.utils import qgisred_criticality_data as data

_STYLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "defaults", "layerStyles")


def test_segments_sharing_a_point_or_a_valve_are_neighbours():
    lines = [(1, (0, 0), (10, 0)), (2, (10, 0), (20, 0)), (3, (50, 0), (60, 0)), (0, (20, 0), (30, 0))]

    neighbours = data.neighbour_segments(lines, valves=[(2, 3), (3, 0)])

    assert neighbours == {1: {2}, 2: {1, 3}, 3: {2}}


def test_neighbour_segments_never_share_a_color():
    # A wheel: the hub touches every segment of the rim, and each of those its two sides
    rim = list(range(2, 12))
    neighbours = {1: set(rim)}
    for index, segment in enumerate(rim):
        neighbours[segment] = {1, rim[index - 1], rim[(index + 1) % len(rim)]}

    colors = data.segment_colors(neighbours)

    assert all(colors[a] != colors[b] for a in neighbours for b in neighbours[a])
    assert all(0 <= color < data.COLOR_COUNT for color in colors.values())


def test_more_neighbours_than_colors_still_gets_a_color():
    neighbours = {1: set(range(2, 12))}
    for segment in range(2, 12):
        neighbours[segment] = set(range(1, 12)) - {segment}

    colors = data.segment_colors(neighbours, count=4)

    assert set(colors) == set(neighbours)
    assert all(0 <= color < 4 for color in colors.values())


def test_classes_rank_the_segments_so_one_huge_value_does_not_flatten_the_rest():
    values = {1: 0.0, 2: 1.0, 3: 2.0, 4: 3.0, 5: 4.0, 6: 5000.0}

    classes = data.criticality_classes(values)

    assert classes[1] == 0, "what affects nothing is always the lowest class"
    assert classes[6] == data.CLASS_COUNT - 1
    assert [classes[s] for s in (2, 3, 4, 5, 6)] == sorted(classes[s] for s in (2, 3, 4, 5, 6))
    assert len({classes[s] for s in (2, 3, 4, 5, 6)}) == 5


def test_a_single_value_is_the_highest_class():
    assert data.criticality_classes({1: 0, 2: 7.5, 3: 7.5}) == {1: 0, 2: 4, 3: 4}


def test_class_ranges_give_the_values_of_each_class():
    values = {1: 0.0, 2: 3.0, 3: 9.0}
    classes = {1: 0, 2: 4, 3: 4}

    assert data.class_ranges(values, classes) == {0: (0.0, 0.0), 4: (3.0, 9.0)}


def test_classes_are_encoded_as_the_json_map_the_styles_read():
    encoded = data.encode_classes({2: 3, 1: 0})

    assert json.loads(encoded) == {"1": 0, "2": 3}


def test_every_style_reads_the_classes_from_the_layer_variable():
    for name in ("CriticalityLinks", "CriticalityNodes", "CriticalityRankLinks", "CriticalityRankNodes"):
        with open(os.path.join(_STYLES, name + ".qml.bak"), encoding="utf-8") as file:
            assert "json_to_map(@qgisred_criticality_classes)" in file.read(), name


def test_options_are_sent_as_key_value_lines_without_the_empty_ones():
    text = data.options_text({"unit": "mixed", "maxPipes": 20, "pipes": "", "expand": None})

    assert text == "unit=mixed\nmaxPipes=20"


def test_csv_is_written_for_a_spreadsheet(tmp_path):
    path = tmp_path / "criticality.csv"

    data.write_csv(str(path), ["No.", "Demand (l/s)"], [["1", "2.50"], ["2", "0.00"]])

    assert path.read_bytes().startswith(b"\xef\xbb\xbf"), "Excel needs the BOM to read the accents"
    assert path.read_text(encoding="utf-8-sig").splitlines() == ["No.;Demand (l/s)", "1;2.50", "2;0.00"]


def test_results_are_outdated_once_a_network_file_changes(tmp_path):
    results = tmp_path / "Queries" / "Criticality"
    results.mkdir(parents=True)
    pipes = tmp_path / "Net_Pipes.dbf"
    other = tmp_path / "Other_Pipes.dbf"
    pipes.write_bytes(b"")
    other.write_bytes(b"")
    segments = results / "Net_Criticality_Segments.dbf"
    segments.write_bytes(b"")
    now = time.time()
    os.utime(pipes, (now - 60, now - 60))
    os.utime(segments, (now - 30, now - 30))
    os.utime(other, (now, now))

    assert not data.is_outdated(str(tmp_path), "Net", str(results))

    os.utime(pipes, (now, now))
    assert data.is_outdated(str(tmp_path), "Net", str(results))


def test_without_results_nothing_is_outdated(tmp_path):
    assert not data.is_outdated(str(tmp_path), "Net", str(tmp_path / "Queries" / "Criticality"))


def test_ranking_puts_the_most_critical_first_and_sets_apart_what_affects_nothing():
    rows = [
        {"Segment": 1, "Unit": "SEGMENT", "Demand": 0.5},
        {"Segment": 2, "Unit": "SEGMENT", "Demand": 0},
        {"Segment": 3, "Unit": "SEGMENT", "Demand": 4.0},
        {"Segment": 4, "Unit": "SEGMENT", "Demand": None},
    ]
    ranked, harmless = data.ranking(rows, "Demand")
    assert [row["Segment"] for row in ranked] == [3, 1]
    assert [row["Segment"] for row in harmless] == [2, 4]


def test_ranking_orders_ties_by_pipe_id_in_natural_order():
    rows = [
        {"Segment": 7, "Unit": "PIPE", "ElemId": "P10", "Demand": 1},
        {"Segment": 8, "Unit": "PIPE", "ElemId": "P2", "Demand": 1},
    ]
    ranked, _harmless = data.ranking(rows, "Demand")
    assert [row["ElemId"] for row in ranked] == ["P2", "P10"]


def test_operations_lists_what_to_close_and_what_to_open_for_a_case():
    affected = [
        {"Segment": 1, "Id": "IV10", "Status": "TO CLOSE"},
        {"Segment": 1, "Id": "IV2", "Status": "TO CLOSE"},
        {"Segment": 1, "Id": "IV2", "Status": "TO CLOSE"},
        {"Segment": 1, "Id": "IV1", "Status": "TO OPEN"},
        {"Segment": 1, "Id": "T1", "ElemType": "Tank", "Status": "TO CLOSE"},
        {"Segment": 1, "Id": "PU1", "ElemType": "Pump", "Status": "TO CLOSE"},
        {"Segment": 1, "Id": "P5", "Status": "ISOLATED"},
        {"Segment": 2, "Id": "IV7", "Status": "TO CLOSE"},
    ]
    assert data.operations(affected, 1) == {
        "close": ["IV2", "IV10"], "controls": ["PU1"], "sources": ["T1"], "open": ["IV1"]}


def test_the_kind_groups_pumps_and_sources_and_knows_its_indicators():
    assert data.kind_of({"Unit": "TANK"}) == data.kind_of({"Unit": "PUMP"}) == "SOURCE"
    assert data.kind_of({"Unit": "SEGMENT"}) == "SEGMENT"
    assert "Length" not in data.KIND_INDICATORS["SOURCE"]
    assert data.KIND_INDICATORS["FIRE"][0] == "FireLack"


def test_share_is_a_percentage_of_the_total_when_there_is_one():
    assert data.share(5, 20) == 25.0
    assert data.share(5, 0) is None
    assert data.share(5, None) is None
