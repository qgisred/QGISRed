# -*- coding: utf-8 -*-
import os
from collections import namedtuple

from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QAbstractItemView, QComboBox, QHeaderView, QTableWidget, QTableWidgetItem

from ...tools.utils.qgisred_ui_utils import QGISRedUIUtils

LayerType = namedtuple("LayerType", "key tag page layerCombo layerLabel fieldsMethod geometries")

LAYER_TYPES = (
    LayerType("Pipes", "[PIPES]", "tabPipes", "cbPipeLayer", "label_6", "_pipeFields", ("Line",)),
    LayerType("Valves", "[VALVES]", "tabValves", "cbValveLayer", "label_8", "_valveFields", ("Line", "Point")),
    LayerType("Pumps", "[PUMPS]", "tabPumps", "cbPumpLayer", "label_30", "_pumpFields", ("Line", "Point")),
    LayerType("Tanks", "[TANKS]", "tabTanks", "cbTankLayer", "label_43", "_tankFields", ("Point",)),
    LayerType("Reservoirs", "[RESERVOIRS]", "tabReservoirs", "cbReservoirLayer", "label_58", "_reservoirFields", ("Point",)),
    LayerType("Junctions", "[JUNCTIONS]", "tabJunctions", "cbJunctionLayer", "label_63", "_junctionFields", ("Point",)),
    LayerType("ServiceConnections", "[SERVICECONNECTIONS]", "tabServiceConnections", "cbServiceConnectionLayer",
              "label_53", "_serviceConnectionFields", ("Line", "Point")),
    LayerType("IsolationValves", "[ISOLATIONVALVES]", "tabIsolationValves", "cbIsolationValveLayer",
              "label_78", "_isolationValveFields", ("Point",)),
    LayerType("Meters", "[METERS]", "tabMeters", "cbMeterLayer", "label_85", "_meterFields", ("Point",)),
)
LAYER_TYPE_BY_KEY = {layerType.key: layerType for layerType in LAYER_TYPES}
COMPLEMENTARY_KEYS = ("ServiceConnections", "IsolationValves", "Meters")


