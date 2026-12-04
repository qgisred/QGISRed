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


def _createSection(section, monkeypatch, answer, states):
    from QGISRed.sections import tools_section

    monkeypatch.setattr(tools_section.GISRed, "DemandSectors", MagicMock(return_value=answer), raising=False)
    section.isLayerOnEdition = MagicMock(return_value=False)
    section._demandSectorThemeStates = MagicMock(return_value=states)
    section._openIdentifiedDemandSectors = MagicMock(return_value=True)
    section.processCsharpResult = MagicMock()
    section.ProjectDirectory = "project"
    section.NetworkName = "net"
    return tools_section.GISRed.DemandSectors


def test_updating_sectors_sends_the_renames_and_reloads_only_the_loaded_themes(section, monkeypatch):
    create = _createSection(section, monkeypatch, "commit", {"Nodes": (True, True), "Links": (True, False)})

    assert section._createDemandSectors("zLimit=0.1", {"SD1": "North", "SD2": "SD1"}) is True

    create.assert_called_once_with("project", "net", "zLimit=0.1", "SD1\tNorth\nSD2\tSD1")
    section._openIdentifiedDemandSectors.assert_called_once_with({"Nodes"})
    section.processCsharpResult.assert_not_called()


def test_the_first_creation_opens_every_theme(section, monkeypatch):
    _createSection(section, monkeypatch, "commit", {"Nodes": (False, False), "Links": (False, False)})

    section._createDemandSectors("zLimit=0.1", {})

    section._openIdentifiedDemandSectors.assert_called_once_with(None)


def test_refused_names_are_reported_and_nothing_is_reloaded(section, monkeypatch):
    _createSection(section, monkeypatch, "Error^The sector 'SD2' already exists.", {"Nodes": (True, True)})

    assert section._createDemandSectors("zLimit=0.1", {"SD1": "SD2"}) is False

    section._openIdentifiedDemandSectors.assert_not_called()
    section.processCsharpResult.assert_called_once()


def test_nothing_is_created_while_a_layer_is_being_edited(section, monkeypatch):
    create = _createSection(section, monkeypatch, "commit", {})
    section.isLayerOnEdition.return_value = True

    assert section._createDemandSectors("zLimit=0.1", {}) is False

    create.assert_not_called()


def _writtenSectors(section, tmp_path):
    section.ProjectDirectory = str(tmp_path)
    aux = tmp_path / "_aux_DemandSectors"
    aux.mkdir()
    for theme in ("Nodes", "Links"):
        (aux / "DemandSectors_{}.shp".format(theme)).write_text("x")
    section.getDemandSectorizationGroup = MagicMock()
    section.openDemandSectorTheme = MagicMock()


def test_renaming_without_loaded_layers_creates_no_legend_group_and_opens_nothing(section, tmp_path):
    _writtenSectors(section, tmp_path)

    assert section._openIdentifiedDemandSectors(set()) is True

    section.getDemandSectorizationGroup.assert_not_called()
    section.openDemandSectorTheme.assert_not_called()
    assert (tmp_path / "Auxiliary Layers" / "DemandSectors" / "DemandSectors" / "DemandSectors_Nodes.shp").exists()


def test_creating_the_sectors_opens_every_theme(section, tmp_path):
    _writtenSectors(section, tmp_path)

    section._openIdentifiedDemandSectors()

    assert section.openDemandSectorTheme.call_count == 2


def test_deleting_a_theme_removes_its_layer_and_every_file_of_the_shapefile(section, monkeypatch, tmp_path):
    from QGISRed.sections import tools_section

    folder = tmp_path / "Auxiliary Layers" / "DemandSectors" / "DemandSectors"
    folder.mkdir(parents=True)
    for extension in ("shp", "dbf", "shx", "prj"):
        (folder / "DemandSectors_Links.{}".format(extension)).write_text("x")
    (folder / "DemandSectors_Nodes.shp").write_text("x")
    layer = MagicMock()
    section._demandSectorThemePath = MagicMock(return_value=str(folder / "DemandSectors_Links.shp"))
    section._demandSectorThemeLayer = MagicMock(return_value=layer)
    project = MagicMock()
    project.layerTreeRoot.return_value.findGroups.return_value = []
    monkeypatch.setattr(tools_section, "QgsProject", MagicMock(instance=MagicMock(return_value=project)))
    monkeypatch.setattr(tools_section.QTimer, "singleShot", lambda _delay, action: action())
    stop = MagicMock()
    monkeypatch.setattr(tools_section.QGISRedLayerUtils, "stopRenderingForRemoval", stop)
    section.iface = MagicMock()
    done = MagicMock()

    section._deleteDemandSectorTheme("Links", done)

    project.removeMapLayer.assert_called_once_with(layer.id())
    stop.assert_called_once()
    assert sorted(path.name for path in folder.iterdir()) == ["DemandSectors_Nodes.shp"]
    done.assert_called_once_with()


@pytest.mark.parametrize("theme, siblings, expected", [
    ("Frontiers", [], 0),
    ("Frontiers", ["DemandSectors_Polygons", "DemandSectors_Nodes"], 0),
    ("Nodes", ["DemandSectors_Frontiers", "DemandSectors_Polygons"], 1),
    ("Polygons", ["DemandSectors_Frontiers", "DemandSectors_Nodes", "DemandSectors_Links"], 3),
    ("Links", ["DemandSectors_Frontiers", "DemandSectors_MultiNodes", "DemandSectors_Polygons"], 2),
])
def test_a_theme_goes_to_its_fixed_place_in_the_legend(theme, siblings, expected):
    from QGISRed.sections.layer_management_section import LayerManagementSection

    group = MagicMock()
    group.children.return_value = [
        MagicMock(**{"layer.return_value.customProperty.return_value": "qgisred_" + name.lower()}) for name in siblings]

    assert LayerManagementSection._demandSectorThemePosition(group, theme) == expected
