# -*- coding: utf-8 -*-
"""Tools section for QGISRed (lengths, roughness, elevation, demands, scenarios, isolated segments, tree)."""

from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QMessageBox
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsProject, QgsLayerTreeGroup, QgsSymbol, QgsCategorizedSymbolRenderer,
    QgsRendererCategory, Qgis, QgsVectorLayer, NULL,
)
import hashlib
from contextlib import contextmanager, suppress
import os
import shutil

from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from ..tools.utils.qgisred_styling_utils import QGISRedStylingUtils
from ..tools.utils.qgisred_filesystem_utils import (
    DIR_QUERIES, DIR_RESULTS, LAYER_TYPE_CONFIG, PLANNING_DEMAND_SECTORS_SUBDIR, QGISRedFileSystemUtils,
)
from ..tools.utils.qgisred_auxiliary_layers import deleteTheme
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..tools.map_tools.qgisred_multilayerSelection import QGISRedMultiLayerSelection
from ..tools.map_tools.qgisred_selectPoint import QGISRedSelectPointTool, SelectPointType
from ..compat import LAYER_TYPE_VECTOR

from ..ui.tools.qgisred_demandsectorbuilder_dialog import (QGISRedDemandSectorBuilderDialog)
from ..ui.digitaltwin.qgisred_demandsectors_dialog import QGISRedDemandSectorsDialog
from ..ui.digitaltwin import demand_sectors_data as ds_data
from ..ui.digitaltwin.demand_sectors_flows import flows_option


class _DemandSectorsHost:
    def __init__(self, section):
        self._section = section

    def createSectors(self, options, renames):
        return self._section._createDemandSectors(options, renames)

    def themeStates(self):
        return self._section._demandSectorThemeStates()

    def setThemeLoaded(self, theme, loaded):
        self._section._setDemandSectorThemeLoaded(theme, loaded)

    def deleteTheme(self, theme, done):
        self._section._deleteDemandSectorTheme(theme, done)

    def simulationResultsAvailable(self):
        return self._section._demandSectorFlowsAvailable()


