# -*- coding: utf-8 -*-
"""Criticality analysis: options, computation in the DLL, result layers and results panel."""
import gc
import os
from contextlib import suppress

from qgis.core import QgsExpressionContextUtils, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorLayer
from qgis.gui import QgsVertexMarker
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QApplication

from ..compat import WKB_POINT_GEOMETRY, sip
from ..tools.map_tools.qgisred_selectPoint import QGISRedSelectPointTool, SelectPointType
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..tools.utils import qgisred_criticality_data as data
from ..tools.utils.qgisred_filesystem_utils import LAYER_TYPE_CONFIG
from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from ..tools.utils.qgisred_project_utils import QGISRedProjectUtils
from ..tools.utils.qgisred_styling_utils import QGISRedStylingUtils
from ..ui.analysis.qgisred_criticality_dock import QGISRedCriticalityDock
from ..ui.analysis.qgisred_criticality_options_dialog import QGISRedCriticalityOptionsDialog

_ICON = ":/images/iconCriticality.svg"
_VARIABLE = "qgisred_criticality_classes"
_SELECTION_PROPERTY = "qgisred_criticality_selection"
_LAYERS = ("Links", "Nodes")
_DIMMED_OPACITY = 0.3


# Nodes the simulation finds harmed outside what is closed: ringed on the map
_MARKER_COLORS = {"LOW PRESSURE": (255, 128, 0), "NO SERVICE": (215, 25, 28), "FAILED": (200, 0, 200),
                  "FIRE": (215, 25, 28)}
# What the case is about is boxed instead
_BOXED = ("FAILED", "FIRE")


