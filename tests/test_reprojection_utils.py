# -*- coding: utf-8 -*-
from unittest.mock import MagicMock

import QGISRed.tools.utils.qgisred_reprojection_utils as module
from QGISRed.tools.utils.qgisred_reprojection_utils import QGISRedReprojectionUtils


def patchQgis(monkeypatch, valid=True, writerResult=(0, "")):
    source = MagicMock()
    source.isValid.return_value = valid
    source.dataProvider.return_value.encoding.return_value = "cp1252"
    writer = MagicMock()
    writer.writeAsVectorFormatV3.return_value = writerResult
    monkeypatch.setattr(module, "QgsVectorLayer", lambda *a: source)
    monkeypatch.setattr(module, "QgsVectorFileWriter", writer)
    monkeypatch.setattr(module, "QgsCoordinateTransform", MagicMock())
    monkeypatch.setattr(module, "QgsProject", MagicMock())
    return source, writer


def test_the_copy_is_written_beside_its_name_without_extension(monkeypatch):
    source, writer = patchQgis(monkeypatch)

    path, error = QGISRedReprojectionUtils.reprojectShapefile("a.shp", MagicMock(), "tmp", "pipes")

    assert (path, error) == (module.os.path.join("tmp", "pipes"), "")
    assert writer.writeAsVectorFormatV3.call_args[0][1] == module.os.path.join("tmp", "pipes") + ".shp"


def test_the_copy_keeps_the_encoding_of_the_source(monkeypatch):
    _, writer = patchQgis(monkeypatch)

    QGISRedReprojectionUtils.reprojectShapefile("a.shp", MagicMock(), "tmp", "pipes")

    assert writer.SaveVectorOptions.return_value.fileEncoding == "cp1252"


def test_an_unreadable_source_reports_its_path(monkeypatch):
    patchQgis(monkeypatch, valid=False)

    assert QGISRedReprojectionUtils.reprojectShapefile("a.shp", MagicMock(), "tmp", "pipes") == (None, "a.shp")


def test_a_writer_error_is_reported(monkeypatch):
    patchQgis(monkeypatch, writerResult=(1, "disk full"))

    assert QGISRedReprojectionUtils.reprojectShapefile("a.shp", MagicMock(), "tmp", "pipes") == (None, "disk full")
