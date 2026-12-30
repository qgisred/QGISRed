# -*- coding: utf-8 -*-
"""The elements that change between two compared scenarios, shown on the map."""
import gc
import os

from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsLineSymbol, QgsMarkerSymbol, QgsProject, QgsProperty, QgsRendererCategory
)

from ..compat import SL_PROP_NAME, SL_PROP_SIZE, SL_PROP_STROKE_WIDTH
from ..tools.utils import qgisred_scenario_comparison as comparison
from ..tools.utils.qgisred_filesystem_utils import LAYER_TYPE_CONFIG
from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils


class ScenarioComparisonSection:
    def _scenarioComparisonFolder(self):
        return os.path.join(self.ProjectDirectory, LAYER_TYPE_CONFIG["ScenarioComparison"]["subdir"])

    def _scenarioComparisonLayer(self, name):
        return self._layerOfFile(comparison.layerPath(self._scenarioComparisonFolder(), self.NetworkName, name))

    def showScenarioComparison(self):
        """Puts on the map the comparison that the scenario manager has left waiting, if there is one."""
        folder = self._scenarioComparisonFolder()
        if not comparison.hasPending(folder):
            return
        # The files of the previous comparison are replaced: their layers must let go of them
        self._removeScenarioComparisonLayers()
        comparison.takePending(folder)
        opened = self._openScenarioComparisonLayers()
        reference, second = comparison.scenarioNames(folder, self.NetworkName)
        if opened:
            self.pushMessage(
                self.tr("The elements that «{}» changes with respect to «{}» are in the Queries group.").format(second, reference),
                level=0, duration=8)

    def _removeScenarioComparisonLayers(self):
        for name in comparison.LAYERS:
            layer = self._scenarioComparisonLayer(name)
            if layer is not None:
                QgsProject.instance().removeMapLayer(layer.id())
        gc.collect()

    def _openScenarioComparisonLayers(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="ScenarioComparison")
        group = None
        opened = 0
        for name in comparison.LAYERS:
            path = comparison.layerPath(self._scenarioComparisonFolder(), self.NetworkName, name)
            if not os.path.exists(path):
                continue
            group = group or utils.getOrCreateNestedGroup([self.NetworkName] + LAYER_TYPE_CONFIG["ScenarioComparison"]["tree_path"])
            utils.openLayer(group, comparison.layerName(name))
            layer = self._scenarioComparisonLayer(name)
            if layer is None:
                continue
            if layer.featureCount() == 0:
                # Nothing of this kind changes: an empty layer would only take room in the legend
                QgsProject.instance().removeMapLayer(layer.id())
                continue
            self._styleScenarioComparisonLayer(layer, name == "Links")
            opened += 1
        return opened

    def _scenarioChangeNames(self):
        return {comparison.ADD: self.tr("Added"), comparison.REMOVE: self.tr("Removed"), comparison.CHANGE: self.tr("Modified")}

    def _scenarioElementNames(self):
        return {
            "Pipe": self.tr("Pipe"), "Valve": self.tr("Valve"), "Pump": self.tr("Pump"),
            "ServiceConnection": self.tr("Service connection"), "Junction": self.tr("Junction"), "Tank": self.tr("Tank"),
            "Reservoir": self.tr("Reservoir"), "IsolationValve": self.tr("Isolation valve"), "Meter": self.tr("Meter"),
            "Hydrant": self.tr("Hydrant"), "WashoutValve": self.tr("Washout valve"),
            "AirReleaseValve": self.tr("Air release valve"),
        }

    def _styleScenarioComparisonLayer(self, layer, isLine):
        """Green for what is added, red for what is removed and orange for what is modified; the type gives the symbol."""
        categories = []
        for change, label in self._scenarioChangeNames().items():
            color = comparison.COLORS[change]
            if isLine:
                symbol = QgsLineSymbol.createSimple(
                    {"line_color": color, "line_width": "1.1", "capstyle": "round", "joinstyle": "round"})
                widths = {key: str(value) for key, value in comparison.WIDTHS.items()}
                symbol.symbolLayer(0).setDataDefinedProperty(
                    SL_PROP_STROKE_WIDTH, QgsProperty.fromExpression(comparison.caseExpression("ElemType", widths, "1.1")))
            else:
                symbol = QgsMarkerSymbol.createSimple(
                    {"name": "circle", "color": color, "size": "2.6", "outline_color": "#ffffff", "outline_width": "0.3"})
                markers = {key: comparison.quoted(value) for key, value in comparison.MARKERS.items()}
                sizes = {key: "3.8" for key in comparison.MARKERS}
                symbol.symbolLayer(0).setDataDefinedProperty(
                    SL_PROP_NAME, QgsProperty.fromExpression(comparison.caseExpression("ElemType", markers, "'circle'")))
                symbol.symbolLayer(0).setDataDefinedProperty(
                    SL_PROP_SIZE, QgsProperty.fromExpression(comparison.caseExpression("ElemType", sizes, "2.6")))
            categories.append(QgsRendererCategory(change, symbol, label))
        layer.setRenderer(QgsCategorizedSymbolRenderer("ChangeType", categories))
        layer.setMapTipTemplate(comparison.mapTip(
            self._scenarioElementNames(), self._scenarioChangeNames(), self.tr("Layout modified")))
        layer.triggerRepaint()
        self.iface.layerTreeView().refreshLayerSymbology(layer.id())