class CriticalitySection:
    def runCriticality(self, _checked=False):
        if not self._criticalityReady():
            return
        if data.read_options(self._criticalityFolder(), self.NetworkName):
            self.showCriticalityResults()
        else:
            self.askCriticalityOptions()

    def _criticalityReady(self):
        if not self.checkDependencies():
            return False
        self.defineCurrentProject()
        return self.isValidProject() and not self.isLayerOnEdition()

    def _criticalityFolder(self):
        return os.path.join(self.ProjectDirectory, LAYER_TYPE_CONFIG["Criticality"]["subdir"])

    def askCriticalityOptions(self):
        if not self._criticalityReady():
            return
        us = QGISRedProjectUtils.getUnits() == "US"
        pipes = self._layerOfFile(os.path.join(self.ProjectDirectory, self.NetworkName + "_Pipes.shp"))
        selected = [str(feature["Id"]) for feature in pipes.selectedFeatures()] if pipes else []
        dialog = QGISRedCriticalityOptionsDialog(
            self.iface.mainWindow(), data.read_options(self._criticalityFolder(), self.NetworkName),
            selected, "ft" if us else "m", "psi" if us else "m", QGISRedProjectUtils.getFlowUnitSymbol(),
            data.FIRE_FLOW.get(QGISRedProjectUtils.getFlowUnit().upper(), 16.67), "in" if us else "mm")
        if dialog.exec():
            self.computeCriticality(dialog.options())

    def computeCriticality(self, options):
        # The DLL rewrites the files of the previous run: their layers must let go of them
        self._removeCriticalitySelection()
        self._removeCriticalityLayers()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = GISRed.Criticality(self.ProjectDirectory, self.NetworkName, data.options_text(options))
        finally:
            QApplication.restoreOverrideCursor()

        if result not in ("shps", "Cancelled", "False"):
            self.processCsharpResult(result, "")
        self.showCriticalityResults()

    # -- Layers ------------------------------------------------------------
    def _layerOfFile(self, path):
        wanted = os.path.normcase(os.path.normpath(path))
        for layer in QgsProject.instance().mapLayers().values():
            if os.path.normcase(os.path.normpath(layer.source().split("|")[0])) == wanted:
                return layer
        return None

    def _criticalityGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateNestedGroup([self.NetworkName] + LAYER_TYPE_CONFIG["Criticality"]["tree_path"])

    def _criticalityLayer(self, name):
        fileName = "{}_Criticality_{}.shp".format(self.NetworkName, name)
        return self._layerOfFile(os.path.join(self._criticalityFolder(), fileName))

    def _openCriticalityLayers(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="Criticality")
        group = None
        for name in _LAYERS:
            if self._criticalityLayer(name) is None:
                group = group or self._criticalityGroup()
                utils.openLayer(group, "Criticality_" + name)

    def _removeCriticalityLayers(self):
        for name in _LAYERS:
            layer = self._criticalityLayer(name)
            if layer is not None:
                QgsProject.instance().removeMapLayer(layer.id())
        gc.collect()

    # -- Panel -------------------------------------------------------------
    def showCriticalityResults(self):
        folder = self._criticalityFolder()
        options = data.read_options(folder, self.NetworkName)
        if not options:
            return
        self._criticalityOptions = options
        self._criticalityRows = data.read_table(data.table_path(folder, self.NetworkName, "Segments"))
        self._criticalityAffected = data.read_table(data.table_path(folder, self.NetworkName, "Affected"))
        self._openCriticalityLayers()
        self._criticalityNeighbours = self._readNeighbours()

        dock = self._criticalityDock()
        us = QGISRedProjectUtils.getUnits() == "US"
        units = {"flow": QGISRedProjectUtils.getFlowUnitSymbol(), "length": "ft" if us else "m",
                 "volume": "ft³" if us else "m³", "pressure": "psi" if us else "m"}
        project, network = self.ProjectDirectory, self.NetworkName
        dock.exportFolder, dock.exportName = project, network + "_Criticality.csv"
        dock.load(self._criticalityRows, self._criticalityAffected, options, units,
                  data.segment_colors(self._criticalityNeighbours), lambda: data.is_outdated(project, network, folder))
        self.colorCriticality(dock.mapIndicator() if dock.mapCriticality.isChecked() else "")
        dock.show()
        dock.raise_()
        self.arrangeRightDocks()

    def _criticalityDock(self):
        dock = getattr(self, "criticalityDock", None)
        if dock is not None and not sip.isdeleted(dock):
            return dock
        dock = QGISRedCriticalityDock(self.iface.mainWindow())
        dock.mapStyleChanged.connect(self.colorCriticality)
        dock.pickToggled.connect(self._onCriticalityPickToggled)
        dock.caseSelected.connect(self.highlightCriticalityCase)
        dock.selectionCleared.connect(self._removeCriticalitySelection)
        dock.expandRequested.connect(self.expandCriticalitySegment)
        dock.newAnalysisRequested.connect(self.askCriticalityOptions)
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        manager = getattr(self, "highlightManager", None)
        if manager is not None:
            with suppress(Exception):
                manager.register(dock)
        self.criticalityDock = dock
        return dock

    def expandCriticalitySegment(self, segment):
        pipe = next((row["Id"] for row in self._criticalityAffected
                     if int(row["Segment"]) == segment and row["ElemType"] == "Pipe" and row["Status"] == "ISOLATED"),
                    None)
        if pipe is None or not self._criticalityReady():
            return
        options = {key: value for key, value in self._criticalityOptions.items() if key not in ("date", "scope")}
        options["expand"] = " ".join(dict.fromkeys(options.get("expand", "").split() + [str(pipe)]))
        self.computeCriticality(options)

    # -- Selection on the map ----------------------------------------------
    def _onCriticalityPickToggled(self, checked):
        canvas = self.iface.mapCanvas()
        dock = self.criticalityDock
        if not checked:
            if dock.pickTool is not None and canvas.mapTool() is dock.pickTool:
                canvas.unsetMapTool(dock.pickTool)
            return
        if dock.pickTool is None:
            dock.pickTool = QGISRedSelectPointTool(
                None, self, self.pickCriticalityCase, SelectPointType.Line, cursor=_ICON)
            if not getattr(self, "_criticalityPickWatched", False):
                # The tool restarts itself after each click, so its own signal cannot tell
                # when another tool takes the canvas: the canvas does
                canvas.mapToolSet.connect(self._onCriticalityMapToolSet)
                self._criticalityPickWatched = True
        canvas.setMapTool(dock.pickTool)

    def _onCriticalityMapToolSet(self, tool, _old=None):
        dock = getattr(self, "criticalityDock", None)
        if dock is not None and not sip.isdeleted(dock) and tool is not dock.pickTool:
            dock.pickButton.setChecked(False)

    def pickCriticalityCase(self, mapPoint):
        """Selects in the panel the case of the pipe nearest to a point of the map."""
        links = self._criticalityLayer("Links")
        if links is None:
            return
        canvas = self.iface.mapCanvas()
        point = QgsGeometry.fromPointXY(canvas.mapSettings().mapToLayerCoordinates(links, mapPoint))
        tolerance = canvas.mapUnitsPerPixel() * 8
        box = point.boundingBox().buffered(tolerance)
        nearest, distance = None, tolerance
        for feature in links.getFeatures(box):
            if feature["LinkType"] != "Pipe":
                continue
            away = feature.geometry().distance(point)
            if away <= distance:
                nearest, distance = feature, away
        # The user is already looking at the place: the map stays where it is
        self._criticalityKeepExtent = True
        try:
            found = nearest is not None and self.criticalityDock.selectFromMap(
                int(nearest["Segment"]), str(nearest["Id"]))
        finally:
            self._criticalityKeepExtent = False
        if not found:
            self.pushMessage(self.tr("There is no analysed pipe at that point."), level=0, duration=3)

    # -- Colors ------------------------------------------------------------
    def _mapRows(self):
        """The rows the map is colored with: segments, or pipes when each pipe was analysed alone."""
        segments = [row for row in self._criticalityRows if row["Unit"] == "SEGMENT"]
        return segments or self._criticalityRows

    def _readNeighbours(self):
        lines, valves = [], []
        links = self._criticalityLayer("Links")
        if links is not None:
            for feature in links.getFeatures():
                if feature["LinkType"] != "Pipe":
                    continue
                points = list(feature.geometry().vertices())
                if len(points) > 1:
                    lines.append((int(feature["Segment"]), (points[0].x(), points[0].y()),
                                  (points[-1].x(), points[-1].y())))
        nodes = self._criticalityLayer("Nodes")
        if nodes is not None:
            valves = [(int(feature["Segment"]), int(feature["Segment2"])) for feature in nodes.getFeatures()
                      if feature["NodeType"] == "IsolationValve"]
        return data.neighbour_segments(lines, valves)

    def colorCriticality(self, indicator):
        ranges = {}
        if indicator:
            values = {int(row["Segment"]): float(row[indicator] or 0) for row in self._mapRows()}
            classes = data.criticality_classes(values)
            ranges = data.class_ranges(values, classes)
        else:
            classes = data.segment_colors(self._criticalityNeighbours)

        styling = QGISRedStylingUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        for name in _LAYERS:
            layer = self._criticalityLayer(name)
            if layer is None:
                continue
            opacity = layer.opacity()
            QgsExpressionContextUtils.setLayerVariable(layer, _VARIABLE, data.encode_classes(classes))
            styling.setStyle(layer, "criticality{}{}".format("rank" if indicator else "", name.lower()))
            layer.setOpacity(opacity)
            self._labelLegend(layer, ranges if indicator else None)
            layer.triggerRepaint()
            self.iface.layerTreeView().refreshLayerSymbology(layer.id())

    def _labelLegend(self, layer, ranges):
        """Translates the fixed entries of the legend and, in a ranking (ranges given), writes the values each
        class holds; the classes nothing falls in are hidden."""
        renderer = layer.renderer()
        if not hasattr(renderer, "categories"):
            return
        fixed = {
            "control": self.tr("Pumps and valves"),
            "none": self.tr("Out of the analysis"),
            "valve": self.tr("Isolation valves"),
            "source": self.tr("Tanks and reservoirs"),
        }
        for index, category in enumerate(renderer.categories()):
            value = str(category.value())
            if value in fixed:
                renderer.updateCategoryLabel(index, fixed[value])
            elif ranges is None:
                renderer.updateCategoryLabel(index, self.tr("Segments") if value == "0" else " ")
            elif int(value) not in ranges:
                renderer.updateCategoryRenderState(index, False)
            else:
                low, high = ranges[int(value)]
                label = "{:g}".format(round(low, 2))
                if high != low:
                    label += " – {:g}".format(round(high, 2))
                renderer.updateCategoryLabel(index, label)

    # -- Highlight of one case ---------------------------------------------
    def highlightCriticalityCase(self, case):
        self._removeCriticalitySelection()
        links, nodes = self._criticalityLayer("Links"), self._criticalityLayer("Nodes")
        if links is None or nodes is None:
            return
        affected = [row for row in self._criticalityAffected if int(row["Segment"]) == case]
        extent = QgsRectangle()
        extent.setNull()

        selection = []
        marked = []
        self._criticalityMarkers = []
        for source, typeField, layerName in ((links, "LinkType", "Links"), (nodes, "NodeType", "Nodes")):
            geometries = {}
            for feature in source.getFeatures():
                pieces = geometries.setdefault((str(feature[typeField]), str(feature["Id"])), {})
                pieces[int(feature["Piece"]) if layerName == "Links" else 0] = feature.geometry()
            memory = QgsVectorLayer(
                "{}?crs={}&field=Id:string&field={}:string&field=Status:string".format(
                    "LineString" if layerName == "Links" else "Point", source.crs().authid(), typeField),
                "{} ({})".format(self.tr("Closure"), self.tr("links") if layerName == "Links" else self.tr("nodes")),
                "memory")
            memory.setCrs(source.crs())
            added = []
            for row in affected:
                pieces = geometries.get((str(row["ElemType"]), str(row["Id"])))
                if not pieces:
                    continue
                piece = int(row["Piece"] or 0)
                shapes = [pieces[piece]] if piece in pieces else list(pieces.values())
                if row["Status"] in _MARKER_COLORS:
                    marked.extend((shape, row["Status"]) for shape in shapes)
                    continue
                status = "ISOLATED" if row["Status"] == "COLLATERAL" else row["Status"]
                for shape in shapes:
                    feature = QgsFeature(memory.fields())
                    feature.setGeometry(QgsGeometry(shape))
                    feature.setAttributes([str(row["Id"]), str(row["ElemType"]).upper(), status])
                    added.append(feature)
                    extent.combineExtentWith(shape.boundingBox())
            memory.dataProvider().addFeatures(added)
            memory.updateExtents()
            selection.append((memory, layerName))

        styling = QGISRedStylingUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        group = self._criticalityGroup()
        for memory, layerName in selection:
            styling.setStyle(memory, "isolatedsegments" + layerName.lower())
            memory.setCustomProperty(_SELECTION_PROPERTY, True)
            QgsProject.instance().addMapLayer(memory, False)
            # Its legend is the one of the isolated segments, already known: it stays folded
            group.insertLayer(0, memory).setExpanded(False)
        for layer in (links, nodes):
            layer.setOpacity(_DIMMED_OPACITY)
            layer.triggerRepaint()

        canvas = self.iface.mapCanvas()
        for shape, status in marked:
            marker = QgsVertexMarker(canvas)
            # A pump is a line: it is marked at its middle
            point = shape if shape.type() == WKB_POINT_GEOMETRY else shape.interpolate(shape.length() / 2)
            point = point.asPoint()
            marker.setCenter(canvas.mapSettings().layerToMapCoordinates(nodes, point))
            marker.setIconType(QgsVertexMarker.ICON_BOX if status in _BOXED else QgsVertexMarker.ICON_CIRCLE)
            marker.setColor(QColor(*_MARKER_COLORS[status]))
            marker.setIconSize(22 if status in _BOXED else 16)
            marker.setPenWidth(3)
            self._criticalityMarkers.append(marker)
            extent.combineExtentWith(shape.boundingBox())

        if not extent.isNull() and not getattr(self, "_criticalityKeepExtent", False):
            zoom = canvas.mapSettings().layerExtentToOutputExtent(links, extent)
            if zoom.width() < 1e-6 and zoom.height() < 1e-6:
                # A single node: some room around it
                zoom = zoom.buffered(canvas.mapUnitsPerPixel() * 250)
            zoom.scale(1.3)
            canvas.setExtent(zoom)
        canvas.refresh()

    def _removeCriticalitySelection(self):
        project = QgsProject.instance()
        ids = [layer.id() for layer in project.mapLayers().values() if layer.customProperty(_SELECTION_PROPERTY)]
        if ids:
            project.removeMapLayers(ids)
        if getattr(self, "ProjectDirectory", "") and getattr(self, "NetworkName", ""):
            for name in _LAYERS:
                layer = self._criticalityLayer(name)
                if layer is not None and layer.opacity() != 1:
                    layer.setOpacity(1)
                    layer.triggerRepaint()
        for marker in getattr(self, "_criticalityMarkers", []):
            with suppress(Exception):
                self.iface.mapCanvas().scene().removeItem(marker)
        self._criticalityMarkers = []
