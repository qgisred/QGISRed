# -*- coding: utf-8 -*-
from __future__ import annotations

from contextlib import suppress
import copy
import math

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QColor, QFont, QIcon
from qgis.PyQt.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QButtonGroup,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import timeseries_field_data as field_data
from .timeseries_axis_settings import TimeSeriesAxisSettings, TimeSeriesGeneralSettings, clone_axis_settings, clone_general_settings
from .timeseries_plot_style import FONT_FAMILY, GRID_COLOR
from .timeseries_time_utils import civil_time_parts


class TimeSeriesAxisOptionsDialog(QDialog):
    _MIN_DIALOG_WIDTH = 520
    _MIN_DIALOG_HEIGHT = 400
    _LONG_FIELD_WIDTH = 360
    _FORM_FIELD_WIDTH = 280
    _FONT_FIELD_WIDTH = 260
    _AXIS_TAB_HEADING_FONT_PT = 12
    _LIVE_UPDATE_SETTINGS_KEY = "QGISRed/timeseries_chart_live_update"

    def __init__(self, plot_widget, parent=None):
        win = parent.window() if parent is not None else None
        super().__init__(win if win is not None else parent)
        self._plot = plot_widget
        self.setWindowTitle(self.tr("QGISRed: Chart options"))
        self.setWindowIcon(QIcon(":/images/iconTsAxes.svg"))
        self.setMinimumSize(self._MIN_DIALOG_WIDTH, self._MIN_DIALOG_HEIGHT)
        self.setSizeGripEnabled(True)

        self._cfg_x = clone_axis_settings(plot_widget._axis_cfg_x)
        self._cfg_yl = clone_axis_settings(plot_widget._axis_cfg_y_left)
        self._cfg_yr = clone_axis_settings(plot_widget._axis_cfg_y_right)
        self._cfg_gen = clone_general_settings(getattr(plot_widget, "_general_cfg", TimeSeriesGeneralSettings()))
        self._curve_cfg = copy.deepcopy(getattr(plot_widget, "series", []) or [])
        self._snapshot_x = clone_axis_settings(plot_widget._axis_cfg_x)
        self._snapshot_yl = clone_axis_settings(plot_widget._axis_cfg_y_left)
        self._snapshot_yr = clone_axis_settings(plot_widget._axis_cfg_y_right)
        self._snapshot_gen = clone_general_settings(getattr(plot_widget, "_general_cfg", TimeSeriesGeneralSettings()))
        self._snapshot_series = copy.deepcopy(getattr(plot_widget, "series", []) or [])
        self._dirty_applied = False
        self._ui_dirty = False
        self._live_apply_timer = QTimer(self)
        self._live_apply_timer.setSingleShot(True)
        self._live_apply_timer.timeout.connect(self._apply_options_if_live)

        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(12, 12, 12, 12)

        content_scroll = QScrollArea(self)
        content_scroll.setWidgetResizable(True)
        content_scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget(content_scroll)
        content_lay = QVBoxLayout(content)
        content_lay.setSpacing(10)
        content_lay.setContentsMargins(0, 0, 0, 0)

        tabs = QTabWidget(self)
        tab_general = self._build_general_tab(self._cfg_gen)
        tabs.addTab(tab_general, self.tr("General"))
        axes_tab, axes_tabs = self._build_axes_tab()
        tabs.addTab(axes_tab, self.tr("Axes"))
        tab_legend = self._build_legend_tab(self._cfg_gen)
        tabs.addTab(tab_legend, self.tr("Legend"))
        tab_curves = self._build_curves_tab()
        tabs.addTab(tab_curves, self.tr("Curves"))
        tab_field = self._build_field_data_tab(self._cfg_gen)
        tabs.addTab(tab_field, self.tr("Field data"))

        content_lay.addWidget(tabs)
        content_scroll.setWidget(content)
        root.addWidget(content_scroll, 1)

        _std_btn = QDialogButtonBox.StandardButton
        _confirm_btn = getattr(_std_btn, "Accept", _std_btn.Ok)
        buttons = QDialogButtonBox(_confirm_btn | _std_btn.Cancel)
        accept_btn = buttons.button(_confirm_btn)
        if accept_btn is not None:
            accept_btn.setText(self.tr("Accept"))
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self._on_reject)

        self._chk_live_update = QCheckBox(self.tr("Live update"))
        self._chk_live_update.setChecked(self._load_live_update_pref())
        self._chk_live_update.toggled.connect(self._on_live_update_toggled)

        footer = QWidget(self)
        footer_lay = QHBoxLayout(footer)
        footer_lay.setContentsMargins(0, 0, 0, 0)
        footer_lay.setSpacing(12)
        footer_lay.addWidget(self._chk_live_update)
        footer_lay.addStretch(1)
        footer_lay.addWidget(buttons)
        root.addWidget(footer)

        self._tabs = tabs
        self._axes_tabs = axes_tabs
        self._tab_general = tab_general
        self._tab_legend = tab_legend
        self._tab_curves = tab_curves
        self._tab_field = tab_field
        self._connect_live_update_signals(content)
        self._configure_initial_geometry()

    def _make_form_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        return lbl

    def _limit_field_width(self, field: QWidget, width=None) -> QWidget:
        field.setMaximumWidth(int(width or self._FORM_FIELD_WIDTH))
        with suppress(Exception):
            field.setSizePolicy(QSizePolicy.Policy.Preferred, field.sizePolicy().verticalPolicy())
        return field

    def _show_color_on_button(self, btn: QPushButton, color: QColor) -> None:
        hex_color = color.name(QColor.NameFormat.HexRgb)
        btn.setText("")
        btn.setToolTip("")
        btn.setStyleSheet(
            "QPushButton {"
            f"background-color: {hex_color};"
            "border: 1px solid palette(mid);"
            "border-radius: 2px;"
            "}"
        )

    def _add_form_row(self, form: QFormLayout, label_text: str, field: QWidget) -> None:
        form.addRow(self._make_form_label(label_text), field)

    def _compact_group(self, grp: QGroupBox) -> QGroupBox:
        grp.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        return grp

    def _load_live_update_pref(self) -> bool:
        try:
            from qgis.core import QgsSettings

            return bool(QgsSettings().value(self._LIVE_UPDATE_SETTINGS_KEY, False, type=bool))
        except Exception:
            return False

    def _save_live_update_pref(self, enabled: bool) -> None:
        with suppress(Exception):
            from qgis.core import QgsSettings

            QgsSettings().setValue(self._LIVE_UPDATE_SETTINGS_KEY, bool(enabled))

    def _schedule_live_apply(self, *_args) -> None:
        sender = self.sender()
        with suppress(Exception):
            if sender is not None and bool(sender.property("qgisred_skip_live_update")):
                return
        if bool(getattr(self._tab_curves, "_curve_loading", False)):
            return
        if not self._chk_live_update.isChecked():
            self._ui_dirty = True
            return
        self._live_apply_timer.start(80)

    def _apply_options_if_live(self) -> None:
        if self._chk_live_update.isChecked():
            self._apply_options()

    def _on_live_update_toggled(self, checked: bool) -> None:
        self._save_live_update_pref(checked)
        if checked and self._ui_dirty:
            self._apply_options()
            self._ui_dirty = False

    def _connect_live_update_signals(self, root: QWidget) -> None:
        for spin in root.findChildren(QSpinBox):
            spin.valueChanged.connect(self._schedule_live_apply)
        for spin in root.findChildren(QDoubleSpinBox):
            spin.valueChanged.connect(self._schedule_live_apply)
        for combo in root.findChildren(QComboBox):
            combo.currentIndexChanged.connect(self._schedule_live_apply)
        for chk in root.findChildren(QCheckBox):
            chk.toggled.connect(self._schedule_live_apply)
        for edit in root.findChildren(QLineEdit):
            edit.textChanged.connect(self._schedule_live_apply)
        for radio in root.findChildren(QRadioButton):
            radio.toggled.connect(self._schedule_live_apply)
        for font_combo in root.findChildren(QFontComboBox):
            with suppress(Exception):
                font_combo.currentFontChanged.connect(self._schedule_live_apply)
        for grp in root.findChildren(QGroupBox):
            if grp.isCheckable():
                grp.toggled.connect(self._schedule_live_apply)

    def _restore_snapshot(self) -> None:
        self._plot._axis_cfg_x = clone_axis_settings(self._snapshot_x)
        self._plot._axis_cfg_y_left = clone_axis_settings(self._snapshot_yl)
        self._plot._axis_cfg_y_right = clone_axis_settings(self._snapshot_yr)
        self._plot._general_cfg = clone_general_settings(self._snapshot_gen)
        series = getattr(self._plot, "series", []) or []
        for idx, snap in enumerate(self._snapshot_series):
            if idx >= len(series):
                break
            if isinstance(snap, dict):
                series[idx].clear()
                series[idx].update(copy.deepcopy(snap))
        self._plot._updateMinimumWidthForTitle()
        self._plot.update()
        with suppress(Exception):
            self._plot._emitSeriesEmphasisChanged()

    def _has_pending_changes(self) -> bool:
        return bool(self._ui_dirty or self._dirty_applied)

    def _confirm_discard_changes(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.tr("QGISRed: Chart options"))
        box.setText(
            self.tr("If you do not click Accept, all changes made will be lost. Continue?")
        )
        continue_btn = box.addButton(self.tr("Continue"), QMessageBox.ButtonRole.YesRole)
        stay_btn = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(stay_btn)
        box.exec()
        return box.clickedButton() is continue_btn

    def _discard_pending_changes(self) -> None:
        if self._dirty_applied:
            self._restore_snapshot()
        self._dirty_applied = False
        self._ui_dirty = False

    def _on_reject(self) -> None:
        if self._has_pending_changes() and not self._confirm_discard_changes():
            return
        self._discard_pending_changes()
        super().reject()

    def closeEvent(self, event) -> None:
        if self._has_pending_changes() and not self._confirm_discard_changes():
            event.ignore()
            return
        self._discard_pending_changes()
        event.accept()

    def _build_text_style_row(
        self,
        *,
        font_family: str,
        font_size: int,
        color: QColor,
        color_title: str,
        on_changed=None,
        include_color: bool = True,
    ):
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)

        font_combo = QFontComboBox()
        font_combo.setMaxVisibleItems(8)
        font_combo.setMinimumWidth(150)
        font_combo.setMaximumWidth(self._FONT_FIELD_WIDTH)
        fam = (font_family or "").strip()
        if fam:
            font_combo.setCurrentFont(QFont(fam))

        sp_size = QSpinBox()
        sp_size.setRange(5, 48)
        sp_size.setValue(max(5, min(int(font_size or 10), 48)))
        sp_size.setMinimumWidth(64)
        sp_size.setMaximumWidth(80)

        row_lay.addWidget(QLabel(self.tr("Font:")))
        row_lay.addWidget(font_combo, 1)
        row_lay.addWidget(QLabel(self.tr("Size:")))
        row_lay.addWidget(sp_size)

        if include_color:
            picked_color = QColor(color)
            if not picked_color.isValid():
                picked_color = QColor("#000000")
            btn_color = QPushButton()
            btn_color.setMinimumHeight(28)
            btn_color.setMinimumWidth(46)
            self._show_color_on_button(btn_color, picked_color)
            row._text_style_color = picked_color

            def pick_color():
                current = getattr(row, "_text_style_color", picked_color)
                nc = QColorDialog.getColor(current, self, color_title)
                if nc.isValid():
                    row._text_style_color = nc
                    self._show_color_on_button(btn_color, nc)
                    if callable(on_changed):
                        on_changed()

            btn_color.clicked.connect(pick_color)
            row_lay.addWidget(QLabel(self.tr("Color:")))
            row_lay.addWidget(btn_color)

        row_lay.addStretch(1)
        return row, font_combo, sp_size

    def _build_line_style_row(self, cb_style: QComboBox, sp_width: QDoubleSpinBox, color: QColor, *, on_changed=None):
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)

        picked_color = QColor(color)
        if not picked_color.isValid():
            picked_color = QColor("#0078d7")
        btn_color = QPushButton()
        btn_color.setMinimumHeight(28)
        btn_color.setMinimumWidth(46)
        self._show_color_on_button(btn_color, picked_color)
        row._style_color = picked_color

        def pick_color():
            current = getattr(row, "_style_color", picked_color)
            nc = QColorDialog.getColor(current, self, self.tr("Curve color"))
            if nc.isValid():
                row._style_color = nc
                self._show_color_on_button(btn_color, nc)
                if callable(on_changed):
                    on_changed()

        btn_color.clicked.connect(pick_color)

        sp_width.setMinimumWidth(64)
        sp_width.setMaximumWidth(80)
        row_lay.addWidget(QLabel(self.tr("Line:")))
        row_lay.addWidget(cb_style, 1)
        row_lay.addWidget(QLabel(self.tr("Width:")))
        row_lay.addWidget(sp_width)
        row_lay.addWidget(QLabel(self.tr("Color:")))
        row_lay.addWidget(btn_color)
        row_lay.addStretch(1)
        return row

    def _build_marker_style_row(
        self,
        cb_symbol: QComboBox,
        sp_size: QSpinBox,
        color: QColor,
        *,
        on_changed=None,
    ):
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)

        picked_color = QColor(color)
        if not picked_color.isValid():
            picked_color = QColor("#0078d7")
        btn_color = QPushButton()
        btn_color.setMinimumHeight(28)
        btn_color.setMinimumWidth(46)
        self._show_color_on_button(btn_color, picked_color)
        row._style_color = picked_color

        def pick_color():
            current = getattr(row, "_style_color", picked_color)
            nc = QColorDialog.getColor(current, self, self.tr("Marker color"))
            if nc.isValid():
                row._style_color = nc
                self._show_color_on_button(btn_color, nc)
                if callable(on_changed):
                    on_changed()

        btn_color.clicked.connect(pick_color)

        sp_size.setMinimumWidth(64)
        sp_size.setMaximumWidth(80)
        row_lay.addWidget(QLabel(self.tr("Symbol:")))
        row_lay.addWidget(cb_symbol, 1)
        row_lay.addWidget(QLabel(self.tr("Size:")))
        row_lay.addWidget(sp_size)
        row_lay.addWidget(QLabel(self.tr("Color:")))
        row_lay.addWidget(btn_color)
        row_lay.addStretch(1)
        return row

    def _apply_color_to_style_row(self, style_row: QWidget, color: QColor) -> None:
        qc = QColor(color)
        if not qc.isValid():
            return
        style_row._style_color = qc
        for btn in style_row.findChildren(QPushButton):
            self._show_color_on_button(btn, qc)
            return

    def _configure_initial_geometry(self) -> None:
        max_w = max(self._MIN_DIALOG_WIDTH, 700)
        max_h = max(self._MIN_DIALOG_HEIGHT, 720)
        with suppress(Exception):
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                max_w = max(self._MIN_DIALOG_WIDTH, int(available.width() * 0.85))
                max_h = max(self._MIN_DIALOG_HEIGHT, int(available.height() * 0.92))
                self.setMaximumSize(max_w, max_h)

        with suppress(Exception):
            self.layout().activate()

        time_axis_h = self._MIN_DIALOG_HEIGHT
        with suppress(Exception):
            time_axis_h = int(self._axes_tabs.widget(0).sizeHint().height())
        target_h = min(max_h, max(self._MIN_DIALOG_HEIGHT, time_axis_h + 110))
        self.resize(min(max_w, self.minimumWidth()), target_h)

    def _build_axes_tab(self) -> tuple[QWidget, QTabWidget]:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        tabs = QTabWidget(w)
        x_title = self.tr("Axis X time")
        y_left_title = self.tr("Axis Y left")
        y_right_title = self.tr("Axis Y right")
        self._tab_axis_x = self._build_tab(self._cfg_x, axis_title=x_title, show_decimals=False, is_time_axis=True)
        self._tab_axis_yl = None
        self._tab_axis_yr = None

        tabs.addTab(self._tab_axis_x, x_title)
        self._tab_axis_yl = self._build_tab(self._cfg_yl, axis_title=y_left_title, show_decimals=True, is_time_axis=False)
        tabs.addTab(self._tab_axis_yl, y_left_title)
        self._tab_axis_yr = self._build_tab(self._cfg_yr, axis_title=y_right_title, show_decimals=True, is_time_axis=False)
        tabs.addTab(self._tab_axis_yr, y_right_title)
        lay.addWidget(tabs, 1)

        return w, tabs

    def _axis_is_used(self, side: str) -> bool:
        try:
            left_series, right_series = self._plot._seriesByAxis()
        except Exception:
            left_series, right_series = [], []
            for series in getattr(self._plot, "series", []) or []:
                if (series.get("y_axis") or "left") == "right":
                    right_series.append(series)
                else:
                    left_series.append(series)
        return bool(right_series if side == "right" else left_series)

    def _current_auto_scale_values(self, *, is_time_axis: bool, cfg: TimeSeriesAxisSettings):
        if is_time_axis:
            state = getattr(self._plot, "_last_x_state", None) or getattr(self._plot, "_last_auto_x_state", None)
            min_key, max_key = "min_x", "max_x"
            divisions = None
            if state:
                ticks = state.get("x_tick_values") or []
                if len(ticks) >= 2:
                    divisions = len(ticks) - 1
                scale = state.get("x_scale")
                if divisions is None and scale is not None:
                    divisions = getattr(scale, "divisions", None)
        else:
            state_name = "_last_y_state_left" if cfg is self._cfg_yl else "_last_y_state_right"
            state = getattr(self._plot, state_name, None)
            min_key, max_key = "min_y", "max_y"
            divisions = state.get("num_ticks_y") if state else None

        if not state:
            return None

        try:
            axis_min = float(state[min_key])
            axis_max = float(state[max_key])
        except Exception:
            return None

        if not math.isfinite(axis_min) or not math.isfinite(axis_max) or axis_max <= axis_min:
            return None

        try:
            divisions = int(divisions)
        except Exception:
            divisions = int(getattr(cfg, "fixed_divisions", 5) or 5)
        divisions = max(1, min(30, divisions))
        return axis_min, axis_max, divisions

    def _build_curves_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        if not self._curve_cfg:
            info = QLabel(self.tr("No curves available."))
            info.setWordWrap(True)
            info.setStyleSheet("color: palette(mid);")
            lay.addWidget(info)
            return w

        def curve_magnitude(curve):
            return (curve.get("magnitude") or self._plot.y_label or self.tr("Magnitude")).strip() or self.tr("Magnitude")

        def curve_label(curve):
            return (curve.get("label") or "").strip() or self.tr("Series")

        def clamp_int(value, default, lo, hi):
            try:
                n = int(value)
            except Exception:
                n = default
            return max(lo, min(n, hi))

        def clamp_float(value, default, lo, hi):
            try:
                n = float(value)
            except Exception:
                n = default
            return max(lo, min(n, hi))

        w._curve_rows = []
        w._curve_current_idx = -1
        w._curve_loading = False
        w._curve_dirty = False

        selector_grp = self._compact_group(QGroupBox(self.tr("Select curve")))
        selector_lay = QHBoxLayout(selector_grp)
        selector_lay.setContentsMargins(8, 8, 8, 8)
        selector_lay.setSpacing(10)

        combo_magnitude = QComboBox()
        combo_curve = QComboBox()
        combo_magnitude.setProperty("qgisred_skip_live_update", True)
        combo_curve.setProperty("qgisred_skip_live_update", True)
        self._limit_field_width(combo_magnitude, self._LONG_FIELD_WIDTH)
        self._limit_field_width(combo_curve, self._LONG_FIELD_WIDTH)

        magnitudes = []
        for curve in self._curve_cfg:
            magnitude = curve_magnitude(curve)
            if magnitude not in magnitudes:
                magnitudes.append(magnitude)
        for magnitude in magnitudes:
            combo_magnitude.addItem(magnitude, magnitude)

        selector_lay.addWidget(QLabel(self.tr("Magnitude:")))
        selector_lay.addWidget(combo_magnitude, 1)
        selector_lay.addWidget(QLabel(self.tr("Curve:")))
        selector_lay.addWidget(combo_curve, 1)
        lay.addWidget(selector_grp)

        title = QLabel()
        title.setWordWrap(True)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_font = QFont(title.font())
        title_font.setPointSize(11)
        title_font.setBold(True)
        title.setFont(title_font)
        lay.addWidget(title)

        axis_grp = self._compact_group(QGroupBox(self.tr("Y axis")))
        axis_lay = QHBoxLayout(axis_grp)
        axis_lay.setContentsMargins(8, 8, 8, 8)
        axis_lay.setSpacing(12)
        rb_axis_left = QRadioButton(self.tr("Axis Y left"))
        rb_axis_right = QRadioButton(self.tr("Axis Y right"))
        axis_button_group = QButtonGroup(w)
        axis_button_group.addButton(rb_axis_left)
        axis_button_group.addButton(rb_axis_right)
        axis_lay.addWidget(rb_axis_left)
        axis_lay.addWidget(rb_axis_right)
        axis_lay.addStretch(1)
        lay.addWidget(axis_grp)

        row = {
            "color": QColor("#0078d7"),
            "marker_color": QColor("#0078d7"),
        }
        ed_label = QLineEdit()
        ed_label.setClearButtonEnabled(True)
        ed_label.setMinimumHeight(26)
        ed_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        font_combo = QFontComboBox()
        font_combo.setMaxVisibleItems(8)
        font_combo.setMinimumWidth(150)
        font_combo.setMaximumWidth(self._FONT_FIELD_WIDTH)

        sp_font_size = QSpinBox()
        sp_font_size.setRange(6, 32)
        sp_font_size.setMinimumWidth(64)
        sp_font_size.setMaximumWidth(80)

        cb_style = QComboBox()
        cb_style.addItem(self.tr("Solid"), "solid")
        cb_style.addItem(self.tr("Dashed"), "dash")
        cb_style.addItem(self.tr("Dotted"), "dot")
        cb_style.addItem(self.tr("Dash-dot"), "dashdot")
        self._limit_field_width(cb_style, self._FORM_FIELD_WIDTH)

        sp_width = QDoubleSpinBox()
        sp_width.setRange(0.5, 12.0)
        sp_width.setDecimals(1)
        sp_width.setSingleStep(0.5)

        rb_normal = QRadioButton(self.tr("Normal"))
        rb_muted = QRadioButton(self.tr("Dimmed"))
        rb_highlighted = QRadioButton(self.tr("Highlighted"))
        emphasis_group = QButtonGroup(w)
        emphasis_group.addButton(rb_normal)
        emphasis_group.addButton(rb_muted)
        emphasis_group.addButton(rb_highlighted)
        emphasis_row = QWidget()
        emphasis_lay = QHBoxLayout(emphasis_row)
        emphasis_lay.setContentsMargins(0, 0, 0, 0)
        emphasis_lay.setSpacing(10)
        emphasis_lay.addWidget(rb_normal)
        emphasis_lay.addWidget(rb_muted)
        emphasis_lay.addWidget(rb_highlighted)
        emphasis_lay.addStretch(1)

        cb_marker_symbol = QComboBox()
        cb_marker_symbol.addItem(self.tr("Circle"), "circle")
        cb_marker_symbol.addItem(self.tr("Square"), "square")
        cb_marker_symbol.addItem(self.tr("Triangle"), "triangle")
        cb_marker_symbol.addItem(self.tr("Diamond"), "diamond")
        cb_marker_symbol.addItem(self.tr("Cross"), "cross")
        self._limit_field_width(cb_marker_symbol, self._FORM_FIELD_WIDTH)

        sp_marker_size = QSpinBox()
        sp_marker_size.setRange(2, 24)

        chk_marker_hollow = QCheckBox(self.tr("Hollow"))
        chk_marker_hollow.setChecked(True)
        chk_show_point_values = QCheckBox(self.tr("Show step point values as text"))

        def mark_current_curve_dirty(*_args) -> None:
            if bool(getattr(w, "_curve_loading", False)):
                return
            w._curve_dirty = True
            self._schedule_live_apply()

        legend_grp = self._compact_group(QGroupBox(self.tr("Legend")))
        legend_form = QFormLayout(legend_grp)
        legend_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        legend_form.setHorizontalSpacing(12)
        legend_form.setVerticalSpacing(8)
        try:
            legend_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        except AttributeError:
            legend_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        self._add_form_row(legend_form, self.tr("Name:"), ed_label)

        font_size_row = QWidget()
        font_size_lay = QHBoxLayout(font_size_row)
        font_size_lay.setContentsMargins(0, 0, 0, 0)
        font_size_lay.setSpacing(8)
        font_size_lay.addWidget(font_combo, 1)
        font_size_lay.addWidget(QLabel(self.tr("Size:")))
        font_size_lay.addWidget(sp_font_size)
        font_size_lay.addStretch(1)
        self._add_form_row(legend_form, self.tr("Font:"), font_size_row)
        lay.addWidget(legend_grp)

        style_grp = self._compact_group(QGroupBox(self.tr("Line style")))
        style_grp.setCheckable(True)
        style_lay = QVBoxLayout(style_grp)
        line_style_row = self._build_line_style_row(
            cb_style,
            sp_width,
            row["color"],
            on_changed=mark_current_curve_dirty,
        )
        style_lay.addWidget(line_style_row)
        style_lay.addWidget(emphasis_row)
        lay.addWidget(style_grp)

        markers_grp = self._compact_group(QGroupBox(self.tr("Markers")))
        markers_grp.setCheckable(True)
        markers_lay = QVBoxLayout(markers_grp)
        marker_style_row = self._build_marker_style_row(
            cb_marker_symbol,
            sp_marker_size,
            row["marker_color"],
            on_changed=mark_current_curve_dirty,
        )
        markers_lay.addWidget(marker_style_row)
        marker_opts_row = QWidget()
        marker_opts_lay = QHBoxLayout(marker_opts_row)
        marker_opts_lay.setContentsMargins(0, 0, 0, 0)
        marker_opts_lay.setSpacing(12)
        marker_opts_lay.addWidget(chk_marker_hollow)
        marker_opts_lay.addWidget(chk_show_point_values)
        marker_opts_lay.addStretch(1)
        markers_lay.addWidget(marker_opts_row)
        lay.addWidget(markers_grp)

        row.update({
            "label": ed_label,
            "font_family": font_combo,
            "font_size": sp_font_size,
            "line_style_row": line_style_row,
            "style": cb_style,
            "width": sp_width,
            "visible": style_grp,
            "normal": rb_normal,
            "muted": rb_muted,
            "highlighted": rb_highlighted,
            "show_markers": markers_grp,
            "marker_symbol": cb_marker_symbol,
            "marker_size": sp_marker_size,
            "marker_style_row": marker_style_row,
            "marker_hollow": chk_marker_hollow,
            "show_point_values": chk_show_point_values,
        })
        w._curve_rows.append(row)

        def sync_marker_options():
            enabled = bool(markers_grp.isChecked())
            marker_style_row.setEnabled(enabled)
            chk_marker_hollow.setEnabled(enabled)
            chk_show_point_values.setEnabled(enabled)

        def sync_emphasis_options():
            enabled = bool(style_grp.isChecked())
            rb_normal.setEnabled(enabled)
            rb_muted.setEnabled(enabled)
            rb_highlighted.setEnabled(enabled)

        def current_emphasis_mode():
            if rb_highlighted.isChecked():
                return "highlighted"
            if rb_muted.isChecked():
                return "muted"
            return "normal"

        def apply_emphasis_mode(curve, mode):
            curve["emphasis_mode"] = mode
            if mode == "highlighted":
                curve["highlighted"] = True
                curve["muted"] = False
            elif mode == "muted":
                curve["highlighted"] = False
                curve["muted"] = True
            else:
                curve["highlighted"] = False
                curve["muted"] = False

        def curve_axis(curve) -> str:
            axis = (curve.get("y_axis") or "").strip().lower()
            return axis if axis in ("left", "right") else "left"

        def set_curve_axis(idx, side: str) -> None:
            if idx is None or idx < 0 or idx >= len(self._curve_cfg):
                return
            self._curve_cfg[idx]["y_axis"] = "right" if str(side).strip().lower() == "right" else "left"

        def sync_magnitude_axis_radios(idx=None) -> None:
            if idx is None:
                idx = int(getattr(w, "_curve_current_idx", -1))
            axis = curve_axis(self._curve_cfg[idx]) if 0 <= idx < len(self._curve_cfg) else "left"
            rb_axis_left.blockSignals(True)
            rb_axis_right.blockSignals(True)
            rb_axis_left.setChecked(axis != "right")
            rb_axis_right.setChecked(axis == "right")
            rb_axis_left.blockSignals(False)
            rb_axis_right.blockSignals(False)

        def on_magnitude_axis_changed(_checked=False) -> None:
            if bool(getattr(w, "_curve_loading", False)):
                return
            idx = int(getattr(w, "_curve_current_idx", -1))
            if idx < 0:
                return
            side = "right" if rb_axis_right.isChecked() else "left"
            set_curve_axis(idx, side)
            self._schedule_live_apply()

        def store_current_curve():
            idx = int(getattr(w, "_curve_current_idx", -1))
            if idx < 0 or idx >= len(self._curve_cfg) or bool(getattr(w, "_curve_loading", False)):
                return
            curve = self._curve_cfg[idx]
            plot_series = getattr(self._plot, "series", []) or []
            if not curve.get("series_key") and idx < len(plot_series):
                curve["series_key"] = str(plot_series[idx].get("series_key") or "").strip()
            curve["label"] = ed_label.text().strip() or self.tr("Series")
            curve["legend_font_family"] = font_combo.currentFont().family()
            curve["legend_font_size"] = int(sp_font_size.value())
            line_color = getattr(line_style_row, "_style_color", row["color"])
            curve["color"] = line_color.name(QColor.NameFormat.HexRgb) if isinstance(line_color, QColor) else "#0078d7"
            try:
                curve["line_style"] = str(cb_style.currentData() or "solid")
            except Exception:
                curve["line_style"] = "solid"
            curve["line_width"] = float(sp_width.value())
            curve["visible"] = bool(style_grp.isChecked())
            apply_emphasis_mode(curve, current_emphasis_mode())
            curve["show_markers"] = bool(markers_grp.isChecked())
            try:
                curve["marker_symbol"] = str(cb_marker_symbol.currentData() or "circle")
            except Exception:
                curve["marker_symbol"] = "circle"
            curve["marker_size"] = int(sp_marker_size.value())
            marker_color = getattr(marker_style_row, "_style_color", row["marker_color"])
            curve["marker_color"] = marker_color.name(QColor.NameFormat.HexRgb) if isinstance(marker_color, QColor) else "#0078d7"
            curve["marker_hollow"] = bool(chk_marker_hollow.isChecked())
            curve["show_point_values"] = bool(chk_show_point_values.isChecked())
            w._curve_dirty = False

        def refresh_curve_combo(selected_idx=None):
            current_magnitude = combo_magnitude.currentData()
            combo_curve.blockSignals(True)
            combo_curve.clear()
            first_idx = None
            selected_combo_idx = 0
            for idx, curve in enumerate(self._curve_cfg):
                if curve_magnitude(curve) != current_magnitude:
                    continue
                if first_idx is None:
                    first_idx = idx
                combo_curve.addItem(curve_label(curve), idx)
                if selected_idx == idx:
                    selected_combo_idx = combo_curve.count() - 1
            if combo_curve.count() > 0:
                combo_curve.setCurrentIndex(selected_combo_idx)
            combo_curve.blockSignals(False)
            return first_idx

        def load_curve(idx):
            if idx is None or idx < 0 or idx >= len(self._curve_cfg):
                return
            w._curve_loading = True
            w._curve_current_idx = idx
            curve = self._curve_cfg[idx]
            magnitude = curve_magnitude(curve)
            label = curve_label(curve)
            title.setText(f"{magnitude} - {label}")

            ed_label.setText(label)
            fam = (curve.get("legend_font_family") or "").strip()
            font_combo.setCurrentFont(QFont(fam or FONT_FAMILY))
            sp_font_size.setValue(clamp_int(curve.get("legend_font_size") or 8, 8, 6, 32))

            line_color = QColor(curve.get("color") or "#0078d7")
            if not line_color.isValid():
                line_color = QColor("#0078d7")
            row["color"] = line_color
            self._apply_color_to_style_row(line_style_row, line_color)

            idx_style = cb_style.findData((curve.get("line_style") or "solid").strip())
            cb_style.setCurrentIndex(idx_style if idx_style >= 0 else 0)
            sp_width.setValue(clamp_float(curve.get("line_width") or 2.0, 2.0, 0.5, 12.0))
            style_grp.setChecked(bool(curve.get("visible", True)))
            emphasis_mode = str(curve.get("emphasis_mode") or "normal").strip()
            if emphasis_mode == "highlighted":
                rb_highlighted.setChecked(True)
            elif emphasis_mode == "muted":
                rb_muted.setChecked(True)
            else:
                rb_normal.setChecked(True)
            sync_emphasis_options()

            markers_grp.setChecked(bool(curve.get("show_markers", False)))
            chk_show_point_values.setChecked(bool(curve.get("show_point_values", False)))
            idx_marker_symbol = cb_marker_symbol.findData((curve.get("marker_symbol") or "circle").strip())
            cb_marker_symbol.setCurrentIndex(idx_marker_symbol if idx_marker_symbol >= 0 else 0)
            sp_marker_size.setValue(clamp_int(curve.get("marker_size") or 6, 6, 2, 24))
            marker_color_raw = curve.get("marker_color") or curve.get("color") or "#0078d7"
            marker_qcolor = QColor(marker_color_raw)
            if not marker_qcolor.isValid():
                marker_qcolor = QColor("#0078d7")
            row["marker_color"] = marker_qcolor
            self._apply_color_to_style_row(marker_style_row, marker_qcolor)
            chk_marker_hollow.setChecked(bool(curve.get("marker_hollow", True)))
            sync_marker_options()
            sync_magnitude_axis_radios(idx)
            w._curve_dirty = False
            w._curve_loading = False

        def select_curve_from_combo():
            if bool(getattr(w, "_curve_dirty", False)):
                store_current_curve()
            idx = combo_curve.currentData()
            if idx is not None:
                load_curve(int(idx))

        def select_magnitude():
            if bool(getattr(w, "_curve_dirty", False)):
                store_current_curve()
            first_idx = refresh_curve_combo()
            if first_idx is not None:
                load_curve(int(combo_curve.currentData()))

        def update_current_label(text):
            if bool(getattr(w, "_curve_loading", False)):
                return
            idx = int(getattr(w, "_curve_current_idx", -1))
            if idx < 0 or idx >= len(self._curve_cfg):
                return
            label = text.strip() or self.tr("Series")
            self._curve_cfg[idx]["label"] = label
            w._curve_dirty = True
            title.setText(f"{curve_magnitude(self._curve_cfg[idx])} - {label}")
            combo_idx = combo_curve.findData(idx)
            if combo_idx >= 0:
                combo_curve.setItemText(combo_idx, label)

        rb_axis_left.toggled.connect(on_magnitude_axis_changed)
        rb_axis_right.toggled.connect(on_magnitude_axis_changed)

        def on_marker_option_changed(*_args):
            if bool(getattr(w, "_curve_loading", False)):
                return
            store_current_curve()
            self._schedule_live_apply()

        combo_magnitude.currentIndexChanged.connect(lambda _i: select_magnitude())
        combo_curve.currentIndexChanged.connect(lambda _i: select_curve_from_combo())
        ed_label.textChanged.connect(update_current_label)
        markers_grp.toggled.connect(lambda _checked: (sync_marker_options(), on_marker_option_changed()))
        style_grp.toggled.connect(lambda _checked: (sync_emphasis_options(), mark_current_curve_dirty()))
        font_combo.currentFontChanged.connect(mark_current_curve_dirty)
        sp_font_size.valueChanged.connect(mark_current_curve_dirty)
        cb_style.currentIndexChanged.connect(mark_current_curve_dirty)
        sp_width.valueChanged.connect(mark_current_curve_dirty)
        rb_normal.toggled.connect(mark_current_curve_dirty)
        rb_muted.toggled.connect(mark_current_curve_dirty)
        rb_highlighted.toggled.connect(mark_current_curve_dirty)
        cb_marker_symbol.currentIndexChanged.connect(on_marker_option_changed)
        sp_marker_size.valueChanged.connect(on_marker_option_changed)
        chk_marker_hollow.toggled.connect(on_marker_option_changed)
        chk_show_point_values.toggled.connect(on_marker_option_changed)

        w._curve_store_current = store_current_curve

        refresh_curve_combo()
        if combo_curve.count() > 0:
            load_curve(int(combo_curve.currentData()))
        elif combo_magnitude.count() > 0:
            sync_magnitude_axis_radios()

        return w

    def _build_general_tab(self, cfg: TimeSeriesGeneralSettings) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        default_cfg = TimeSeriesGeneralSettings()

        def make_color_picker(current_raw: str, current_color: QColor, default_color: QColor, title: str):
            picked = QColor(current_color)
            if not picked.isValid():
                picked = QColor(default_color)

            btn = QPushButton()
            chk_default = QCheckBox(self.tr("Use default"))
            chk_default.setChecked(not (current_raw or "").strip())
            row = QWidget()
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(8)
            row_lay.addWidget(btn, 1)
            row_lay.addWidget(chk_default)
            row_lay.addStretch(1)

            def refresh():
                if chk_default.isChecked():
                    self._show_color_on_button(btn, default_color)
                else:
                    self._show_color_on_button(btn, picked)

            def pick_color():
                nonlocal picked
                nc = QColorDialog.getColor(picked, self, title)
                if nc.isValid():
                    picked = nc
                    chk_default.setChecked(False)
                    refresh()
                    self._schedule_live_apply()

            btn.clicked.connect(pick_color)

            def on_default_toggled(_checked):
                refresh()
                self._schedule_live_apply()

            chk_default.toggled.connect(on_default_toggled)
            refresh()

            def value():
                return "" if chk_default.isChecked() else picked.name(QColor.NameFormat.HexRgb)

            return row, value

        title_grp = self._compact_group(QGroupBox(self.tr("Plot title")))
        title_lay = QVBoxLayout(title_grp)
        ed_title = QLineEdit()
        ed_title.setText((cfg.title or "").strip())
        ed_title.setPlaceholderText(self.tr("Leave empty to use the default title"))
        ed_title.setClearButtonEnabled(True)
        ed_title.setMinimumHeight(26)
        self._limit_field_width(ed_title, self._LONG_FIELD_WIDTH)
        title_lay.addWidget(ed_title)
        title_style_row, title_font_combo, title_size_spin = self._build_text_style_row(
            font_family=getattr(cfg, "title_font_family", ""),
            font_size=getattr(cfg, "title_font_size", 10),
            color=cfg.title_qcolor(),
            color_title=self.tr("Plot title color"),
            on_changed=self._schedule_live_apply,
        )
        title_lay.addWidget(title_style_row)
        lay.addWidget(title_grp)

        colors_grp = self._compact_group(QGroupBox(self.tr("Colors")))
        colors_form = QFormLayout(colors_grp)
        colors_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        colors_form.setHorizontalSpacing(12)
        colors_form.setVerticalSpacing(8)
        with suppress(Exception):
            colors_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        widget_bg_row, widget_bg_value = make_color_picker(
            cfg.widget_bg_hex,
            cfg.widget_bg_qcolor(),
            default_cfg.widget_bg_qcolor(),
            self.tr("Widget background"),
        )
        self._add_form_row(colors_form, self.tr("Widget background:"), widget_bg_row)

        plot_bg_row, plot_bg_value = make_color_picker(
            cfg.plot_bg_hex,
            cfg.plot_bg_qcolor(),
            default_cfg.plot_bg_qcolor(),
            self.tr("Plot background"),
        )
        self._add_form_row(colors_form, self.tr("Plot background:"), plot_bg_row)
        lay.addWidget(colors_grp)

        frame_grp = self._compact_group(QGroupBox(self.tr("Frame")))
        frame_form = QFormLayout(frame_grp)
        frame_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        frame_form.setHorizontalSpacing(12)
        frame_form.setVerticalSpacing(8)
        with suppress(Exception):
            frame_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        frame_color_row, frame_color_value = make_color_picker(
            cfg.frame_color_hex,
            cfg.frame_qcolor(),
            default_cfg.frame_qcolor(),
            self.tr("Frame color"),
        )
        sp_w = QSpinBox()
        sp_w.setRange(0, 6)
        sp_w.setSpecialValueText(self.tr("Default"))
        sp_w.setValue(max(0, min(int(cfg.frame_width or 0), 6)))
        self._add_form_row(frame_form, self.tr("Color:"), frame_color_row)
        self._add_form_row(frame_form, self.tr("Width:"), sp_w)
        lay.addWidget(frame_grp)

        w._gen_title = ed_title
        w._gen_widget_bg_value = widget_bg_value
        w._gen_plot_bg_value = plot_bg_value
        w._gen_frame_color_value = frame_color_value
        w._gen_frame_w = sp_w
        w._gen_title_font_combo = title_font_combo
        w._gen_title_size = title_size_spin
        w._gen_title_style_row = title_style_row
        return w

    def _build_field_data_tab(self, cfg: TimeSeriesGeneralSettings) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        def make_color_picker(current_raw: str, default_color: QColor, default_text: str, title: str):
            picked = QColor(current_raw or "")
            if not picked.isValid():
                picked = QColor(default_color)

            btn = QPushButton()
            chk_default = QCheckBox(default_text)
            chk_default.setChecked(not (current_raw or "").strip())
            row = QWidget()
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(8)
            row_lay.addWidget(btn, 1)
            row_lay.addWidget(chk_default)
            row_lay.addStretch(1)

            def refresh():
                self._show_color_on_button(btn, default_color if chk_default.isChecked() else picked)

            def pick_color():
                nonlocal picked
                nc = QColorDialog.getColor(picked, self, title)
                if nc.isValid():
                    picked = nc
                    chk_default.setChecked(False)
                    refresh()
                    self._schedule_live_apply()

            btn.clicked.connect(pick_color)
            chk_default.toggled.connect(lambda _checked: refresh())
            refresh()

            def value():
                return "" if chk_default.isChecked() else picked.name(QColor.NameFormat.HexRgb)

            return row, value

        grp = self._compact_group(QGroupBox(self.tr("Field data markers")))
        form = QFormLayout(grp)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        with suppress(Exception):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        cb_symbol = QComboBox()
        cb_symbol.addItem(self.tr("Circle"), "circle")
        cb_symbol.addItem(self.tr("Square"), "square")
        cb_symbol.addItem(self.tr("Triangle"), "triangle")
        cb_symbol.addItem(self.tr("Diamond"), "diamond")
        cb_symbol.addItem(self.tr("Cross"), "cross")
        idx_symbol = cb_symbol.findData((getattr(cfg, "field_marker_symbol", "") or "square").strip())
        cb_symbol.setCurrentIndex(idx_symbol if idx_symbol >= 0 else 0)
        self._limit_field_width(cb_symbol, self._FORM_FIELD_WIDTH)

        sp_size = QSpinBox()
        sp_size.setRange(2, 24)
        sp_size.setValue(max(2, min(int(getattr(cfg, "field_marker_size", 7) or 7), 24)))

        outline_row, outline_value = make_color_picker(
            getattr(cfg, "field_marker_color_hex", ""),
            field_data.NEUTRAL_COLOR,
            self.tr("Same as the curve"),
            self.tr("Field data marker border color"),
        )
        chk_filled = QCheckBox(self.tr("Fill markers"))
        chk_filled.setChecked(bool(getattr(cfg, "field_marker_filled", True)))
        fill_row, fill_value = make_color_picker(
            getattr(cfg, "field_marker_fill_hex", ""),
            field_data.soft_color(field_data.NEUTRAL_COLOR),
            self.tr("Soft curve color"),
            self.tr("Field data marker fill color"),
        )

        self._add_form_row(form, self.tr("Marker:"), cb_symbol)
        self._add_form_row(form, self.tr("Size:"), sp_size)
        self._add_form_row(form, self.tr("Border color:"), outline_row)
        form.addRow("", chk_filled)
        self._add_form_row(form, self.tr("Fill color:"), fill_row)
        fill_label = form.labelForField(fill_row)

        def sync_fill_controls(checked: bool) -> None:
            fill_row.setEnabled(checked)
            if fill_label is not None:
                fill_label.setEnabled(checked)

        sync_fill_controls(chk_filled.isChecked())
        chk_filled.toggled.connect(sync_fill_controls)
        lay.addWidget(grp)

        w._field_symbol = cb_symbol
        w._field_size = sp_size
        w._field_filled = chk_filled
        w._field_color_value = outline_value
        w._field_fill_value = fill_value
        return w

    def _build_legend_tab(self, cfg: TimeSeriesGeneralSettings) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        default_cfg = TimeSeriesGeneralSettings()

        def make_color_picker(current_raw: str, current_color: QColor, default_color: QColor, title: str):
            picked = QColor(current_color)
            if not picked.isValid():
                picked = QColor(default_color)

            btn = QPushButton()
            chk_default = QCheckBox(self.tr("Use default"))
            chk_default.setChecked(not (current_raw or "").strip())
            row = QWidget()
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(8)
            row_lay.addWidget(btn, 1)
            row_lay.addWidget(chk_default)
            row_lay.addStretch(1)

            def refresh():
                if chk_default.isChecked():
                    self._show_color_on_button(btn, default_color)
                else:
                    self._show_color_on_button(btn, picked)

            def pick_color():
                nonlocal picked
                nc = QColorDialog.getColor(picked, self, title)
                if nc.isValid():
                    picked = nc
                    chk_default.setChecked(False)
                    refresh()
                    self._schedule_live_apply()

            btn.clicked.connect(pick_color)

            def on_default_toggled(_checked):
                refresh()
                self._schedule_live_apply()

            chk_default.toggled.connect(on_default_toggled)
            refresh()

            def value():
                return "" if chk_default.isChecked() else picked.name(QColor.NameFormat.HexRgb)

            return row, value

        legend_grp = self._compact_group(QGroupBox(self.tr("Legend")))
        legend_form = QFormLayout(legend_grp)
        legend_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        legend_form.setHorizontalSpacing(12)
        legend_form.setVerticalSpacing(8)
        with suppress(Exception):
            legend_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        cb_pos = QComboBox()
        cb_pos.addItem(self.tr("Right (outside)"), "right")
        cb_pos.addItem(self.tr("Left (outside)"), "left")
        cb_pos.addItem(self.tr("Top (outside)"), "top")
        cb_pos.addItem(self.tr("Bottom (outside)"), "bottom")
        cur_pos = (getattr(cfg, "legend_position", "") or "right").strip()
        idx_pos = cb_pos.findData(cur_pos)
        cb_pos.setCurrentIndex(idx_pos if idx_pos >= 0 else 0)
        self._limit_field_width(cb_pos, self._FORM_FIELD_WIDTH)

        chk_frame = QCheckBox(self.tr("Draw frame"))
        chk_frame.setChecked(bool(getattr(cfg, "legend_show_frame", False)))
        chk_bg = QCheckBox(self.tr("Fill background"))
        chk_bg.setChecked(bool(getattr(cfg, "legend_show_background", False)))
        bg_color_row, bg_color_value = make_color_picker(
            getattr(cfg, "legend_bg_hex", ""),
            cfg.legend_bg_qcolor(),
            default_cfg.legend_bg_qcolor(),
            self.tr("Legend background"),
        )
        sp_sym = QSpinBox()
        sp_sym.setRange(6, 24)
        sp_sym.setValue(max(6, min(int(getattr(cfg, "legend_symbol_size", 12) or 12), 24)))

        self._add_form_row(legend_form, self.tr("Position:"), cb_pos)
        self._add_form_row(legend_form, self.tr("Symbol size:"), sp_sym)
        legend_form.addRow("", chk_bg)
        self._add_form_row(legend_form, self.tr("Background color:"), bg_color_row)
        bg_color_label = legend_form.labelForField(bg_color_row)

        def sync_legend_bg_controls(checked: bool) -> None:
            bg_color_row.setEnabled(checked)
            if bg_color_label is not None:
                bg_color_label.setEnabled(checked)

        sync_legend_bg_controls(chk_bg.isChecked())
        chk_bg.toggled.connect(sync_legend_bg_controls)
        legend_form.addRow("", chk_frame)
        lay.addWidget(legend_grp)

        w._legend_pos = cb_pos
        w._legend_frame = chk_frame
        w._legend_bg = chk_bg
        w._legend_bg_color_value = bg_color_value
        w._legend_sym = sp_sym
        return w

    def _build_tab(self, cfg: TimeSeriesAxisSettings, *, axis_title: str, show_decimals: bool, is_time_axis: bool) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        title = QLabel(axis_title)
        title_font = QFont(title.font())
        title_font.setBold(True)
        title_font.setPointSize(self._AXIS_TAB_HEADING_FONT_PT)
        title.setFont(title_font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay.addWidget(title)

        title_grp = self._compact_group(QGroupBox(self.tr("Title")))
        title_lay = QVBoxLayout(title_grp)
        title_edit = QLineEdit()
        title_edit.setText(cfg.title)
        title_edit.setPlaceholderText(self.tr("Leave empty for default label"))
        title_edit.setMinimumHeight(26)
        title_edit.setClearButtonEnabled(True)
        self._limit_field_width(title_edit, self._LONG_FIELD_WIDTH)
        title_lay.addWidget(title_edit)
        title_style_row, title_font_combo, title_size_spin = self._build_text_style_row(
            font_family=getattr(cfg, "title_font_family", ""),
            font_size=getattr(cfg, "title_font_size", 10),
            color=cfg.title_qcolor(),
            color_title=self.tr("Axis title color"),
            on_changed=self._schedule_live_apply,
        )
        title_lay.addWidget(title_style_row)
        lay.addWidget(title_grp)

        scale_group = self._compact_group(QGroupBox(self.tr("Scale")))
        scale_form = QFormLayout(scale_group)
        scale_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        scale_form.setHorizontalSpacing(12)
        scale_form.setVerticalSpacing(8)
        with suppress(Exception):
            scale_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        try:
            scale_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        except AttributeError:
            scale_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        combo_scale = QComboBox()
        combo_scale.addItem(self.tr("Automatic"), True)
        combo_scale.addItem(self.tr("Fixed (min, max, divisions)"), False)
        combo_scale.setCurrentIndex(0 if cfg.auto_scale else 1)
        combo_scale.setMinimumWidth(180)
        self._limit_field_width(combo_scale, self._FORM_FIELD_WIDTH)
        self._add_form_row(scale_form, self.tr("Mode:"), combo_scale)

        sp_min = QDoubleSpinBox()
        sp_min.setRange(-1e12, 1e12)
        sp_min.setValue(float(cfg.fixed_min))
        sp_min.setMinimumWidth(140)

        sp_max = QDoubleSpinBox()
        sp_max.setRange(-1e12, 1e12)
        sp_max.setValue(float(cfg.fixed_max))
        sp_max.setMinimumWidth(140)

        sp_div = QSpinBox()
        sp_div.setRange(1, 30)
        sp_div.setValue(int(cfg.fixed_divisions))
        sp_div.setMinimumWidth(100)

        _hint_min = None
        _hint_max = None
        if is_time_axis:
            _start_secs = int(getattr(self._plot, "_start_clock_seconds", 0) or 0)
            _hfmt = (getattr(self._plot._axis_cfg_x, "x_hour_format", "") or "hm").strip()
            _dfmt = (getattr(self._plot._axis_cfg_x, "x_day_format", "") or "split_days").strip()
            _is_civil = _hfmt in ("hm", "hm_ampm", "tod_hm", "tod_ampm")
            _is_elapsed_split = not _is_civil and _hfmt == "elapsed_hm" and _dfmt == "split_days"
            _am_pm = "ampm" in _hfmt
            _show_hint = _is_civil or _is_elapsed_split
        else:
            _is_civil = False
            _is_elapsed_split = False
            _show_hint = False

        if _show_hint:
            def _fmt_hint(h):
                if _is_civil:
                    parts = civil_time_parts(h, _start_secs)
                    if parts is None:
                        return ""
                    d, hr, mn, _ = parts
                    if _am_pm:
                        period = "am" if hr < 12 else "pm"
                        h12 = hr % 12 or 12
                        txt = f"→ {h12}:{mn:02d} {period}"
                    else:
                        txt = f"→ {hr:02d}:{mn:02d}"
                    if d > 0:
                        txt += f" (+{d}d)"
                    return txt
                else:
                    total_seconds = int(round(h * 3600))
                    sign = "-" if total_seconds < 0 else ""
                    abs_s = abs(total_seconds)
                    d = abs_s // 86400
                    rem = abs_s % 86400
                    hr = rem // 3600
                    mn = (rem % 3600) // 60
                    if d > 0:
                        return f"→ {sign}{d}d {hr}:{mn:02d}"
                    return f"→ {sign}{hr}:{mn:02d}"

            _hint_min = QLabel(_fmt_hint(sp_min.value()))
            _hint_min.setStyleSheet("color: palette(mid);")
            _hint_max = QLabel(_fmt_hint(sp_max.value()))
            _hint_max.setStyleSheet("color: palette(mid);")
            sp_min.valueChanged.connect(lambda v: _hint_min.setText(_fmt_hint(v)))
            sp_max.valueChanged.connect(lambda v: _hint_max.setText(_fmt_hint(v)))

            def _make_hint_row(spinbox, hint_lbl):
                ctr = QWidget()
                hl = QHBoxLayout(ctr)
                hl.setContentsMargins(0, 0, 0, 0)
                hl.setSpacing(8)
                hl.addWidget(spinbox)
                hl.addWidget(hint_lbl)
                hl.addStretch()
                return ctr

            self._add_form_row(scale_form, self.tr("Minimum:"), _make_hint_row(sp_min, _hint_min))
            self._add_form_row(scale_form, self.tr("Maximum:"), _make_hint_row(sp_max, _hint_max))
        else:
            self._add_form_row(scale_form, self.tr("Minimum:"), sp_min)
            self._add_form_row(scale_form, self.tr("Maximum:"), sp_max)
        self._add_form_row(scale_form, self.tr("Divisions:"), sp_div)
        lay.addWidget(scale_group)

        grid_grp = self._compact_group(QGroupBox(self.tr("Grid")))
        grid_form = QFormLayout(grid_grp)
        grid_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid_form.setHorizontalSpacing(12)
        grid_form.setVerticalSpacing(8)
        with suppress(Exception):
            grid_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        chk_grid = QCheckBox(self.tr("Show grid lines for this axis"))
        chk_grid.setChecked(cfg.show_grid)
        grid_form.addRow("", chk_grid)

        default_grid_color = QColor(GRID_COLOR)

        def make_grid_color_picker():
            picked = cfg.grid_qcolor()
            if not picked.isValid():
                picked = QColor(default_grid_color)
            btn = QPushButton()
            chk_default = QCheckBox(self.tr("Use default"))
            chk_default.setChecked(not (cfg.grid_color_hex or "").strip())
            row = QWidget()
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(8)
            row_lay.addWidget(btn, 1)
            row_lay.addWidget(chk_default)
            row_lay.addStretch(1)

            def refresh():
                if chk_default.isChecked():
                    self._show_color_on_button(btn, default_grid_color)
                else:
                    self._show_color_on_button(btn, picked)

            def pick_color():
                nonlocal picked
                nc = QColorDialog.getColor(picked, self, self.tr("Grid color"))
                if nc.isValid():
                    picked = nc
                    chk_default.setChecked(False)
                    refresh()
                    self._schedule_live_apply()

            btn.clicked.connect(pick_color)

            def on_default_toggled(_checked):
                refresh()
                self._schedule_live_apply()

            chk_default.toggled.connect(on_default_toggled)
            refresh()

            def value():
                return "" if chk_default.isChecked() else picked.name(QColor.NameFormat.HexRgb)

            return row, value

        grid_color_row, grid_color_value = make_grid_color_picker()
        sp_grid_w = QDoubleSpinBox()
        sp_grid_w.setRange(0.0, 6.0)
        sp_grid_w.setSingleStep(0.5)
        sp_grid_w.setDecimals(1)
        sp_grid_w.setSpecialValueText(self.tr("Default"))
        current_grid_w = float(cfg.resolved_grid_width())
        sp_grid_w.setValue(0.0 if float(cfg.grid_width or 0.0) <= 0.0 else current_grid_w)
        self._add_form_row(grid_form, self.tr("Color:"), grid_color_row)
        self._add_form_row(grid_form, self.tr("Width:"), sp_grid_w)
        lay.addWidget(grid_grp)

        tick_grp = self._compact_group(QGroupBox(self.tr("Tick marks and labels")))
        tick_lay = QVBoxLayout(tick_grp)
        tick_style_row, font_combo, sp_size = self._build_text_style_row(
            font_family=cfg.tick_font_family,
            font_size=cfg.tick_font_size,
            color=cfg.tick_qcolor(),
            color_title=self.tr("Tick color"),
            on_changed=self._schedule_live_apply,
        )
        tick_lay.addWidget(tick_style_row)

        chk_tick_marks = QCheckBox(self.tr("Show tick marks outside the axis"))
        chk_tick_marks.setChecked(bool(getattr(cfg, "show_tick_marks", False)))
        tick_lay.addWidget(chk_tick_marks)
        lay.addWidget(tick_grp)

        sp_dec = QSpinBox()
        sp_dec.setRange(-1, 10)
        sp_dec.setSpecialValueText(self.tr("Auto"))
        sp_dec.setValue(-1 if cfg.decimal_places < 0 else int(cfg.decimal_places))
        if show_decimals:
            dec_grp = self._compact_group(QGroupBox(self.tr("Numeric format")))
            dec_lay = QVBoxLayout(dec_grp)
            dec_lay.addWidget(QLabel(self.tr("Decimal places for Y tick values:")))
            dec_lay.addWidget(sp_dec)
            lay.addWidget(dec_grp)
        else:
            sp_dec.hide()

        if is_time_axis:
            time_grp = self._compact_group(QGroupBox(self.tr("Time format")))
            time_vlay = QVBoxLayout(time_grp)
            time_vlay.setSpacing(6)

            chk_hours_only = QCheckBox(self.tr("Show only hours"))
            chk_hours_only.setChecked(getattr(cfg, "x_precision", "hms") == "h")
            time_vlay.addWidget(chk_hours_only)
            lay.addWidget(time_grp)

        def sync_fixed_enabled():
            auto = combo_scale.currentIndex() == 0
            sp_min.setEnabled(not auto)
            sp_max.setEnabled(not auto)
            sp_div.setEnabled(not auto)
            if _hint_min is not None:
                _hint_min.setEnabled(not auto)
            if _hint_max is not None:
                _hint_max.setEnabled(not auto)

        def apply_auto_scale_defaults():
            vals = self._current_auto_scale_values(is_time_axis=is_time_axis, cfg=cfg)
            if vals is None:
                return
            axis_min, axis_max, divisions = vals
            sp_min.setValue(float(axis_min))
            sp_max.setValue(float(axis_max))
            sp_div.setValue(int(divisions))

        if cfg.auto_scale:
            apply_auto_scale_defaults()

        def on_scale_changed(_i):
            if combo_scale.currentIndex() != 0:
                apply_auto_scale_defaults()
            sync_fixed_enabled()

        combo_scale.currentIndexChanged.connect(on_scale_changed)
        sync_fixed_enabled()

        w._title_edit = title_edit
        w._title_font_combo = title_font_combo
        w._title_size = title_size_spin
        w._title_style_row = title_style_row
        w._combo_scale = combo_scale
        w._sp_min = sp_min
        w._sp_max = sp_max
        w._sp_div = sp_div
        w._chk_grid = chk_grid
        w._grid_color_value = grid_color_value
        w._sp_grid_w = sp_grid_w
        w._chk_tick_marks = chk_tick_marks
        w._tick_style_row = tick_style_row
        w._sp_size = sp_size
        w._font_combo = font_combo
        w._sp_dec = sp_dec
        if is_time_axis:
            w._chk_hours_only = chk_hours_only
        return w

    def _read_tab(self, tab: QWidget, cfg: TimeSeriesAxisSettings) -> None:
        cfg.title = tab._title_edit.text().strip()
        cfg.title_font_family = tab._title_font_combo.currentFont().family()
        cfg.title_font_size = int(tab._title_size.value())
        title_color = getattr(tab._title_style_row, "_text_style_color", QColor("#000000"))
        cfg.title_color_hex = title_color.name(QColor.NameFormat.HexRgb) if isinstance(title_color, QColor) else "#000000"
        cfg.auto_scale = tab._combo_scale.currentIndex() == 0
        cfg.fixed_min = float(tab._sp_min.value())
        cfg.fixed_max = float(tab._sp_max.value())
        cfg.fixed_divisions = int(tab._sp_div.value())
        cfg.show_grid = tab._chk_grid.isChecked()
        cfg.grid_color_hex = tab._grid_color_value()
        cfg.grid_width = float(tab._sp_grid_w.value())
        cfg.show_tick_marks = bool(tab._chk_tick_marks.isChecked())
        cfg.tick_font_size = int(tab._sp_size.value())
        cfg.tick_font_family = tab._font_combo.currentFont().family()
        tick_color = getattr(tab._tick_style_row, "_text_style_color", QColor("#000000"))
        cfg.tick_color_hex = tick_color.name(QColor.NameFormat.HexRgb) if isinstance(tick_color, QColor) else "#000000"
        if not tab._sp_dec.isHidden():
            dv = int(tab._sp_dec.value())
            cfg.decimal_places = -1 if dv < 0 else dv
        else:
            cfg.decimal_places = -1
        if getattr(tab, "_chk_hours_only", None) is not None:
            cfg.x_precision = "h" if tab._chk_hours_only.isChecked() else "hms"

    def _apply_options(self) -> None:
        gen_tab = self._tab_general
        legend_tab = self._tab_legend
        old_title_sig = (
            (getattr(self._cfg_gen, "title", "") or "").strip(),
            getattr(self._cfg_gen, "title_font_family", "") or "",
            int(getattr(self._cfg_gen, "title_font_size", 10) or 10),
            getattr(self._cfg_gen, "title_color_hex", "") or "",
        )
        self._cfg_gen.title = gen_tab._gen_title.text().strip()
        self._cfg_gen.title_font_family = gen_tab._gen_title_font_combo.currentFont().family()
        self._cfg_gen.title_font_size = int(gen_tab._gen_title_size.value())
        gen_title_color = getattr(gen_tab._gen_title_style_row, "_text_style_color", QColor("#000000"))
        self._cfg_gen.title_color_hex = gen_title_color.name(QColor.NameFormat.HexRgb) if isinstance(gen_title_color, QColor) else "#000000"
        new_title_sig = (
            (self._cfg_gen.title or "").strip(),
            self._cfg_gen.title_font_family or "",
            int(self._cfg_gen.title_font_size or 10),
            self._cfg_gen.title_color_hex or "",
        )
        self._cfg_gen.widget_bg_hex = gen_tab._gen_widget_bg_value()
        self._cfg_gen.plot_bg_hex = gen_tab._gen_plot_bg_value()
        self._cfg_gen.frame_color_hex = gen_tab._gen_frame_color_value()
        self._cfg_gen.frame_width = int(gen_tab._gen_frame_w.value())
        try:
            self._cfg_gen.legend_position = str(legend_tab._legend_pos.currentData() or "right")
        except Exception:
            self._cfg_gen.legend_position = "right"
        self._cfg_gen.legend_show_frame = bool(legend_tab._legend_frame.isChecked())
        self._cfg_gen.legend_show_background = bool(legend_tab._legend_bg.isChecked())
        self._cfg_gen.legend_bg_hex = legend_tab._legend_bg_color_value()
        self._cfg_gen.legend_symbol_size = int(legend_tab._legend_sym.value())
        field_tab = self._tab_field
        self._cfg_gen.field_marker_symbol = str(field_tab._field_symbol.currentData() or "square")
        self._cfg_gen.field_marker_size = int(field_tab._field_size.value())
        self._cfg_gen.field_marker_filled = bool(field_tab._field_filled.isChecked())
        self._cfg_gen.field_marker_color_hex = field_tab._field_color_value()
        self._cfg_gen.field_marker_fill_hex = field_tab._field_fill_value()

        self._read_tab(self._tab_axis_x, self._cfg_x)
        if self._tab_axis_yl is not None:
            self._read_tab(self._tab_axis_yl, self._cfg_yl)
        if self._tab_axis_yr is not None:
            self._read_tab(self._tab_axis_yr, self._cfg_yr)
        self._read_curves_tab(self._tab_curves)
        if not self._cfg_x.auto_scale:
            self._plot._view_x_min = None
            self._plot._view_x_max = None
        self._plot._axis_cfg_x = self._cfg_x
        self._plot._axis_cfg_y_left = self._cfg_yl
        self._plot._axis_cfg_y_right = self._cfg_yr
        self._plot._general_cfg = self._cfg_gen
        if old_title_sig != new_title_sig:
            self._plot._updateMinimumWidthForTitle()
        self._plot.update()
        self._dirty_applied = True
        self._ui_dirty = False

    def _on_accept(self) -> None:
        self._apply_options()
        self._dirty_applied = False
        self._ui_dirty = False
        self.accept()

    def _apply_curve_cfg_to_series(self, curve: dict, s: dict) -> None:
        s["label"] = (curve.get("label") or "").strip() or self.tr("Series")
        s["legend_font_family"] = curve.get("legend_font_family") or ""
        s["legend_font_size"] = int(curve.get("legend_font_size") or 8)
        s["color"] = curve.get("color") or "#0078d7"
        s["line_style"] = curve.get("line_style") or "solid"
        s["line_width"] = float(curve.get("line_width") or 2.0)
        s["visible"] = bool(curve.get("visible", True))
        emphasis_mode = str(curve.get("emphasis_mode") or "normal").strip()
        s["emphasis_mode"] = emphasis_mode if emphasis_mode in ("muted", "highlighted") else "normal"
        s["show_markers"] = bool(curve.get("show_markers", False))
        s["marker_symbol"] = curve.get("marker_symbol") or "circle"
        s["marker_size"] = int(curve.get("marker_size") or 6)
        s["marker_color"] = curve.get("marker_color") or curve.get("color") or "#0078d7"
        s["marker_hollow"] = bool(curve.get("marker_hollow", True))
        s["show_point_values"] = bool(curve.get("show_point_values", False))
        s["muted"] = bool(curve.get("muted", False))
        s["highlighted"] = bool(curve.get("highlighted", False))
        if s["highlighted"]:
            s["muted"] = False
        axis = (curve.get("y_axis") or "").strip().lower()
        s["y_axis"] = axis if axis in ("left", "right") else "left"

    def _read_curves_tab(self, tab: QWidget) -> None:
        store_current = getattr(tab, "_curve_store_current", None)
        if callable(store_current) and bool(getattr(tab, "_curve_dirty", False)):
            store_current()
        rows = getattr(tab, "_curve_rows", []) or []
        if not rows:
            return
        series = getattr(self._plot, "series", []) or []
        cfg_by_key = {}
        for curve in self._curve_cfg:
            key = str(curve.get("series_key") or "").strip()
            if key:
                cfg_by_key[key] = curve
        if cfg_by_key:
            for s in series:
                key = str(s.get("series_key") or "").strip()
                curve = cfg_by_key.get(key)
                if curve is None:
                    continue
                self._apply_curve_cfg_to_series(curve, s)
        else:
            for idx, curve in enumerate(self._curve_cfg):
                if idx >= len(series):
                    break
                self._apply_curve_cfg_to_series(curve, series[idx])
        with suppress(Exception):
            self._plot._assignYAxisByMagnitude()
        with suppress(Exception):
            self._plot._emitSeriesEmphasisChanged()
