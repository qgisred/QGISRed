# -*- coding: utf-8 -*-
import os
import shutil
import tempfile
from collections import Counter, namedtuple

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtGui import QBrush, QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QComboBox, QHeaderView, QLabel, QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from ...tools.utils.qgisred_reprojection_utils import QGISRedReprojectionUtils
from ...tools.utils.qgisred_ui_utils import QGISRedUIUtils

LayerType = namedtuple("LayerType", "key tag page layerCombo layerLabel fieldsMethod geometries")

LAYER_TYPES = (
    LayerType("Pipes", "[PIPES]", "tabPipes", "cbPipeLayer", "label_6", "_pipeFields", ("Line",)),
    LayerType("Valves", "[VALVES]", "tabValves", "cbValveLayer", "label_8", "_valveFields", ("Line", "Point")),
    LayerType("Pumps", "[PUMPS]", "tabPumps", "cbPumpLayer", "label_30", "_pumpFields", ("Line", "Point")),
    LayerType("Tanks", "[TANKS]", "tabTanks", "cbTankLayer", "label_43", "_tankFields", ("Point",)),
    LayerType("Reservoirs", "[RESERVOIRS]", "tabReservoirs", "cbReservoirLayer", "label_58",
              "_reservoirFields", ("Point",)),
    LayerType("Junctions", "[JUNCTIONS]", "tabJunctions", "cbJunctionLayer", "label_63", "_junctionFields", ("Point",)),
    LayerType("ServiceConnections", "[SERVICECONNECTIONS]", "tabServiceConnections", "cbServiceConnectionLayer",
              "label_53", "_serviceConnectionFields", ("Line", "Point")),
    LayerType("IsolationValves", "[ISOLATIONVALVES]", "tabIsolationValves", "cbIsolationValveLayer",
              "label_78", "_isolationValveFields", ("Point",)),
    LayerType("Meters", "[METERS]", "tabMeters", "cbMeterLayer", "label_85", "_meterFields", ("Point",)),
)
LAYER_TYPE_BY_KEY = {layerType.key: layerType for layerType in LAYER_TYPES}
COMPLEMENTARY_KEYS = ("ServiceConnections", "IsolationValves", "Meters")
COLUMN_TYPE = 3
COLUMN_FIELDS = 4
NOT_A_FIELD = "cbMeterType"
MISSING_CRS_COLOR = QColor(255, 214, 153)
OTHER_CRS_COLOR = QColor(255, 244, 179)


