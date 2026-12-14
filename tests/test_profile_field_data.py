# -*- coding: utf-8 -*-
from QGISRed.ui.analysis import profile_field_data


def test_measured_profile_nodes_become_requests_and_the_answer_becomes_marker_points():
    signals = {
        "S1": {"element": "N2", "hasData": True},
        "S2": {"element": "N3", "hasData": False},
        "S3": {"element": "n4", "hasData": True},
    }
    series = [
        {"variable": "Head", "node_ids": ["N1", "N2"], "points": [(0.0, 50.0), (100.0, 48.0)]},
        {"node_ids": ["N1", "N2"], "points": [(0.0, 10.0), (100.0, 12.0)]},
        {"variable": "HeadLoss", "node_ids": ["N1", "N2"], "points": [(0.0, 0.0), (100.0, 2.0)]},
        {"variable": "Head", "node_ids": ["N2", "N3", "N4"], "points": [(100.0, 48.0), (150.0, 47.0), (220.0, 45.0)]},
    ]

    requests = profile_field_data.build_requests(series, profile_field_data.measured_elements(signals), lambda _key: "m")
    values, undated = profile_field_data.parse_values("OK\n0:1\t47.5\n3:0\t47.5\n3:2\tUNDATED\nbroken")
    shown = profile_field_data.attach(series, values)

    assert requests == "0:1\tN2\tHead\tm\n3:0\tN2\tHead\tm\n3:2\tN4\tHead\tm"
    assert undated is True
    assert shown == 2
    assert series[0]["field_points"] == [(100.0, 47.5)]
    assert series[3]["field_points"] == [(100.0, 47.5)]
    assert "field_points" not in series[1]
    assert profile_field_data.parse_values("Error: no folder") == ({}, False)
