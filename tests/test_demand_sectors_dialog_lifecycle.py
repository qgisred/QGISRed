# -*- coding: utf-8 -*-
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def section():
    # Imported here, not at module level: see the same note in test_auto_tree_info.py.
    from QGISRed.sections.tools_section import ToolsSection

    return ToolsSection()


def test_closing_the_demand_sectors_dialog_closes_it_and_forgets_it(section):
    dialog = MagicMock()
    section._demandSectorsDialog = dialog

    section.closeDemandSectorsDialog()

    dialog.close.assert_called_once_with()
    assert section._demandSectorsDialog is None


def test_closing_without_a_dialog_does_nothing(section):
    section.closeDemandSectorsDialog()

    assert getattr(section, "_demandSectorsDialog", None) is None


def _renameSection(section, monkeypatch, answer):
    from QGISRed.sections import tools_section

    monkeypatch.setattr(tools_section.GISRed, "DemandSectorsRename", MagicMock(return_value=answer), raising=False)
    section.isLayerOnEdition = MagicMock(return_value=False)
    section._demandSectorThemeStates = MagicMock(return_value={"Nodes": (True, True), "Links": (True, False)})
    section._openIdentifiedDemandSectors = MagicMock(return_value=True)
    section.processCsharpResult = MagicMock()
    section.ProjectDirectory = "project"
    section.NetworkName = "net"
    return tools_section.GISRed.DemandSectorsRename


def test_a_rename_reloads_only_the_themes_that_were_loaded(section, monkeypatch):
    rename = _renameSection(section, monkeypatch, "commit")

    assert section._renameDemandSectors({"SD1": "North", "SD2": "SD1"}) is True

    rename.assert_called_once_with("project", "net", "SD1\tNorth\nSD2\tSD1")
    section._openIdentifiedDemandSectors.assert_called_once_with({"Nodes"})
    section.processCsharpResult.assert_not_called()


def test_a_refused_rename_is_reported_and_nothing_is_reloaded(section, monkeypatch):
    _renameSection(section, monkeypatch, "Error^The sector 'SD2' already exists.")

    assert section._renameDemandSectors({"SD1": "SD2"}) is False

    section._openIdentifiedDemandSectors.assert_not_called()
    section.processCsharpResult.assert_called_once()


def test_nothing_is_renamed_while_a_layer_is_being_edited(section, monkeypatch):
    rename = _renameSection(section, monkeypatch, "commit")
    section.isLayerOnEdition.return_value = True

    assert section._renameDemandSectors({"SD1": "SD2"}) is False

    rename.assert_not_called()
