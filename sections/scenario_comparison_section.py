# -*- coding: utf-8 -*-
"""The elements that change between two compared scenarios, shown on the map."""
import gc
import os

from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsLayerTreeGroup, QgsLineSymbol, QgsMarkerSymbol, QgsProject, QgsProperty,
    QgsRendererCategory
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QApplication

from ..compat import SL_PROP_NAME, SL_PROP_SIZE, SL_PROP_STROKE_WIDTH
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..tools.utils import qgisred_scenario_comparison as comparison
from ..tools.utils.qgisred_filesystem_utils import DIR_RESULTS, LAYER_TYPE_CONFIG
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
        self._removeComparedResults(comparison.resultsScenario(folder, self.NetworkName)[1])
        comparison.takePending(folder)
        opened = self._openScenarioComparisonLayers()
        reference, second = comparison.scenarioNames(folder, self.NetworkName)
        if opened:
            self.pushMessage(
                self.tr("The elements that «{}» changes with respect to «{}» are in the Queries group.").format(second, reference),
                level=0, duration=8)
        self._compareScenarioResults()

    # -- Results -----------------------------------------------------------
    def _resultsDockWithResults(self):
        dock = getattr(self, "ResultDockwidget", None)
        if dock is None or not getattr(dock, "outPath", "") or not dock.TimeLabels:
            return None
        return dock if dock.isCurrentProject() else None

    def _scenarioResultsGroup(self, key):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        results = utils.getOrCreateGroup("Results")
        for child in results.children():
            if isinstance(child, QgsLayerTreeGroup) and child.name() == key:
                return child
        return None

    def _removeComparedResults(self, key):
        """Takes from the map and from the Results folder the results of the scenario compared before."""
        if not key or key == comparison.PROJECT_RESULTS:
            return
        dock = getattr(self, "ResultDockwidget", None)
        if dock is not None and dock.Scenario == key:
            dock.showScenarioResults(comparison.PROJECT_RESULTS)
        resultsFolder = os.path.join(self.ProjectDirectory, DIR_RESULTS)
        for name in ("Node", "Link"):
            layer = self._layerOfFile(os.path.join(resultsFolder, "{}_{}_{}.shp".format(self.NetworkName, key, name)))
            if layer is not None:
                QgsProject.instance().removeMapLayer(layer.id())
        group = self._scenarioResultsGroup(key)
        if group is not None and not group.children():
            group.parent().removeChildNode(group)
        gc.collect()
        comparison.removeResultFiles(resultsFolder, self.NetworkName, key)

    def _compareScenarioResults(self):
        """Simulates the compared scenario and opens its results next to the ones of the project."""
        name, key = comparison.resultsScenario(self._scenarioComparisonFolder(), self.NetworkName)
        if not key:
            return
        dock = self._resultsDockWithResults()
        if dock is None:
            # Without the results of the project there is nothing to compare the ones of the other scenario with
            self.pushMessage(
                self.tr("Run the model and compare the scenarios again to compare their results too."), level=0, duration=8)
            return
        dock.freezeCanvases()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = GISRed.ComputeComparedScenario(self.ProjectDirectory, self.NetworkName)
        finally:
            QApplication.restoreOverrideCursor()
            dock.unfreezeCanvases()
        if result == "Cancelled":
            return
        if result != "True":
            if result != "False":
                self.pushMessage(result, level=2, duration=8)
            return
        dock.openOrReloadLayerResults(key)
        group = self._scenarioResultsGroup(key)
        if group is not None:
            # The dock stays on the results of the project until the user turns to the other group
            group.setCustomProperty("qgisred_scenario_results", name)
            group.setItemVisibilityChecked(False)
        self.watchScenarioResultGroups()
        self.pushMessage(
            self.tr("The results of «{}» are in the Results group: check its group to see them.").format(name),
            level=0, duration=8)

    def watchScenarioResultGroups(self):
        """The results panel works on the group of results that is checked: only one of them at a time."""
        if getattr(self, "ProjectDirectory", "") in ("", "Temporal Folder"):
            return
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        root = QgsProject.instance().layerTreeRoot()
        results = next((group for group in root.findGroups(True)
                        if group.customProperty("qgisred_identifier") == utils.groupIdentifiers.get("Results")), None)
        if results is None:
            return
        watched = getattr(self, "_watchedResultGroups", None)
        if watched is None:
            watched = self._watchedResultGroups = set()
        for child in results.children():
            if isinstance(child, QgsLayerTreeGroup) and id(child) not in watched:
                watched.add(id(child))
                child.visibilityChanged.connect(self._onScenarioResultsGroupToggled)

    def _onScenarioResultsGroupToggled(self, node):
        if getattr(self, "_switchingScenarioResults", False) or not isinstance(node, QgsLayerTreeGroup):
            return
        results = node.parent()
        if results is None:
            return
        groups = [child for child in results.children() if isinstance(child, QgsLayerTreeGroup)]
        if len(groups) < 2 or node not in groups:
            return
        dock = self._resultsDockWithResults()
        if dock is None:
            return
        # Checking a group turns to its results; unchecking it turns back to the ones of the project
        wanted = node if node.itemVisibilityChecked() else next(
            (group for group in groups if group.name() == comparison.PROJECT_RESULTS), node)
        self._switchingScenarioResults = True
        try:
            if not dock.showScenarioResults(wanted.name()):
                wanted = next((group for group in groups if group.name() == dock.Scenario), wanted)
            for group in groups:
                group.setItemVisibilityChecked(group is wanted)
        finally:
            self._switchingScenarioResults = False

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
