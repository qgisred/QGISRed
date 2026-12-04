# -*- coding: utf-8 -*-
from qgis.PyQt.QtCore import QEvent, QLocale, Qt, QTimer
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QStyle, QTableWidget,
    QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from . import demand_sectors_data as ds_data

_REFRESH_DELAY_MS = 300


class QGISRedDemandSectorsDialog(QDialog):
    def __init__(self, identify, host, parent=None):
        super().__init__(parent)
        self._identify = identify
        self._host = host
        self._identification = None
        self._themeChecks = {}

        self.setWindowTitle(self.tr("Demand sectors"))
        self.setWindowIcon(QIcon(":/images/iconDemandSectors.svg"))
        self.setSizeGripEnabled(True)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(_REFRESH_DELAY_MS)
        self._timer.timeout.connect(self.refresh)

        layout = QVBoxLayout(self)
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

        self.resize(640, 560)
        self.refresh()
        self.refreshThemes()
        self.refreshSectorIds()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and self.isVisible():
            self.refresh()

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
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        self.lbSummary = QLabel()
        self.lbSummary.setWordWrap(True)
        layout.addWidget(self.lbSummary)
        layout.addWidget(self._buildOutdatedWarning())
        layout.addWidget(self._buildThemesBox())
        layout.addWidget(self._buildRenameBox())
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

    def _buildRenameBox(self):
        box = QGroupBox(self.tr("Rename sectors"))
        layout = QHBoxLayout(box)
        self.cbSectorId = QComboBox()
        self.cbSectorId.currentTextChanged.connect(self._sectorChosen)
        self.edNewId = QLineEdit()
        self.edNewId.setMaxLength(ds_data.MAX_ID_LENGTH)
        self.edNewId.textChanged.connect(lambda _text: self._updateRenameButton())
        self.btRename = QPushButton(self.tr("Rename"))
        self.btRename.clicked.connect(self.renameSector)
        layout.addWidget(QLabel(self.tr("Sector ID:")))
        layout.addWidget(self.cbSectorId, 1)
        layout.addWidget(QLabel(self.tr("New ID:")))
        layout.addWidget(self.edNewId, 1)
        layout.addWidget(self.btRename)
        return box

    def _buildThemesBox(self):
        box = QGroupBox(self.tr("Themes"))
        grid = QGridLayout(box)
        names = {
            "Links": self.tr("Links"), "Nodes": self.tr("Nodes"), "Frontiers": self.tr("Frontiers"),
            "Polygons": self.tr("Polygons"), "MultiLinks": self.tr("Multilinks"), "MultiNodes": self.tr("Multinodes"),
        }
        for index, theme in enumerate(ds_data.THEMES):
            check = QCheckBox(names[theme])
            check.toggled.connect(lambda checked, theme=theme: self._host.setThemeLoaded(theme, checked))
            self._themeChecks[theme] = check
            grid.addWidget(check, index // 3, index % 3)
        return box

    def refreshThemes(self):
        states = self._host.themeStates()
        for theme, check in self._themeChecks.items():
            exists, loaded = states.get(theme, (False, False))
            check.blockSignals(True)
            check.setEnabled(exists)
            check.setChecked(exists and loaded)
            check.blockSignals(False)

    def options(self):
        return ds_data.build_options(self.sbZLimit.value())

    def kindText(self, kind):
        if kind == ds_data.Z:
            return self.tr("Z (no demand)")
        if kind == ds_data.UNCONTROLLED:
            return self.tr("Uncontrolled")
        return self.tr("Valid")

    def refresh(self):
        self._timer.stop()
        answer = self._identify(self.options())
        self._identification = ds_data.parse_identification(answer)
        if self._identification is None:
            self.table.setRowCount(0)
            self.lbSummary.setText(ds_data.error_message(answer))
        else:
            self._fillTable(self._identification["sectors"])
            summary = self._identification["summary"]
            self.lbSummary.setText(self.tr(
                "{0} valid sectors, {1} Z sectors and {2} uncontrolled sectors (these are not created). "
                "Ignored meters: {3}."
            ).format(summary[ds_data.VALID], summary[ds_data.Z], summary[ds_data.UNCONTROLLED],
                     summary["ignoredMeters"]))
        self.btCreate.setEnabled(ds_data.can_create(self._identification))
        self.btCreate.setText(self.tr("Update sectors") if ds_data.has_written_sectors(self._identification)
                              else self.tr("Create sectors"))
        outdated = ds_data.is_outdated(self._identification) and ds_data.can_create(self._identification)
        self.btOutdated.setVisible(outdated)

    def _fillTable(self, sectors):
        locale = QLocale()
        self.table.setRowCount(len(sectors))
        for row, sector in enumerate(sectors):
            values = [sector["id"], self.kindText(sector["kind"]), str(sector["nodes"]), str(sector["links"]),
                      str(sector["meters"]), locale.toString(sector["demand"], "f", 3)]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, column, item)

    def createSectors(self):
        if not ds_data.can_create(self._identification):
            return
        self._host.createSectors(self.options())
        self.refresh()
        self.refreshThemes()
        self.refreshSectorIds()

    def refreshSectorIds(self):
        chosen = self.cbSectorId.currentText()
        self.cbSectorId.blockSignals(True)
        self.cbSectorId.clear()
        self.cbSectorId.addItems(self._host.sectorIds())
        index = self.cbSectorId.findText(chosen)
        self.cbSectorId.setCurrentIndex(max(index, 0))
        self.cbSectorId.blockSignals(False)
        self._sectorChosen(self.cbSectorId.currentText())

    def _sectorChosen(self, sectorId):
        self.edNewId.setText(sectorId)
        self._updateRenameButton()

    def _updateRenameButton(self):
        oldId = self.cbSectorId.currentText()
        newId = self.edNewId.text().strip()
        self.btRename.setEnabled(bool(oldId) and newId != oldId and bool(newId))

    def renameSector(self):
        oldId = self.cbSectorId.currentText()
        newId = self.edNewId.text().strip()
        existing = [self.cbSectorId.itemText(index) for index in range(self.cbSectorId.count())]
        problem = ds_data.rename_problem(oldId, newId, existing)
        if problem is not None:
            QMessageBox.warning(self, self.windowTitle(), self._renameProblemText(problem))
            return
        if self._host.renameSector(oldId, newId):
            self.refresh()
            self.refreshSectorIds()
            self.cbSectorId.setCurrentIndex(max(self.cbSectorId.findText(newId), 0))

    def _renameProblemText(self, problem):
        return {
            "empty": self.tr("The new ID cannot be empty."),
            "tooLong": self.tr("The ID cannot be longer than {0} characters.").format(ds_data.MAX_ID_LENGTH),
            "characters": self.tr("The ID contains characters that are not allowed."),
            "exists": self.tr("There is already a sector with that ID."),
        }[problem]
