# -*- coding: utf-8 -*-
"""Options of the criticality analysis."""
from qgis.PyQt.QtCore import QTime
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGroupBox, QLabel, QRadioButton, QSpinBox, QTimeEdit, QVBoxLayout
)


class QGISRedCriticalityOptionsDialog(QDialog):
    def __init__(self, parent=None, previous=None, selectedPipes=(), lengthUnit="m", pressureUnit="m", flowUnit="l/s",
                 fireFlow=16.67, diameterUnit="mm"):
        super().__init__(parent)
        previous = previous or {}
        self._selectedPipes = list(selectedPipes)
        self.setWindowTitle(self.tr("Criticality analysis"))
        self.setWindowIcon(QIcon(":/images/iconCriticality.svg"))
        layout = QVBoxLayout(self)

        layout.addWidget(self._unitBox(previous, lengthUnit))
        layout.addWidget(self._scopeBox())
        layout.addWidget(self._hydraulicBox(previous, pressureUnit))
        layout.addWidget(self._alsoBox(previous, flowUnit, fireFlow, diameterUnit))
        self.hydraulic.toggled.connect(self._onHydraulicToggled)
        self._onHydraulicToggled(self.hydraulic.isChecked())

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

        period = previous.get("time") == "period"
        seconds = int(float(previous.get("outageStart" if period else "instant", 0)))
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

        self.duration = QDoubleSpinBox()
        self.duration.setRange(0, 9999)
        self.duration.setDecimals(1)
        self.duration.setSuffix(" h")
        self.duration.setSpecialValueText(self.tr("Until the end"))
        self.duration.setValue(float(previous.get("outageDuration", 0)) / 3600.0)
        self.timeHint = QLabel()
        self.timeHint.setWordWrap(True)
        self.timeHint.setStyleSheet("color:#555555;")

        form.addRow(self.tr("Time"), self.timeMode)
        form.addRow(self.timeHint)
        form.addRow(self.tr("Day"), self.days)
        form.addRow(self.tr("Hour"), self.instant)
        form.addRow(self.tr("Closure duration"), self.duration)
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

    def _alsoBox(self, previous, flowUnit, fireFlow, diameterUnit):
        box = QGroupBox(self.tr("Analyse also"))
        layout = QVBoxLayout(box)
        self.valves = QCheckBox(self.tr("Each isolation valve that cannot be closed"))
        self.valves.setToolTip(self.tr("The two segments it separates have to be closed together"))
        self.sources = QCheckBox(self.tr("Each pump, tank and reservoir out of service"))
        self.fire = QCheckBox(self.tr("A fire flow at each junction (needs the simulation)"))
        self.valves.setChecked(previous.get("valves") == "1")
        self.sources.setChecked(previous.get("sources") == "1")
        self.fire.setChecked(previous.get("fire") == "1")
        for box_ in (self.valves, self.sources, self.fire):
            layout.addWidget(box_)

        form = QFormLayout()
        form.setContentsMargins(22, 0, 0, 0)
        stored = float(previous.get("fireFlow", 0) or 0)
        self.fireFlow = self._number(stored if stored > 0 else fireFlow, 0, 1e7, 2, flowUnit)
        default = 4 if diameterUnit == "in" else 100
        self.fireDiameter = self._number(float(previous.get("fireDiameter", default)), 0, 1e5, 0, diameterUnit)
        form.addRow(self.tr("Fire flow"), self.fireFlow)
        form.addRow(self.tr("On pipes of at least"), self.fireDiameter)
        layout.addLayout(form)
        self.fire.toggled.connect(self._onFireToggled)
        return box

    def _onHydraulicToggled(self, checked):
        self.fire.setEnabled(checked)
        self._onFireToggled()

    def _onFireToggled(self, _checked=False):
        active = self.fire.isEnabled() and self.fire.isChecked()
        self.fireFlow.setEnabled(active)
        self.fireDiameter.setEnabled(active)

    def _onTimeModeChanged(self, _index=0):
        mode = self.timeMode.currentData()
        self.instant.setEnabled(mode != "peak")
        self.days.setEnabled(mode != "peak")
        self.duration.setEnabled(mode == "period")
        self.timeHint.setText({
            "peak": self.tr("Each closure is solved once, with the network as it is at its busiest moment."),
            "instant": self.tr("Each closure is solved once, with the network as it is at this day and hour."),
            "period": self.tr("The closure starts at this day and hour and lasts what is said; "
                              "the tanks empty and fill meanwhile."),
        }[mode])

    def options(self):
        unit = next(key for key, button in self.units.items() if button.isChecked())
        time = self.instant.time()
        seconds = self.days.value() * 86400 + time.hour() * 3600 + time.minute() * 60
        period = self.timeMode.currentData() == "period"
        return {
            "outageStart": seconds if period else 0,
            "outageDuration": int(round(self.duration.value() * 3600)) if period else 0,
            "valves": "1" if self.valves.isChecked() else "0",
            "sources": "1" if self.sources.isChecked() else "0",
            "fire": "1" if self.fire.isChecked() and self.hydraulic.isChecked() else "0",
            "fireFlow": self.fireFlow.value(),
            "fireDiameter": self.fireDiameter.value(),
            "unit": unit,
            "maxLength": self.maxLength.value(),
            "maxPipes": self.maxPipes.value(),
            "hydraulic": "1" if self.hydraulic.isChecked() else "0",
            "time": self.timeMode.currentData(),
            "instant": 0 if period else seconds,
            "minPressure": self.minimumPressure.value(),
            "requiredPressure": self.requiredPressure.value(),
            "pipes": " ".join(self._selectedPipes) if self.selection.isChecked() else "",
        }