class ImportLayerListMixin:
    """The table that assigns a type to every shapefile of the folder and the per-layer field assignment."""

    def _setupLayerList(self):
        self._layerMappings = {}
        self._shownLayer = None
        self.layerGeometryType = {}

        self.twLayers = QTableWidget(0, 3, self.tab)
        self.twLayers.setHorizontalHeaderLabels([
            QCoreApplication.translate("QGISRedImportDialog", "Layer"),
            QCoreApplication.translate("QGISRedImportDialog", "Geometry"),
            QCoreApplication.translate("QGISRedImportDialog", "Type"),
        ])
        self.twLayers.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.twLayers.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.twLayers.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.twLayers.verticalHeader().setVisible(False)
        self.twLayers.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.twLayers.setMinimumHeight(120)

        grid = self.tab.layout()
        grid.removeWidget(self.tabWidgetGIS)
        grid.addWidget(self.twLayers, 0, 0)
        grid.addWidget(self.tabWidgetGIS, 1, 0)
        self.tabWidgetGIS.tabBar().hide()
        self.tabWidgetGIS.hide()
        for layerType in LAYER_TYPES:
            getattr(self, layerType.layerCombo).hide()
            getattr(self, layerType.layerLabel).hide()

        self.twLayers.currentCellChanged.connect(self._onLayerRowChanged)

    def _typeLabel(self, layerType):
        page = getattr(self, layerType.page)
        return self.tabWidgetGIS.tabText(self.tabWidgetGIS.indexOf(page))

    def _geometryLabel(self, geometry):
        if geometry == "Line":
            return QCoreApplication.translate("QGISRedImportDialog", "Line")
        return QCoreApplication.translate("QGISRedImportDialog", "Point")

    def _fillLayerList(self, layers):
        self._layerMappings = {}
        self._shownLayer = None
        self.layerGeometryType = dict(layers)
        self.twLayers.blockSignals(True)
        self.twLayers.setRowCount(0)
        for name, geometry in layers:
            row = self.twLayers.rowCount()
            self.twLayers.insertRow(row)
            self.twLayers.setItem(row, 0, QTableWidgetItem(name))
            self.twLayers.setItem(row, 1, QTableWidgetItem(self._geometryLabel(geometry)))
            combo = QComboBox()
            combo.addItem(self.noneLabel, None)
            for layerType in LAYER_TYPES:
                if geometry in layerType.geometries:
                    combo.addItem(self._typeLabel(layerType), layerType.key)
            QGISRedUIUtils.applyComboStyle(combo)
            combo.currentIndexChanged.connect(lambda _index, layerName=name: self._onLayerTypeChanged(layerName))
            self.twLayers.setCellWidget(row, 2, combo)
        self.twLayers.blockSignals(False)
        self._hideLayerPanel()

    def _rowOf(self, name):
        for row in range(self.twLayers.rowCount()):
            if self.twLayers.item(row, 0).text() == name:
                return row
        return -1

    def _typeKeyOfRow(self, row):
        return self.twLayers.cellWidget(row, 2).currentData()

    def assignedLayers(self):
        assigned = []
        for row in range(self.twLayers.rowCount()):
            key = self._typeKeyOfRow(row)
            if key:
                assigned.append((self.twLayers.item(row, 0).text(), key))
        return assigned

    def _onLayerRowChanged(self, row, _column, _previousRow, _previousColumn):
        self._saveShownMapping()
        self._showRowPanel(row)

    def _onLayerTypeChanged(self, name):
        self._layerMappings.pop(name, None)
        if self._shownLayer and self._shownLayer[0] == name:
            self._shownLayer = None
        row = self._rowOf(name)
        if self.twLayers.currentRow() == row:
            self._showRowPanel(row)
        else:
            self.twLayers.selectRow(row)

    def _showRowPanel(self, row):
        key = self._typeKeyOfRow(row) if row >= 0 else None
        if key:
            self._showLayerPanel(self.twLayers.item(row, 0).text(), key)
        else:
            self._hideLayerPanel()

    def _hideLayerPanel(self):
        self._shownLayer = None
        self.tabWidgetGIS.hide()
        self._refreshServiceConnectionState()

    def _showLayerPanel(self, name, key):
        layerType = LAYER_TYPE_BY_KEY[key]
        self._shownLayer = (name, key)
        combo = getattr(self, layerType.layerCombo)
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(self.noneLabel)
        combo.addItem(name)
        combo.blockSignals(False)
        combo.setCurrentIndex(1)
        self.tabWidgetGIS.setCurrentWidget(getattr(self, layerType.page))
        self.tabWidgetGIS.show()
        self._restoreMapping(name, layerType)
        self._refreshServiceConnectionState()

    def _mappingCombos(self, layerType):
        layerCombo = getattr(self, layerType.layerCombo)
        combos = [c for c in getattr(self, layerType.page).findChildren(QComboBox) if c is not layerCombo]
        return sorted(combos, key=lambda c: c.objectName() != "cbMeterType")

    def _saveShownMapping(self):
        if not self._shownLayer:
            return
        name, key = self._shownLayer
        combos = self._mappingCombos(LAYER_TYPE_BY_KEY[key])
        self._layerMappings[name] = {c.objectName(): c.currentText() for c in combos}

    def _restoreMapping(self, name, layerType):
        mapping = self._layerMappings.get(name)
        if not mapping:
            return
        for combo in self._mappingCombos(layerType):
            index = combo.findText(mapping.get(combo.objectName(), ""))
            if index >= 0:
                combo.setCurrentIndex(index)

    def _refreshServiceConnectionState(self):
        self.isPunctualConnection = any(
            key == "ServiceConnections" and self.layerGeometryType.get(name) == "Point"
            for name, key in self.assignedLayers()
        )
        self.tbScLength.setEnabled(self.isPunctualConnection)
        self.updateServiceConnectionRestrictions()

    def createShpsNames(self):
        shpFolder = self.tbShpDirectory.text()
        return "".join(
            LAYER_TYPE_BY_KEY[key].tag + os.path.join(shpFolder, name) + ","
            for name, key in self.assignedLayers()
        )

    def createShpFields(self):
        self._saveShownMapping()
        fields = ""
        for name, key in self.assignedLayers():
            self._showLayerPanel(name, key)
            fields += getattr(self, LAYER_TYPE_BY_KEY[key].fieldsMethod)()
        self._showRowPanel(self.twLayers.currentRow())
        return fields