class ToolsSection:
    """Calculate lengths, set/convert roughness, interpolate elevation, demand sectors, scenario/demands manager."""

    def runCalculateLengths(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        # Process
        if not self.getSelectedFeaturesIds():
            return

        ids = ""
        for key in self.selectedIds:
            ids = ids + key + ":" + str(self.selectedIds[key]) + ";"

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.CalculateLengths(self.ProjectDirectory, self.NetworkName, ids)
        QApplication.restoreOverrideCursor()

        self.processCsharpResult(resMessage, self.tr("No issues ocurred"))

    def runElevationInterpolation(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        self.ElevationFiles = ""
        qfd = QFileDialog()
        path = ""
        filter = "asc(*.asc)"
        f = QFileDialog.getOpenFileNames(qfd, "Select ASC file", path, filter)
        if not f[1] == "":
            for fil in f[0]:
                self.ElevationFiles = self.ElevationFiles + fil + ";"

            # Process
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            resMessage = GISRed.ElevationInterpolation(self.ProjectDirectory, self.NetworkName, self.ElevationFiles)
            QApplication.restoreOverrideCursor()

            self.processCsharpResult(resMessage, self.tr("Any elevation has been estimated"))

    def runSetRoughness(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        # Process
        if not self.getSelectedFeaturesIds():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.SetRoughness(self.ProjectDirectory, self.NetworkName, self.linkIds)
        QApplication.restoreOverrideCursor()

        self.processCsharpResult(resMessage, self.tr("No issues ocurred"))

    def runConvertRoughness(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        # Process
        if not self.getSelectedFeaturesIds():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.ConvertRoughness(self.ProjectDirectory, self.NetworkName, self.linkIds)
        QApplication.restoreOverrideCursor()

        self.processCsharpResult(resMessage, self.tr("No issues ocurred"))

    def _getExternalLoadedLayers(self):
        points, lines, polygons = [], [], []
        for layer in QGISRedLayerUtils().getLayers():
            if layer is None:
                continue
            if layer.type() != LAYER_TYPE_VECTOR:
                continue
            if layer.customProperty("qgisred_identifier"):
                continue
            geom_type = layer.geometryType()
            path = layer.source()
            if geom_type == 0:
                points.append(path)
            elif geom_type == 1:
                lines.append(path)
            elif geom_type == 2:
                polygons.append(path)
        result = ""
        if points:
            result += "[POINT]" + ";".join(points)
        if lines:
            result += "[LINE]" + ";".join(lines)
        if polygons:
            result += "[POLYGON]" + ";".join(polygons)
        return result

    def _getSelectedAuxiliaryLayerFids(self):
        selected = []

        for layer in QGISRedLayerUtils().getLayers():
            if layer is None:
                continue
            if layer.type() != LAYER_TYPE_VECTOR:
                continue

            fids = [str(feature.id()) for feature in layer.getSelectedFeatures()]
            if not fids:
                continue

            path = self.getLayerPath(layer)
            if path is None or path == "":
                path = layer.source()

            selected.append(path + "|" + ",".join(fids))

        return ";;".join(selected)

    def _getDemandBuilderPointLayers(self):
        points = []
        demand_builder_id = QGISRedLayerUtils.groupIdentifiers.get("DemandBuilder")
        root = QgsProject.instance().layerTreeRoot()

        for layer in QGISRedLayerUtils().getLayers():
            if layer is None:
                continue
            if layer.type() != LAYER_TYPE_VECTOR:
                continue
            if layer.geometryType() != 0:
                continue
            if not layer.customProperty("qgisred_identifier"):
                continue

            layer_node = root.findLayer(layer.id())
            if layer_node is None:
                continue

            parent = layer_node.parent()
            while parent is not None:
                if isinstance(parent, QgsLayerTreeGroup):
                    if parent.customProperty("qgisred_identifier") == demand_builder_id:
                        points.append(layer.source())
                        break
                    if parent.name() in ("DemandBuilder", "Demand Builder"):
                        points.append(layer.source())
                        break
                parent = parent.parent()

        result = ""
        if points:
            result = "[POINT]" + ";".join(points)
        return result

    def _getDemandBuilderLineLayers(self):
        lines = []
        demand_builder_id = QGISRedLayerUtils.groupIdentifiers.get("DemandBuilder")
        root = QgsProject.instance().layerTreeRoot()

        for layer in QGISRedLayerUtils().getLayers():
            if layer is None:
                continue
            if layer.type() != LAYER_TYPE_VECTOR:
                continue
            if layer.geometryType() != 1:
                continue
            if not layer.customProperty("qgisred_identifier"):
                continue

            layer_node = root.findLayer(layer.id())
            if layer_node is None:
                continue

            parent = layer_node.parent()
            while parent is not None:
                if isinstance(parent, QgsLayerTreeGroup):
                    if parent.customProperty("qgisred_identifier") == demand_builder_id:
                        lines.append(layer.source())
                        break
                    if parent.name() in ("DemandBuilder", "Demand Builder"):
                        lines.append(layer.source())
                        break
                parent = parent.parent()

        result = ""
        if lines:
            result = "[LINE]" + ";".join(lines)
        return result

    def _getDemandBuilderSectorLayers(self):
        polygons = []
        demand_builder_id = QGISRedLayerUtils.groupIdentifiers.get("DemandBuilder")
        root = QgsProject.instance().layerTreeRoot()

        for layer in QGISRedLayerUtils().getLayers():
            if layer is None:
                continue

            if layer.type() != LAYER_TYPE_VECTOR:
                continue

            if layer.geometryType() != 2:
                continue

            layer_node = root.findLayer(layer.id())
            if layer_node is None:
                continue

            in_demand_builder_group = False

            parent = layer_node.parent()
            while parent is not None:
                if isinstance(parent, QgsLayerTreeGroup):
                    if parent.customProperty("qgisred_identifier") == demand_builder_id:
                        in_demand_builder_group = True
                        break

                    if parent.name() in ("DemandBuilder", "Demand Builder"):
                        in_demand_builder_group = True
                        break

                parent = parent.parent()

            if not in_demand_builder_group:
                continue

            source = layer.source().split("|")[0]

            if not source:
                continue

            polygons.append(source)

        if not polygons:
            return ""

        return "[POLYGON]" + ";".join(polygons)

    def runDemandBuilder(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        self.getSelectedFeaturesIds()
        ids = ""
        if "Junctions" in self.selectedIds:
            ids = "Junctions:" + str(self.selectedIds["Junctions"]) + ";"

        if "ServiceConnections" in self.selectedIds:
            ids += "ServiceConnections:" + str(self.selectedIds["ServiceConnections"]) + ";"

        externalLayers = self._getExternalLoadedLayers()
        qgisredPointLayers = self._getDemandBuilderPointLayers()
        qgisredLineLayers = self._getDemandBuilderLineLayers()
        qgisredSectorLayers = self._getDemandBuilderSectorLayers()
        selectedAuxiliaryLayerFids = self._getSelectedAuxiliaryLayerFids()

        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.especificComplementaryLayers = ["ServiceConnections"]
        resMessage = GISRed.DemandBuilder(
            self.ProjectDirectory,
            self.NetworkName,
            ids,
            externalLayers,
            qgisredPointLayers,
            qgisredLineLayers,
            qgisredSectorLayers,
            selectedAuxiliaryLayerFids
        )
        QApplication.restoreOverrideCursor()

        self.processCsharpResult(resMessage, "", layerType="demandBuilder")

    def runScenarioManager(self):
        # It may be coming back from selecting on the map: the pick ends and its select tool is put away.
        self.endPendingSelect()
        selectTool = self.myMapTools.get("selectElements")
        if self._scenarioManagerSelecting and selectTool is not None and self.iface.mapCanvas().mapTool() is selectTool:
            self.iface.mapCanvas().unsetMapTool(selectTool)
        self._scenarioManagerSelecting = False
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        if not self.getSelectedFeaturesIds():
            return

        ids = ""
        for key in self.selectedIds:
            ids = ids + key + ":" + str(self.selectedIds[key]) + ";"

        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.ScenarioManager(self.ProjectDirectory, self.NetworkName, ids)
        QApplication.restoreOverrideCursor()

        if resMessage == "Select":
            self._selectForScenarioManager()
            return
        if self._scenarioManagerBlockedLayers:
            self._scenarioManagerBlockedLayers = False
            self.blockLayers(False)
        self.processCsharpResult(resMessage, "")
        self.setActiveScenario()
        self.showScenarioComparison()
        if resMessage == "commit^reopen":
            # The dialog closed only for the project to take another scenario: it comes back with the layers reloaded.
            QTimer.singleShot(0, self.runScenarioManager)

    _scenarioManagerSelecting = False
    _scenarioManagerBlockedLayers = False

    def _selectForScenarioManager(self):
        """The dialog stays alive in the DLL while the user selects; its layers must not be edited meanwhile."""
        self._scenarioManagerBlockedLayers = True
        self.blockLayers(True)
        tool = "selectElements"
        canvas = self.iface.mapCanvas()
        self.myMapTools[tool] = QGISRedMultiLayerSelection(self.iface, canvas, self.selectElementsButton)
        canvas.setMapTool(self.myMapTools[tool])
        self._scenarioManagerSelecting = True
        self.beginPendingSelect(
            tool, self.runScenarioManager, alsoKeep=[self.scenarioManagerButton],
            notice=(
                self.tr("Select the elements on the map and go back to the Scenario manager when you are done."),
                self.tr("Back to the Scenario manager"),
            ),
        )

    def runDemandSectors(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        if not self._hasDemandSectorMeters():
            message = self.tr("The project has no flow or level meters, so the demand sectors cannot be identified.")
            self.pushMessage(message, level=1, duration=5)
            return

        dialog = getattr(self, "_demandSectorsDialog", None)
        if dialog is None:
            dialog = QGISRedDemandSectorsDialog(
                self._identifyDemandSectors, _DemandSectorsHost(self), self.iface.mainWindow())
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.destroyed.connect(self._demandSectorsDialogClosed)
            self._demandSectorsDialog = dialog
            QgsProject.instance().layersAdded.connect(dialog.scheduleThemeRefresh)
            QgsProject.instance().layersRemoved.connect(dialog.scheduleThemeRefresh)
        dialog.refreshThemes()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _demandSectorsDialogClosed(self, *_args):
        self._demandSectorsDialog = None

    def closeDemandSectorsDialog(self):
        dialog = getattr(self, "_demandSectorsDialog", None)
        self._demandSectorsDialog = None
        if dialog is not None:
            with suppress(Exception):
                dialog.close()

    def _createDemandSectors(self, options, renames):
        if self.isLayerOnEdition():
            return False
        states = self._demandSectorThemeStates()
        written = any(exists for exists, _ in states.values())
        reopen = {theme for theme, (_, loaded) in states.items() if loaded} if written else None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            with self._demandSectorOptions(options) as complete:
                resMessage = GISRed.DemandSectors(
                    self.ProjectDirectory, self.NetworkName, complete, ds_data.renames_text(renames))
        finally:
            QApplication.restoreOverrideCursor()

        resMessage = resMessage.replace("\x00", "").strip() if resMessage else resMessage
        if resMessage != "commit" or not self._openIdentifiedDemandSectors(reopen):
            self.processCsharpResult(resMessage, "")
            return False
        return True

    def _demandSectorThemePath(self, theme):
        name = ds_data.SECTORIZATION
        path = os.path.join(self.ProjectDirectory, PLANNING_DEMAND_SECTORS_SUBDIR, "{}_{}.shp".format(name, theme))
        # Open layers are matched against the resolved path, which a plain join never equals on Windows.
        return QGISRedFileSystemUtils(self.ProjectDirectory, self.NetworkName, self.iface).getUniformedPath(path)

    def _demandSectorThemeLayer(self, theme):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils._findLayerByPath(self._demandSectorThemePath(theme))

    def _demandSectorThemeStates(self):
        paths = {theme: self._demandSectorThemePath(theme) for theme in ds_data.THEMES}
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        loaded = utils._findLayersByPaths(paths.values())
        return {theme: (os.path.isfile(path), path in loaded) for theme, path in paths.items()}

    def _setDemandSectorThemeLoaded(self, theme, loaded):
        if loaded and self._demandSectorThemeLayer(theme) is None:
            self.openPlanningDemandSectorTheme(theme)
        elif not loaded:
            self._removeDemandSectorLayer(theme)

    def _removeDemandSectorLayer(self, theme):
        layer = self._demandSectorThemeLayer(theme)
        if layer is None:
            return
        QGISRedLayerUtils.stopRenderingForRemoval(self.iface)
        QgsProject.instance().removeMapLayer(layer.id())
        self.iface.mapCanvas().refreshAllLayers()

    def _deleteDemandSectorTheme(self, theme, done):
        path = self._demandSectorThemePath(theme)
        self._removeDemandSectorLayer(theme)
        # The file stays open until the event loop destroys the layer.
        QTimer.singleShot(0, lambda: self._deleteDemandSectorThemeFiles(path, done))

    def _deleteDemandSectorThemeFiles(self, path, done):
        error = deleteTheme(path)
        folder = os.path.dirname(path)
        for emptyFolder in (folder, os.path.dirname(folder)):
            if os.path.isdir(emptyFolder) and not os.listdir(emptyFolder):
                with suppress(OSError):
                    os.rmdir(emptyFolder)
        for identifier in ("qgisred_planningdemandsectors", "qgisred_sectors"):
            for group in QgsProject.instance().layerTreeRoot().findGroups(True):
                if group.customProperty("qgisred_identifier") == identifier and not group.children():
                    group.parent().removeChildNode(group)
        if error:
            self.pushMessage(self.tr("Error"), error, level=2)
        done()

    def _openDemandSectorThemes(self, resMessage):
        if not (resMessage and resMessage.startswith("commit/demandSectorBuilder^")):
            return False
        payload = resMessage.split("^")[1:]

        createdSectorizations = []
        createdThemes = []

        for part in payload:
            if part.startswith("sectorizations="):
                createdSectorizations = [
                    s.strip()
                    for s in part.split("=", 1)[1].split(";")
                    if s.strip()
                ]

            elif part.startswith("themes="):
                createdThemes = [
                    s.strip()
                    for s in part.split("=", 1)[1].split("|")
                    if s.strip()
                ]

        for sectorizationName in createdSectorizations:
            self.getDemandSectorizationGroup(sectorizationName)

        for theme in createdThemes:
            parts = theme.split(";", 1)

            if len(parts) != 2:
                continue

            sectorizationName = parts[0].strip()
            themeName = parts[1].strip()

            if sectorizationName and themeName:
                self.openDemandSectorTheme(sectorizationName, themeName)
        return True

    def _openIdentifiedDemandSectors(self, onlyThemes=None):
        auxFolder = os.path.join(self.ProjectDirectory, "_aux_DemandSectors")
        if not os.path.isdir(auxFolder):
            return False
        themes = []
        for name in sorted(os.listdir(auxFolder)):
            base, extension = os.path.splitext(name)
            if extension.lower() == ".shp":
                themes.append(base.rpartition("_")[2])
        target = os.path.join(self.ProjectDirectory, PLANNING_DEMAND_SECTORS_SUBDIR)
        os.makedirs(target, exist_ok=True)
        for name in os.listdir(auxFolder):
            shutil.copy2(os.path.join(auxFolder, name), os.path.join(target, name))
        shutil.rmtree(auxFolder)
        for theme in themes:
            if onlyThemes is None or theme in onlyThemes:
                self.openPlanningDemandSectorTheme(theme)
        return True

    def _hasDemandSectorMeters(self):
        for layer in self.getLayers():
            if layer is None or layer.customProperty("qgisred_identifier") != "qgisred_meters":
                continue
            index = layer.fields().indexOf("MeterType")
            if index < 0:
                return layer.featureCount() > 0
            return ds_data.has_sector_meters(feature.attribute(index) for feature in layer.getFeatures())
        return False

    def _demandSectorBaseResults(self):
        return os.path.join(self.ProjectDirectory, DIR_RESULTS, "{}_Base.out".format(self.NetworkName))

    def _demandSectorFlowsAvailable(self):
        return os.path.isfile(self._demandSectorBaseResults())

    @contextmanager
    def _demandSectorOptions(self, options):
        if not ds_data.needs_flow_directions(options) or not self._demandSectorFlowsAvailable():
            yield options
            return
        with flows_option(options, self._demandSectorBaseResults()) as complete:
            yield complete

    def _identifyDemandSectors(self, options):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            with self._demandSectorOptions(options) as complete:
                return GISRed.DemandSectorsIdentify(self.ProjectDirectory, self.NetworkName, complete)
        except Exception as exc:
            return "Error: {}".format(exc)
        finally:
            QApplication.restoreOverrideCursor()

    def runDemandSectorBuilder(self):
        if not self.checkDependencies():
            return

        self.defineCurrentProject()

        if not self.isValidProject():
            return

        if self.isLayerOnEdition():
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        resMessage = GISRed.DemandSectorBuilder(self.ProjectDirectory, self.NetworkName)

        QApplication.restoreOverrideCursor()

        if resMessage:
            resMessage = resMessage.replace("\x00", "").strip()

        if self._openDemandSectorThemes(resMessage):
            return

        if resMessage in ("Cancelled", "True", "commit"):
            return

        if resMessage:
            QMessageBox.warning(None, "QGISRed", resMessage)

    def runDemandSectorBuilderPython(self):

        if not self.checkDependencies():
            return

        self.defineCurrentProject()

        if not self.isValidProject():
            return

        if self.isLayerOnEdition():
            return

        self.demandSectorBuilderPythonDialog = (
            QGISRedDemandSectorBuilderDialog(
                self.iface.mainWindow()
            )
        )

        self.demandSectorBuilderPythonDialog.config(
            self.iface,
            self.ProjectDirectory,
            self.NetworkName,
            self._applyDemandSectorBuilderStyle
        )

        self.demandSectorBuilderPythonDialog.exec()

    """Isolated Segments"""

    def runIsolatedSegments(self, point):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        resMessage = "Select"
        if point is True or point is False:
            point = ""
            self.gisredDll = None
        if not point == "":
            point = self.transformPoint(point)
            pointCode = str(point.x()) + ":" + str(point.y())
            resMessage = self._computeIsolatedSegments(pointCode)

        self._handleIsolatedSegmentsResult(resMessage, "pointIsolatedSegment")

    def runAutoIsolatedSegments(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        pointCode = self._readIncidencePoint()
        if pointCode is None:
            self.runIsolatedSegments(False)
            return

        self.gisredDll = None
        resMessage = self._computeIsolatedSegments(pointCode)
        self._handleIsolatedSegmentsResult(resMessage, "pointIsolatedSegment")

    def _computeIsolatedSegments(self, pointCode):
        if self.gisredDll is None:
            self.gisredDll = GISRed.CreateInstance()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.IsolatedSegments(self.gisredDll, self.ProjectDirectory, self.NetworkName, pointCode)
        QApplication.restoreOverrideCursor()
        return resMessage

    def _handleIsolatedSegmentsResult(self, resMessage, tool):
        if resMessage in ("False", "Cancelled"):
            return
        if resMessage == "Select":
            self.blockLayers(True)
            self.myMapTools[tool] = QGISRedSelectPointTool(self.isolatedSegmentsButton, self, self.runIsolatedSegments, SelectPointType.Line, cursor=":/images/iconIsolatedSegments.svg")
            self.iface.mapCanvas().setMapTool(self.myMapTools[tool])
            return
        if "shps" in resMessage:
            if tool in self.myMapTools.keys() and self.iface.mapCanvas().mapTool() is self.myMapTools[tool]:
                self.iface.mapCanvas().unsetMapTool(self.myMapTools[tool])
                self.isolatedSegmentsButton.setChecked(False)
            self.gisredDll = None
        self.blockLayers(False)
        self.processCsharpResult(resMessage, "", layerType="isolatedSegments")

    def _readIncidencePoint(self):
        """The "x:y" string IsolatedSegments needs, read off the INCIDENCE node
        WriteIsolatedNodes stamps on its own run -- the exact point the user originally
        clicked. It's already in the project's own CRS (the one the DLL writes shapefiles
        in), so unlike a fresh canvas click it needs no transformPoint."""
        nodesPath = os.path.join(
            self.ProjectDirectory, LAYER_TYPE_CONFIG["IsolatedSegments"]["subdir"],
            self.NetworkName + "_IsolatedSegments_Nodes.shp"
        )
        if not os.path.exists(nodesPath):
            return None

        nodesLayer = QgsVectorLayer(nodesPath, "temp", "ogr")
        if not nodesLayer.isValid():
            return None
        if nodesLayer.fields().indexFromName("NodeType") < 0:
            return None

        for feature in nodesLayer.getFeatures():
            if feature["NodeType"] != "INCIDENCE":
                continue
            point = feature.geometry().asPoint()
            return str(point.x()) + ":" + str(point.y())

        return None

    def _applyDemandBuilderStyle(self, vlayer, sourceName=""):
        """Style a Demand Builder auxiliary layer.

        The style is a QML looked up per theme (see setDemandBuilderStyle); it lives in
        QGISRedStylingUtils so that openLayer can apply it when a layer is opened rather
        than every caller remembering to.

        The base demand column is passed on only when the DLL just named one: it is empty
        on every other path — project open, layer manager — and the style resolves it from
        the layer instead, which is the only thing that knows how the user named it.
        """
        from ..tools.utils.qgisred_styling_utils import QGISRedStylingUtils

        baseDemandField = getattr(self, "_demandBuilderNewBaseDemandFieldName", "")
        QGISRedStylingUtils(self.ProjectDirectory, self.NetworkName, self.iface).setDemandBuilderStyle(
            vlayer, sourceName, baseDemandField
        )

    """Demand Sectors"""

    def _colorForSectorId(self, sector_id, pastel=False):
        text = "" if sector_id is None else str(sector_id).strip()

        if text == "" or text.lower() in ("null", "undefined"):
            return QColor("orange")

        normalized = text.lower()

        digest = hashlib.md5(
            normalized.encode("utf-8"),
            usedforsecurity=False
        ).hexdigest()

        hue = int(digest[:8], 16) % 360

        color = QColor()
        if pastel:
            color.setHsv(hue, 70, 250)
        else:
            color.setHsv(hue, 180, 220)

        return color

    def _applyDemandSectorBuilderStyle(
        self,
        vlayer,
        themeName=None
    ):
        normalized_theme = (
            ""
            if themeName is None
            else str(themeName).strip().lower()
        )

        if normalized_theme == "nodes" or normalized_theme == "multinodes":
            self._applyDemandSectorNodeBasedStyle(vlayer)
            return

        if normalized_theme == "links":
            self._applyDemandSectorLinksStyle(vlayer)
            return

        if normalized_theme == "multilinks":
            self._applyDemandSectorMultiLinksStyle(vlayer)
            return

        if normalized_theme == "frontiers":
            self._applyDemandSectorFrontiersStyle(vlayer)
            return

        layer_name = os.path.splitext(
            os.path.basename(
                vlayer.source().split("|")[0]
            )
        )[0].lower()

        if layer_name.endswith("_nodes"):
            self._applyDemandSectorNodesStyle(vlayer)
        elif layer_name.endswith("_links"):
            self._applyDemandSectorLinksStyle(vlayer)
        elif layer_name.endswith("_frontiers"):
            self._applyDemandSectorFrontiersStyle(vlayer)

    def _applyDemandSectorNodeBasedStyle(self, vlayer):
        sector_field_index = vlayer.fields().indexFromName("SectorID")

        if sector_field_index == -1:
            return

        sector_ids = set()
        has_undeclared = False

        for feature in vlayer.getFeatures():
            raw_sector_id = feature[sector_field_index]

            sector_id = (
                ""
                if raw_sector_id is None
                else str(raw_sector_id).strip()
            )

            if (
                sector_id == ""
                or sector_id.lower() in ("null", "undefined")
            ):
                has_undeclared = True
            else:
                sector_ids.add(sector_id)

        categories = []

        if has_undeclared:
            symbol = QgsSymbol.defaultSymbol(
                vlayer.geometryType()
            )

            symbol.setColor(QColor("orange"))

            categories.append(
                QgsRendererCategory(
                    "Undeclared",
                    symbol,
                    "Undeclared"
                )
            )

        for sector_id in sorted(
            sector_ids,
            key=str.casefold
        ):
            symbol = QgsSymbol.defaultSymbol(
                vlayer.geometryType()
            )

            symbol.setColor(
                self._colorForSectorId(sector_id, pastel=True)
            )

            categories.append(
                QgsRendererCategory(
                    sector_id,
                    symbol,
                    sector_id
                )
            )

        sector_expression = (
            "CASE "
            "WHEN \"SectorID\" IS NULL "
            "OR trim(to_string(\"SectorID\")) = '' "
            "OR lower(trim(to_string(\"SectorID\"))) "
            "IN ('null', 'undefined') "
            "THEN 'Undeclared' "
            "ELSE trim(to_string(\"SectorID\")) "
            "END"
        )

        renderer = QgsCategorizedSymbolRenderer(
            sector_expression,
            categories
        )

        vlayer.setRenderer(renderer)

        QGISRedStylingUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        ).translateRendererLabels(vlayer)

        vlayer.triggerRepaint()

    def _applyDemandSectorLinksStyle(self, vlayer):
        sector_field_index = vlayer.fields().indexFromName(
            "SectorID"
        )

        frontier_field_index = vlayer.fields().indexFromName(
            "Frontier"
        )

        if (
            sector_field_index == -1
            or frontier_field_index == -1
        ):
            return

        non_frontier_sector_ids = set()
        has_undeclared_non_frontier = False

        for feature in vlayer.getFeatures():
            raw_frontier = feature[frontier_field_index]

            frontier = (
                ""
                if raw_frontier is None
                else str(raw_frontier).strip()
            )

            if frontier == "1":
                continue

            raw_sector_id = feature[sector_field_index]

            sector_id = (
                ""
                if raw_sector_id is None
                else str(raw_sector_id).strip()
            )

            if (
                sector_id == ""
                or sector_id.lower() in ("null", "undefined")
            ):
                has_undeclared_non_frontier = True
            else:
                non_frontier_sector_ids.add(sector_id)

        categories = []

        frontier_symbol = QgsSymbol.defaultSymbol(
            vlayer.geometryType()
        )

        frontier_symbol.setColor(QColor("gray"))
        frontier_symbol.setWidth(0.7)

        categories.append(
            QgsRendererCategory(
                "FRONTIER",
                frontier_symbol,
                "Frontier"
            )
        )

        if has_undeclared_non_frontier:
            undeclared_symbol = QgsSymbol.defaultSymbol(
                vlayer.geometryType()
            )

            undeclared_symbol.setColor(QColor("orange"))

            categories.append(
                QgsRendererCategory(
                    "Undeclared",
                    undeclared_symbol,
                    "Undeclared"
                )
            )

        for sector_id in sorted(
            non_frontier_sector_ids,
            key=str.casefold
        ):
            symbol = QgsSymbol.defaultSymbol(
                vlayer.geometryType()
            )

            symbol.setColor(
                self._colorForSectorId(sector_id)
            )

            symbol.setWidth(0.7)

            categories.append(
                QgsRendererCategory(
                    sector_id,
                    symbol,
                    sector_id
                )
            )

        renderer_expression = (
            "CASE "
            "WHEN coalesce("
            "trim(to_string(\"Frontier\")), '') = '1' "
            "THEN 'FRONTIER' "

            "WHEN \"SectorID\" IS NULL "
            "OR trim(to_string(\"SectorID\")) = '' "
            "OR lower(trim(to_string(\"SectorID\"))) "
            "IN ('null', 'undefined') "
            "THEN 'Undeclared' "

            "ELSE trim(to_string(\"SectorID\")) "
            "END"
        )

        renderer = QgsCategorizedSymbolRenderer(
            renderer_expression,
            categories
        )

        vlayer.setRenderer(renderer)

        QGISRedStylingUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        ).translateRendererLabels(vlayer)

        vlayer.triggerRepaint()

    def _applyDemandSectorMultiLinksStyle(self, vlayer):
        sector_field_index = vlayer.fields().indexFromName("SectorID")

        if sector_field_index == -1:
            return

        sector_ids = set()
        has_undeclared = False

        for feature in vlayer.getFeatures():
            raw_sector_id = feature[sector_field_index]

            sector_id = (
                ""
                if raw_sector_id is None
                else str(raw_sector_id).strip()
            )

            if (
                sector_id == ""
                or sector_id.lower() in ("null", "undefined")
            ):
                has_undeclared = True
            else:
                sector_ids.add(sector_id)

        categories = []

        if has_undeclared:
            undeclared_symbol = QgsSymbol.defaultSymbol(
                vlayer.geometryType()
            )

            undeclared_symbol.setColor(QColor("orange"))
            undeclared_symbol.setWidth(0.7)

            categories.append(
                QgsRendererCategory(
                    "Undeclared",
                    undeclared_symbol,
                    "Undeclared"
                )
            )

        for sector_id in sorted(
            sector_ids,
            key=str.casefold
        ):
            symbol = QgsSymbol.defaultSymbol(
                vlayer.geometryType()
            )

            symbol.setColor(
                self._colorForSectorId(sector_id)
            )

            symbol.setWidth(0.7)

            categories.append(
                QgsRendererCategory(
                    sector_id,
                    symbol,
                    sector_id
                )
            )

        renderer_expression = (
            "CASE "
            "WHEN \"SectorID\" IS NULL "
            "OR trim(to_string(\"SectorID\")) = '' "
            "OR lower(trim(to_string(\"SectorID\"))) "
            "IN ('null', 'undefined') "
            "THEN 'Undeclared' "
            "ELSE trim(to_string(\"SectorID\")) "
            "END"
        )

        renderer = QgsCategorizedSymbolRenderer(
            renderer_expression,
            categories
        )

        vlayer.setRenderer(renderer)

        QGISRedStylingUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        ).translateRendererLabels(vlayer)

        vlayer.triggerRepaint()

    def _applyDemandSectorFrontiersStyle(self, vlayer):
        status_field = vlayer.fields().indexFromName("Status")

        if status_field == -1:
            return

        categories = []

        styles = {
            "OPEN": QColor(60, 170, 210),
            "CLOSED": QColor("red"),
            "IGNORE": QColor(210, 210, 210)
        }

        for status, color in styles.items():
            symbol = QgsSymbol.defaultSymbol(
                vlayer.geometryType()
            )

            symbol.symbolLayer(0).setShape(
                Qgis.MarkerShape.Star
            )

            symbol.setColor(color)
            symbol.setSize(6)

            categories.append(
                QgsRendererCategory(
                    status,
                    symbol,
                    status
                )
            )

        renderer = QgsCategorizedSymbolRenderer(
            'upper(trim("Status"))',
            categories
        )

        vlayer.setRenderer(renderer)

        QGISRedStylingUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        ).translateRendererLabels(vlayer)

        vlayer.triggerRepaint()

    """Tree"""

    def runTree(self, point):
        self.endPendingSelect()
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        point1 = ""
        if point is not False:
            point = self.transformPoint(point)
            point1 = str(point.x()) + ":" + str(point.y())

        tool = "treeNode"
        if tool in self.myMapTools.keys() and self.iface.mapCanvas().mapTool() is self.myMapTools[tool]:
            self.iface.mapCanvas().unsetMapTool(self.myMapTools[tool])

        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.Tree(self.ProjectDirectory, self.NetworkName, point1)
        QApplication.restoreOverrideCursor()

        self._handleTreeResult(resMessage)

    def runAutoTree(self, layerId):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        treeInfo = self._readAutoTreeInfo(layerId)
        if treeInfo is None:
            self.runTree(False)
            return
        treeName, root, functionCostCode, ignoreClosedPipes = treeInfo

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.AutoTree(
            self.ProjectDirectory, self.NetworkName,
            treeName, root, functionCostCode, ignoreClosedPipes
        )
        QApplication.restoreOverrideCursor()

        self._handleTreeResult(resMessage)

    def _handleTreeResult(self, resMessage):
        if resMessage in ("False", "Cancelled"):
            return
        if resMessage == "Select":
            self.selectPointToTree()
            self.beginPendingSelect("treeNode", lambda: self.runTree(False))
            return
        if resMessage.startswith("removeTree^"):
            treeName = resMessage.split("^", 1)[1]
            utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
            utils.runTask(
                lambda: self._removeTreeLayersFromMap(treeName),
                lambda: self.runTree(False),
            )
            return
        if "shps" in resMessage:
            self.treeName = resMessage.split("^")[1]
            resMessage = "shps"
        self.processCsharpResult(resMessage, "", layerType="tree")

    def _removeTreeLayersFromMap(self, treeName):
        """Unload a tree's Nodes/Links layers (and their now-empty groups) from QGIS.

        DeleteSelectedTree (C# side) defers the actual file deletion when it finds the
        shapefiles still open as QGIS layers, closes the dialog and returns
        "removeTree^<name>" instead. removeMapLayer() only *schedules* the layer's
        destruction -- the OGR file handle isn't released until one turn of the event
        loop runs (same reason qgisred_layermanagement_dialog.deleteAuxiliaryTheme defers
        its own file deletion) -- so the caller reopens Tree() only after that turn, via
        QGISRedLayerUtils.runTask(), or C# would find the shapefiles still locked.
        """
        QGISRedLayerUtils.stopRenderingForRemoval(self.iface)

        treesFolder = os.path.join(self.ProjectDirectory, DIR_QUERIES, "Trees")
        targetPaths = {
            os.path.normcase(os.path.join(treesFolder, self.NetworkName + "_" + treeName + suffix + ".shp"))
            for suffix in ("_Nodes", "_Links")
        }

        for layer in list(QgsProject.instance().mapLayers().values()):
            try:
                layerPath = layer.dataProvider().dataSourceUri().split("|")[0].strip()
            except AttributeError:
                continue
            if os.path.normcase(layerPath) in targetPaths:
                QgsProject.instance().removeMapLayer(layer.id())

        self.removeEmptyQuerySubGroup(QGISRedLayerUtils.treeGroupName(treeName))
        self.removeEmptyQuerySubGroup("Trees")

    def _readAutoTreeInfo(self, layerId):
        """(treeName, root, functionCostCode, ignoreClosedPipes) read off the tree's own Nodes
        shapefile, or None when any of it is missing -- e.g. a tree built before AutoTree
        existed, whose Nodes shapefile carries no CostFn/IgnClosed columns at all."""
        layer = QgsProject.instance().mapLayer(layerId)
        if layer is None:
            return None
        treeName = self._treeNameFromLayerPath(layer.dataProvider().dataSourceUri().split("|")[0].strip())
        if not treeName:
            return None

        nodesPath = os.path.join(
            self.ProjectDirectory, DIR_QUERIES, "Trees",
            self.NetworkName + "_" + treeName + "_Nodes.shp"
        )
        if not os.path.exists(nodesPath):
            return None

        nodesLayer = QgsVectorLayer(nodesPath, "temp", "ogr")
        if not nodesLayer.isValid():
            return None
        fields = nodesLayer.fields()
        if any(fields.indexFromName(name) < 0 for name in ("Id", "NodeType", "CostFn", "IgnClosed")):
            return None

        for feature in nodesLayer.getFeatures():
            if feature["NodeType"] != "ROOT":
                continue
            root = feature["Id"]
            functionCostCode = feature["CostFn"]
            ignoreClosedPipes = feature["IgnClosed"]
            if root == NULL or functionCostCode == NULL or ignoreClosedPipes == NULL:
                return None
            return treeName, root, functionCostCode, ignoreClosedPipes

        return None

    def _treeNameFromLayerPath(self, layerPath):
        return QGISRedLayerUtils.treeNameFromLayerPath(layerPath, self.NetworkName)

    def selectPointToTree(self):
        tool = "treeNode"
        if tool in self.myMapTools.keys() and self.iface.mapCanvas().mapTool() is self.myMapTools[tool]:
            self.iface.mapCanvas().unsetMapTool(self.myMapTools[tool])
        else:
            self.myMapTools[tool] = QGISRedSelectPointTool(None, self, self.runTree, SelectPointType.Point)
            self.iface.mapCanvas().setMapTool(self.myMapTools[tool])
