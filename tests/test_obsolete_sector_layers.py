# -*- coding: utf-8 -*-
"""The sector layers a previous version wrote in Auxiliary Layers/DemandSectors are offered for removal."""

import os
from unittest.mock import MagicMock

import pytest

_SECTION_MOD = "QGISRed.sections.project_management_section"


@pytest.fixture
def module():
    import importlib
    return importlib.import_module(_SECTION_MOD)


@pytest.fixture
def section(module, tmp_path):
    section = object.__new__(module.ProjectManagementSection)
    section.ProjectDirectory = str(tmp_path)
    section.NetworkName = "Net"
    section.TemporalFolder = "Temporal Folder"
    section.iface = MagicMock()
    section.isUnloading = False
    section.tr = lambda text: text
    section.pushMessage = MagicMock()
    return section


def _theme(section, *parts):
    path = os.path.join(section.ProjectDirectory, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").close()
    return path


def _layer(layerId, source):
    layer = MagicMock()
    layer.id.return_value = layerId
    layer.source.return_value = source
    return layer


def _answer(module, monkeypatch, yes):
    box = MagicMock()
    box.StandardButton.Yes = 1
    box.StandardButton.No = 2
    box.question.return_value = 1 if yes else 2
    monkeypatch.setattr(module, "QMessageBox", box)
    return box


def _project(module, monkeypatch, layers):
    project = MagicMock()
    project.mapLayers.return_value = {layer.id(): layer for layer in layers}
    project.layerTreeRoot.return_value.findLayer.return_value = None
    qgsProject = MagicMock()
    qgsProject.instance.return_value = project
    monkeypatch.setattr(module, "QgsProject", qgsProject)
    return project


def test_a_project_without_the_old_folder_is_not_asked_anything(section, module, monkeypatch):
    _theme(section, "Auxiliary Layers", "Sectors", "Zones", "Zones_Links.shp")
    box = _answer(module, monkeypatch, yes=True)

    section.removeObsoleteSectorLayers()

    box.question.assert_not_called()


def test_an_old_folder_without_shapefiles_is_not_asked_about(section, module, monkeypatch):
    _theme(section, "Auxiliary Layers", "DemandSectors", "notes.txt")
    box = _answer(module, monkeypatch, yes=True)

    section.removeObsoleteSectorLayers()

    box.question.assert_not_called()


def test_the_temporal_project_is_not_asked_about(section):
    section.ProjectDirectory = section.TemporalFolder

    assert section._hasObsoleteSectorLayers() is False


def test_answering_no_leaves_layers_and_files_as_they_are(section, module, monkeypatch):
    old = _theme(section, "Auxiliary Layers", "DemandSectors", "Zones", "Zones_Links.shp")
    _answer(module, monkeypatch, yes=False)
    project = _project(module, monkeypatch, [_layer("old", old)])
    timer = MagicMock()
    monkeypatch.setattr(module, "QTimer", timer)

    section.removeObsoleteSectorLayers()

    project.removeMapLayer.assert_not_called()
    timer.singleShot.assert_not_called()
    assert os.path.isfile(old)


def test_answering_yes_removes_only_the_layers_of_the_old_folder(section, module, monkeypatch):
    old = _theme(section, "Auxiliary Layers", "DemandSectors", "Zones", "Zones_Links.shp")
    legacy = _theme(section, "Auxiliary Layers", "DemandSectors", "Net_DemandSectors_Links.shp")
    current = _theme(section, "Auxiliary Layers", "Sectors", "Zones", "Zones_Links.shp")
    planning = _theme(section, "Auxiliary Layers", "Sectors", "DemandSectors", "DemandSectors_Links.shp")
    _answer(module, monkeypatch, yes=True)
    project = _project(module, monkeypatch, [
        _layer("old", old), _layer("legacy", legacy + "|layername=x"), _layer("current", current),
        _layer("planning", planning)])
    timer = MagicMock()
    monkeypatch.setattr(module, "QTimer", timer)
    monkeypatch.setattr(module, "QGISRedLayerUtils", MagicMock())

    section.removeObsoleteSectorLayers()

    assert sorted(call.args[0] for call in project.removeMapLayer.call_args_list) == ["legacy", "old"]
    timer.singleShot.assert_called_once_with(0, section._recycleObsoleteSectorFiles)


def test_the_whole_old_folder_goes_to_the_recycle_bin(section, module, monkeypatch):
    recycle = MagicMock(return_value=[])
    monkeypatch.setattr(module, "moveToRecycleBin", recycle)

    section._recycleObsoleteSectorFiles()

    recycle.assert_called_once_with([os.path.join(section.ProjectDirectory, "Auxiliary Layers", "DemandSectors")])
    section.pushMessage.assert_not_called()


def test_a_folder_that_cannot_be_recycled_is_told_to_the_user(section, module, monkeypatch):
    monkeypatch.setattr(module, "moveToRecycleBin", MagicMock(return_value=["left"]))

    section._recycleObsoleteSectorFiles()

    section.pushMessage.assert_called_once()


def test_the_groups_left_empty_are_removed_up_to_the_first_one_with_content(module):
    root = MagicMock()
    auxiliary = MagicMock()
    auxiliary.children.return_value = ["another layer"]
    auxiliary.parent.return_value = root
    sectors = MagicMock()
    sectors.children.return_value = []
    sectors.parent.return_value = auxiliary
    zones = MagicMock()
    zones.children.return_value = []
    zones.parent.return_value = sectors

    module.ProjectManagementSection._removeGroupWhileEmpty(zones, root)

    sectors.removeChildNode.assert_called_once_with(zones)
    auxiliary.removeChildNode.assert_called_once_with(sectors)
    root.removeChildNode.assert_not_called()


@pytest.mark.parametrize("saved, asked", [("", True), ("0.18", True), ("0.19.3", True), ("0.19.4", False), ("0.20", False)])
def test_only_a_project_saved_by_a_version_before_the_move_is_asked(section, module, monkeypatch, saved, asked):
    timer = MagicMock()
    monkeypatch.setattr(module, "QTimer", timer)
    monkeypatch.setattr(module, "QGISRedProjectIO", MagicMock())
    monkeypatch.setattr(module, "QGISRedIdentifierUtils", MagicMock())
    monkeypatch.setattr(module, "QgsProject", MagicMock())
    section._writePluginVersionToProject = MagicMock()
    section._migrateLayersToSubfolders = MagicMock()

    section._post_qgz_open({"inputs_to_restyle": [], "results_no_id": False, "results_with_id": [], "saved_version": saved})

    scheduled = [call.args[1] for call in timer.singleShot.call_args_list]
    assert (section.removeObsoleteSectorLayers in scheduled) is asked


def _metadata(section, body):
    path = os.path.join(section.ProjectDirectory, section.NetworkName + "_Metadata.txt")
    with open(path, "w", encoding="utf-8") as file:
        file.write('<?xml version="1.0" encoding="utf-16"?>\n<GISRed>%s</GISRed>' % body)


def _snapshotWith(section, module, monkeypatch, qgisVersion):
    project = MagicMock()
    project.readEntry.return_value = (qgisVersion, True)
    qgsProject = MagicMock()
    qgsProject.instance.return_value = project
    monkeypatch.setattr(module, "QgsProject", qgsProject)
    monkeypatch.setattr(module, "QGISRedLayerUtils", MagicMock(findGroupByIdentifier=MagicMock(return_value=None)))
    section._getPluginVersion = lambda: qgisVersion
    return section._collectOpenSnapshot()


def test_the_version_of_the_project_is_the_one_in_its_metadata(section, module, monkeypatch):
    _metadata(section, "<Title>Net</Title><Version>0.19.4</Version>")

    assert _snapshotWith(section, module, monkeypatch, "0.19.1")["saved_version"] == "0.19.4"


def test_without_a_version_in_the_metadata_the_one_of_the_qgis_project_is_used(section, module, monkeypatch):
    _metadata(section, "<Title>Net</Title>")

    assert _snapshotWith(section, module, monkeypatch, "0.19.1")["saved_version"] == "0.19.1"


def test_a_project_without_metadata_or_qgis_version_has_no_version(section, module, monkeypatch):
    assert _snapshotWith(section, module, monkeypatch, "")["saved_version"] == ""
