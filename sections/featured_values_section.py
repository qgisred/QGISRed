# -*- coding: utf-8 -*-
import os
from contextlib import suppress

from qgis.PyQt.QtCore import QLocale, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsBookmark, QgsFeatureRequest, QgsGeometry, QgsMessageLog, QgsPointXY, QgsProject, QgsRectangle,
    QgsReferencedRectangle, QgsVectorLayer,
)
from qgis.gui import QgsMapTool, QgsMapToolEmitPoint, QgsRubberBand

from ..compat import QGIS_WARNING, WKB_POLYGON_GEOMETRY
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..tools.utils.qgisred_field_utils import QGISRedFieldUtils
from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from ..tools.utils.qgisred_result_fields import resultIdField
from ..ui.analysis import featured_values_config as fv_config
from ..ui.analysis import featured_values_fielddata as fv_data
from ..ui.analysis import featured_values_layer as fv_layer

_SIGNAL_COLOR = "#555555"
_MISSING_TEXT = "—"
_PICK_TOLERANCE_PIXELS = 10
_HIDDEN_ON_UNLOAD = "qgisred_featuredvalues_hidden_on_unload"
_LARGE_ICON_FILES = {
    "Tanks": fv_config.NODE, "Reservoirs": fv_config.NODE, "Pumps": fv_config.LINK, "Valves": fv_config.LINK,
}
_SMALL_ICON_GAP = 2.0
_LARGE_ICON_GAP = 6.0


class _FeaturedValuesPickTool(QgsMapToolEmitPoint):
    def __init__(self, canvas, callback):
        super().__init__(canvas)
        self._callback = callback

    def canvasReleaseEvent(self, event):
        self._callback(self.toMapCoordinates(event.pos()))


class _FeaturedValuesMoveTool(QgsMapTool):
    def __init__(self, canvas, find, moved):
        super().__init__(canvas)
        self._find = find
        self._moved = moved
        self._target = None
        self._start = None
        self._rect = None
        self._band = None
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def _clear(self):
        if self._band is not None:
            self.canvas().scene().removeItem(self._band)
        self._band = None
        self._target = None
        self._start = None
        self._rect = None

    def _drawBand(self, dx, dy):
        rect = QgsRectangle(self._rect.xMinimum() + dx, self._rect.yMinimum() + dy,
                            self._rect.xMaximum() + dx, self._rect.yMaximum() + dy)
        self._band.setToGeometry(QgsGeometry.fromRect(rect), None)

    def canvasPressEvent(self, event):
        self._clear()
        point = self.toMapCoordinates(event.pos())
        found = self._find(point)
        if found is None:
            return
        self._target, self._rect = found
        self._start = point
        self._band = QgsRubberBand(self.canvas(), WKB_POLYGON_GEOMETRY)
        self._band.setColor(QColor(0, 0, 0, 160))
        self._band.setFillColor(QColor(0, 0, 0, 40))
        self._band.setWidth(1)
        self._drawBand(0.0, 0.0)

    def canvasMoveEvent(self, event):
        if self._start is None:
            return
        point = self.toMapCoordinates(event.pos())
        self._drawBand(point.x() - self._start.x(), point.y() - self._start.y())

    def canvasReleaseEvent(self, event):
        if self._start is None:
            return
        point = self.toMapCoordinates(event.pos())
        target, dx, dy = self._target, point.x() - self._start.x(), point.y() - self._start.y()
        self._clear()
        self._moved(target, dx, dy)

    def deactivate(self):
        self._clear()
        super().deactivate()


