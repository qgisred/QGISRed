# -*- coding: utf-8 -*-
"""The docks of the right column are stacked in a fixed order, leaving alone the ones the user moved away."""
import pytest


class FakeDock:
    def __init__(self, name, visible=True, floating=False):
        self.name = name
        self.visible = visible
        self.floating = floating

    def isVisible(self):
        return self.visible

    def isFloating(self):
        return self.floating


class FakeMainWindow:
    def __init__(self, tabified=()):
        self.tabified = tabified
        self.splits = []

    def tabifiedDockWidgets(self, dock):
        return [dock] if dock in self.tabified else []

    def splitDockWidget(self, upper, lower, orientation):
        self.splits.append((upper.name, lower.name))


@pytest.fixture
def arrange(monkeypatch):
    # Imported here, not at module level: see the same note in test_auto_tree_info.py.
    from QGISRed.tools.utils import qgisred_ui_utils as module

    monkeypatch.setattr(module.sip, "isdeleted", lambda dock: False, raising=False)
    return module.QGISRedUIUtils.arrangeDockOrder


def test_the_docks_are_stacked_in_the_order_they_come(arrange):
    window = FakeMainWindow()
    arrange(window, [FakeDock("sectors"), FakeDock("criticality"), FakeDock("results")])
    assert window.splits == [("sectors", "criticality"), ("criticality", "results")]


def test_the_docks_that_are_not_open_are_skipped(arrange):
    window = FakeMainWindow()
    arrange(window, [FakeDock("criticality"), None, FakeDock("explorer", visible=False), FakeDock("queries")])
    assert window.splits == [("criticality", "queries")]


def test_the_docks_the_user_floated_or_tabbed_stay_where_they_are(arrange):
    tabbed = FakeDock("explorer")
    window = FakeMainWindow(tabified=[tabbed])
    arrange(window, [FakeDock("criticality", floating=True), FakeDock("results"), tabbed, FakeDock("statistics")])
    assert window.splits == [("results", "statistics")]


def test_a_single_dock_is_left_alone(arrange):
    window = FakeMainWindow()
    arrange(window, [FakeDock("results")])
    assert window.splits == []
