# -*- coding: utf-8 -*-
from html import escape

from qgis.PyQt.QtCore import QEvent, QLocale, Qt, QTimer
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QRadioButton, QTableWidget,
    QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from ...tools.utils.qgisred_maptip import setDiscardedMeterNotes
from ...tools.utils.qgisred_ui_utils import QGISRedBanner
from . import demand_sectors_data as ds_data

_REFRESH_DELAY_MS = 300
_THEMES_DELAY_MS = 100
_PENDING_COLOR = QColor(255, 244, 191)


class QGISRedDemandSectorsDialog(QDialog):
    def __init__(self, identify, host, parent=None):
        super().__init__(parent)
        self._identify = identify
        self._host = host
        self._identification = None
        self._themeChecks = {}
        self._strategyRadios = {}
        self._themeDeletes = {}
        self._originalIds = []
        self._editableRows = []
        self._filling = False

        self.setWindowTitle(self.tr("Demand sectors"))
        self.setWindowIcon(QIcon(":/images/iconDemandSectors.svg"))
        self.setSizeGripEnabled(True)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(_REFRESH_DELAY_MS)
        self._timer.timeout.connect(self.refresh)

        self._themesTimer = QTimer(self)
        self._themesTimer.setSingleShot(True)
        self._themesTimer.setInterval(_THEMES_DELAY_MS)
        self._themesTimer.timeout.connect(self.refreshThemes)

        layout = QVBoxLayout(self)
        self.outdatedBanner = QGISRedBanner.inject(self, layout)
        tabs = QTabWidget()
        tabs.addTab(self._buildIdentificationTab(), self.tr("Identification"))
        tabs.addTab(QWidget(), self.tr("Analysis"))
        tabs.setTabEnabled(1, False)
        layout.addWidget(tabs, 1)

        buttons = QDialogButtonBox()
        self.btCreate = QPushButton(self.tr("Create sectors"))
        self.btClose = QPushButton(self.tr("Close"))
        buttons.addButton(self.btCreate, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.btClose, QDialogButtonBox.ButtonRole.RejectRole)
        layout.addWidget(buttons)
        self.btCreate.clicked.connect(self.createSectors)
        self.btClose.clicked.connect(self.close)

        self.resize(960, 700)
        self.refresh()
        self.refreshThemes()

    def closeEvent(self, event):
        setDiscardedMeterNotes({})
        super().closeEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and self.isVisible():
            self._timer.start()

    def _buildIdentificationTab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        intro = QLabel(self.tr("The sectors are delimited by the active flow meters, counters and level sensors."))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.sbZLimit = QDoubleSpinBox()
        self.sbZLimit.setDecimals(3)
        self.sbZLimit.setRange(0, 1000000)
        self.sbZLimit.setSingleStep(0.1)
        self.sbZLimit.setValue(0.1)
        self.sbZLimit.valueChanged.connect(lambda _value: self._timer.start())
        form.addRow(self.tr("Demand below which a sector is Z (l/s)"), self.sbZLimit)
        layout.addLayout(form)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            self.tr("Sector"), self.tr("Type"), self.tr("Nodes"), self.tr("Links"), self.tr("Meters"),
            self.tr("Demand (l/s)"),
        ])
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._cellEdited)
        layout.addWidget(self.table, 1)

        self.lbSummary = QLabel()
        self.lbSummary.setWordWrap(True)
        layout.addWidget(self.lbSummary)
        layout.addWidget(self._buildStrategiesBox())
        layout.addWidget(self._buildReportBox())
        layout.addWidget(self._buildThemesBox())
        return tab

    def _buildStrategiesBox(self):
        box = QGroupBox(self.tr("Sectors without demand"))
        layout = QVBoxLayout(box)
        texts = {
            ds_data.Z_ADJUST_OUTPUTS: self.tr("Adjust the measurements of the downstream flow meters"),
            ds_data.Z_DISCARD_LEAST_RELEVANT: self.tr("Ignore the least relevant or least reliable meter"),
            ds_data.Z_IGNORE_DOWNSTREAM: self.tr("Ignore all the downstream flow meters"),
            ds_data.Z_IGNORE_UPSTREAM: self.tr("Ignore all the upstream flow meters"),
        }
        for strategy in ds_data.Z_STRATEGIES:
            radio = QRadioButton(texts[strategy])
            radio.setChecked(strategy == ds_data.Z_ADJUST_OUTPUTS)
            radio.toggled.connect(lambda checked: self._timer.start() if checked else None)
            layout.addWidget(radio)
            self._strategyRadios[strategy] = radio
        return box

    def zStrategy(self):
        for strategy, radio in self._strategyRadios.items():
            if radio.isChecked():
                return strategy
        return ds_data.Z_ADJUST_OUTPUTS

    def _strategyReasonText(self, reason):
        return {
            "noSignal": self.tr("Some meter of the sectors without demand has no signal with precision and full scale."),
            "noResults": self.tr("Run the model first: the direction of the flows is needed to tell the inflow "
                                 "meters from the outflow ones."),
        }.get(reason, "")

    def _updateStrategyAvailability(self):
        capabilities = self._identification["capabilities"] if self._identification else {}
        availability = ds_data.strategy_availability(capabilities, self._host.simulationResultsAvailable())
        for strategy, radio in self._strategyRadios.items():
            reason = availability[strategy]
            radio.setEnabled(reason is None)
            radio.setToolTip(self._strategyReasonText(reason))
        if availability[self.zStrategy()] is not None:
            self._strategyRadios[ds_data.Z_ADJUST_OUTPUTS].setChecked(True)

    def _buildReportBox(self):
        box = QGroupBox(self.tr("Report"))
        layout = QVBoxLayout(box)
        header = QHBoxLayout()
        self.chSingleSector = QCheckBox(self.tr("Individual sector"))
        self.chSingleSector.toggled.connect(lambda _checked: self._showReport())
        header.addWidget(self.chSingleSector)
        self.lbReportSector = QLabel(self.tr("Sector ID"))
        header.addWidget(self.lbReportSector)
        self.cbReportSector = QComboBox()
        self.cbReportSector.currentIndexChanged.connect(lambda _index: self._showReport())
        header.addWidget(self.cbReportSector, 1)
        layout.addLayout(header)
        self.reportView = QTextBrowser()
        self.reportView.setMaximumHeight(130)
        layout.addWidget(self.reportView)
        return box

    def meterIssueText(self, issue):
        return {
            "Inactive": self.tr("Discarded: the meter is not active."),
            "LowFrequency": self.tr("Discarded: its signals are not frequent enough for the modulation interval."),
            "NotOverElement": self.tr("Discarded: it is not over a pipe (or over a tank, for a level sensor)."),
            "ClosedLink": self.tr("Discarded: it is on a closed pipe."),
            "Internal": self.tr("Discarded: it is inside a sector and does not delimit any boundary."),
        }.get(issue, self.tr("Discarded."))

    def _updateDiscardedMeters(self):
        meters = self._identification["discardedMeters"] if self._identification else []
        notes = {meter["id"]: self.meterIssueText(meter["reason"]) for meter in meters}
        setDiscardedMeterNotes(notes)
        self.lbSummary.setToolTip("\n".join("{0}: {1}".format(meter_id, note) for meter_id, note in notes.items()))

    def _reportRows(self, sector):
        locale = QLocale()
        return [
            (self.tr("Type"), self.kindText(sector["kind"])),
            (self.tr("Nodes"), str(sector["nodes"])),
            (self.tr("Links"), str(sector["links"])),
            (self.tr("Connections"), str(sector["connections"])),
            (self.tr("Base demand (l/s)"), locale.toString(sector["demand"], "f", 3)),
            (self.tr("Average demand (l/s)"), locale.toString(sector["averageDemand"], "f", 3)),
            (self.tr("Frontier meters"), ", ".join(sector["frontierMeters"]) or "-"),
            (self.tr("Level meters"), ", ".join(sector["levelMeters"]) or "-"),
            (self.tr("Reservoirs and tanks"), ", ".join(sector["supplies"]) or "-"),
        ]

    def _reportHtml(self, sector):
        rows = "".join("<tr><td><b>{0}</b></td><td>{1}</td></tr>".format(escape(label), escape(value))
                       for label, value in self._reportRows(sector))
        return "<table cellspacing='2'>{0}</table>".format(rows)

    def _reportTableHtml(self, sectors):
        if not sectors:
            return ""
        labels = [label for label, _value in self._reportRows(sectors[0])]
        head = "".join("<th>{0}</th>".format(escape(label)) for label in [self.tr("Sector")] + labels)
        body = "".join(self._reportTableRow(sector) for sector in sectors)
        return "<table border='1' cellspacing='0' cellpadding='3'><tr>{0}</tr>{1}</table>".format(head, body)

    def _reportTableRow(self, sector):
        cells = "".join("<td>{0}</td>".format(escape(value)) for _label, value in self._reportRows(sector))
        return "<tr><td>{0}</td>{1}</tr>".format(escape(sector["id"]), cells)

    def _reportSectors(self):
        return self._identification["sectors"] if self._identification else []

    def _fillReportSectors(self):
        selected = self.cbReportSector.currentText()
        sectors = self._reportSectors()
        self.cbReportSector.blockSignals(True)
        self.cbReportSector.clear()
        self.cbReportSector.addItems([sector["id"] for sector in sectors])
        index = self.cbReportSector.findText(selected)
        self.cbReportSector.setCurrentIndex(max(index, 0))
        self.cbReportSector.blockSignals(False)
        self._showReport()

    def _showReport(self):
        sectors = self._reportSectors()
        single = self.chSingleSector.isChecked()
        self.lbReportSector.setVisible(single)
        self.cbReportSector.setVisible(single)
        self.cbReportSector.setEnabled(bool(sectors))
        if not single:
            self.reportView.setHtml(self._reportTableHtml(sectors))
            return
        index = self.cbReportSector.currentIndex()
        self.reportView.setHtml(self._reportHtml(sectors[index]) if 0 <= index < len(sectors) else "")

    def _updateOutdatedBanner(self):
        if not ds_data.is_outdated(self._identification):
            self.outdatedBanner.hide()
            return
        if ds_data.can_create(self._identification):
            text = self.tr("The network has changed since the sectors were created. Click Update sectors to refresh them.")
        else:
            text = self.tr("The network has changed and no sector is delimited by meters any more, so the saved "
                           "sectors cannot be updated. Restore the meters, or delete the themes below.")
        self.outdatedBanner.pushMessage(self.tr("Outdated sectors"), text, level=1, duration=0)

    def _buildThemesBox(self):
        box = QGroupBox(self.tr("Themes"))
        grid = QGridLayout(box)
        names = {
            "Links": self.tr("Links"), "Nodes": self.tr("Nodes"), "Frontiers": self.tr("Frontiers"),
            "Polygons": self.tr("Polygons"), "MultiLinks": self.tr("Multilinks"), "MultiNodes": self.tr("Multinodes"),
        }
        for index, theme in enumerate(ds_data.THEMES):
            check = QCheckBox(names[theme])
            check.toggled.connect(lambda checked, theme=theme: self._themeToggled(theme, checked))
            delete = QPushButton("-")
            delete.setMaximumWidth(20)
            delete.setToolTip(self.tr("Delete the theme from the disk"))
            delete.clicked.connect(lambda _checked=False, theme=theme, name=names[theme]: self._deleteTheme(theme, name))
            self._themeChecks[theme] = check
            self._themeDeletes[theme] = delete
            cell = QHBoxLayout()
            cell.addWidget(check)
            cell.addWidget(delete)
            cell.addStretch(1)
            grid.addLayout(cell, index // 3, index % 3)
        return box

    def _themeToggled(self, theme, checked):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._host.setThemeLoaded(theme, checked)
        finally:
            QApplication.restoreOverrideCursor()
        self.refreshThemes()

    def _deleteTheme(self, theme, name):
        answer = QMessageBox.question(
            self, self.windowTitle(),
            self.tr("The {0} theme will be deleted from the disk. Continue?").format(name))
        if answer != QMessageBox.StandardButton.Yes:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._host.deleteTheme(theme, self._themeDeleted)

    def _themeDeleted(self):
        QApplication.restoreOverrideCursor()
        self.refresh()
        self.refreshThemes()

    def scheduleThemeRefresh(self, *_args):
        # QGIS announces a new layer before it is in the legend tree, so the state is read once things settle.
        self._themesTimer.start()

    def refreshThemes(self):
        self._themesTimer.stop()
        states = self._host.themeStates()
        for theme, check in self._themeChecks.items():
            exists, loaded = states.get(theme, (False, False))
            check.blockSignals(True)
            check.setEnabled(exists)
            check.setChecked(exists and loaded)
            self._themeDeletes[theme].setEnabled(exists)
            check.blockSignals(False)

    def options(self):
        return ds_data.build_options(self.sbZLimit.value(), self.zStrategy())

    def kindText(self, kind):
        if kind == ds_data.Z:
            return self.tr("Z (no demand)")
        if kind == ds_data.UNCONTROLLED:
            return self.tr("Uncontrolled")
        return self.tr("Valid")

    def refresh(self):
        self._timer.stop()
        pending = self.pendingRenames() if self._originalIds else {}
        answer = self._identify(self.options())
        self._identification = ds_data.parse_identification(answer)
        if self._identification is None:
            self._fillTable([], False)
            self.lbSummary.setText(ds_data.error_message(answer))
        else:
            self._fillTable(self._identification["sectors"], True)
            self._restorePendingNames(pending)
            summary = self._identification["summary"]
            self.lbSummary.setText(self.tr(
                "{0} valid sectors, {1} Z sectors and {2} uncontrolled sectors. "
                "Ignored meters: {3}."
            ).format(summary[ds_data.VALID], summary[ds_data.Z], summary[ds_data.UNCONTROLLED],
                     summary["ignoredMeters"]))
        self.btCreate.setEnabled(ds_data.can_create(self._identification))
        self.btCreate.setText(self.tr("Update sectors") if ds_data.has_written_sectors(self._identification)
                              else self.tr("Create sectors"))
        self._updateStrategyAvailability()
        self._updateOutdatedBanner()
        self._updateDiscardedMeters()
        self._fillReportSectors()

    def _fillTable(self, sectors, renamable):
        locale = QLocale()
        self._filling = True
        self.table.setRowCount(len(sectors))
        self._originalIds = [sector["id"] for sector in sectors]
        self._editableRows = [row for row, sector in enumerate(sectors)
                              if renamable and sector["kind"] != ds_data.UNCONTROLLED]
        for row, sector in enumerate(sectors):
            values = [sector["id"], self.kindText(sector["kind"]), str(sector["nodes"]), str(sector["links"]),
                      str(sector["meters"]), locale.toString(sector["demand"], "f", 3)]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if column != 0 or row not in self._editableRows:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, column, item)
        self._filling = False

    def _restorePendingNames(self, pending):
        for row in self._editableRows:
            newId = pending.get(self._originalIds[row])
            if newId is not None:
                self.table.item(row, 0).setText(newId)

    def pendingRenames(self):
        edited = {row: self.table.item(row, 0).text() for row in self._editableRows if self.table.item(row, 0)}
        return ds_data.pending_renames({row: self._originalIds[row] for row in self._editableRows}, edited)

    def _cellEdited(self, item):
        if self._filling or item.column() != 0 or item.row() not in self._editableRows:
            return
        self._filling = True
        changed = item.text().strip() != self._originalIds[item.row()]
        font = QFont(item.font())
        font.setBold(changed)
        item.setFont(font)
        item.setBackground(QBrush(_PENDING_COLOR) if changed else QBrush())
        self._filling = False

    def createSectors(self):
        if not ds_data.can_create(self._identification):
            return
        renames = self.pendingRenames()
        problem = ds_data.rename_problem(renames, [self._originalIds[row] for row in self._editableRows])
        if problem is not None:
            QMessageBox.warning(self, self.windowTitle(), self._renameProblemText(problem))
            return
        self._host.createSectors(self.options(), renames)
        self.refresh()
        self.refreshThemes()

    def _renameProblemText(self, problem):
        return {
            "empty": self.tr("The new ID cannot be empty."),
            "tooLong": self.tr("The ID cannot be longer than {0} characters.").format(ds_data.MAX_ID_LENGTH),
            "characters": self.tr("The ID contains characters that are not allowed."),
            "exists": self.tr("There is already a sector with that ID."),
        }[problem]
