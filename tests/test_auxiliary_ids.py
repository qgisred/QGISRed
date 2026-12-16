import os
from unittest.mock import MagicMock

import pytest

from QGISRed.tools.utils import qgisred_auxiliary_ids as ids
from .conftest import REAL_QGIS


class TestBuildIdExpression:
    def test_joins_the_prefix_and_the_next_number(self):
        expression = ids.buildIdExpression("DemID", "CP", 1, 1)
        assert expression.startswith("'CP' || to_string(coalesce(maximum(")
        assert expression.endswith("+ 1, 1))")

    def test_quotes_a_prefix_with_an_apostrophe(self):
        assert ids.buildIdExpression("DemID", "C'P", 1, 1).startswith("'C''P' ||")

    def test_uses_the_increment_and_the_initial_number(self):
        assert ids.buildIdExpression("SectorID", "DS", 10, 5).endswith("+ 5, 10))")


class TestIdSettings:
    def test_a_theme_without_an_id_column_has_no_settings(self):
        assert ids.idSettings("/p", "Net", "Links") is None

    def test_missing_default_values_fall_back_to_the_factory_ones(self, tmp_path):
        assert ids.idSettings(str(tmp_path), "Net", "Consumptions") == ("DemID", "CP", 1, 1)
        assert ids.idSettings(str(tmp_path), "Net", "Sectors") == ("SectorID", "DS", 1, 1)

    def test_reads_the_project_default_values(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            ids, "readDefaultValues",
            lambda *a: {"ConsumptionPointsPrefix": "PT", "InitialConsumptionPointId": "20", "IncrementId": "5"},
        )
        assert ids.idSettings(str(tmp_path), "Net", "Consumptions") == ("DemID", "PT", 20, 5)

    def test_an_increment_below_one_is_raised_to_one(self, monkeypatch):
        monkeypatch.setattr(ids, "readDefaultValues", lambda *a: {"IncrementId": "0"})
        assert ids.idSettings("/p", "Net", "Consumptions")[3] == 1


class TestApplyAutomaticIds:
    def _layer(self, index):
        layer = MagicMock()
        layer.fields.return_value.indexFromName.return_value = index
        return layer

    def test_sets_the_default_of_the_id_column(self, tmp_path):
        layer = self._layer(2)
        assert ids.applyAutomaticIds(layer, "Consumptions", str(tmp_path), "Net") is True
        assert layer.setDefaultValueDefinition.call_args[0][0] == 2

    def test_does_nothing_without_the_id_column(self, tmp_path):
        layer = self._layer(-1)
        assert ids.applyAutomaticIds(layer, "Consumptions", str(tmp_path), "Net") is False
        layer.setDefaultValueDefinition.assert_not_called()

    def test_does_nothing_for_a_theme_without_ids(self, tmp_path):
        layer = self._layer(0)
        assert ids.applyAutomaticIds(layer, "Links", str(tmp_path), "Net") is False


@pytest.mark.skipif(not REAL_QGIS, reason="needs the real expression engine")
class TestExpressionInQgis:
    def _next(self, existing, prefix="CP", initial=1, increment=1):
        from qgis.core import QgsFeature, QgsVectorLayer, QgsVectorLayerUtils

        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=DemID:string", "t", "memory")
        layer.startEditing()
        for value in existing:
            feature = QgsFeature(layer.fields())
            feature.setAttribute("DemID", value)
            layer.addFeature(feature)
        index = layer.fields().indexFromName("DemID")
        from qgis.core import QgsDefaultValue
        layer.setDefaultValueDefinition(index, QgsDefaultValue(ids.buildIdExpression("DemID", prefix, initial, increment), False))
        return QgsVectorLayerUtils.createFeature(layer).attribute("DemID")

    def test_the_first_one_is_the_initial_number(self):
        assert self._next([], initial=10) == "CP10"

    def test_follows_the_highest_number_with_the_prefix(self):
        assert self._next(["CP1", "CP7", "CP3"], increment=2) == "CP9"

    def test_ignores_ids_of_other_prefixes_and_free_text(self):
        assert self._next(["X99", "CPabc", "CP2", None, ""]) == "CP3"
