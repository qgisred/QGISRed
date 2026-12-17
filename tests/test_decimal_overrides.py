import pytest

from QGISRed.tools.utils import qgisred_decimal_overrides as overrides
from .conftest import REAL_QGIS


def _writeTable(path, rows):
    from qgis.core import QgsVectorLayer, QgsFeature, QgsVectorFileWriter, QgsProject, QgsField
    from qgis.PyQt.QtCore import QVariant

    memory = QgsVectorLayer("None", "table", "memory")
    provider = memory.dataProvider()
    provider.addAttributes([QgsField("Group", QVariant.String), QgsField("Name", QVariant.String), QgsField("Value", QVariant.String)])
    memory.updateFields()
    for row in rows:
        feature = QgsFeature(memory.fields())
        feature.setAttributes(list(row))
        provider.addFeature(feature)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, str(path)[:-len(".dbf")], QgsProject.instance().transformContext(), options)


@pytest.mark.skipif(not REAL_QGIS, reason="needs the real OGR provider")
class TestReadTable:
    def test_reads_only_the_decimals_rows(self, tmp_path):
        path = tmp_path / "Net_DefaultValues.dbf"
        _writeTable(path, [
            ("Prefix", "JunctionsPrefix", "J"),
            ("Decimals", "Pipes|Diameter|Diameter||SI", "3"),
            ("Decimals", "Global|FlowUnits|FlowUnits|LPS|SI", "4"),
            ("Decimals", "Pipes|Length|Length||SI", "x"),
        ])

        assert overrides.decimalOverrides(str(path)) == {
            "Pipes|Diameter|Diameter||SI": 3,
            "Global|FlowUnits|FlowUnits|LPS|SI": 4,
        }

    def test_reads_again_when_the_table_changes(self, tmp_path):
        import os
        path = tmp_path / "Net_DefaultValues.dbf"
        _writeTable(path, [("Decimals", "Pipes|Diameter|Diameter||SI", "3")])
        assert overrides.decimalOverrides(str(path)) == {"Pipes|Diameter|Diameter||SI": 3}

        _writeTable(path, [("Decimals", "Pipes|Diameter|Diameter||SI", "5")])
        os.utime(path, (os.path.getmtime(path) + 10, os.path.getmtime(path) + 10))

        assert overrides.decimalOverrides(str(path)) == {"Pipes|Diameter|Diameter||SI": 5}