class ImportLayerListMixin:
    """The common table of layers and the per-layer field assignment shown in the tab of each type."""

    _importPaths = {}
    _importTempFolder = None
    _layerFiles = {}
    _layerFolders = []

    def _setupLayerList(self):
        self._layerMappings = {}
        self._shownByType = {}
        self._assignedType = {}
        self.layerGeometryType = {}
        self.layerCrs = {}
        self._layerFiles = {}
        self._layerFolders = []
        self._importPaths = {}
        self._importTempFolder = None
        self._crsChosenByUser = False

        self.twLayers = QTableWidget(0, 5)
        self.twLayers.setHorizontalHeaderLabels([
            QCoreApplication.translate("QGISRedImportDialog", "Layer"),
            QCoreApplication.translate("QGISRedImportDialog", "Geometry"),
            QCoreApplication.translate("QGISRedImportDialog", "CRS"),
            QCoreApplication.translate("QGISRedImportDialog", "Type"),
            QCoreApplication.translate("QGISRedImportDialog", "Fields"),
        ])
        self.twLayers.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.twLayers.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.twLayers.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.twLayers.verticalHeader().setVisible(False)
        self.twLayers.verticalHeader().setMinimumSectionSize(1)
        header = self.twLayers.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COLUMN_FIELDS, QHeaderView.ResizeMode.ResizeToContents)

        self.lbLayersMessage = QLabel()
        self.lbLayersMessage.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbLayersMessage.setWordWrap(True)
        self._layersPage = QWidget()
        layersLayout = QVBoxLayout(self._layersPage)
        layersLayout.addWidget(self.lbLayersMessage)
        layersLayout.addWidget(self.twLayers)
        self.tabWidget_2.insertTab(0, self._layersPage, QCoreApplication.translate("QGISRedImportDialog", "Layers"))
        self.tabWidget_2.setCurrentIndex(0)

        for layerType in LAYER_TYPES:
            getattr(self, layerType.layerCombo).activated.connect(
                lambda _index, key=layerType.key: self._onTypeLayerPicked(key))
            for combo in self._mappingCombos(layerType):
                combo.activated.connect(lambda _index, key=layerType.key: self._onMappingEdited(key))
            self._enableTypeTab(layerType, False)
        self._selectFirstTypeTabs()
        self._refreshLayersMessage()

    def _typeTabs(self, layerType):
        page = getattr(self, layerType.page)
        return self.tabWidgetGIS if self.tabWidgetGIS.indexOf(page) >= 0 else self.tabWidgetGIS_2

    def _enableTypeTab(self, layerType, enabled):
        tabs = self._typeTabs(layerType)
        page = getattr(self, layerType.page)
        index = tabs.indexOf(page)
        reason = "" if enabled else QCoreApplication.translate(
            "QGISRedImportDialog", "First link a layer to this element type in the Layers tab.")
        tabs.setTabEnabled(index, enabled)
        tabs.setTabToolTip(index, reason)
        page.setEnabled(enabled)
        page.setToolTip(reason)

    def _selectFirstTypeTabs(self):
        # Qt moves the current tab to the next enabled one whenever the current one is disabled, so after
        # disabling them all the selected tab would be whichever was disabled last.
        for tabs in (self.tabWidgetGIS, self.tabWidgetGIS_2):
            tabs.setCurrentIndex(0)

    def _refreshLayersMessage(self):
        hasLayers = self.twLayers.rowCount() > 0
        if not hasLayers:
            self.lbLayersMessage.setText(QCoreApplication.translate(
                "QGISRedImportDialog", "The selected folder has no layers that can be imported.")
                if self._layerFolders else QCoreApplication.translate(
                "QGISRedImportDialog", "Select a folder to list its layers here."))
        self.lbLayersMessage.setVisible(not hasLayers)
        self.twLayers.setVisible(hasLayers)

    def _typeLabel(self, layerType):
        tabs = self._typeTabs(layerType)
        return tabs.tabText(tabs.indexOf(getattr(self, layerType.page)))

    def _geometryLabel(self, geometry):
        if geometry == "Line":
            return QCoreApplication.translate("QGISRedImportDialog", "Line")
        return QCoreApplication.translate("QGISRedImportDialog", "Point")

    def layerFolders(self):
        return self._layerFolders or [self.tbShpDirectory.text()]

    def layerFilePath(self, name):
        return self._layerFiles.get(name) or os.path.join(self.tbShpDirectory.text(), name + ".shp")

    def _loadLayerFolder(self, directory, layers):
        append = False
        if self.twLayers.rowCount():
            box = QMessageBox(self)
            box.setWindowTitle(QCoreApplication.translate("QGISRedImportDialog", "Layers"))
            box.setText(QCoreApplication.translate(
                "QGISRedImportDialog",
                "The table already has layers. Do you want to add the ones of this folder or replace them?"))
            add = box.addButton(QCoreApplication.translate("QGISRedImportDialog", "Add"),
                                QMessageBox.ButtonRole.AcceptRole)
            replace = box.addButton(QCoreApplication.translate("QGISRedImportDialog", "Replace"),
                                    QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() not in (add, replace):
                return
            append = box.clickedButton() is add
        folders = list(self._layerFolders) if append else []
        if directory not in folders:
            folders.append(directory)
        self._layerFolders = folders
        self.tbShpDirectory.setText("; ".join(folders))
        self._fillLayerList(layers, append)
        self.tabWidget_2.setCurrentIndex(0)

    def _uniqueName(self, name, path):
        if name not in self._layerFiles:
            return name
        folder = os.path.basename(os.path.dirname(path))
        candidate = "{} ({})".format(name, folder)
        counter = 2
        while candidate in self._layerFiles:
            candidate = "{} ({} {})".format(name, folder, counter)
            counter += 1
        return candidate

    def _fillLayerList(self, layers, append=False):
        if not append:
            self._layerMappings = {}
            self._shownByType = {}
            self._assignedType = {}
            self.layerGeometryType = {}
            self.layerCrs = {}
            self._layerFiles = {}
            self.twLayers.setRowCount(0)
            for layerType in LAYER_TYPES:
                self._populateTypeCombo(layerType.key)
            self._selectFirstTypeTabs()
        known = set(self._layerFiles.values())
        for name, geometry, crs, path in layers:
            if path in known:
                continue
            known.add(path)
            name = self._uniqueName(name, path)
            self._layerFiles[name] = path
            self.layerGeometryType[name] = geometry
            self.layerCrs[name] = crs
            row = self.twLayers.rowCount()
            self.twLayers.insertRow(row)
            nameItem = QTableWidgetItem(name)
            nameItem.setToolTip(path)
            self.twLayers.setItem(row, 0, nameItem)
            self.twLayers.setItem(row, 1, QTableWidgetItem(self._geometryLabel(geometry)))
            self.twLayers.setItem(row, 2, QTableWidgetItem())
            fieldsItem = QTableWidgetItem()
            fieldsItem.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.twLayers.setItem(row, COLUMN_FIELDS, fieldsItem)
            combo = QComboBox()
            combo.addItem(self.noneLabel, None)
            for layerType in LAYER_TYPES:
                if geometry in layerType.geometries:
                    combo.addItem(self._typeLabel(layerType), layerType.key)
            QGISRedUIUtils.applyComboStyle(combo)
            combo.currentIndexChanged.connect(lambda _index, layerName=name: self._onLayerTypeChanged(layerName))
            self.twLayers.setCellWidget(row, COLUMN_TYPE, combo)
            self.twLayers.setRowHeight(row, combo.sizeHint().height())
        self._refreshLayersMessage()
        self._suggestProjectCrs()
        self._refreshCrsMarks()
        self._refreshFieldCounts()

    def _suggestProjectCrs(self):
        if not self.NewProject or self._crsChosenByUser:
            return
        known = [crs for crs in self.layerCrs.values() if crs.isValid()]
        if not known:
            return
        mostCommon = Counter(crs.toWkt() for crs in known).most_common(1)[0][0]
        crs = next(crs for crs in known if crs.toWkt() == mostCommon)
        if crs == self.crs:
            return
        self.crs = crs
        self.tbCRS.setText(crs.description())
        title = QCoreApplication.translate("QGISRedImportDialog", "Coordinate system")
        text = QCoreApplication.translate(
            "QGISRedImportDialog", "The coordinate system of the project is now {}, the one most layers use")
        self.pushMessage(title, text.format(crs.description()))

    def _refreshCrsMarks(self):
        for row in range(self.twLayers.rowCount()):
            item = self.twLayers.item(row, 2)
            crs = self.layerCrs.get(self.twLayers.item(row, 0).text())
            if crs is None or not crs.isValid():
                item.setText(QCoreApplication.translate("QGISRedImportDialog", "Not defined"))
                item.setBackground(QBrush(MISSING_CRS_COLOR))
                item.setToolTip(QCoreApplication.translate(
                    "QGISRedImportDialog", "The layer has no coordinate system: it is taken as the one of the project"))
            elif crs != self.crs:
                item.setText(crs.description())
                item.setBackground(QBrush(OTHER_CRS_COLOR))
                item.setToolTip(QCoreApplication.translate(
                    "QGISRedImportDialog", "The layer is reprojected to the coordinate system of the project"))
            else:
                item.setText(crs.description())
                item.setBackground(QBrush())
                item.setToolTip("")

    def _rowOf(self, name):
        for row in range(self.twLayers.rowCount()):
            if self.twLayers.item(row, 0).text() == name:
                return row
        return -1

    def _typeKeyOfRow(self, row):
        return self.twLayers.cellWidget(row, COLUMN_TYPE).currentData()

    def assignedLayers(self):
        assigned = []
        for row in range(self.twLayers.rowCount()):
            key = self._typeKeyOfRow(row)
            if key:
                assigned.append((self.twLayers.item(row, 0).text(), key))
        return assigned

    def _onLayerTypeChanged(self, name):
        key = self._typeKeyOfRow(self._rowOf(name))
        previous = self._assignedType.pop(name, None)
        self._layerMappings.pop(name, None)
        if key:
            self._assignedType[name] = key
        if previous and previous != key:
            self._populateTypeCombo(previous)
        if key:
            layerType = LAYER_TYPE_BY_KEY[key]
            self._populateTypeCombo(key, select=name)
            self._saveMapping(key)
            self._typeTabs(layerType).setCurrentWidget(getattr(self, layerType.page))
        self._refreshServiceConnectionState()
        self._refreshFieldCounts()

    def _populateTypeCombo(self, key, select=None):
        layerType = LAYER_TYPE_BY_KEY[key]
        names = [name for name, assignedKey in self.assignedLayers() if assignedKey == key]
        current = select or self._shownByType.get(key)
        if current not in names:
            current = names[0] if names else None
        combo = getattr(self, layerType.layerCombo)
        index = names.index(current) if current else 0
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(names or [self.noneLabel])
        combo.setCurrentIndex(index)
        combo.blockSignals(False)
        self._enableTypeTab(layerType, bool(names))
        combo.currentIndexChanged.emit(index)
        if current is None:
            self._shownByType.pop(key, None)
            return
        self._shownByType[key] = current
        self._restoreMapping(current, layerType)

    def _onTypeLayerPicked(self, key):
        layerType = LAYER_TYPE_BY_KEY[key]
        name = getattr(self, layerType.layerCombo).currentText()
        if name not in self.layerGeometryType:
            return
        self._shownByType[key] = name
        self._restoreMapping(name, layerType)
        self._refreshFieldCounts()

    def _onMappingEdited(self, key):
        self._saveMapping(key)
        self._refreshFieldCounts()

    def _mappingCombos(self, layerType):
        layerCombo = getattr(self, layerType.layerCombo)
        combos = [c for c in getattr(self, layerType.page).findChildren(QComboBox) if c is not layerCombo]
        return sorted(combos, key=lambda c: c.objectName() != NOT_A_FIELD)

    def _saveMapping(self, key):
        name = self._shownByType.get(key)
        if not name:
            return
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

    def _matchedFields(self, name, key):
        mapping = self._layerMappings.get(name, {})
        fieldNames = [c.objectName() for c in self._mappingCombos(LAYER_TYPE_BY_KEY[key])
                      if c.objectName() != NOT_A_FIELD]
        unmatched = ("", self.noneLabel)
        matched = sum(1 for fieldName in fieldNames if mapping.get(fieldName, self.noneLabel) not in unmatched)
        return matched, len(fieldNames)

    def _refreshFieldCounts(self):
        for row in range(self.twLayers.rowCount()):
            item = self.twLayers.item(row, COLUMN_FIELDS)
            key = self._typeKeyOfRow(row)
            if not key:
                item.setText("")
                continue
            matched, total = self._matchedFields(self.twLayers.item(row, 0).text(), key)
            item.setText("{}/{}".format(matched, total))

    def _refreshServiceConnectionState(self):
        self.isPunctualConnection = any(
            key == "ServiceConnections" and self.layerGeometryType.get(name) == "Point"
            for name, key in self.assignedLayers()
        )
        self.tbScLength.setEnabled(self.isPunctualConnection)
        self.updateServiceConnectionRestrictions()

    def createShpsNames(self):
        return "".join(
            LAYER_TYPE_BY_KEY[key].tag + self.layerImportPath(name) + ","
            for name, key in self.assignedLayers()
        )

    def layerImportPath(self, name):
        """The path the DLL reads the layer from: it adds the .shp extension itself."""
        if name in self._importPaths:
            return self._importPaths[name]
        return os.path.splitext(self.layerFilePath(name))[0]

    def prepareLayersCrs(self):
        """Reproject into a temporary folder the layers that are not in the project CRS.

        Returns False when the import must stop. The temporary folder is removed by cleanLayersCrs.
        """
        self._importPaths = {}
        assigned = [name for name, _ in self.assignedLayers()]
        missing = [name for name in assigned if not self.layerCrs[name].isValid()]
        different = [name for name in assigned if self.layerCrs[name].isValid() and self.layerCrs[name] != self.crs]

        if missing:
            title = QCoreApplication.translate("QGISRedImportDialog", "Coordinate system")
            question = QCoreApplication.translate(
                "QGISRedImportDialog",
                "These layers have no coordinate system and will be taken as {}:\n\n{}\n\nContinue?")
            answer = QMessageBox.question(self, title, question.format(self.crs.description(), "\n".join(missing)))
            if answer != QMessageBox.StandardButton.Yes:
                return False
        if not different:
            return True

        self._importTempFolder = tempfile.mkdtemp(prefix="qgisred_import_")
        for name in different:
            path, error = QGISRedReprojectionUtils.reprojectShapefile(
                self.layerFilePath(name), self.crs, self._importTempFolder, self._safeFileName(name))
            if path is None:
                self.cleanLayersCrs()
                title = QCoreApplication.translate("QGISRedImportDialog", "Coordinate system")
                text = QCoreApplication.translate("QGISRedImportDialog", "The layer {} could not be reprojected: {}")
                self.pushMessage(title, text.format(name, error), level=1)
                return False
            self._importPaths[name] = path
        return True

    def cleanLayersCrs(self):
        self._importPaths = {}
        if self._importTempFolder:
            shutil.rmtree(self._importTempFolder, ignore_errors=True)
            self._importTempFolder = None

    @staticmethod
    def _safeFileName(name):
        return "".join(c if c.isalnum() or c in "-_" else "_" for c in name)

    def createShpFields(self):
        shown = dict(self._shownByType)
        fields = ""
        for name, key in self.assignedLayers():
            self._populateTypeCombo(key, select=name)
            fields += getattr(self, LAYER_TYPE_BY_KEY[key].fieldsMethod)()
        for key, name in shown.items():
            self._populateTypeCombo(key, select=name)
        return fields
