# -*- coding: utf-8 -*-
import os
from unittest.mock import MagicMock, patch

from QGISRed.ui.digitaltwin import demand_sectors_data as ds_data
from QGISRed.ui.digitaltwin import demand_sectors_flows as flows
from QGISRed.ui.digitaltwin.qgisred_demandsectors_dialog import QGISRedDemandSectorsDialog


def test_the_default_strategy_adds_nothing_to_the_options():
    assert ds_data.build_options(0.1) == "zLimit=0.1"
    assert ds_data.build_options(0.1, ds_data.Z_ADJUST_OUTPUTS) == "zLimit=0.1"


def test_any_other_strategy_travels_in_the_options():
    assert ds_data.build_options(0.1, ds_data.Z_IGNORE_UPSTREAM) == "zLimit=0.1;zStrategy=IgnoreUpstream"


def test_an_unknown_strategy_is_not_sent():
    assert ds_data.build_options(0.1, "Other") == "zLimit=0.1"


def test_only_the_strategies_that_read_the_flow_directions_ask_for_them():
    assert ds_data.needs_flow_directions(ds_data.build_options(1, ds_data.Z_IGNORE_DOWNSTREAM))
    assert ds_data.needs_flow_directions(ds_data.build_options(1, ds_data.Z_IGNORE_UPSTREAM))
    assert not ds_data.needs_flow_directions(ds_data.build_options(1, ds_data.Z_DISCARD_LEAST_RELEVANT))
    assert not ds_data.needs_flow_directions(ds_data.build_options(1))
    assert not ds_data.needs_flow_directions(None)


def test_every_strategy_is_available_when_nothing_prevents_it():
    availability = ds_data.strategy_availability({"leastRelevant": True}, True)

    assert availability == dict.fromkeys(ds_data.Z_STRATEGIES)


def test_without_results_the_two_strategies_that_need_them_say_why():
    availability = ds_data.strategy_availability({}, False)

    assert availability[ds_data.Z_IGNORE_DOWNSTREAM] == "noResults"
    assert availability[ds_data.Z_IGNORE_UPSTREAM] == "noResults"
    assert availability[ds_data.Z_ADJUST_OUTPUTS] is None
    assert availability[ds_data.Z_DISCARD_LEAST_RELEVANT] is None


def test_the_least_relevant_meter_needs_every_meter_to_have_its_signal():
    availability = ds_data.strategy_availability({"leastRelevant": False}, True)

    assert availability[ds_data.Z_DISCARD_LEAST_RELEVANT] == "noSignal"


def test_the_capabilities_are_read_from_the_answer():
    result = ds_data.parse_identification("OK\ncapability\tleastRelevant\t0\ncapability\tother\t1")

    assert result["capabilities"] == {"leastRelevant": False, "other": True}


def test_an_answer_without_capabilities_restricts_nothing():
    assert ds_data.parse_identification("OK")["capabilities"] == {}


def test_the_predominant_direction_is_the_sign_of_the_mean_flow():
    stats = {"P1": {"Flow": {"Value": 3.0}}, "P2": {"Flow": {"Value": -0.2}}, "P3": {"Flow": {"Value": 0.0}},
             "P4": {"Flow": None}, "P5": None}

    with patch.object(flows, "getOut_StatLinksProperties", return_value=stats) as read:
        assert flows.flow_signs("results.out") == {"P1": 1, "P2": -1}

    read.assert_called_once_with("results.out", "Average")


def test_the_flows_file_holds_one_signed_link_per_line_and_is_removed_afterwards():
    with patch.object(flows, "getOut_StatLinksProperties", return_value={"P1": {"Flow": {"Value": -2}}}):
        with flows.flows_option("zLimit=0.1", "results.out") as options:
            path = options.split("flowsFile=")[1]
            assert options.startswith("zLimit=0.1;")
            assert open(path, encoding="utf-8").read() == "P1\t-1\n"

    assert not os.path.exists(path)


def _dialog(radios, results, capabilities):
    dialog = QGISRedDemandSectorsDialog.__new__(QGISRedDemandSectorsDialog)
    dialog.tr = lambda text: text
    dialog._identification = {"capabilities": capabilities}
    dialog._host = MagicMock()
    dialog._host.simulationResultsAvailable.return_value = results
    dialog._strategyRadios = radios
    return dialog


def _radios(checked):
    radios = {strategy: MagicMock() for strategy in ds_data.Z_STRATEGIES}
    for strategy, radio in radios.items():
        radio.isChecked.return_value = strategy == checked
    return radios


def test_a_disabled_strategy_explains_itself_in_its_tooltip():
    radios = _radios(ds_data.Z_ADJUST_OUTPUTS)
    dialog = _dialog(radios, results=False, capabilities={})

    dialog._updateStrategyAvailability()

    radios[ds_data.Z_IGNORE_UPSTREAM].setEnabled.assert_called_once_with(False)
    assert "model" in radios[ds_data.Z_IGNORE_UPSTREAM].setToolTip.call_args.args[0]
    radios[ds_data.Z_ADJUST_OUTPUTS].setEnabled.assert_called_once_with(True)
    radios[ds_data.Z_ADJUST_OUTPUTS].setToolTip.assert_called_once_with("")


def test_a_strategy_that_stops_being_available_returns_to_the_default():
    radios = _radios(ds_data.Z_IGNORE_DOWNSTREAM)
    dialog = _dialog(radios, results=False, capabilities={})

    dialog._updateStrategyAvailability()

    radios[ds_data.Z_ADJUST_OUTPUTS].setChecked.assert_called_once_with(True)


def test_an_available_strategy_stays_selected():
    radios = _radios(ds_data.Z_IGNORE_DOWNSTREAM)
    dialog = _dialog(radios, results=True, capabilities={})

    dialog._updateStrategyAvailability()

    radios[ds_data.Z_ADJUST_OUTPUTS].setChecked.assert_not_called()


def test_the_selected_strategy_goes_into_the_options():
    dialog = _dialog(_radios(ds_data.Z_DISCARD_LEAST_RELEVANT), True, {})
    dialog.sbZLimit = MagicMock()
    dialog.sbZLimit.value.return_value = 0.5

    assert dialog.options() == "zLimit=0.5;zStrategy=DiscardLeastRelevant"
