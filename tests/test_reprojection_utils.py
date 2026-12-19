# -*- coding: utf-8 -*-
import os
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


class FakeCrs:
    def __init__(self, code):
        self.code = code

    def isValid(self):
        return self.code is not None

    def __eq__(self, other):
        return self.code == other.code

    def __hash__(self):
        return hash(self.code)


def writeShapefile(folder, name, content=b"old"):
    for extension in (".shp", ".shx", ".dbf"):
        (folder / (name + extension)).write_bytes(content)
    return str(folder / (name + ".shp"))


class TestListingTheProjectShapefiles:
    def test_the_shapefiles_of_every_group_are_listed_and_the_staging_folders_skipped(self, tmp_path):
        for sub in ("", "Issues", "Queries/Sectors", "Results", "_aux_Trees"):
            (tmp_path / sub).mkdir(parents=True, exist_ok=True)
            writeShapefile(tmp_path / sub, "Net_Layer")
        writeShapefile(tmp_path, "Other_Layer")

        found = QGISRedReprojectionUtils.projectShapefiles(str(tmp_path), "Net")

        names = sorted(os.path.relpath(path, tmp_path).replace("\\", "/") for path in found)
        assert names == ["Issues/Net_Layer.shp", "Net_Layer.shp", "Queries/Sectors/Net_Layer.shp", "Results/Net_Layer.shp"]


class TestReprojectingInPlace:
    def _patch(self, monkeypatch, crsOfFile, produce=True):
        def fakeLayer(path, *_):
            layer = MagicMock()
            layer.crs.return_value = crsOfFile.get(os.path.basename(path), FakeCrs(None))
            return layer

        def fakeReproject(path, target, folder, base, current):
            if not produce:
                return None, "boom"
            for extension in (".shp", ".shx", ".prj"):
                with open(os.path.join(folder, base + extension), "wb") as handle:
                    handle.write(b"new")
            return os.path.join(folder, base), ""

        monkeypatch.setattr(module, "QgsVectorLayer", fakeLayer)
        monkeypatch.setattr(QGISRedReprojectionUtils, "reprojectShapefile", staticmethod(fakeReproject))

    def test_the_files_are_overwritten_where_they_are(self, tmp_path, monkeypatch):
        path = writeShapefile(tmp_path, "Net_Pipes")
        self._patch(monkeypatch, {"Net_Pipes.shp": FakeCrs(4326)})

        changed, errors = QGISRedReprojectionUtils.reprojectInPlace([path], FakeCrs(25830), FakeCrs(4326))

        assert changed == [path] and not errors
        assert (tmp_path / "Net_Pipes.shp").read_bytes() == b"new"
        assert (tmp_path / "Net_Pipes.dbf").read_bytes() == b"old"

    def test_a_file_already_in_the_target_crs_is_left_alone(self, tmp_path, monkeypatch):
        path = writeShapefile(tmp_path, "Net_Pipes")
        self._patch(monkeypatch, {"Net_Pipes.shp": FakeCrs(25830)})

        changed, _ = QGISRedReprojectionUtils.reprojectInPlace([path], FakeCrs(25830), FakeCrs(4326))

        assert changed == []
        assert (tmp_path / "Net_Pipes.shp").read_bytes() == b"old"

    def test_a_file_without_crs_is_read_as_the_crs_the_project_had(self, tmp_path, monkeypatch):
        path = writeShapefile(tmp_path, "Net_Pipes")
        self._patch(monkeypatch, {})

        changed, _ = QGISRedReprojectionUtils.reprojectInPlace([path], FakeCrs(25830), FakeCrs(4326))

        assert changed == [path]

    def test_nothing_is_touched_when_one_file_fails(self, tmp_path, monkeypatch):
        path = writeShapefile(tmp_path, "Net_Pipes")
        self._patch(monkeypatch, {"Net_Pipes.shp": FakeCrs(4326)}, produce=False)

        changed, errors = QGISRedReprojectionUtils.reprojectInPlace([path], FakeCrs(25830), FakeCrs(4326))

        assert changed == [] and errors == [(path, "boom")]
        assert (tmp_path / "Net_Pipes.shp").read_bytes() == b"old"