class FeaturedValuesSection:
    featuredValuesDialog = None
    _featuredValuesConfig = None
    _featuredValuesConfigPath = ""
    _featuredValuesPending = False
    _featuredValuesPickTool = None
    _featuredValuesMoveTool = None
    _featuredValuesRecordItems = None
    _featuredValuesStyleKey = None
    _featuredValuesPoints = None
    _featuredValuesSignals = None
    _featuredValuesLargeIconsCache = None

    def runFeaturedValues(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if not os.path.exists(self._outFilePath()):
            self.pushMessage(self.tr("Run the model before declaring featured values."), level=1)
            return
        dock = self.ResultDockwidget
        if dock is None or not getattr(dock, "outPath", "") or not dock.TimeLabels:
            self.runShowResultsDock()
        if self.ResultDockwidget is None:
            return

        from ..ui.analysis.qgisred_featuredvalues_dialog import QGISRedFeaturedValuesDialog
        if self.featuredValuesDialog is None:
            self.featuredValuesDialog = QGISRedFeaturedValuesDialog(self, self.iface.mainWindow())
            self.featuredValuesDialog.keepOver(self.iface.mapCanvas().viewport())
        self._restoreFeaturedValuesHiddenOnUnload()
        self._loadFeaturedValuesDialog()
        self.featuredValuesDialog.showNormal()
        self.featuredValuesDialog.raise_()
        self.featuredValuesDialog.activateWindow()
        self.refreshFeaturedValues(create=True)

    def closeFeaturedValues(self):
        self.featuredValuesStopPicking()
        self.featuredValuesStopMoving()
        dialog, self.featuredValuesDialog = self.featuredValuesDialog, None
        if dialog is not None:
            with suppress(Exception):
                dialog.close()
                dialog.deleteLater()
        if not getattr(self, "_qgisIsQuitting", False):
            with suppress(Exception):
                self._hideFeaturedValuesOnUnload()
        self._featuredValuesConfig = None
        self._featuredValuesConfigPath = ""
        self._featuredValuesStyleKey = None
        self._featuredValuesPoints = None
        self._featuredValuesSignals = None
        self._featuredValuesLargeIconsCache = None

    def _hideFeaturedValuesOnUnload(self):
        layer = fv_layer.find_layer()
        if layer is not None and self.featuredValuesLayerVisible():
            layer.setCustomProperty(_HIDDEN_ON_UNLOAD, 1)
            self._setFeaturedValuesLayerVisible(layer, False)

    def _restoreFeaturedValuesHiddenOnUnload(self):
        layer = fv_layer.find_layer()
        if layer is not None and layer.customProperty(_HIDDEN_ON_UNLOAD):
            layer.removeCustomProperty(_HIDDEN_ON_UNLOAD)
            self._setFeaturedValuesLayerVisible(layer, True)

    def _connectFeaturedValuesToResultsDock(self):
        dock = self.ResultDockwidget
        dock.timeTextChanged.connect(self._scheduleFeaturedValuesRefresh)
        dock.simulationFinished.connect(self._scheduleFeaturedValuesRefresh)
        dock.statisticsModeChanged.connect(self._scheduleFeaturedValuesRefresh)
        dock.resultPropertyChanged.connect(self._scheduleFeaturedValuesRefresh)

    def _scheduleFeaturedValuesRefresh(self, *_args):
        if self._featuredValuesPending:
            return
        self._featuredValuesPending = True
        QTimer.singleShot(0, self._runScheduledFeaturedValuesRefresh)

    def _runScheduledFeaturedValuesRefresh(self):
        self._featuredValuesPending = False
        self.refreshFeaturedValues()

    def _featuredValuesCurrentConfig(self):
        path = fv_config.config_path(self.ProjectDirectory, self.NetworkName)
        if self._featuredValuesConfig is None or path != self._featuredValuesConfigPath:
            self._featuredValuesConfig = fv_config.load(path)
            self._featuredValuesConfigPath = path
            self._featuredValuesStyleKey = None
        return self._featuredValuesConfig

    def _featuredValuesTopology(self):
        topology = None
        with suppress(Exception):
            topology = self.ResultDockwidget._resultsTopology()
        if not topology:
            return [], []
        return list(topology[0]), list(topology[1])

    def _featuredValuesQuery(self, method, *arguments):
        try:
            answer = method(self.ProjectDirectory, self.NetworkName, *arguments)
        except Exception as exc:
            answer = str(exc)
        if not answer.startswith(fv_data.OK):
            QgsMessageLog.logMessage("Featured values: {}".format(answer), "QGISRed", QGIS_WARNING)
        return answer

    def featuredValuesSignals(self, reload=False):
        if reload or self._featuredValuesSignals is None:
            self._featuredValuesSignals = fv_data.parse_signals(self._featuredValuesQuery(GISRed.GetFieldDataSignals))
        return self._featuredValuesSignals

    def _featuredValuesMeasured(self, rows, elapsed_seconds):
        signal_ids = sorted({row["signal"] for row in rows if row["slot"] >= 0 and row["showMeasured"]})
        if not signal_ids:
            return {}
        step = self.fieldDataCalculationStep(elapsed_seconds)
        return fv_data.parse_values(self._featuredValuesQuery(
            GISRed.GetFieldDataValues, fv_data.join_ids(signal_ids), repr(float(elapsed_seconds)), repr(float(step))))

    def _fieldDataCalculationTimes(self):
        hyd_path, out_path = self._hydFilePath(), self._outFilePath()
        if os.path.exists(hyd_path) and os.path.exists(out_path):
            stamp = tuple((path, os.path.getmtime(path), os.path.getsize(path)) for path in (hyd_path, out_path))
            cache = getattr(self, "_fieldDataCalculationTimesCache", None)
            if cache is None or cache[0] != stamp:
                from ..ui.analysis.qgisred_results_hyd import getHyd_Metadata
                times = []
                with suppress(Exception):
                    times = list((getHyd_Metadata(hyd_path, out_path) or {}).get("hyd_times") or [])
                cache = (stamp, times)
                self._fieldDataCalculationTimesCache = cache
            if cache[1]:
                return cache[1]
        source = None
        with suppress(Exception):
            source = self._getTimeSeriesSource()
        return list(source["times"]) if source else []

    def fieldDataCalculationStep(self, elapsed_seconds):
        return fv_data.calculation_step(self._fieldDataCalculationTimes(), elapsed_seconds)

    def _featuredValuesElementData(self, rows):
        dock = self.ResultDockwidget
        data = {}
        for element in (fv_config.NODE, fv_config.LINK):
            ids = sorted({row["id"] for row in rows if row["element"] == element})
            layer = dock._findResultLayer(element) if ids else None
            if layer is None:
                continue
            id_field = resultIdField(layer)
            quoted = ",".join("'" + element_id.replace("'", "''") + "'" for element_id in ids)
            request = QgsFeatureRequest().setFilterExpression('"{}" IN ({})'.format(id_field, quoted))
            names = layer.fields().names()
            for feature in layer.getFeatures(request):
                if not feature.hasGeometry():
                    continue
                geometry = feature.geometry()
                if element == fv_config.LINK:
                    geometry = geometry.interpolate(geometry.length() / 2.0)
                values = {}
                for name in names:
                    value = feature[name]
                    values[name] = value if isinstance(value, (int, float, str)) else None
                data[(element, str(feature[id_field]))] = (geometry.asPoint(), values)
        return data

    def _featuredValuesLargeIcons(self):
        paths = {name: os.path.join(self.ProjectDirectory, "{}_{}.dbf".format(self.NetworkName, name))
                 for name in _LARGE_ICON_FILES}
        stamp = tuple((path, os.path.getmtime(path), os.path.getsize(path))
                      for path in paths.values() if os.path.exists(path))
        if self._featuredValuesLargeIconsCache is not None and self._featuredValuesLargeIconsCache[0] == stamp:
            return self._featuredValuesLargeIconsCache[1]
        large = set()
        for name, path in paths.items():
            if not os.path.exists(path):
                continue
            table = QgsVectorLayer(path, name, "ogr")
            if not table.isValid() or "Id" not in table.fields().names():
                continue
            for feature in table.getFeatures():
                large.add((_LARGE_ICON_FILES[name], str(feature["Id"])))
        self._featuredValuesLargeIconsCache = (stamp, large)
        return large

    def featuredValuesFieldName(self, element, field):
        dock = self.ResultDockwidget
        field_map = getattr(dock, "_node_field_map" if element == fv_config.NODE else "_link_field_map", {})
        return next((label for label, name in field_map.items() if name == field), field)

    def featuredValuesMagnitudeName(self, key):
        element, _, field = key.partition("/")
        if element == "Signal":
            return field
        name = self.featuredValuesFieldName(element, field)
        if element == fv_config.LINK and field in fv_config.NODE_FIELDS:
            name = "{} ({})".format(name, self.tr("links"))
        return name

    def _featuredValuesColor(self, key):
        element, _, field = key.partition("/")
        if element == "Signal":
            return _SIGNAL_COLOR
        color = None
        with suppress(Exception):
            color = self.ResultDockwidget._magnitudeColor(field, element == fv_config.NODE)
        return color or _SIGNAL_COLOR

    def featuredValuesRows(self):
        config = self._featuredValuesCurrentConfig()
        node_ids, link_ids = self._featuredValuesTopology()
        return fv_config.build_rows(config, self.featuredValuesSignals(), node_ids, link_ids)

    def _formatFeaturedValue(self, value, decimals, unit, show_units):
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        text = QLocale().toString(float(value), "f", decimals)
        return "{} {}".format(text, unit) if show_units and unit else text

    def _featuredValuesRecords(self, rows, display):
        dock = self.ResultDockwidget
        signals = self.featuredValuesSignals()
        elements = self._featuredValuesElementData(rows)
        field_utils = QGISRedFieldUtils()
        stats_mode = bool(getattr(dock, "_statsMode", False))
        index = dock.cbTimes.currentIndex()
        elapsed_text = dock.TimeLabels[index] if 0 <= index < len(dock.TimeLabels) else ""
        elapsed = dock._elapsedTextToSeconds(elapsed_text) if elapsed_text else 0
        var_decimals = getattr(dock, "_varDecimals", {}) or {}
        measured = {} if stats_mode else self._featuredValuesMeasured(rows, elapsed)
        large_icons = self._featuredValuesLargeIcons()

        records = []
        items = []
        points = {}
        for row in rows:
            element_data = elements.get((row["element"], row["id"]))
            signal = signals.get(row["signal"], {}) if row["signal"] else {}
            point = QgsPointXY(*signal["point"]) if signal.get("point") else None
            if point is None and element_data is not None:
                point = element_data[0]
            if point is None:
                continue
            points[fv_config.item_key(row["item"])] = point
            if row["slot"] < 0:
                continue

            decimals, unit = 2, ""
            if row["field"]:
                plural = "Nodes" if row["element"] == fv_config.NODE else "Links"
                decimals = var_decimals.get(row["field"])
                if decimals is None:
                    decimals = field_utils.getDecimals(plural, row["field"])
                unit = field_utils.getUnitAbbreviation(plural, row["field"])

            sim_value = element_data[1].get(row["field"]) if element_data and row["showSimulated"] else None
            sim_text = self._formatFeaturedValue(sim_value, decimals, unit, display["showUnits"])
            meas_value, meas_text = None, ""
            if row["showMeasured"] and not stats_mode:
                meas_value = measured.get(row["signal"])
                meas_text = self._formatFeaturedValue(meas_value, decimals, signal.get("units", ""),
                                                      display["showUnits"]) or _MISSING_TEXT
            if not sim_text and not meas_text:
                continue
            prefix = (row["id"] or row["signal"]) + ":" if display["showId"] else ""
            sim_id = prefix if sim_text else ""
            meas_id = prefix if meas_text and not sim_text else ""
            on_meter = bool(signal.get("point"))
            large = on_meter or (row["element"], row["id"]) in large_icons

            color = self._featuredValuesColor(row["magnitude"])
            sim_offset = fv_config.label_offset(row["item"], fv_config.SIMULATED_OFFSET)
            meas_offset = fv_config.label_offset(row["item"], fv_config.MEASURED_OFFSET)
            items.append(row["item"])
            records.append({
                "point": point,
                "Id": row["id"] or row["meter"],
                "Type": row["element"] or fv_config.METER,
                "Magnitude": self.featuredValuesMagnitudeName(row["magnitude"]),
                "Signal": row["signal"],
                "SimValue": sim_value if isinstance(sim_value, (int, float)) else None,
                "MeasValue": meas_value,
                "SimText": sim_text,
                "MeasText": meas_text,
                "SimId": sim_id,
                "MeasId": meas_id,
                "Gap": _LARGE_ICON_GAP if large else _SMALL_ICON_GAP,
                "SimDX": sim_offset[0],
                "SimDY": sim_offset[1],
                "MeasDX": meas_offset[0],
                "MeasDY": meas_offset[1],
                "Level": row["level"],
                "Row": row["slot"],
                "Color": color,
                "Contrast": fv_layer.contrast_color(color),
            })
        self._featuredValuesPoints = points
        self._featuredValuesRecordItems = items
        return records

    def _removeFeaturedValuesLayer(self):
        layer = fv_layer.find_layer()
        if layer is None:
            return
        QGISRedLayerUtils.stopRenderingForRemoval(self.iface)
        QgsProject.instance().removeMapLayer(layer.id())
        self._featuredValuesStyleKey = None

    def _featuredValuesLayer(self, display, create):
        layer = fv_layer.find_layer()
        if layer is not None and not fv_layer.is_current(layer):
            self._removeFeaturedValuesLayer()
            layer = None
            create = True
        if layer is not None or not create:
            return layer
        dock = self.ResultDockwidget
        node_layer = dock._findResultLayer(fv_config.NODE)
        crs = node_layer.crs() if node_layer is not None else QgsProject.instance().crs()
        path = fv_layer.layer_path(dock.getResultsPath(), self.NetworkName, dock.Scenario)
        layer = fv_layer.create_layer(crs, self.tr("Featured values"), path)
        if layer is None:
            return None
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        group = utils.getOrCreateNestedGroup([self.NetworkName, "Results", dock.Scenario])
        QgsProject.instance().addMapLayer(layer, False)
        group.insertLayer(0, layer)
        self._featuredValuesStyleKey = None
        self._setFeaturedValuesLayerVisible(layer, display["visible"])
        return layer

    def _setFeaturedValuesLayerVisible(self, layer, visible):
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setItemVisibilityChecked(bool(visible))

    def featuredValuesLayerVisible(self):
        layer = fv_layer.find_layer()
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id()) if layer is not None else None
        return None if node is None else node.itemVisibilityChecked()

    def featuredValuesSetVisible(self, visible):
        config = self._featuredValuesCurrentConfig()
        config["display"]["visible"] = bool(visible)
        self.featuredValuesConfigChanged()
        layer = fv_layer.find_layer()
        if layer is not None:
            self._setFeaturedValuesLayerVisible(layer, visible)

    def refreshFeaturedValues(self, create=False):
        try:
            self._refreshFeaturedValues(create)
        except Exception as exc:
            QgsMessageLog.logMessage("Featured values: {}".format(exc), "QGISRed", QGIS_WARNING)

    def _refreshFeaturedValues(self, create):
        dock = self.ResultDockwidget
        if dock is None or not self.ProjectDirectory or not self.NetworkName:
            return
        if not getattr(dock, "TimeLabels", None) or not dock.isCurrentProject():
            return
        config = self._featuredValuesCurrentConfig()
        display = config["display"]
        self.featuredValuesSignals(reload=True)
        rows = fv_config.assign_slots(self.featuredValuesRows(), display)
        records = self._featuredValuesRecords(rows, display) if rows else []
        layer = self._featuredValuesLayer(display, create and bool(records))
        if layer is None:
            return
        fv_layer.set_records(layer, records)
        if not records:
            return
        magnitudes = sorted({(record["Magnitude"], record["Color"]) for record in records})
        extent = None
        node_layer = dock._findResultLayer(fv_config.NODE)
        if node_layer is not None:
            extent = node_layer.extent()
        network_size = max(extent.width(), extent.height()) if extent is not None else 0.0
        style_key = (repr(sorted(display.items())), tuple(magnitudes), network_size)
        if style_key != self._featuredValuesStyleKey:
            fv_layer.apply_labeling(layer, display, network_size, self.tr("Simulated"), self.tr("Measured"))
            fv_layer.apply_renderer(layer, magnitudes)
            self._featuredValuesStyleKey = style_key
            with suppress(Exception):
                self.iface.layerTreeView().refreshLayerSymbology(layer.id())
        layer.triggerRepaint()

    def _loadFeaturedValuesDialog(self):
        node_ids, link_ids = self._featuredValuesTopology()
        config = self._featuredValuesCurrentConfig()
        visible = self.featuredValuesLayerVisible()
        if visible is not None:
            config["display"]["visible"] = visible
        self.featuredValuesDialog.setData(config, node_ids, link_ids, self.featuredValuesSignals(reload=True))

    def featuredValuesConfigChanged(self):
        config = self._featuredValuesCurrentConfig()
        try:
            fv_config.save(self._featuredValuesConfigPath, config)
        except OSError as exc:
            self.pushMessage(self.tr("The featured values could not be saved: %1").replace("%1", str(exc)), level=1)
        self.refreshFeaturedValues(create=True)

    def featuredValuesStartPicking(self):
        canvas = self.iface.mapCanvas()
        if self._featuredValuesPickTool is None:
            self._featuredValuesPickTool = _FeaturedValuesPickTool(canvas, self._featuredValuesPicked)
            self._featuredValuesPickTool.deactivated.connect(self._onFeaturedValuesPickDeactivated)
        canvas.setMapTool(self._featuredValuesPickTool)

    def featuredValuesStopPicking(self):
        tool = self._featuredValuesPickTool
        if tool is not None:
            with suppress(Exception):
                if self.iface.mapCanvas().mapTool() is tool:
                    self.iface.mapCanvas().unsetMapTool(tool)

    def featuredValuesStartMoving(self):
        canvas = self.iface.mapCanvas()
        if self._featuredValuesMoveTool is None:
            self._featuredValuesMoveTool = _FeaturedValuesMoveTool(
                canvas, self._featuredValuesLabelAt, self._featuredValuesLabelMoved)
            self._featuredValuesMoveTool.deactivated.connect(self._onFeaturedValuesMoveDeactivated)
        canvas.setMapTool(self._featuredValuesMoveTool)

    def featuredValuesStopMoving(self):
        tool = self._featuredValuesMoveTool
        if tool is not None:
            with suppress(Exception):
                if self.iface.mapCanvas().mapTool() is tool:
                    self.iface.mapCanvas().unsetMapTool(tool)

    def _onFeaturedValuesMoveDeactivated(self):
        if self.featuredValuesDialog is not None:
            self.featuredValuesDialog.setMoving(False)

    def _featuredValuesLabelAt(self, point):
        layer = fv_layer.find_layer()
        results = self.iface.mapCanvas().labelingResults()
        items = self._featuredValuesRecordItems
        if layer is None or results is None or not items:
            return None
        simulated_key, measured_key = fv_layer.label_rule_keys(layer)
        feature_ids = [feature.id() for feature in layer.dataProvider().getFeatures()]
        for label in results.labelsAtPosition(point):
            if label.layerID != layer.id() or label.featureId not in feature_ids:
                continue
            index = feature_ids.index(label.featureId)
            if index >= len(items):
                continue
            if label.providerID == simulated_key:
                return (items[index], fv_config.SIMULATED_OFFSET), label.labelRect
            if label.providerID == measured_key:
                return (items[index], fv_config.MEASURED_OFFSET), label.labelRect
        return None

    def _featuredValuesLabelMoved(self, target, dx, dy):
        item, key = target
        settings = self.iface.mapCanvas().mapSettings()
        units_per_millimeter = settings.mapUnitsPerPixel() * settings.outputDpi() / 25.4
        if units_per_millimeter <= 0:
            return
        current = fv_config.label_offset(item, key)
        item[key] = [round(current[0] + dx / units_per_millimeter, 2),
                     round(current[1] - dy / units_per_millimeter, 2)]
        self.featuredValuesConfigChanged()

    def featuredValuesResetOffsets(self, items):
        for item in items:
            for key in fv_config.OFFSET_KEYS:
                item.pop(key, None)
        self.featuredValuesConfigChanged()

    def _onFeaturedValuesPickDeactivated(self):
        if self.featuredValuesDialog is not None:
            self.featuredValuesDialog.setPicking(False)

    def _featuredValuesPicked(self, point):
        dialog = self.featuredValuesDialog
        dock = self.ResultDockwidget
        if dialog is None or dock is None:
            return
        element = dialog.currentElement()
        layer = dock._findResultLayer(element)
        if layer is None:
            return
        tolerance = self.iface.mapCanvas().getCoordinateTransform().mapUnitsPerPixel() * _PICK_TOLERANCE_PIXELS
        rect = QgsRectangle(point.x() - tolerance, point.y() - tolerance, point.x() + tolerance, point.y() + tolerance)
        target = QgsGeometry.fromPointXY(point)
        nearest, nearest_distance = None, None
        for feature in layer.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
            distance = feature.geometry().distance(target)
            if nearest is None or distance < nearest_distance:
                nearest, nearest_distance = feature, distance
        if nearest is None:
            self.pushMessage(self.tr("No network element found at this location."), level=1)
            return
        dialog.addSimulated(element, str(nearest[resultIdField(layer)]))

    def _featuredValuesExtent(self, items):
        points = [self._featuredValuesPoints.get(fv_config.item_key(item)) for item in items] \
            if self._featuredValuesPoints else []
        points = [point for point in points if point is not None]
        if not points:
            return None
        rect = QgsRectangle(points[0], points[0])
        for point in points[1:]:
            rect.combineExtentWith(point)
        network = None
        node_layer = self.ResultDockwidget._findResultLayer(fv_config.NODE) if self.ResultDockwidget else None
        if node_layer is not None:
            network = node_layer.extent()
        base = max(network.width(), network.height()) / 40.0 if network is not None else 0.0
        margin = max(rect.width(), rect.height()) * 0.5 + base
        if margin <= 0:
            margin = 1.0
        return rect.buffered(margin)

    def featuredValuesZoomTo(self, items):
        rect = self._featuredValuesExtent(items)
        if rect is None:
            self.pushMessage(self.tr("The selected featured values have no position on the map."), level=1)
            return
        canvas = self.iface.mapCanvas()
        canvas.setExtent(rect)
        canvas.refresh()

    def featuredValuesBookmark(self, items, name):
        rect = self._featuredValuesExtent(items)
        if rect is None:
            self.pushMessage(self.tr("The selected featured values have no position on the map."), level=1)
            return
        layer = fv_layer.find_layer()
        crs = layer.crs() if layer is not None else QgsProject.instance().crs()
        bookmark = QgsBookmark()
        bookmark.setName(name)
        bookmark.setGroup("QGISRed")
        bookmark.setExtent(QgsReferencedRectangle(rect, crs))
        QgsProject.instance().bookmarkManager().addBookmark(bookmark)
        self.pushMessage(self.tr("Bookmark '%1' created.").replace("%1", name), level=3)
