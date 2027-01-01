# -*- coding: utf-8 -*-
"""Results panel of the criticality analysis: a ranking and the card of the selected case."""
import os
from contextlib import suppress

from qgis.PyQt.QtCore import QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QButtonGroup, QComboBox, QDockWidget, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QPushButton, QStyledItemDelegate, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget
)

from ...tools.utils import qgisred_criticality_data as data
from ...tools.utils.qgisred_highlight_manager import QGISRedHighlightOwnerMixin

_NAME, _BAR, _VALUE = range(3)
_SEGMENTED = (
    "QToolButton { padding: 3px 12px; border: 1px solid #9a9a9a; background: #f4f4f4; }"
    "QToolButton:checked { background: #00838F; color: white; border-color: #00838F; }"
)


class _BarDelegate(QStyledItemDelegate):
    """Draws the value of a row as a bar, with the color of its class."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        bar = index.data(Qt.ItemDataRole.UserRole)
        if not bar:
            return
        fraction, color = bar
        rect = option.rect.adjusted(3, 5, -3, -5)
        rect.setWidth(max(2, int(rect.width() * fraction)))
        painter.fillRect(rect, QColor(color))


_BUTTON_STYLE = (
    "QToolButton { border: 1px solid #c8c8c8; border-radius: 3px; background-color: #f8f8f8; padding: 1px; }"
    "QToolButton:hover { background-color: #f0f0f0; border-color: #bdbdbd; }"
    "QToolButton:pressed { background-color: #e6e6e6; border-color: #b4b4b4; }"
    "QToolButton:checked { background-color: #d0e4f7; border: 1px solid #3399ff; }"
)


class QGISRedCriticalityDock(QGISRedHighlightOwnerMixin, QDockWidget):
    highlightOwnerKey = "criticality"
    highlightActiveAccent = "#D32F2F"

    # The indicator the map is colored by; empty to show the segments
    mapStyleChanged = pyqtSignal(str)
    caseSelected = pyqtSignal(int)
    selectionCleared = pyqtSignal()
    expandRequested = pyqtSignal(int)
    newAnalysisRequested = pyqtSignal()
    pickToggled = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("QGISRedCriticalityDock")
        self.setWindowTitle(self.tr("QGISRed: Criticality analysis"))
        self.rows = []
        self.affected = []
        self.units = {}
        self.segmentColors = {}
        self.hydraulic = False
        self.totals = {}
        self.pickTool = None
        # Where the CSV export is proposed: the folder of the project
        self.exportFolder = ""
        self.exportName = "criticality.csv"
        self._outdatedCheck = None
        self._current = 0
        self._items = {}

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(6, 6, 6, 6)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.outdated = QLabel(self.tr("The network has changed since this analysis: run it again."))
        self.outdated.setWordWrap(True)
        self.outdated.setStyleSheet("background:#fff3cd;color:#664d03;padding:4px;border-radius:3px;")
        self.outdated.hide()
        layout.addWidget(self.outdated)

        layout.addLayout(self._mapRow())
        layout.addLayout(self._indicatorRow())
        layout.addLayout(self._kindRow())

        self.list = QTreeWidget()
        self.list.setColumnCount(3)
        self.list.setHeaderHidden(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setItemDelegateForColumn(_BAR, _BarDelegate(self.list))
        self.list.setUniformRowHeights(True)
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(_NAME, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(_BAR, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_VALUE, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.list, 1)

        layout.addWidget(self._card())

        buttons = QHBoxLayout()
        self.pickButton = self._iconButton(
            ":/images/iconMultipleSelection.svg",
            self.tr("Select on the map: click a pipe to see what closing it implies"), checkable=True)
        exportButton = self._iconButton(
            ":/images/iconTsExportCsv.svg", self.tr("Export every case with all its indicators to CSV..."))
        newButton = self._iconButton(":/images/iconCriticality.svg", self.tr("New analysis..."))
        buttons.addWidget(self.pickButton)
        buttons.addStretch(1)
        buttons.addWidget(exportButton)
        buttons.addWidget(newButton)
        layout.addLayout(buttons)
        self.setWidget(body)

        self.indicator.currentIndexChanged.connect(self._onIndicatorChanged)
        self.list.itemSelectionChanged.connect(self._onSelectionChanged)
        self.expandButton.clicked.connect(self._onExpandClicked)
        self.pickButton.toggled.connect(self.pickToggled)
        exportButton.clicked.connect(self._onExportClicked)
        newButton.clicked.connect(self._onNewClicked)

        self._timer = QTimer(self)
        self._timer.setInterval(3000)
        self._timer.timeout.connect(self.checkOutdated)
        self.visibilityChanged.connect(self._onVisibilityChanged)
        self.watchDockActivation()
        self.applyHighlightAccent(True)

    # -- Construction ------------------------------------------------------
    def _mapRow(self):
        row = QHBoxLayout()
        row.setSpacing(0)
        label = QLabel(self.tr("Map"))
        label.setMinimumWidth(70)
        row.addWidget(label)
        self.mapSegments = QToolButton()
        self.mapSegments.setText(self.tr("Segments"))
        self.mapCriticality = QToolButton()
        self.mapCriticality.setText(self.tr("Criticality"))
        self._mapGroup = QButtonGroup(self)
        for button in (self.mapSegments, self.mapCriticality):
            button.setCheckable(True)
            button.setStyleSheet(_SEGMENTED)
            self._mapGroup.addButton(button)
            row.addWidget(button)
        self.mapSegments.setChecked(True)
        self.mapCriticality.toggled.connect(self._onMapModeChanged)
        row.addStretch(1)
        return row

    def _indicatorRow(self):
        row = QHBoxLayout()
        label = QLabel(self.tr("Indicator"))
        label.setMinimumWidth(70)
        row.addWidget(label)
        self.indicator = QComboBox()
        row.addWidget(self.indicator, 1)
        return row

    def _kindRow(self):
        row = QHBoxLayout()
        self.kindLabel = QLabel(self.tr("Show"))
        self.kindLabel.setMinimumWidth(70)
        row.addWidget(self.kindLabel)
        self.kind = QComboBox()
        self.kind.currentIndexChanged.connect(self._onKindChanged)
        row.addWidget(self.kind, 1)
        return row

    def kindNames(self):
        return {
            "SEGMENT": self.tr("Segments"),
            "PIPE": self.tr("Pipes"),
            "VALVE": self.tr("Valves that fail"),
            "SOURCE": self.tr("Pumps and sources out of service"),
            "FIRE": self.tr("Fire flows"),
        }

    def currentKind(self):
        return self.kind.currentData() or "SEGMENT"

    def setKind(self, kind):
        index = self.kind.findData(kind)
        if index >= 0:
            self.kind.setCurrentIndex(index)

    def _iconButton(self, icon, tooltip, checkable=False):
        button = QToolButton()
        button.setIcon(QIcon(icon))
        button.setToolTip(tooltip)
        button.setCheckable(checkable)
        button.setIconSize(QSize(18, 18))
        button.setFixedSize(QSize(26, 26))
        button.setStyleSheet(_BUTTON_STYLE)
        return button

    def _card(self):
        self.card = QGroupBox()
        form = QFormLayout(self.card)
        form.setVerticalSpacing(2)
        self.hint = QLabel(self.tr("Select a case in the list or on the map."))
        self.hint.setWordWrap(True)
        form.addRow(self.hint)
        self.cardLabels = {}
        self.cardValues = {}
        for key in data.INDICATORS + data.FRACTION_INDICATORS + (
                "FireLack", "FirePress", "Joined", "ToClose", "Controls", "Sources", "ToOpen"):
            label, value = QLabel(), QLabel()
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(label, value)
            self.cardLabels[key], self.cardValues[key] = label, value
        self.expandButton = QPushButton(self.tr("Analyse by pipes"))
        self.expandButton.setToolTip(self.tr("Add the result of closing each pipe of the selected segment"))
        form.addRow(self.expandButton)
        return self.card

    # -- Content -----------------------------------------------------------
    def indicatorNames(self):
        return {
            "Demand": self.tr("Affected demand"),
            "Connects": self.tr("Service connections"),
            "Length": self.tr("Length"),
            "Volume": self.tr("Volume"),
            "Valves": self.tr("Isolation valves to close"),
            "NoServ": self.tr("Nodes without service"),
            "LowPress": self.tr("Nodes with insufficient pressure"),
            "Unserved": self.tr("Unserved demand"),
            "DemInc": self.tr("Demand growth of the segment"),
            "LenInc": self.tr("Length growth of the segment"),
            "FireLack": self.tr("Fire flow not delivered"),
        }

    def indicatorUnit(self, key):
        if key in data.FRACTION_INDICATORS:
            return "%"
        kind = {"Demand": "flow", "Unserved": "flow", "FireLack": "flow", "Length": "length", "Volume": "volume",
                "FirePress": "pressure"}.get(key)
        return self.units.get(kind, "")

    def caseName(self, row):
        unit = row.get("Unit")
        if unit == "SEGMENT":
            return self.tr("Segment %1").replace("%1", str(int(row["Segment"])))
        text = {
            "PIPE": self.tr("Pipe %1"), "VALVE": self.tr("Valve %1"), "PUMP": self.tr("Pump %1"),
            "TANK": self.tr("Tank %1"), "RESERVOIR": self.tr("Reservoir %1"), "FIRE": self.tr("Junction %1"),
        }.get(unit, "%1")
        return text.replace("%1", str(row.get("ElemId", "")))

    def formatValue(self, key, value, withUnit=False):
        value = float(value or 0)
        if key in data.FRACTION_INDICATORS:
            text = "{:.0f}".format(value * 100)
        elif key in data.COUNT_INDICATORS:
            text = str(int(value))
        else:
            text = "{:.{}f}".format(value, 1 if key == "Length" else 2)
        unit = self.indicatorUnit(key)
        return "{} {}".format(text, unit) if withUnit and unit else text

    def load(self, rows, affected, options, units, segmentColors, outdatedCheck):
        self.rows = rows
        self.affected = affected
        self.units = units
        self.segmentColors = segmentColors
        self.hydraulic = options.get("hydraulic") == "1"
        self.totals = {"Demand": options.get("totalDemand"), "Unserved": options.get("normalDelivered")}
        self._outdatedCheck = outdatedCheck
        self.summary.setText(self._summaryText(rows, options))

        kinds = {data.kind_of(row) for row in rows}
        selected = self.currentKind()
        names = self.kindNames()
        self.kind.blockSignals(True)
        self.kind.clear()
        for kind in data.KINDS:
            if kind in kinds:
                self.kind.addItem(names[kind], kind)
        self.kind.setCurrentIndex(max(self.kind.findData(selected), 0))
        self.kind.blockSignals(False)
        for widget in (self.kindLabel, self.kind):
            widget.setVisible(len(kinds) > 1)
        self._fillIndicators()
        # Each pipe alone has no neighbouring segments to tell apart
        self.mapSegments.setEnabled("SEGMENT" in kinds)
        if "SEGMENT" not in kinds:
            self.mapCriticality.setChecked(True)
        # The highlight of the selected case went away with the layers of the previous run
        self.refreshList(redraw=True)
        self.checkOutdated()

    def indicators(self):
        """The indicators of the kind of case the list shows, in the order they are offered."""
        return [key for key in data.KIND_INDICATORS[self.currentKind()]
                if self.hydraulic or key not in data.SIMULATED_INDICATORS]

    def mapIndicator(self):
        """The indicator the segments are colored by: the one of the list when it is one of theirs."""
        key = self.indicator.currentData()
        return key if key in data.INDICATORS else "Demand"

    def _fillIndicators(self):
        selected = self.indicator.currentData()
        self.indicator.blockSignals(True)
        self.indicator.clear()
        names = self.indicatorNames()
        for key in self.indicators():
            unit = self.indicatorUnit(key)
            self.indicator.addItem("{} ({})".format(names[key], unit) if unit else names[key], key)
        self.indicator.setCurrentIndex(max(self.indicator.findData(selected), 0))
        self.indicator.blockSignals(False)

    def _summaryText(self, rows, options):
        parts = [options.get("date", "")]
        texts = {
            "SEGMENT": self.tr("%1 segments"), "PIPE": self.tr("%1 pipes"), "VALVE": self.tr("%1 valves"),
            "SOURCE": self.tr("%1 pumps and sources"), "FIRE": self.tr("%1 fire flows"),
        }
        for kind in data.KINDS:
            count = sum(1 for row in rows if data.kind_of(row) == kind)
            if count:
                parts.append(texts[kind].replace("%1", str(count)))
        parts.append(self.tr("with hydraulic simulation") if self.hydraulic
                     else self.tr("without hydraulic simulation"))
        return " · ".join(part for part in parts if part)

    def classColors(self):
        """Case -> color of the map for the segments, as the map shows them now."""
        segments = [row for row in self.rows if row.get("Unit") == "SEGMENT"] or self.rows
        if not self.mapCriticality.isChecked():
            return {segment: data.SEGMENT_COLORS[index % len(data.SEGMENT_COLORS)]
                    for segment, index in self.segmentColors.items()}
        key = self.mapIndicator()
        classes = data.criticality_classes({int(row["Segment"]): float(row.get(key) or 0) for row in segments})
        return {segment: data.RANK_COLORS[number] for segment, number in classes.items()}

    def refreshList(self, redraw=False):
        """Fills the ranking again. The selected case stays selected, without drawing it again unless asked."""
        key = self.indicator.currentData()
        kind = self.currentKind()
        shown = [row for row in self.rows if data.kind_of(row) == kind]
        children = {}
        if kind == "SEGMENT":
            for row in self.rows:
                if row.get("Unit") == "PIPE" and int(row.get("Parent") or 0):
                    children.setdefault(int(row["Parent"]), []).append(row)
        ranked, harmless = data.ranking(shown, key)
        # One scale for everything the list shows, so that the bars can be compared
        listed = shown + [child for rows in children.values() for child in rows]
        highest = max((float(row.get(key) or 0) for row in listed), default=0) or 1
        colors = self.classColors()
        current = self._current

        self.list.blockSignals(True)
        self.list.clear()
        self._items = {}
        for position, row in enumerate(ranked, start=1):
            item = self._item(self.list, row, key, highest, colors, str(position))
            for child in data.ranking(children.get(int(row["Segment"]), []), key)[0]:
                self._item(item, child, key, highest, colors, "")
        if harmless:
            text = {"SEGMENT": self.tr("%1 segments that affect nothing"),
                    "PIPE": self.tr("%1 pipes that affect nothing")}.get(kind, self.tr("%1 that affect nothing"))
            group = QTreeWidgetItem(self.list, [text.replace("%1", str(len(harmless)))])
            group.setFirstColumnSpanned(True)
            group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            group.setForeground(_NAME, QColor("#666666"))
            for row in harmless:
                self._item(group, row, key, highest, colors, "")
        self.list.blockSignals(False)

        item = self._items.get(current)
        if item is None:
            self._onSelectionChanged()
            return
        self.list.blockSignals(True)
        self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.list.scrollToItem(item)
        self._showCard(next(row for row in self.rows if int(row["Segment"]) == current))
        if redraw:
            self.notifyHighlightDrawn()
            self.caseSelected.emit(current)

    def _item(self, parent, row, key, highest, colors, position):
        value = float(row.get(key) or 0)
        name = self.caseName(row)
        item = QTreeWidgetItem(parent, ["{}  {}".format(position, name) if position else name, "",
                                        self.formatValue(key, value)])
        case = int(row["Segment"])
        color = colors.get(case if row.get("Unit") in ("SEGMENT", "PIPE") and not (
            row.get("Unit") == "PIPE" and int(row.get("Parent") or 0)) else -1)
        if color:
            chip = QPixmap(12, 12)
            chip.fill(QColor(color))
            item.setIcon(_NAME, QIcon(chip))
        item.setData(_NAME, Qt.ItemDataRole.UserRole, case)
        if value > 0:
            item.setData(_BAR, Qt.ItemDataRole.UserRole, (value / highest, color or "#8a8a8a"))
        item.setTextAlignment(_VALUE, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if row.get("SimStatus") == "ERROR":
            item.setForeground(_NAME, QColor("#b02a37"))
            item.setToolTip(_NAME, self.tr("This closure could not be simulated."))
        self._items[case] = item
        return item

    def _showCard(self, row):
        self.hint.setVisible(row is None)
        for key in self.cardLabels:
            self.cardLabels[key].setVisible(False)
            self.cardValues[key].setVisible(False)
        self.expandButton.setVisible(False)
        self.card.setTitle(self.caseName(row) if row else "")
        if row is None:
            return
        names = self.indicatorNames()
        kind = data.kind_of(row)
        if kind == "VALVE":
            self._setCardRow("Joined", self.tr("Segments it joins"), self.tr("%1 and %2").replace(
                "%1", str(int(row.get("Parent") or 0))).replace("%2", str(int(row.get("Second") or 0))))
        for key in data.KIND_INDICATORS[kind]:
            if not self.hydraulic and key in data.SIMULATED_INDICATORS:
                continue
            text = self.formatValue(key, row.get(key), withUnit=True)
            part = data.share(row.get(key), self.totals.get(key))
            if part is not None and float(row.get(key) or 0) > 0:
                text += "  ({:.0f} %)".format(part) if part >= 1 else "  (< 1 %)"
            self._setCardRow(key, names[key], text)
        if kind == "FIRE":
            self._setCardRow("FirePress", self.tr("Pressure left at the junction"),
                             self.formatValue("FirePress", row.get("FirePress"), withUnit=True))
        operations = data.operations(self.affected, int(row["Segment"]))
        if operations["close"]:
            self._setCardRow("ToClose", self.tr("Valves to close"), ", ".join(operations["close"]))
        if operations["controls"]:
            self._setCardRow("Controls", self.tr("Pumps and valves to close"), ", ".join(operations["controls"]))
        if operations["sources"]:
            self._setCardRow("Sources", self.tr("Tanks to isolate"), ", ".join(operations["sources"]))
        if operations["open"]:
            self._setCardRow("ToOpen", self.tr("To open to recover"), ", ".join(operations["open"]))
        self.expandButton.setVisible(row.get("Unit") == "SEGMENT" and int(row.get("Pipes") or 0) > 1)
        self.expandButton.setEnabled(not any(
            other.get("Unit") == "PIPE" and int(other.get("Parent") or 0) == int(row["Segment"])
            for other in self.rows))

    def _setCardRow(self, key, label, value):
        self.cardLabels[key].setText(label)
        self.cardValues[key].setText(value)
        self.cardLabels[key].setVisible(True)
        self.cardValues[key].setVisible(True)

    # -- Interaction -------------------------------------------------------
    def selectedCase(self):
        items = self.list.selectedItems()
        return (items[0].data(_NAME, Qt.ItemDataRole.UserRole) or 0) if items else 0

    def selectCase(self, case):
        item = self._items.get(case)
        if item is None:
            return False
        self.list.setCurrentItem(item)
        self.list.scrollToItem(item)
        return True

    def selectFromMap(self, segment, pipeId):
        """Selects the case of a pipe clicked on the map: the pipe itself when the pipes are listed and it was
        analysed alone, its segment otherwise. False when it belongs to no case."""
        pipeCase = next((int(row["Segment"]) for row in self.rows
                         if row.get("Unit") == "PIPE" and str(row.get("ElemId")) == str(pipeId)), 0)
        segmentCase = next((int(row["Segment"]) for row in self.rows
                            if row.get("Unit") == "SEGMENT" and int(row["Segment"]) == segment), 0)
        if pipeCase and (self.currentKind() == "PIPE" or not segmentCase):
            self.setKind("PIPE")
            return self.selectCase(pipeCase)
        if segmentCase:
            self.setKind("SEGMENT")
            return self.selectCase(segmentCase)
        return False

    def clearSelection(self):
        self.list.setCurrentItem(None)
        self.list.clearSelection()

    def _emitMapStyle(self):
        self.mapStyleChanged.emit(self.mapIndicator() if self.mapCriticality.isChecked() else "")

    def _onMapModeChanged(self, _checked):
        self.refreshList()
        self._emitMapStyle()

    def _onIndicatorChanged(self, _index):
        self.refreshList()
        if self.mapCriticality.isChecked():
            self._emitMapStyle()

    def _onKindChanged(self, _index):
        before = self.mapIndicator()
        self._fillIndicators()
        self.refreshList()
        if self.mapCriticality.isChecked() and self.mapIndicator() != before:
            self._emitMapStyle()

    def _onExpandClicked(self, _checked=False):
        self.expandRequested.emit(self._current)

    def _onExportClicked(self, _checked=False):
        self.exportCsv()

    def _onNewClicked(self, _checked=False):
        self.newAnalysisRequested.emit()

    def _onSelectionChanged(self):
        case = self.selectedCase()
        row = next((row for row in self.rows if int(row["Segment"]) == case), None)
        self._showCard(row)
        if case == self._current:
            return
        self._current = case
        if row:
            self.notifyHighlightDrawn()
            self.caseSelected.emit(case)
        else:
            self.selectionCleared.emit()

    def csvTable(self):
        """Every case with all its indicators, whatever the panel is showing."""
        names = self.indicatorNames()
        kinds = {data.kind_of(row) for row in self.rows}
        keys = [key for key in data.INDICATORS + data.FRACTION_INDICATORS + ("FireLack", "FirePress")
                if (self.hydraulic or key not in data.SIMULATED_INDICATORS + ("FirePress",))
                and (key in data.INDICATORS or any(key in data.KIND_INDICATORS[kind] for kind in kinds)
                     or key == "FirePress" and "FIRE" in kinds)]
        names["FirePress"] = self.tr("Pressure left at the junction")
        headers = [self.tr("Case"), self.tr("Segment")]
        for key in keys:
            unit = self.indicatorUnit(key)
            headers.append("{} ({})".format(names[key], unit) if unit else names[key])
        headers += [self.tr("Valves to close"), self.tr("Pumps and valves to close"), self.tr("Tanks to isolate"),
                    self.tr("To open to recover")]
        table = []
        for row in sorted(self.rows, key=lambda row: int(row["Segment"])):
            operations = data.operations(self.affected, int(row["Segment"]))
            unit = row.get("Unit")
            parent = {"SEGMENT": str(int(row["Segment"])), "PIPE": str(int(row.get("Parent") or 0) or ""),
                      "VALVE": "{} {}".format(int(row.get("Parent") or 0), int(row.get("Second") or 0))}.get(unit, "")
            table.append([self.caseName(row), parent] + [self.formatValue(key, row.get(key)) for key in keys]
                         + [" ".join(operations[key]) for key in ("close", "controls", "sources", "open")])
        return headers, table

    def exportCsv(self, path=""):
        if not path:
            path, _filter = QFileDialog.getSaveFileName(
                self, self.tr("Export CSV"), os.path.join(self.exportFolder, self.exportName), "CSV (*.csv)")
        if not path:
            return
        headers, table = self.csvTable()
        data.write_csv(path, headers, table)

    def checkOutdated(self):
        if self._outdatedCheck is None:
            return
        with suppress(OSError):
            self.outdated.setVisible(self._outdatedCheck())

    def _onVisibilityChanged(self, visible):
        if visible:
            self.checkOutdated()
            self._timer.start()
        else:
            self._timer.stop()

    # -- Highlight protocol ------------------------------------------------
    def ownsMapTool(self, tool):
        return tool is not None and tool is self.pickTool

    def canActivate(self):
        return bool(self._current)

    def clearMapHighlights(self):
        self.selectionCleared.emit()

    def redrawMapHighlights(self):
        if self._current:
            self.caseSelected.emit(self._current)

    def closeEvent(self, event):
        self.pickButton.setChecked(False)
        self.clearSelection()
        super().closeEvent(event)
