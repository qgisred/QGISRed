# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import QEvent, QLocale, Qt, QTimer
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QStyle, QTableWidget, QTableWidgetItem, QTabWidget,
    QToolButton, QVBoxLayout, QWidget,
)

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
        self._timer.timeout.connect(self._refreshUnlessEditing)

        self._themesTimer = QTimer(self)
        self._themesTimer.setSingleShot(True)
        self._themesTimer.setInterval(_THEMES_DELAY_MS)
        self._themesTimer.timeout.connect(self.refreshThemes)

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._buildIdentificationTab(), self.tr("Identification"))
        tabs.addTab(QWidget(), self.tr("Analysis"))
        tabs.setTabEnabled(1, False)
        layout.addWidget(tabs, 1)

        buttons = QDialogButtonBox()
        self.btCreate = QPushButton(self.tr("Create sectors"))
        self.btApplyNames = QPushButton(self.tr("Apply names"))
        self.btClose = QPushButton(self.tr("Close"))
        buttons.addButton(self.btCreate, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.btApplyNames, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.btClose, QDialogButtonBox.ButtonRole.RejectRole)
        layout.addWidget(buttons)
        self.btApplyNames.setEnabled(False)
        self.btCreate.clicked.connect(self.createSectors)
        self.btApplyNames.clicked.connect(self.applyNames)
        self.btClose.clicked.connect(self.close)

        self.resize(640, 560)
        self.refresh()
        self.refreshThemes()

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
        layout.addWidget(self._buildOutdatedWarning())
        layout.addWidget(self._buildThemesBox())
        return tab

    def _buildOutdatedWarning(self):
        self.btOutdated = QToolButton()
        self.btOutdated.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning))
        self.btOutdated.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btOutdated.setText(self.tr("The sectors have changed since they were created. Click here to update them."))
        self.btOutdated.setAutoRaise(True)
        self.btOutdated.setVisible(False)
        self.btOutdated.clicked.connect(self.createSectors)
        return self.btOutdated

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
            delete = QToolButton()
            delete.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TrashIcon))
            delete.setAutoRaise(True)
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
        try:
            self._host.deleteTheme(theme)
        finally:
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
        return ds_data.build_options(self.sbZLimit.value())

    def kindText(self, kind):
        if kind == ds_data.Z:
            return self.tr("Z (no demand)")
        if kind == ds_data.UNCONTROLLED:
            return self.tr("Uncontrolled")
        return self.tr("Valid")

    def hasPendingNames(self):
        return bool(self.pendingRenames())

    def _refreshUnlessEditing(self):
        if self.hasPendingNames():
            self._timer.stop()
            return
        self.refresh()

    def refresh(self):
        self._timer.stop()
        answer = self._identify(self.options())
        self._identification = ds_data.parse_identification(answer)
        if self._identification is None:
            self._fillTable([], False)
            self.lbSummary.setText(ds_data.error_message(answer))
        else:
            self._fillTable(self._identification["sectors"], self._identification["summary"]["state"] == ds_data.CURRENT)
            summary = self._identification["summary"]
            self.lbSummary.setText(self.tr(
                "{0} valid sectors, {1} Z sectors and {2} uncontrolled sectors. "
                "Ignored meters: {3}."
            ).format(summary[ds_data.VALID], summary[ds_data.Z], summary[ds_data.UNCONTROLLED],
                     summary["ignoredMeters"]))
        self.btCreate.setEnabled(ds_data.can_create(self._identification))
        self.btCreate.setText(self.tr("Update sectors") if ds_data.has_written_sectors(self._identification)
                              else self.tr("Create sectors"))
        outdated = ds_data.is_outdated(self._identification) and ds_data.can_create(self._identification)
        self.btOutdated.setVisible(outdated)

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
                if column == 0 and row not in self._editableRows and sector["kind"] != ds_data.UNCONTROLLED:
                    item.setToolTip(self.tr("Create or update the sectors to be able to rename them."))
                self.table.setItem(row, column, item)
        self._filling = False
        self.btApplyNames.setEnabled(False)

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
        self.btApplyNames.setEnabled(self.hasPendingNames())

    def createSectors(self):
        if not ds_data.can_create(self._identification):
            return
        if self.hasPendingNames() and not self._confirmDiscardNames():
            return
        self._host.createSectors(self.options())
        self.refresh()
        self.refreshThemes()

    def _confirmDiscardNames(self):
        answer = QMessageBox.question(
            self, self.windowTitle(), self.tr("The names you changed have not been applied and will be lost. Continue?"))
        return answer == QMessageBox.StandardButton.Yes

    def applyNames(self):
        renames = self.pendingRenames()
        if not renames:
            return
        problem = ds_data.rename_problem(renames, [self._originalIds[row] for row in self._editableRows])
        if problem is not None:
            QMessageBox.warning(self, self.windowTitle(), self._renameProblemText(problem))
            return
        self._host.renameSectors(renames)
        self.refresh()
        self.refreshThemes()

    def _renameProblemText(self, problem):
        return {
            "empty": self.tr("The new ID cannot be empty."),
            "tooLong": self.tr("The ID cannot be longer than {0} characters.").format(ds_data.MAX_ID_LENGTH),
            "characters": self.tr("The ID contains characters that are not allowed."),
            "exists": self.tr("There is already a sector with that ID."),
        }[problem]
