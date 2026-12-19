# -*- coding: utf-8 -*-
from unittest.mock import MagicMock

import QGISRed.sections.project_management_section as module
from QGISRed.sections.project_management_section import ProjectManagementSection


def makeSection(original, target):
    section = ProjectManagementSection.__new__(ProjectManagementSection)
    section.ProjectDirectory = "C:/net"
    section.NetworkName = "Net"
    section.iface = MagicMock()
    section.specificOriginalCrs = original
    section.specificCrs = target
    section.tr = lambda text: text
    section.messages = []
    section.pushMessage = lambda *a, **k: section.messages.append(a)
    return section


def patchUtils(monkeypatch, changed, errors):
    utils = MagicMock()
    monkeypatch.setattr(module.QGISRedReprojectionUtils, "projectShapefiles", staticmethod(lambda *a: ["a.shp"]))
    monkeypatch.setattr(module.QGISRedReprojectionUtils, "reprojectInPlace",
                        staticmethod(lambda *a: (changed, errors)))
    monkeypatch.setattr(module, "QGISRedLayerUtils", lambda *a: utils)
    monkeypatch.setattr(module, "QgsProject", MagicMock())
    return utils


def test_without_a_known_original_crs_the_files_are_only_relabelled(monkeypatch):
    utils = patchUtils(monkeypatch, ["a.shp"], [])
    original = MagicMock()
    original.isValid.return_value = False

    assert makeSection(original, MagicMock()).reprojectProjectFiles() is True
    utils._tryReloadExistingLayer.assert_not_called()


def test_the_open_layers_are_reloaded_in_the_new_crs(monkeypatch):
    utils = patchUtils(monkeypatch, ["a.shp"], [])
    target = MagicMock()

    assert makeSection(MagicMock(), target).reprojectProjectFiles() is True
    utils._tryReloadExistingLayer.assert_called_once_with("a.shp")
    utils._tryReloadExistingLayer.return_value.setCrs.assert_called_once_with(target)
    module.QgsProject.instance.return_value.setCrs.assert_called_once_with(target)


def test_a_failure_is_reported_and_the_project_crs_stays(monkeypatch):
    patchUtils(monkeypatch, [], [("C:/net/Net_Pipes.shp", "boom")])
    section = makeSection(MagicMock(), MagicMock())

    assert section.reprojectProjectFiles() is False
    assert "Net_Pipes.shp" in section.messages[0][0]
    module.QgsProject.instance.return_value.setCrs.assert_not_called()


def test_a_failed_reprojection_does_not_call_the_dll(monkeypatch):
    patchUtils(monkeypatch, [], [("a.shp", "boom")])
    monkeypatch.setattr(module, "QApplication", MagicMock())
    monkeypatch.setattr(module, "Qt", MagicMock())
    calls = []
    monkeypatch.setattr(module.GISRed, "ChangeCrs", lambda *a: calls.append(a))
    section = makeSection(MagicMock(), MagicMock())
    section.specificEpsg = "25830"

    section.runChangeCrs()

    assert not calls
