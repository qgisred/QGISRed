# -*- coding: utf-8 -*-
"""Options of the criticality analysis."""
from qgis.PyQt.QtCore import QTime
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGroupBox, QRadioButton, QSpinBox, QTimeEdit, QVBoxLayout
)


class QGISRedCriticalityOptionsDialog(QDialog):
    def __init__(self, parent=None, previous=None, selectedPipes=(), lengthUnit="m", pressureUnit="m"):
        super().__init__(parent)
        previous = previous or {}
        self._selectedPipes = list(selectedPipes)
        self.setWindowTitle(self.tr("Criticality analysis"))
        layout = QVBoxLayout(self)

        layout.addWidget(self._unitBox(previous, lengthUnit))
        layout.addWidget(self._scopeBox())
        layout.addWidget(self._hydraulicBox(previous, pressureUnit))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _unitBox(self, previous, lengthUnit):
        box = QGroupBox(self.tr("What to close each time"))
        layout = QVBoxLayout(box)
        self.units = {
            "segments": QRadioButton(self.tr("Each segment bounded by isolation valves")),
            "pipes": QRadioButton(self.tr("Each pipe")),
            "mixed": QRadioButton(self.tr("Each segment, and each pipe of the big ones")),
        }
        group = QButtonGroup(box)
        for button in self.units.values():
            group.addButton(button)
            layout.addWidget(button)

        limits = QFormLayout()
        limits.setContentsMargins(22, 0, 0, 0)
        self.maxLength = self._number(float(previous.get("maxLength", 1000)), 0, 1e7, 0, lengthUnit)
        self.maxPipes = QSpinBox()
        self.maxPipes.setRange(1, 100000)
        self.maxPipes.setValue(int(float(previous.get("maxPipes", 20))))
        limits.addRow(self.tr("Big: longer than"), self.maxLength)
        limits.addRow(self.tr("or with more pipes than"), self.maxPipes)
        layout.addLayout(limits)

        self.units["mixed"].toggled.connect(self.maxLength.setEnabled)
        self.units["mixed"].toggled.connect(self.maxPipes.setEnabled)
        self.maxLength.setEnabled(False)
        self.maxPipes.setEnabled(False)
        self.units.get(previous.get("unit"), self.units["segments"]).setChecked(True)
        return box

    def _scopeBox(self):
        box = QGroupBox(self.tr("Scope"))
        layout = QVBoxLayout(box)
        self.wholeNetwork = QRadioButton(self.tr("Whole network"))
        self.selection = QRadioButton(self.tr("Selected pipes (%1)").replace("%1", str(len(self._selectedPipes))))
        self.selection.setEnabled(bool(self._selectedPipes))
        self.wholeNetwork.setChecked(True)
        layout.addWidget(self.wholeNetwork)
        layout.addWidget(self.selection)
        return box

    def _hydraulicBox(self, previous, pressureUnit):
        self.hydraulic = QGroupBox(self.tr("Simulate each closure (pressure driven demands)"))
        self.hydraulic.setCheckable(True)
        self.hydraulic.setChecked(previous.get("hydraulic", "1") == "1")
        form = QFormLayout(self.hydraulic)

        seconds = int(float(previous.get("instant", 0)))
        self.timeMode = QComboBox()
        self.timeMode.addItem(self.tr("Peak demand instant"), "peak")
        self.timeMode.addItem(self.tr("A given instant"), "instant")
        self.timeMode.addItem(self.tr("Whole simulation period (slower)"), "period")
        self.instant = QTimeEdit()
        self.instant.setDisplayFormat("HH:mm")
        self.instant.setTime(QTime(0, 0).addSecs(seconds % 86400))
        self.days = QSpinBox()
        self.days.setRange(0, 999)
        self.days.setValue(seconds // 86400)
        self.timeMode.setCurrentIndex(max(self.timeMode.findData(previous.get("time", "peak")), 0))
        self.timeMode.currentIndexChanged.connect(self._onTimeModeChanged)

        self.requiredPressure = self._number(float(previous.get("requiredPressure", 10)), 0, 1e5, 2, pressureUnit)
        self.minimumPressure = self._number(float(previous.get("minPressure", 0)), 0, 1e5, 2, pressureUnit)

        form.addRow(self.tr("Time"), self.timeMode)
        form.addRow(self.tr("Day"), self.days)
        form.addRow(self.tr("Hour"), self.instant)
        form.addRow(self.tr("Required pressure"), self.requiredPressure)
        form.addRow(self.tr("Minimum pressure"), self.minimumPressure)
        self._onTimeModeChanged()
        return self.hydraulic

    def _number(self, value, lowest, highest, decimals, unit):
        spin = QDoubleSpinBox()
        spin.setRange(lowest, highest)
        spin.setDecimals(decimals)
        spin.setValue(value)
        spin.setSuffix(" " + unit)
        return spin

    def _onTimeModeChanged(self, _index=0):
        given = self.timeMode.currentData() == "instant"
        self.instant.setEnabled(given)
        self.days.setEnabled(given)

    def options(self):
        unit = next(key for key, button in self.units.items() if button.isChecked())
        time = self.instant.time()
        return {
            "unit": unit,
            "maxLength": self.maxLength.value(),
            "maxPipes": self.maxPipes.value(),
            "hydraulic": "1" if self.hydraulic.isChecked() else "0",
            "time": self.timeMode.currentData(),
            "instant": self.days.value() * 86400 + time.hour() * 3600 + time.minute() * 60,
            "minPressure": self.minimumPressure.value(),
            "requiredPressure": self.requiredPressure.value(),
            "pipes": " ".join(self._selectedPipes) if self.selection.isChecked() else "",
        }
