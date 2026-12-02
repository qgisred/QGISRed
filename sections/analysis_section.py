# -*- coding: utf-8 -*-
"""Analysis and results section for QGISRed (model, results dock, time series, export)."""

from contextlib import suppress
import os

from qgis.core import QgsMessageLog, QgsRectangle
from qgis.PyQt.QtWidgets import QApplication
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.gui import QgsHighlight

from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from ..tools.utils.qgisred_filesystem_utils import DIR_RESULTS
from ..tools.utils.qgisred_ui_utils import QGISRedUIUtils
from ..tools.utils.qgisred_field_utils import QGISRedFieldUtils, normalize_element
from ..compat import DIALOG_ACCEPTED, QGIS_WARNING
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..tools.map_tools.qgisred_selectPoint import QGISRedSelectPointTool, SelectPointType
from ..ui.analysis.qgisred_results_dock import QGISRedResultsDock
from ..ui.queries.qgisred_element_explorer_dock import QGISRedElementExplorerDock
from ..ui.analysis.qgisred_timeseries_dock import QGISRedTimeSeriesDock
from ..ui.analysis import timeseries_field_data as field_data
from ..ui.analysis.qgisred_results_data import export_results_to_csv, get_regional_separators


class AnalysisSection:
    # Identify the two analysis subjects in the highlight arbiter.
    TIMESERIES_HIGHLIGHT_KEY = "timeseries"
    RESULTS_EVOLUTION_HIGHLIGHT_KEY = "resultsEvolution"

    @property
    def activeTimeSeriesDock(self):
        return getattr(self, "_activeTimeSeriesDock", None)

    @property
    def timeSeriesDock(self):
        return getattr(self, "_activeTimeSeriesDock", None)

    @property
    def timeSeriesSelection(self):
        dock = self.activeTimeSeriesDock
        return dock.selection if dock is not None else []

    @timeSeriesSelection.setter
    def timeSeriesSelection(self, value):
        dock = self.activeTimeSeriesDock
        if dock is not None:
            dock.selection = value

    @property
    def _timeSeriesSelectionKey(self):
        dock = self.activeTimeSeriesDock
        return dock.selectionKey if dock is not None else None

    @_timeSeriesSelectionKey.setter
    def _timeSeriesSelectionKey(self, value):
        dock = self.activeTimeSeriesDock
        if dock is not None:
            dock.selectionKey = value

    @property
    def lastTimeSeriesLayer(self):
        dock = self.activeTimeSeriesDock
        return dock.lastLayer if dock is not None else None

    @lastTimeSeriesLayer.setter
    def lastTimeSeriesLayer(self, value):
        dock = self.activeTimeSeriesDock
        if dock is not None:
            dock.lastLayer = value

    @property
    def lastTimeSeriesFeature(self):
        dock = self.activeTimeSeriesDock
        return dock.lastFeature if dock is not None else None

    @lastTimeSeriesFeature.setter
    def lastTimeSeriesFeature(self, value):
        dock = self.activeTimeSeriesDock
        if dock is not None:
            dock.lastFeature = value

    @property
    def lastTimeSeriesCategory(self):
        dock = self.activeTimeSeriesDock
        return dock.lastCategory if dock is not None else None

    @lastTimeSeriesCategory.setter
    def lastTimeSeriesCategory(self, value):
        dock = self.activeTimeSeriesDock
        if dock is not None:
            dock.lastCategory = value

    def _resolveTimeSeriesDock(self):
        try:
            dock = self.sender()
        except Exception:
            dock = None
        if isinstance(dock, QGISRedTimeSeriesDock):
            return dock
        return self.activeTimeSeriesDock

    def _restyleTimeSeriesDocks(self):
        active = getattr(self, "_activeTimeSeriesDock", None)
        docks = list(getattr(self, "timeSeriesDocks", []) or [])
        multiple = len(docks) > 1
        ceded = getattr(self, "_timeSeriesFocusCeded", False)
        for dock in docks:
            with suppress(Exception):
                is_active = (not ceded) and (dock is active or not multiple)
                accent = "#0097A7" if is_active else "#B0BEC5"
                QGISRedUIUtils.applyDockStyle(dock, accent, backgroundColor="white")

    def _applyTimeSeriesMapStateForDock(self, dock):
        if dock is None:
            return
        # Reactive redraw: guarded like the profile one, so switching the
        # current chart while another dock owns the canvas does not put the
        # chart highlights back on top of it.
        if getattr(self, "_timeSeriesFocusCeded", False):
            return
        with suppress(Exception):
            self._syncTimeSeriesHighlights(dock.lastLayer, dock.lastFeature, dock=dock)

    def _setActiveTimeSeriesDock(self, dock):
        if dock is None:
            return
        previous = getattr(self, "_activeTimeSeriesDock", None)
        if previous is dock:
            return
        self._activeTimeSeriesDock = dock
        with suppress(Exception):
            self._suspendResultsEvolutionOwner()
        if previous is not None:
            with suppress(Exception):
                self._clearTimeSeriesHighlight(previous)
        self._restyleTimeSeriesDocks()
        self._applyTimeSeriesMapStateForDock(dock)

    def runAnalysisOptions(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.AnalysisOptions(self.ProjectDirectory, self.NetworkName)
        QApplication.restoreOverrideCursor()

        if resMessage == "commit":
            self.processCsharpResult(resMessage, self.tr("Pipe's roughness converted"))
        elif resMessage == "False":
            self.pushMessage(self.tr("Some issues occurred in the process"), level=1, duration=5)
        else:
            self.processCsharpResult(resMessage, "")

    def _outFilePath(self):
        scenario = getattr(self.ResultDockwidget, 'Scenario', 'Base') if self.ResultDockwidget else 'Base'
        return os.path.join(self.ProjectDirectory, DIR_RESULTS, f"{self.NetworkName}_{scenario}.out")

    def _hydFilePath(self):
        scenario = getattr(self.ResultDockwidget, 'Scenario', 'Base') if self.ResultDockwidget else 'Base'
        return os.path.join(self.ProjectDirectory, DIR_RESULTS, f"{self.NetworkName}_{scenario}.hyd")

    def _useHydForTimeSeries(self):
        dock = getattr(self, "ResultDockwidget", None)
        if dock is None:
            return False
        try:
            return bool(dock.isAllCalculationTimesMode())
        except Exception:
            return False

    def _getTimeSeriesSource(self):
        """Return active source metadata for TimeSeries based on Results dock mode."""
        out_path = self._outFilePath()
        if not os.path.exists(out_path):
            return None

        if self._useHydForTimeSeries():
            hyd_path = self._hydFilePath()
            if os.path.exists(hyd_path):
                with suppress(Exception):
                    from ..ui.analysis.qgisred_results_hyd import getHyd_Metadata
                    hyd_meta = getHyd_Metadata(hyd_path, out_path)
                    if hyd_meta and hyd_meta.get("hyd_num_periods", 0) > 1:
                        times = list(hyd_meta.get("hyd_times") or [])
                        if not times:
                            start = hyd_meta.get("hyd_report_start", 0)
                            step = hyd_meta.get("hyd_report_step", 0)
                            n = hyd_meta.get("hyd_num_periods", 0)
                            times = [start + i * step for i in range(n)]
                        if times:
                            return {
                                "kind": "hyd",
                                "out_path": out_path,
                                "hyd_path": hyd_path,
                                "times": times,
                                "project_directory": self.ProjectDirectory,
                                "network_name": self.NetworkName,
                            }

        from ..ui.analysis.qgisred_results_binary import getOut_Metadata
        with open(out_path, 'rb') as f:
            meta = getOut_Metadata(f)
        if not meta:
            return None
        start = meta["report_start"]
        step = meta["report_step"]
        times = [start + i * step for i in range(meta["num_periods"])]
        return {
            "kind": "out",
            "out_path": out_path,
            "times": times,
            "project_directory": self.ProjectDirectory,
            "network_name": self.NetworkName,
        }

    def _getSeriesValuesForSource(self, source, category, element_id, prop_internal):
        if category == "Node" and prop_internal in ("Volume", "TankSpill"):
            return self._getTankSeriesForSource(source, element_id, prop_internal)

        if source["kind"] == "out":
            from ..ui.analysis.qgisred_results_binary import getOut_TimesNodeProperty, getOut_TimesLinkProperty
            if category == "Node":
                return getOut_TimesNodeProperty(source["out_path"], element_id, prop_internal)
            return getOut_TimesLinkProperty(source["out_path"], element_id, prop_internal)

        from ..ui.analysis.qgisred_results_hyd import getHyd_TimeNodesProperties, getHyd_TimeLinksProperties
        out_path = source["out_path"]
        hyd_path = source["hyd_path"]
        values = []
        for t in source["times"]:
            if category == "Node":
                step_results = getHyd_TimeNodesProperties(hyd_path, out_path, t)
            else:
                step_results = getHyd_TimeLinksProperties(hyd_path, out_path, t)
            v = step_results.get(element_id, {}).get(prop_internal)
            values.append(v)
        return values

    def _getTankSeriesForSource(self, source, tank_id, prop_internal):
        """Time series for a tank-only magnitude (stored volume / overflow flow).

        Stored volume is converted to the project display units (Nodes/Volume), the
        same as the system-wide Total Stored Volume it can be plotted against.
        """
        project_directory = source.get("project_directory") or ""
        network_name = source.get("network_name") or ""
        from ..ui.analysis.qgisred_tank_storage import (
            getHyd_TimesTankSpill,
            getHyd_TimesTankVolume,
            getOut_TimesTankSpill,
            getOut_TimesTankVolume,
        )
        if prop_internal == "Volume":
            from ..ui.analysis.timeseries_globals import stored_volume_display_factor
            if source["kind"] == "out":
                series = getOut_TimesTankVolume(source["out_path"], project_directory, network_name, tank_id)
            else:
                series = getHyd_TimesTankVolume(
                    source["hyd_path"], source["out_path"], project_directory, network_name, tank_id)
            factor = stored_volume_display_factor()
            return [v * factor for v in series] if factor != 1.0 else series
        # TankSpill (overflow flow)
        if source["kind"] == "out":
            return getOut_TimesTankSpill(source["out_path"], project_directory, network_name, tank_id)
        return getHyd_TimesTankSpill(source["hyd_path"], source["out_path"], project_directory, network_name, tank_id)

    def _arrangeDocksIfVisible(self, visible):
        if not visible:
            return
        QGISRedUIUtils.arrangeDockOrder(
            self.iface.mainWindow(),
            self.ResultDockwidget,
            QGISRedElementExplorerDock._instance,
            getattr(self, 'queriesByPropertiesDock', None),
            getattr(self, 'statisticsDock', None)
        )

    def _onStatisticsModeChanged(self, _stat):
        self.updateMetadata()

    def _initResultsDock(self):
        if self.ResultDockwidget is None:
            self.readOptions()
            self.ResultDockwidget = QGISRedResultsDock(self.iface)
            self.ResultDockwidget.restoreDisplayPreferences(self.ProjectDirectory, self.NetworkName)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.ResultDockwidget)
            self.ResultDockwidget.visibilityChanged.connect(self.activeInputGroup)
            self.ResultDockwidget.visibilityChanged.connect(self._arrangeDocksIfVisible)
            self.ResultDockwidget.simulationFinished.connect(self.refreshTimeSeries)
            self.ResultDockwidget.simulationFinished.connect(self._staleLayerManager.forceCheck)
            with suppress(Exception):
                self.ResultDockwidget.cbResultTimes.currentIndexChanged.connect(self.refreshTimeSeries)
            self.ResultDockwidget.simulationFinished.connect(self.updateMetadata)
            self.ResultDockwidget.resultPropertyChanged.connect(self.updateMetadata)
            self.ResultDockwidget.statisticsModeChanged.connect(self._onStatisticsModeChanged)
            self.ResultDockwidget.evolutionPickRequested.connect(self._onResultsEvolutionPickRequested)
            self.ResultDockwidget.evolutionPickCancelled.connect(self._onResultsEvolutionPickCancelled)
            self.ResultDockwidget.evolutionVariableChanged.connect(self._onResultsEvolutionVariableChanged)
            self.ResultDockwidget.evolutionTankToggleRequested.connect(self._onResultsEvolutionTankToggle)
            self.ResultDockwidget.timeTextChanged.connect(self._onResultsEvolutionTimeTextChanged)
            self.ResultDockwidget.visibilityChanged.connect(self._onResultsDockVisibilityForEvolution)
            self._registerResultsEvolutionHighlightOwner()
            self._connectFeaturedValuesToResultsDock()

    def _registerTimeSeriesHighlightOwner(self):
        """Publish the time series charts to the highlight arbiter as one subject.

        Which of several charts is the current one is decided inside this section
        (_setActiveTimeSeriesDock already clears the previous chart's highlight);
        towards the rest of the plugin they behave as a single owner.
        """
        manager = getattr(self, "highlightManager", None)
        if manager is None or manager.ownerByKey(self.TIMESERIES_HIGHLIGHT_KEY) is not None:
            return
        from ..tools.utils.qgisred_highlight_manager import QGISRedDelegatedHighlightOwner

        manager.register(QGISRedDelegatedHighlightOwner(
            self.TIMESERIES_HIGHLIGHT_KEY,
            lambda: list(getattr(self, "timeSeriesDocks", None) or []),
            self._cedeTimeSeriesFocus,
            self._reclaimTimeSeriesFocus,
            ownedTools=lambda: [getattr(self, "myMapTools", {}).get("TimeSeries")],
            accent=lambda _active: self._restyleTimeSeriesDocks(),
        ))

    def _registerResultsEvolutionHighlightOwner(self):
        manager = getattr(self, "highlightManager", None)
        if manager is None or manager.ownerByKey(self.RESULTS_EVOLUTION_HIGHLIGHT_KEY) is not None:
            return
        from ..tools.utils.qgisred_highlight_manager import QGISRedDelegatedHighlightOwner

        manager.register(QGISRedDelegatedHighlightOwner(
            self.RESULTS_EVOLUTION_HIGHLIGHT_KEY,
            lambda: [getattr(self, "ResultDockwidget", None)],
            self._clearResultsEvolutionHighlight,
            self._reclaimMapToolForResultsEvolution,
            ownedTools=lambda: [getattr(self, "myMapTools", {}).get("ResultsEvolution")],
            # The Results dock is mostly simulation controls. Only when an
            # evolution chart is on does clicking in it mean "this is the
            # subject now"; otherwise it must not take the canvas from a
            # profile or a time series that is using it.
            canActivate=self._hasActiveResultsEvolution,
        ))

    def _hasActiveResultsEvolution(self):
        dock = self._resultsEvolutionDock()
        return dock is not None and dock._activeEvolutionLayerType() is not None

    def _suspendResultsEvolutionOwner(self):
        """Clear the evolution highlight through the arbiter, so it stays in
        sync about who is showing what. Falls back to the direct call when the
        owner is not registered yet."""
        manager = getattr(self, "highlightManager", None)
        owner = manager.ownerByKey(self.RESULTS_EVOLUTION_HIGHLIGHT_KEY) if manager is not None else None
        if owner is None:
            self._clearResultsEvolutionHighlight()
            return
        manager.suspend(owner)

    def _cedeTimeSeriesFocus(self):
        self._timeSeriesFocusCeded = True
        for dock in (getattr(self, "timeSeriesDocks", None) or []):
            with suppress(Exception):
                self._clearTimeSeriesHighlight(dock)
        with suppress(Exception):
            self._restyleTimeSeriesDocks()

    def _reclaimTimeSeriesFocus(self):
        dock = getattr(self, "_pendingTimeSeriesDock", None) or self.activeTimeSeriesDock
        self._pendingTimeSeriesDock = None
        if dock is None:
            return
        self._reclaimMapToolForTimeSeries(dock)

    def _reclaimMapToolForTimeSeries(self, dock):
        self._timeSeriesFocusCeded = False
        already_active = getattr(self, "_activeTimeSeriesDock", None) is dock
        self._setActiveTimeSeriesDock(dock)
        if already_active and not (getattr(dock, "highlights", None) or {}):
            with suppress(Exception):
                self._applyTimeSeriesMapStateForDock(dock)
        self._restyleTimeSeriesDocks()
        ts_tool = getattr(self, "myMapTools", {}).get("TimeSeries")
        current = self.iface.mapCanvas().mapTool()
        if ts_tool is not None and self._mayTakeMapTool(current, ts_tool):
            self.iface.mapCanvas().setMapTool(ts_tool)

    # Every QGISRed panel that picks elements off the map. Kept here rather than spelled out
    # at each call site: the list was written twice before, the two copies drifted, and the
    # panel missing from one of them is exactly what left a foreign cursor on the canvas.
    _PANEL_MAP_TOOL_KEYS = ("TimeSeries", "ResultsEvolution", "Profile")

    def _mayTakeMapTool(self, current, ownTool):
        """May the panel that has just been given the canvas arm `ownTool`?

        Yes for a canvas nobody holds, for another QGISRed panel's picking tool, and for the
        Element Explorer's or QGIS's own identify — every one of those is a subject whose turn
        has just ended, and leaving its tool armed sends the next click on the map to the panel
        the user turned away from. Yes as well for pan and zoom when the arbiter is handing the
        canvas back because the user clicked into this panel after navigating. No for pan, zoom
        and digitizing otherwise: that is the user in the middle of a gesture, and no panel has
        any business interrupting it.
        """
        if current is None:
            return True
        if current is ownTool:
            return False
        manager = getattr(self, "highlightManager", None)
        if manager is not None and getattr(manager, "reclaimingFromNavigation", False):
            return True
        tools = getattr(self, "myMapTools", {})
        if any(current is tools.get(key) for key in self._PANEL_MAP_TOOL_KEYS):
            return True
        return self._isElementExplorerMapTool(current) or self._isCompetingSelectionTool(current)

    def _isCompetingSelectionTool(self, tool):
        """Tools whose job is picking things off the map: QGIS's identify and select, and
        QGISRed's own multiple selector.

        The arbiter grades the native tools already — pan and zoom are the user navigating and
        never lose the canvas, digitizing is the user editing the geometry itself — so that
        grading is asked for rather than restated here. The multiple selector needs naming on
        top of it because the grading files every QGISRed tool as "plugin, no owner" before it
        can look at what the tool does. Selecting is a subject, not a gesture, and its turn
        ends when the user turns back to a panel. Nothing is lost with it: the selected
        elements live in the layers (qgis:selectbylocation), not in the tool — only an
        unfinished rubber-band drag goes.
        """
        from ..tools.map_tools.qgisred_multilayerSelection import QGISRedMultiLayerSelection

        with suppress(Exception):
            if isinstance(tool, QGISRedMultiLayerSelection):
                return True
        manager = getattr(self, "highlightManager", None)
        if manager is None:
            return False
        from ..tools.utils.qgisred_highlight_manager import MapToolRole

        with suppress(Exception):
            role, _owner = manager.classifyMapTool(tool)
            return role == MapToolRole.SELECTION
        return False

    def _isElementExplorerMapTool(self, tool):
        """The identify tool, which answers clicks on the map for the Element Explorer.

        Left armed while a chart owns the canvas, a click meant for the chart comes back to
        the Explorer instead: its dock raises itself, it takes the highlight, and there is no
        way to add a series to the chart at all. Only the chart claims it back — the Explorer
        re-arms it in reestablishIdentifyTool() when the arbiter gives it the canvas again, so
        each side acts once per handover and neither reacts to the other taking it.
        """
        from ..tools.map_tools.qgisred_identifyFeature import QGISRedIdentifyFeature

        with suppress(Exception):
            return isinstance(tool, QGISRedIdentifyFeature)
        return False

    def _reclaimMapToolForResultsEvolution(self):
        dock = self._resultsEvolutionDock()
        if dock is None or dock._activeEvolutionLayerType() is None:
            return
        if getattr(self, "_resultsEvolutionHighlight", None) is None:
            remembered = getattr(self, "_resultsEvolutionElement", None)
            if remembered:
                layer, feature = self._resolveEvolutionLayerFeature(remembered)
                if layer is not None and feature is not None:
                    self._setResultsEvolutionHighlight(layer, feature)
        evo_tool = getattr(self, "myMapTools", {}).get("ResultsEvolution")
        current = self.iface.mapCanvas().mapTool()
        if evo_tool is not None and current is evo_tool:
            return
        if self._mayTakeMapTool(current, evo_tool):
            self._resultsEvolutionType = dock._activeEvolutionLayerType()
            if evo_tool is not None:
                self.iface.mapCanvas().setMapTool(evo_tool)
            else:
                self.runResultsEvolutionSelectPointTool()

    def _ensureResultsDockVisibleForTimeSeries(self):
        self._initResultsDock()
        try:
            self.defineCurrentProject()
        except Exception:
            return

        if not self.isValidProject():
            return
        try:
            has_loaded = bool(getattr(self.ResultDockwidget, "outPath", "")) and bool(self.ResultDockwidget.TimeLabels)
        except Exception:
            has_loaded = False

        if not has_loaded:
            out_path = self._outFilePath()
            if os.path.exists(out_path):
                with suppress(Exception):
                    self.ResultDockwidget.loadExistingResults(self.ProjectDirectory, self.NetworkName)

        with suppress(Exception):
            self.ResultDockwidget.show()
            self.ResultDockwidget.raise_()
            QGISRedUIUtils.arrangeDockOrder(
                self.iface.mainWindow(),
                self.ResultDockwidget,
                QGISRedElementExplorerDock._instance,
                getattr(self, 'queriesByPropertiesDock', None)
            )

    def runModel(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        self._initResultsDock()
        self.ResultDockwidget.simulate(self.ProjectDirectory, self.NetworkName)
        QGISRedUIUtils.arrangeDockOrder(
            self.iface.mainWindow(),
            self.ResultDockwidget,
            QGISRedElementExplorerDock._instance,
            getattr(self, 'queriesByPropertiesDock', None),
            getattr(self, 'statisticsDock', None)
        )
        self.connectElementExplorerToResultsDock()

    def runShowResultsDock(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return

        self._initResultsDock()
        QGISRedUIUtils.arrangeDockOrder(
            self.iface.mainWindow(),
            self.ResultDockwidget,
            QGISRedElementExplorerDock._instance,
            getattr(self, 'queriesByPropertiesDock', None),
            getattr(self, 'statisticsDock', None)
        )
        if not getattr(self.ResultDockwidget, 'outPath', '') or not self.ResultDockwidget.TimeLabels:
            if os.path.exists(self._outFilePath()):
                self.ResultDockwidget.loadExistingResults(self.ProjectDirectory, self.NetworkName)
            else:
                self.ResultDockwidget.simulate(self.ProjectDirectory, self.NetworkName)
        else:
            self.ResultDockwidget.openAllResultsProcess()
            self.ResultDockwidget.show()
            self.ResultDockwidget.raise_()
        self.connectElementExplorerToResultsDock()
        self.ResultDockwidget.tabWidget.setCurrentIndex(0)

    def runOpenStatusReport(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        self._initResultsDock()
        QGISRedUIUtils.arrangeDockOrder(
            self.iface.mainWindow(),
            self.ResultDockwidget,
            QGISRedElementExplorerDock._instance,
            getattr(self, 'queriesByPropertiesDock', None),
            getattr(self, 'statisticsDock', None)
        )
        if not getattr(self.ResultDockwidget, 'outPath', '') or not self.ResultDockwidget.TimeLabels:
            if os.path.exists(self._outFilePath()):
                self.ResultDockwidget.loadExistingResults(self.ProjectDirectory, self.NetworkName)
            else:
                self.ResultDockwidget.simulate(self.ProjectDirectory, self.NetworkName)
        else:
            self.ResultDockwidget.openAllResultsProcess()
            self.ResultDockwidget.show()
            self.ResultDockwidget.raise_()
        self.connectElementExplorerToResultsDock()
        self.ResultDockwidget.tabWidget.setCurrentIndex(1)

    def runExportInp(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.ExportToInp(self.ProjectDirectory, self.NetworkName)
        QApplication.restoreOverrideCursor()

        if resMessage == "True":
            self.pushMessage(self.tr("INP file successfully exported"), level=3, duration=5)
        elif resMessage == "False":
            self.pushMessage(self.tr("Some issues occurred in the process"), level=1, duration=5)
        elif not resMessage == "Cancelled":
            self.pushMessage(resMessage, level=2, duration=5)

    def runExportResultsToCsv(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        scenario = getattr(self.ResultDockwidget, 'Scenario', 'Base') if self.ResultDockwidget else 'Base'
        if not os.path.exists(self._outFilePath()):
            self.pushMessage(self.tr("No simulation results found"), level=1, duration=5)
            return

        results_dir = os.path.join(self.ProjectDirectory, DIR_RESULTS)
        base = "{}_{}".format(self.NetworkName, scenario)
        default_nodes = os.path.join(results_dir, base + "_Nodes.csv")
        default_links = os.path.join(results_dir, base + "_Links.csv")
        list_sep, decimal_sep = get_regional_separators()
        binary_path = self._outFilePath()
        from ..ui.analysis.qgisred_export_csv_dialog import QGISRedExportCsvDialog
        dlg = QGISRedExportCsvDialog(
            default_nodes, default_links, list_sep, decimal_sep,
            self.ProjectDirectory, parent=self.iface.mainWindow()
        )
        if dlg.exec() != DIALOG_ACCEPTED:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_results_to_csv(
                binary_path, dlg.nodes_path, dlg.links_path,
                self.iface, dlg.list_sep, dlg.decimal_sep
            )
        finally:
            QApplication.restoreOverrideCursor()

    def runTimeSeries(self):
        if self.timeSeriesButton.isChecked():
            self.defineCurrentProject()
            if not self.isValidProject() or self.isLayerOnEdition():
                self.pushMessage(
                    self.tr("Necessary to have a valid project and no layer on edition."),
                    level=1, duration=5
                )
                self.timeSeriesButton.setChecked(False)
                return

            results_ready = False
            if self.ResultDockwidget:
                out_path = getattr(self.ResultDockwidget, 'outPath', '')
                if out_path and os.path.exists(out_path) and self.ResultDockwidget.isCurrentProject():
                    results_ready = True
            if not results_ready and os.path.exists(self._outFilePath()):
                results_ready = True

            if not results_ready:
                self.pushMessage(
                    self.tr("It is necessary to simulate first."),
                    level=1, duration=5
                )
                self.timeSeriesButton.setChecked(False)
                return

            self._ensureResultsDockVisibleForTimeSeries()

            self.runTimeSeriesSelectPointTool()
            if not getattr(self, "timeSeriesDocks", None):
                dock = self._createTimeSeriesDock()
            else:
                for d in list(self.timeSeriesDocks):
                    with suppress(Exception):
                        d.show()
                dock = self.activeTimeSeriesDock or self.timeSeriesDocks[-1]
            self._setActiveTimeSeriesDock(dock)
            dock.show()
            dock.raise_()
            dock.setFocus()
            self._restoreTimeSeriesState()
            self._refreshTimeSeriesFieldDataAvailability()
        else:
            if "TimeSeries" in self.myMapTools and self.iface.mapCanvas().mapTool() == self.myMapTools["TimeSeries"]:
                self.iface.mapCanvas().unsetMapTool(self.myMapTools["TimeSeries"])
            manager = getattr(self, "highlightManager", None)
            if manager is not None:
                with suppress(Exception):
                    manager.suspend(manager.ownerByKey(self.TIMESERIES_HIGHLIGHT_KEY))
            self._clearTimeSeriesHighlight()

    def _createTimeSeriesDock(self, tabifyWith=None):
        if not getattr(self, "timeSeriesDocks", None):
            self.timeSeriesDocks = []
        dock = QGISRedTimeSeriesDock(self.iface)
        self._timeSeriesDockCounter = int(getattr(self, "_timeSeriesDockCounter", 0)) + 1
        base_title = dock.windowTitle() or self.tr("Time evolution curves")
        dock.setWindowTitle(f"{base_title} {self._timeSeriesDockCounter}")
        dock.visibilityChanged.connect(self.timeSeriesDockVisibilityChanged)
        dock.destroyed.connect(self._onTimeSeriesDockDestroyed)
        dock.seriesReordered.connect(lambda order, d=dock: self._onTimeSeriesSeriesReordered(order, d))
        dock.seriesRemoved.connect(lambda key, d=dock: self._onTimeSeriesSeriesRemoved(key, d))
        dock.seriesEmphasisChanged.connect(lambda payload, d=dock: self._onTimeSeriesSeriesEmphasisChanged(payload, d))
        dock.curveSettingsChanged.connect(lambda settings, d=dock: self._onTimeSeriesCurveSettingsChanged(settings, d))
        dock.clearAllRequested.connect(lambda d=dock: self._onTimeSeriesClearAllRequested(d))
        dock.exportConfigRequested.connect(lambda path, d=dock: self._onTimeSeriesExportConfig(path, d))
        dock.importConfigRequested.connect(lambda path, d=dock: self._onTimeSeriesImportConfig(path, d))
        dock.globalSystemVariableChosen.connect(lambda key, d=dock: self._onTimeSeriesGlobalSystemVariable(key, d))
        dock.newChartRequested.connect(self._onTimeSeriesNewChartRequested)
        dock.fieldDataToggled.connect(lambda checked, d=dock: self._onTimeSeriesFieldDataToggled(checked, d))
        dock.activated.connect(lambda d=dock: self._onTimeSeriesDockActivated(d))
        dock.topLevelChanged.connect(lambda floating, d=dock: self._onTimeSeriesDockTopLevelChanged(floating, d))
        dock.closeHandler = self._onTimeSeriesDockCloseRequested
        self.timeSeriesDocks.append(dock)
        self._registerTimeSeriesHighlightOwner()
        mainWindow = self.iface.mainWindow()
        docked = (
            tabifyWith is not None
            and not tabifyWith.isFloating()
            and mainWindow.dockWidgetArea(tabifyWith) != Qt.DockWidgetArea.NoDockWidgetArea
        )
        if docked:
            # Adding it first would lay it out next to the anchor for a moment; the bottom
            # area then needs both minimum widths and takes them from the Layers panel for good.
            mainWindow.tabifyDockWidget(tabifyWith, dock)
        else:
            self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        with suppress(Exception):
            dock.connectResultsDock(self.ResultDockwidget)
        self._refreshTimeSeriesFieldDataAvailability()
        return dock

    def _refreshTimeSeriesFieldDataAvailability(self):
        docks = getattr(self, "timeSeriesDocks", None) or []
        if not docks:
            return
        available = False
        with suppress(Exception):
            available = field_data.has_stored_data(self.featuredValuesSignals(reload=True))
        for dock in docks:
            with suppress(Exception):
                dock.setFieldDataAvailable(available)

    def _onTimeSeriesFieldDataToggled(self, checked, dock):
        dock._fieldDataUndated = set()
        shown = self._updateTimeSeriesFieldData(dock)
        if checked and not shown and dock.plot.series and not dock._fieldDataUndated:
            self.pushMessage(self.tr("There are no field data for the plotted curves."), level=0, duration=5)

    def _updateTimeSeriesFieldData(self, dock, source=None):
        curves = {}
        undated = set()
        if dock.fieldDataRequested() and dock.plot.series:
            if source is None:
                with suppress(Exception):
                    source = self._getTimeSeriesSource()
            window = field_data.sampling_window(source["times"]) if source else None
            requests = field_data.build_requests(dock.plot.series)
            if window and requests:
                try:
                    answer = GISRed.GetFieldDataSeries(
                        self.ProjectDirectory, self.NetworkName, requests, *(repr(float(value)) for value in window))
                except Exception as exc:
                    answer = str(exc)
                if not answer.startswith(field_data.OK):
                    QgsMessageLog.logMessage("Field data curves: {}".format(answer), "QGISRed", QGIS_WARNING)
                curves = field_data.parse_series(answer)
                undated = field_data.parse_undated(answer)
        if undated - getattr(dock, "_fieldDataUndated", set()):
            self.pushMessage(
                self.tr("The dated field data are ignored because the model has no dated simulation period."), level=1, duration=8)
        dock._fieldDataUndated = undated
        dock.plot.setFieldData(curves)
        return bool(curves)

    def refreshTimeSeriesFieldData(self):
        self._refreshTimeSeriesFieldDataAvailability()
        for dock in (getattr(self, "timeSeriesDocks", None) or []):
            with suppress(Exception):
                self._updateTimeSeriesFieldData(dock)

    def _onTimeSeriesNewChartRequested(self):
        dock = self._createTimeSeriesDock(tabifyWith=self.activeTimeSeriesDock)
        dock.show()
        dock.raise_()
        dock.setFocus()
        self._setActiveTimeSeriesDock(dock)

        def _finishNewChartActivation():
            with suppress(Exception):
                dock.raise_()
            self._setActiveTimeSeriesDock(dock)

        QTimer.singleShot(0, _finishNewChartActivation)

    def _onTimeSeriesDockActivated(self, dock=None):
        if dock is None:
            dock = self._resolveTimeSeriesDock()
        if dock is None:
            return
        self._pendingTimeSeriesDock = dock
        manager = getattr(self, "highlightManager", None)
        owner = manager.ownerByKey(self.TIMESERIES_HIGHLIGHT_KEY) if manager is not None else None
        if owner is None:
            self._reclaimTimeSeriesFocus()
            return
        if manager.activeOwner() is owner and not manager.isSuspended(owner):
            # Already ours — switching between charts stays inside the family.
            self._reclaimTimeSeriesFocus()
            return
        manager.activate(owner)

    def _onTimeSeriesDockTopLevelChanged(self, floating, dock):
        if not floating or dock is None:
            return

        def _activate():
            with suppress(Exception):
                dock.raise_()
            self._setActiveTimeSeriesDock(dock)

        QTimer.singleShot(0, _activate)

    def runTimeSeriesSelectPointTool(self):
        self.myMapTools["TimeSeries"] = QGISRedSelectPointTool(
            self.timeSeriesButton,
            self,
            self.timeSeriesCallback,
            SelectPointType.Line,
            cursor=":/images/iconTimeSeries.svg",
            pass_modifiers=True
        )
        self.iface.mapCanvas().setMapTool(self.myMapTools["TimeSeries"])

    def _resultsEvolutionDock(self):
        return getattr(self, "ResultDockwidget", None)

    def runResultsEvolutionSelectPointTool(self):
        self.myMapTools["ResultsEvolution"] = QGISRedSelectPointTool(
            None, self, self.resultsEvolutionCallback, SelectPointType.Line,
            cursor=":/images/iconTimeSeries.svg",
        )
        self.iface.mapCanvas().setMapTool(self.myMapTools["ResultsEvolution"])

    def resultsEvolutionCallback(self, point):
        self.updateResultsEvolutionPlot(point)

    def _deactivateResultsEvolutionMapTool(self):
        tool = getattr(self, "myMapTools", {}).get("ResultsEvolution")
        if tool is not None and self.iface.mapCanvas().mapTool() is tool:
            self.iface.mapCanvas().unsetMapTool(tool)

    def _onResultsEvolutionPickRequested(self, layer_type):
        dock = self._resultsEvolutionDock()
        self._resultsEvolutionType = layer_type
        self._clearResultsEvolutionHighlight()
        self.runResultsEvolutionSelectPointTool()
        remembered = self._rememberedEvolutionElement(layer_type)
        if remembered:
            layer, feature = self._resolveEvolutionLayerFeature(remembered)
            if layer is not None and feature is not None:
                self._resultsEvolutionElement = remembered
                self._evolutionTankAltActive = None
                self._renderResultsEvolution(layer, feature, highlight=True)
                return
        self._resultsEvolutionElement = None
        if dock is not None:
            dock.clearEvolutionChart(layer_type)
            dock.setEvolutionTankToggle(False)

    def _onResultsEvolutionPickCancelled(self):
        self._resultsEvolutionType = None
        self._deactivateResultsEvolutionMapTool()
        self._clearResultsEvolutionHighlight()

    def _onResultsDockVisibilityForEvolution(self, visible):
        if not visible:
            self._deactivateResultsEvolutionMapTool()
            self._clearResultsEvolutionHighlight()
            return
        dock = self._resultsEvolutionDock()
        if dock is None:
            return
        active = dock._activeEvolutionLayerType()
        if active is None:
            return
        self._resultsEvolutionType = active
        self.runResultsEvolutionSelectPointTool()
        remembered = self._rememberedEvolutionElement(active)
        if remembered:
            layer, feature = self._resolveEvolutionLayerFeature(remembered)
            if layer is not None and feature is not None:
                self._resultsEvolutionElement = remembered
                self._renderResultsEvolution(layer, feature, highlight=True)

    def _onResultsEvolutionVariableChanged(self, category):
        remembered = getattr(self, "_resultsEvolutionElement", None)
        if not remembered or remembered.get("category") != category:
            return
        dock = self._resultsEvolutionDock()
        self._evolutionTankAltActive = None
        layer, feature = self._resolveEvolutionLayerFeature(remembered)
        if layer is None or feature is None:
            if dock is not None:
                dock.clearEvolutionChart(category)
                dock.setEvolutionTankToggle(False)
            return
        active = dock._activeEvolutionLayerType() if dock is not None else None
        self._renderResultsEvolution(layer, feature, highlight=(active == category))

    def _onResultsEvolutionTimeTextChanged(self, text):
        dock = self._resultsEvolutionDock()
        if dock is None:
            return
        try:
            hours = dock._elapsedTextToHours(text)
        except Exception:
            hours = None
        dock.setEvolutionCursorHours(hours)

    def _onResultsEvolutionTankToggle(self, kind):
        from ..ui.analysis.results_evolution_utils import evolution_prop_internal, tank_buttons_visibility
        dock = self._resultsEvolutionDock()
        remembered = getattr(self, "_resultsEvolutionElement", None)
        if dock is None or not remembered:
            return
        category = remembered.get("category") or ""
        layer_identifier = remembered.get("layer_identifier") or ""
        if category == "Node":
            field = dock._node_field_map.get(dock.cbNodes.currentText(), "")
        else:
            field = dock._link_field_map.get(dock.cbLinks.currentText(), "")
        base = evolution_prop_internal(category, field)
        show_volume, show_spill = tank_buttons_visibility(layer_identifier, base)
        current = getattr(self, "_evolutionTankAltActive", None)
        if show_volume:
            self._evolutionTankAltActive = None if current == "Volume" else "Volume"
        elif show_spill:
            self._evolutionTankAltActive = None if current == "TankSpill" else "TankSpill"
        else:
            return
        layer, feature = self._resolveEvolutionLayerFeature(remembered)
        if layer is None or feature is None:
            return
        self._renderResultsEvolution(layer, feature, highlight=True)

    def updateResultsEvolutionPlot(self, point):
        dock = self._resultsEvolutionDock()
        if dock is None:
            return
        layer_type = getattr(self, "_resultsEvolutionType", None) or dock._activeEvolutionLayerType()
        if layer_type is None:
            return

        tolerance = self.iface.mapCanvas().getCoordinateTransform().mapUnitsPerPixel() * 10
        rect = QgsRectangle(point.x() - tolerance, point.y() - tolerance, point.x() + tolerance, point.y() + tolerance)
        if layer_type == "Node":
            layers_to_check = [("qgisred_junctions", "Node"), ("qgisred_tanks", "Node"), ("qgisred_reservoirs", "Node")]
        else:
            layers_to_check = [("qgisred_pipes", "Link"), ("qgisred_valves", "Link"), ("qgisred_pumps", "Link")]

        found_feature = None
        found_layer = None
        category = ""
        for identifier, cat in layers_to_check:
            layer = None
            for lyr in QGISRedLayerUtils().getLayers():
                if lyr.customProperty("qgisred_identifier") == identifier:
                    layer = lyr
                    break
            if layer:
                for feature in layer.getFeatures(rect):
                    found_feature = feature
                    found_layer = layer
                    category = cat
                    break
            if found_feature:
                break

        if not found_feature:
            self.pushMessage(self.tr("No network element found at this location."), level=1)
            return

        element_id = str(found_feature.attribute(QGISRedFieldUtils().getIdFieldName(found_layer)))
        layer_identifier = found_layer.customProperty("qgisred_identifier") if found_layer else ""
        self._resultsEvolutionElement = {
            "category": category,
            "layer_identifier": layer_identifier,
            "element_id": element_id,
        }
        if not isinstance(getattr(self, "_resultsEvolutionElements", None), dict):
            self._resultsEvolutionElements = {}
        self._resultsEvolutionElements[category] = self._resultsEvolutionElement
        self._evolutionTankAltActive = None
        self._renderResultsEvolution(found_layer, found_feature, highlight=True)

    def _rememberedEvolutionElement(self, category):
        elements = getattr(self, "_resultsEvolutionElements", None)
        if not isinstance(elements, dict):
            return None
        return elements.get(category)

    def _resolveEvolutionLayerFeature(self, remembered):
        identifier = remembered.get("layer_identifier")
        element_id = remembered.get("element_id")
        layer = None
        for lyr in QGISRedLayerUtils().getLayers():
            if lyr.customProperty("qgisred_identifier") == identifier:
                layer = lyr
                break
        if layer is None:
            return None, None
        idField = QGISRedFieldUtils().getIdFieldName(layer)
        for feature in layer.getFeatures():
            if str(feature.attribute(idField)) == element_id:
                return layer, feature
        return None, None

    def _renderResultsEvolution(self, layer, feature, highlight=True):
        dock = self._resultsEvolutionDock()
        remembered = getattr(self, "_resultsEvolutionElement", None) or {}
        category = remembered.get("category") or ""
        layer_identifier = remembered.get("layer_identifier") or ""
        element_id = remembered.get("element_id") or ""
        if dock is None or not category:
            return
        override = getattr(self, "_evolutionTankAltActive", None)
        built = self._buildResultsEvolutionSeries(category, layer_identifier, element_id, prop_internal_override=override)
        if built is None:
            dock.clearEvolutionChart(category)
        else:
            dock.setEvolutionSeries(category, **built)
        if highlight:
            self._setResultsEvolutionHighlight(layer, feature)
        self._evaluateEvolutionTankButtons()
        self._pushResultsEvolutionCursorFromDock()

    def _elementTypeLabel(self, layer_identifier, category):
        type_mapping = {
            "qgisred_junctions": self.tr("Junction"),
            "qgisred_tanks": self.tr("Tank"),
            "qgisred_reservoirs": self.tr("Reservoir"),
            "qgisred_pipes": self.tr("Pipe"),
            "qgisred_valves": self.tr("Valve"),
            "qgisred_pumps": self.tr("Pump"),
            "Node": self.tr("Node"),
            "Link": self.tr("Link"),
        }
        return type_mapping.get(layer_identifier) or type_mapping.get(category, category)

    def _evolutionElementLabel(self, category, layer_identifier, element_id):
        return f"{self._elementTypeLabel(layer_identifier, category)} {element_id}"

    def _buildResultsEvolutionSeries(self, category, layer_identifier, element_id, prop_internal_override=None):
        from ..ui.analysis.results_evolution_utils import evolution_prop_internal, map_status_series
        dock = self._resultsEvolutionDock()
        if dock is None or not element_id:
            return None
        source = self._getTimeSeriesSource()
        if not source:
            return None
        x = [t / 3600.0 for t in source["times"]]

        if prop_internal_override == "Volume":
            prop_internal = "Volume"
            prop_display = dock.lbl_tank_volume
        elif prop_internal_override == "TankSpill":
            prop_internal = "TankSpill"
            prop_display = dock.lbl_tank_overflow
        elif category == "Node":
            prop_display = dock.cbNodes.currentText()
            prop_internal = evolution_prop_internal(category, dock._node_field_map.get(prop_display, ""))
        else:
            prop_display = dock.cbLinks.currentText()
            prop_internal = evolution_prop_internal(category, dock._link_field_map.get(prop_display, ""))
        if not prop_internal:
            return None

        y = self._getSeriesValuesForSource(source, category, element_id, prop_internal)
        if not y:
            return None

        is_stepped = False
        y_categorical_labels = None
        if prop_internal == "Status":
            y = map_status_series(y)
            is_stepped = True
            y_categorical_labels = [self.tr("Closed"), self.tr("Active"), self.tr("Open")]

        fieldUtils = QGISRedFieldUtils()
        if prop_internal == "Volume":
            unit_abbr = fieldUtils.getUnitAbbreviation(normalize_element("Nodes"), "Volume")
        elif prop_internal == "TankSpill":
            unit_abbr = fieldUtils.getUnitAbbreviation(normalize_element("Node"), "Demand")
        else:
            unit_abbr = fieldUtils.getUnitAbbreviation(normalize_element(category), prop_internal)
        y_label = f"{prop_display} ({unit_abbr})" if unit_abbr else prop_display
        title = f"{self._evolutionElementLabel(category, layer_identifier, element_id)}: {prop_display}"
        x_label = "{} (h)".format(self.tr("Time"))
        return dict(
            x_hours=x, y_values=y, title=title, x_label=x_label, y_label=y_label,
            is_stepped=is_stepped, y_categorical_labels=y_categorical_labels,
        )

    def _evaluateEvolutionTankButtons(self):
        from ..ui.analysis.results_evolution_utils import evolution_prop_internal, tank_buttons_visibility
        dock = self._resultsEvolutionDock()
        remembered = getattr(self, "_resultsEvolutionElement", None)
        if dock is None:
            return
        if not remembered:
            dock.setEvolutionTankToggle(False)
            return
        category = remembered.get("category") or ""
        layer_identifier = remembered.get("layer_identifier") or ""
        if category == "Node":
            field = dock._node_field_map.get(dock.cbNodes.currentText(), "")
        else:
            field = dock._link_field_map.get(dock.cbLinks.currentText(), "")
        base = evolution_prop_internal(category, field)
        show_volume, show_spill = tank_buttons_visibility(layer_identifier, base)
        alt = getattr(self, "_evolutionTankAltActive", None)
        if show_volume:
            if alt == "Volume":
                dock.setEvolutionTankToggle(True, dock.lbl_pressure, dock.lbl_pressure)
            else:
                dock.setEvolutionTankToggle(True, dock.lbl_tank_volume, dock.tr("Show stored volume instead"))
        elif show_spill:
            if alt == "TankSpill":
                dock.setEvolutionTankToggle(True, dock.lbl_demand, dock.lbl_demand)
            else:
                dock.setEvolutionTankToggle(True, dock.tr("Overflow"), dock.tr("Show overflow flow instead"))
        else:
            dock.setEvolutionTankToggle(False)

    def _pushResultsEvolutionCursorFromDock(self):
        dock = self._resultsEvolutionDock()
        if dock is None:
            return
        try:
            idx = dock.cbTimes.currentIndex()
            labels = getattr(dock, "TimeLabels", []) or []
            text = labels[idx] if 0 <= idx < len(labels) else ""
            hours = dock._elapsedTextToHours(text)
        except Exception:
            hours = None
        dock.setEvolutionCursorHours(hours)

    def _setResultsEvolutionHighlight(self, layer, feature):
        self._clearResultsEvolutionHighlight()
        if layer is None or feature is None:
            return
        try:
            highlight = QgsHighlight(self.iface.mapCanvas(), feature.geometry(), layer)
            highlight.setColor(QColor(255, 0, 0))
            highlight.setWidth(7)
            highlight.show()
            self._resultsEvolutionHighlight = highlight
        except Exception:
            self._resultsEvolutionHighlight = None

    def _clearResultsEvolutionHighlight(self):
        highlight = getattr(self, "_resultsEvolutionHighlight", None)
        self._resultsEvolutionHighlight = None
        if highlight is None:
            return
        canvas = None
        scene = None
        try:
            canvas = self.iface.mapCanvas()
            scene = canvas.scene() if canvas is not None else None
        except Exception:
            scene = None
        with suppress(Exception):
            highlight.hide()
        if scene is not None:
            with suppress(Exception):
                scene.removeItem(highlight)
        if canvas is not None:
            with suppress(Exception):
                canvas.refresh()

    def _resetResultsEvolutionMapState(self):
        self._resultsEvolutionType = None
        self._resultsEvolutionElement = None
        self._resultsEvolutionElements = {}
        self._evolutionTankAltActive = None
        with suppress(Exception):
            self._deactivateResultsEvolutionMapTool()
        with suppress(Exception):
            self._clearResultsEvolutionHighlight()

    def _onTimeSeriesGlobalSystemVariable(self, variable_key: str, dock=None):
        if dock is None:
            dock = self._resolveTimeSeriesDock()
        self._addTimeSeriesGlobalVariable(str(variable_key or "").strip(), dock=dock)

    def _addTimeSeriesGlobalVariable(self, variable_key: str, dock=None):
        dock = dock if dock is not None else self.activeTimeSeriesDock
        if not variable_key or dock is None:
            return

        from ..ui.analysis.timeseries_globals import (
            GLOBAL_SYSTEM_VARIABLE_KEYS,
            get_global_timeseries,
            global_series_y_display_decimals,
            global_variable_display_label,
            global_variable_legend_label,
            global_variable_rgb,
        )

        if variable_key not in GLOBAL_SYSTEM_VARIABLE_KEYS:
            return

        prop_internal = variable_key
        prop_display = global_variable_display_label(variable_key)
        y_label_with_unit = global_variable_legend_label(variable_key)

        palette = [
            QColor(0, 120, 215), QColor(220, 57, 18), QColor(16, 150, 24),
            QColor(153, 0, 153), QColor(0, 153, 198), QColor(255, 153, 0),
            QColor(60, 180, 75), QColor(145, 30, 180)
        ]
        element_id = variable_key
        layer_identifier = "global"
        category = "Global"

        existing_idx = None
        for i, it in enumerate(dock.selection):
            if (
                it.get("category") == category
                and it.get("element_id") == element_id
                and it.get("prop_internal") == prop_internal
            ):
                existing_idx = i
                break

        if existing_idx is not None:
            self.pushMessage(
                self.tr("This system variable is already on the chart."),
                level=0,
                duration=3,
            )
            return

        rgb = global_variable_rgb(variable_key)
        if rgb is not None:
            existing_color = QColor(*rgb)
        else:
            try:
                existing_color = palette[len(dock.selection) % len(palette)]
            except Exception:
                existing_color = QColor(0, 120, 215)

        dock.selection.append({
            "layer": None,
            "layer_identifier": layer_identifier,
            "feature": None,
            "feature_id": None,
            "category": category,
            "element_id": element_id,
            "color": existing_color,
            "prop_internal": prop_internal,
            "prop_display": prop_display,
            "y_label_with_unit": y_label_with_unit,
            "y_display_decimals": global_series_y_display_decimals(variable_key),
            "is_stepped": False,
            "y_categorical_labels": None,
        })

        source = self._getTimeSeriesSource()
        if not source:
            self.pushMessage(self.tr("Results file not found. Please run the model."), level=1)
            dock.selection.pop()
            return
        if not get_global_timeseries(source, variable_key):
            self.pushMessage(self.tr("Could not read the selected system variable."), level=1)
            dock.selection.pop()
            return

        self._renderTimeSeriesSelection(dock)

    def _anyTimeSeriesDockVisible(self):
        for dock in (getattr(self, "timeSeriesDocks", None) or []):
            with suppress(Exception):
                if dock.isVisible():
                    return True
        return False

    def _isDockShowingContent(self, dock):
        try:
            return dock is not None and dock.isVisible() and not dock.visibleRegion().isEmpty()
        except Exception:
            return False

    def _firstVisibleTimeSeriesDock(self, exclude=None):
        for dock in (getattr(self, "timeSeriesDocks", None) or []):
            if dock is exclude:
                continue
            if self._isDockShowingContent(dock):
                return dock
        return None

    def _currentVisibleTimeSeriesDock(self):
        active = self.activeTimeSeriesDock
        if self._isDockShowingContent(active):
            return active
        return self._firstVisibleTimeSeriesDock() or active

    def _onTimeSeriesDockDestroyed(self, obj=None):
        docks = list(getattr(self, "timeSeriesDocks", None) or [])
        remaining = [d for d in docks if d is not obj]
        self.timeSeriesDocks = remaining
        active = getattr(self, "_activeTimeSeriesDock", None)
        active_alive = any(d is active for d in remaining)
        if active is obj or not active_alive:
            self._activeTimeSeriesDock = remaining[-1] if remaining else None
        new_active = self.activeTimeSeriesDock
        if new_active is not None:
            self._applyTimeSeriesMapStateForDock(new_active)
        else:
            with suppress(Exception):
                self.timeSeriesButton.setChecked(False)
        self._restyleTimeSeriesDocks()

    def _timeSeriesDockHasContent(self, dock):
        try:
            if dock._plotHasCurves():
                return True
        except Exception:
            if getattr(dock, "selection", None):
                return True
        return bool(str(getattr(dock, "_chartComment", "") or "").strip())

    def _askChartCloseChoice(self, dock):
        from qgis.PyQt.QtWidgets import QMessageBox
        box = QMessageBox(self.iface.mainWindow())
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(dock.windowTitle())
        box.setText(self.tr("Do you want to keep this chart to reopen it later, or delete it permanently?"))
        keepButton = box.addButton(self.tr("Keep"), QMessageBox.ButtonRole.AcceptRole)
        deleteButton = box.addButton(self.tr("Delete"), QMessageBox.ButtonRole.DestructiveRole)
        cancelButton = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(keepButton)
        box.setEscapeButton(cancelButton)
        box.exec()
        clicked = box.clickedButton()
        if clicked is keepButton:
            return "keep"
        if clicked is deleteButton:
            return "delete"
        return "cancel"

    def _onTimeSeriesDockCloseRequested(self, dock):
        if not self._timeSeriesDockHasContent(dock):
            self._deleteTimeSeriesDock(dock)
            return True
        choice = self._askChartCloseChoice(dock)
        if choice == "cancel":
            return False
        if choice == "delete":
            self._deleteTimeSeriesDock(dock)
        return True

    def _deleteTimeSeriesDock(self, dock):
        with suppress(Exception):
            dock.visibilityChanged.disconnect(self.timeSeriesDockVisibilityChanged)
        with suppress(Exception):
            dock.destroyed.disconnect(self._onTimeSeriesDockDestroyed)
        dock.closeHandler = None
        with suppress(Exception):
            self._clearTimeSeriesHighlight(dock)
        with suppress(Exception):
            dock.disconnectResultsDock()
        self.timeSeriesDocks = [d for d in (getattr(self, "timeSeriesDocks", None) or []) if d is not dock]
        if getattr(self, "_activeTimeSeriesDock", None) is dock:
            self._activeTimeSeriesDock = None
            next_active = self._firstVisibleTimeSeriesDock()
            if next_active is not None:
                self._setActiveTimeSeriesDock(next_active)
        if not self.timeSeriesDocks:
            self._timeSeriesDockCounter = 0
        self._restyleTimeSeriesDocks()
        self._releaseTimeSeriesToolIfNoDockVisible()
        with suppress(Exception):
            self.iface.removeDockWidget(dock)
        with suppress(Exception):
            dock.deleteLater()

    def _releaseTimeSeriesToolIfNoDockVisible(self):
        if self._anyTimeSeriesDockVisible():
            return
        self.timeSeriesButton.setChecked(False)
        if (
            "TimeSeries" in self.myMapTools
            and self.iface.mapCanvas().mapTool() == self.myMapTools.get("TimeSeries")
        ):
            self.iface.mapCanvas().unsetMapTool(self.myMapTools["TimeSeries"])

    def _onTimeSeriesClearAllRequested(self, dock=None):
        """Clear all curves and return the dock to its initial empty state."""
        if dock is None:
            dock = self._resolveTimeSeriesDock()
        try:
            has_curves = bool(dock is not None and dock._plotHasCurves())
        except Exception:
            has_curves = bool(getattr(dock, "selection", None))
        if not has_curves:
            return

        if not self._confirmTimeSeriesClearSelection():
            return

        from ..ui.analysis.timeseries_actions import clear_all_timeseries
        clear_all_timeseries(self, dock)

    def _confirmTimeSeriesClearSelection(self):
        from qgis.PyQt.QtWidgets import QMessageBox
        reply = QMessageBox.question(
            None,
            self.tr("Clear selection"),
            self.tr("All selected curves will be lost. Continue?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def timeSeriesDockVisibilityChanged(self, visible):
        dock = self._resolveTimeSeriesDock()
        if dock is None:
            return

        def _apply_visibility_state():
            really_visible = False
            try:
                really_visible = bool(dock.isVisible())
            except Exception:
                really_visible = False
            if not really_visible:
                self._clearTimeSeriesHighlight(dock)
                if dock is self.activeTimeSeriesDock:
                    next_active = self._firstVisibleTimeSeriesDock(exclude=dock)
                    if next_active is not None:
                        self._setActiveTimeSeriesDock(next_active)
                    else:
                        self._activeTimeSeriesDock = None
                        self._restyleTimeSeriesDocks()
                self._releaseTimeSeriesToolIfNoDockVisible()
            elif not getattr(self, "_timeSeriesFocusCeded", False):
                # Only redraw while the charts still own the canvas. Qt reports
                # a panel dropping to the back of the pile as "not visible" even
                # when it stays on screen next to the other one, and answering
                # that with a redraw would snatch the canvas back from whoever
                # the user just turned to.
                self._setActiveTimeSeriesDock(dock)
                self._restoreTimeSeriesState()

        if visible:
            _apply_visibility_state()
        else:
            QTimer.singleShot(0, _apply_visibility_state)

    def _restoreTimeSeriesState(self):
        selection = getattr(self, "timeSeriesSelection", [])
        if not selection:
            return
        self._syncTimeSeriesHighlights()
        self._renderTimeSeriesSelection()

    def _clearTimeSeriesHighlight(self, dock=None):
        dock = dock if dock is not None else self.activeTimeSeriesDock
        highlights = getattr(dock, "highlights", None) if dock is not None else None
        canvas = None
        scene = None
        try:
            canvas = self.iface.mapCanvas()
            scene = canvas.scene() if canvas is not None else None
        except Exception:
            scene = None
        if isinstance(highlights, dict):
            for _k, h in list(highlights.items()):
                with suppress(Exception):
                    h.hide()
                if scene is not None and h is not None:
                    with suppress(Exception):
                        if h.scene() is scene:
                            scene.removeItem(h)
            highlights.clear()
        if dock is not None:
            dock.highlights = {}
            dock.highlight = None
        if canvas is not None:
            with suppress(Exception):
                canvas.refresh()

    def _setTimeSeriesHighlight(self, layer, feature, color=None, width=5, dock=None):
        dock = dock if dock is not None else self.activeTimeSeriesDock
        if layer is None or feature is None or dock is None:
            return
        try:
            if not isinstance(getattr(dock, "highlights", None), dict):
                dock.highlights = {}
            highlight = QgsHighlight(self.iface.mapCanvas(), feature.geometry(), layer)
            highlight.setColor(color if isinstance(color, QColor) else QColor("blue"))
            highlight.setWidth(int(width) if width else 5)
            highlight.show()
            key = (layer.id(), str(feature.attribute(QGISRedFieldUtils().getIdFieldName(layer))))
            old = dock.highlights.get(key)
            if old is not None:
                with suppress(Exception):
                    old.hide()
            dock.highlights[key] = highlight
            dock.highlight = highlight
        except Exception:
            dock.highlight = None

    def _syncTimeSeriesHighlights(self, last_clicked_layer=None, last_clicked_feature=None, dock=None):
        dock = dock if dock is not None else self.activeTimeSeriesDock
        if dock is None:
            return
        self._clearTimeSeriesHighlight(dock)
        if dock is not self.activeTimeSeriesDock:
            return
        selection = getattr(dock, "selection", None) or []
        if not selection:
            return

        for idx, it in enumerate(selection):
            layer = it.get("layer")
            feat = it.get("feature")
            if layer is None or feat is None:
                continue
            is_last = (layer is last_clicked_layer) and (feat is last_clicked_feature)
            color = it.get("color") if isinstance(it.get("color"), QColor) else QColor(0, 120, 215)
            width = 7 if is_last else 5
            self._setTimeSeriesHighlight(layer, feat, color=color, width=width, dock=dock)

    def _onTimeSeriesSeriesEmphasisChanged(self, payload: dict, dock=None):
        """Sync legend emphasis (highlight/mute) to map highlights."""
        if dock is None:
            dock = self._resolveTimeSeriesDock()
        if dock is None or dock is not self.activeTimeSeriesDock:
            return
        try:
            highlighted = set((payload or {}).get("highlighted") or [])
            muted = set((payload or {}).get("muted") or [])
        except Exception:
            highlighted = set()
            muted = set()

        selection = getattr(dock, "selection", None) or []
        if not selection:
            return

        # Map series_key -> selection item, using the same key format as the plot.
        key_to_item = {}
        for it in selection:
            li = it.get("layer_identifier") or ""
            eid = it.get("element_id") or ""
            cat = it.get("category") or ""
            prop = it.get("prop_internal") or ""
            k = f"{cat}:{li}:{prop}:{eid}"
            key_to_item[k] = it

        # If legend says nothing is highlighted/muted, revert to default highlight behavior.
        if not highlighted and not muted:
            try:
                self._syncTimeSeriesHighlights(dock.lastLayer, dock.lastFeature, dock=dock)
            except Exception:
                self._syncTimeSeriesHighlights(dock=dock)
            return

        self._clearTimeSeriesHighlight(dock)

        for k, it in key_to_item.items():
            layer = it.get("layer")
            feat = it.get("feature")
            if layer is None or feat is None:
                continue

            base_color = it.get("color") if isinstance(it.get("color"), QColor) else QColor(0, 120, 215)
            c = QColor(base_color)
            width = 5

            if k in highlighted:
                c.setAlpha(255)
                width = 8
            elif k in muted:
                c.setAlpha(60)
                width = 3
            else:
                c.setAlpha(180)
                width = 5

            self._setTimeSeriesHighlight(layer, feat, color=c, width=width, dock=dock)

    def timeSeriesCallback(self, point, modifiers=None, mouse_button=None):
        self.updateTimeSeriesPlot(point, modifiers, mouse_button)

    def _timeSeriesIsAdditive(self, modifiers):
        try:
            if modifiers is None:
                return False
            return bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        except Exception:
            return False

    def _timeSeriesResetSelection(self, dock=None):
        dock = dock if dock is not None else self.activeTimeSeriesDock
        if dock is None:
            return
        dock.selection = []
        dock.selectionKey = None

    def _timeSeriesMapSelectionItems(self, dock=None):
        dock = dock if dock is not None else self.activeTimeSeriesDock
        return [
            it for it in (getattr(dock, "selection", None) or [])
            if it.get("category") != "Global"
        ]

    def _timeSeriesResetMapSelection(self, dock=None):
        """Remove map-picked curves but keep system global variables."""
        dock = dock if dock is not None else self.activeTimeSeriesDock
        if dock is None:
            return
        dock.selection = [
            it for it in (getattr(dock, "selection", None) or [])
            if it.get("category") == "Global"
        ]
        dock.selectionKey = None

    def _timeSeriesMagnitudeChoices(self, category, dock, layer_identifier=""):
        if dock is None:
            return []
        try:
            from ..ui.analysis.timeseries_actions import magnitude_choices
            return magnitude_choices(dock, category, is_tank=(layer_identifier == "qgisred_tanks"))
        except Exception:
            return []

    def _timeSeriesPickMagnitudeFromMenu(self, category, dock, layer_identifier=""):
        try:
            from qgis.PyQt.QtWidgets import QMenu
            from qgis.PyQt.QtGui import QCursor
        except Exception:
            return None

        choices = self._timeSeriesMagnitudeChoices(category, dock, layer_identifier)
        if not choices:
            return None

        menu = QMenu()
        menu.setTitle(self.tr("Magnitude"))
        actions = []
        for label in choices:
            actions.append(menu.addAction(label))

        selected = menu.exec(QCursor.pos())
        if selected is None:
            return None
        try:
            return str(selected.text())
        except Exception:
            return None

    def _timeSeriesNoVariableSelected(self, category):
        dock = getattr(self, "ResultDockwidget", None)
        if dock is None:
            return False
        combo = dock.cbNodes if category == "Node" else dock.cbLinks
        return combo.currentText() == dock.lbl_none

    def updateTimeSeriesPlot(self, point, modifiers=None, mouse_button=None):
        target = self._currentVisibleTimeSeriesDock()
        if target is None:
            return
        if target is not self.activeTimeSeriesDock:
            self._setActiveTimeSeriesDock(target)
        with suppress(Exception):
            if modifiers is not None and bool(modifiers & Qt.KeyboardModifier.ControlModifier):
                return
        add_mode = self._timeSeriesIsAdditive(modifiers)
        try:
            is_shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier) if modifiers is not None else False
        except Exception:
            is_shift = False
        if not hasattr(self, "timeSeriesSelection"):
            self.timeSeriesSelection = []
        if not hasattr(self, "_timeSeriesSelectionKey"):
            self._timeSeriesSelectionKey = None

        tolerance = self.iface.mapCanvas().getCoordinateTransform().mapUnitsPerPixel() * 10
        rect = QgsRectangle(point.x() - tolerance, point.y() - tolerance, point.x() + tolerance, point.y() + tolerance)

        found_feature = None
        category = ""

        layers_to_check = [
            ("qgisred_junctions", "Node"), ("qgisred_tanks", "Node"), ("qgisred_reservoirs", "Node"),
            ("qgisred_pipes", "Link"), ("qgisred_valves", "Link"), ("qgisred_pumps", "Link")
        ]

        for identifier, cat in layers_to_check:
            layer = None
            for lyr in QGISRedLayerUtils().getLayers():
                if lyr.customProperty("qgisred_identifier") == identifier:
                    layer = lyr
                    break

            if layer:
                for feature in layer.getFeatures(rect):
                    found_feature = feature
                    category = cat
                    break
            if found_feature:
                break

        if not found_feature:
            self.pushMessage(self.tr("No network element found at this location."), level=1)
            return

        if mouse_button != Qt.MouseButton.RightButton and self._timeSeriesNoVariableSelected(category):
            self.pushMessage(self.tr("No variable selected in the Results panel."), level=1)
            return

        if not add_mode:
            if len(self._timeSeriesMapSelectionItems()) > 1:
                if not self._confirmTimeSeriesClearSelection():
                    return
            self._timeSeriesResetMapSelection()

        try:
            fid = found_feature.id()
        except Exception:
            fid = None
        element_id = str(found_feature.attribute(QGISRedFieldUtils().getIdFieldName(layer)))
        layer_identifier = layer.customProperty("qgisred_identifier") if layer else ""

        prop_internal = ""
        prop_display = ""
        is_stepped = False
        y_categorical_labels = None
        y_label_with_unit = ""
        try:
            dock = self.ResultDockwidget if (hasattr(self, 'ResultDockwidget') and self.ResultDockwidget) else None
        except Exception:
            dock = None

        is_right_click = False
        try:
            is_right_click = (mouse_button == Qt.MouseButton.RightButton)
        except Exception:
            is_right_click = False

        if category == "Node":
            if is_right_click:
                picked = self._timeSeriesPickMagnitudeFromMenu(category, dock, layer_identifier)
                if not picked:
                    return
                prop_display = picked
            else:
                prop_display = dock.cbNodes.currentText() if dock else self.tr("Pressure")
            from ..ui.analysis.timeseries_actions import node_magnitude_field_map
            node_map = node_magnitude_field_map(dock, is_tank=(layer_identifier == "qgisred_tanks")) if dock else {}
            prop_internal = node_map.get(prop_display, "Pressure")
        else:
            if is_right_click:
                picked = self._timeSeriesPickMagnitudeFromMenu(category, dock, layer_identifier)
                if not picked:
                    return
                prop_display = picked
            else:
                prop_display = dock.cbLinks.currentText() if dock else self.tr("Flow")
            link_map = {dock.lbl_flow: "Flow", dock.lbl_velocity: "Velocity", dock.lbl_headloss: "HeadLoss", dock.lbl_unit_headloss: "UnitHdLoss", dock.lbl_friction_factor: "FricFactor", dock.lbl_status: "Status", dock.lbl_reaction_rate: "ReactRate", dock.lbl_quality: "Quality", dock.lbl_signed_flow: "Flow", dock.lbl_unsigned_flow: "Flow"} if dock else {}
            prop_internal = link_map.get(prop_display, "Flow")
            if prop_internal == "Status":
                is_stepped = True
                y_categorical_labels = [self.tr("Closed"), self.tr("Active"), self.tr("Open")]

        fieldUtils = QGISRedFieldUtils()
        y_display_decimals = None
        if category == "Node" and prop_internal == "Volume":
            # Stored volume: project display volume units & decimals (Nodes.Volume).
            unit_abbr = fieldUtils.getUnitAbbreviation(normalize_element("Nodes"), "Volume")
            y_display_decimals = fieldUtils.getDecimals(normalize_element("Nodes"), "Volume")
        elif category == "Node" and prop_internal == "TankSpill":
            # Overflow flow: same units & decimals as node demand (a flow).
            unit_abbr = fieldUtils.getUnitAbbreviation(normalize_element("Node"), "Demand")
            y_display_decimals = fieldUtils.getDecimals(normalize_element("Node"), "Demand")
        else:
            unit_abbr = fieldUtils.getUnitAbbreviation(normalize_element(category), prop_internal)
        if unit_abbr:
            y_label_with_unit = f"{prop_display} ({unit_abbr})"
        else:
            y_label_with_unit = prop_display

        palette = [
            QColor(0, 120, 215), QColor(220, 57, 18), QColor(16, 150, 24),
            QColor(153, 0, 153), QColor(0, 153, 198), QColor(255, 153, 0),
            QColor(60, 180, 75), QColor(145, 30, 180)
        ]
        existing_color = None
        for it in self.timeSeriesSelection:
            if (
                it.get("layer_identifier") == layer_identifier
                and it.get("element_id") == element_id
                and it.get("category") == category
                and it.get("prop_internal") == prop_internal
            ):
                existing_color = it.get("color")
                break
        if existing_color is None:
            try:
                existing_color = palette[len(self.timeSeriesSelection) % len(palette)]
            except Exception:
                existing_color = QColor(0, 120, 215)
        sel_item = {
            "layer": layer,
            "layer_identifier": layer_identifier,
            "feature": found_feature,
            "feature_id": fid,
            "category": category,
            "element_id": element_id,
            "color": existing_color,
            "prop_internal": prop_internal,
            "prop_display": prop_display,
            "y_label_with_unit": y_label_with_unit,
            "is_stepped": bool(is_stepped),
            "y_categorical_labels": y_categorical_labels,
        }
        if y_display_decimals is not None:
            sel_item["y_display_decimals"] = y_display_decimals

        existing_idx = None
        for i, it in enumerate(self.timeSeriesSelection):
            if (
                it.get("layer_identifier") == layer_identifier
                and it.get("element_id") == element_id
                and it.get("category") == category
                and it.get("prop_internal") == prop_internal
            ):
                existing_idx = i
                break

        if is_shift and existing_idx is not None:
            with suppress(Exception):
                self.timeSeriesSelection.pop(existing_idx)
            if not self.timeSeriesSelection:
                self._timeSeriesResetSelection()
                self._clearTimeSeriesHighlight()
                with suppress(Exception):
                    self.timeSeriesDock.updatePlotSeries([], "", "", "")
                return

            self._syncTimeSeriesHighlights(self.lastTimeSeriesLayer, self.lastTimeSeriesFeature)
            self._renderTimeSeriesSelection()
            return

        if existing_idx is None:
            self.timeSeriesSelection.append(sel_item)

        self.lastTimeSeriesFeature = found_feature
        self.lastTimeSeriesCategory = category
        self.lastTimeSeriesLayer = layer
        self._syncTimeSeriesHighlights(layer, found_feature)

        self._renderTimeSeriesSelection()

    def _renderTimeSeriesSelection(self, dock=None):
        dock = dock if dock is not None else self.activeTimeSeriesDock
        if dock is None:
            return
        if not dock.selection:
            return

        source = self._getTimeSeriesSource()
        if not source:
            self.pushMessage(self.tr("Results file not found. Please run the model."), level=1)
            return

        x_data = [t / 3600.0 for t in source["times"]]

        from ..ui.analysis.timeseries_globals import (
            get_global_timeseries,
            global_axis_group_label,
            global_variable_legend_label,
        )

        series = []
        for idx, it in enumerate(dock.selection):
            element_id = it.get("element_id")
            layer = it.get("layer")
            category = it.get("category") or ""
            prop_internal = it.get("prop_internal") or ""
            prop_display = it.get("prop_display") or ""
            y_label_with_unit = it.get("y_label_with_unit") or prop_display
            is_stepped = bool(it.get("is_stepped", False))
            y_categorical_labels = it.get("y_categorical_labels")
            layer_identifier = it.get("layer_identifier") or ""
            if category == "Global":
                y_data = get_global_timeseries(source, prop_internal)
                element_id = it.get("element_id") or prop_internal
            else:
                if not element_id:
                    continue
                y_data = self._getSeriesValuesForSource(source, category, element_id, prop_internal)
            if not y_data:
                continue

            if prop_internal == "Status":
                mapped_data = []
                for status in y_data:
                    status_upper = str(status).upper()
                    if "CLOSED" in status_upper:
                        mapped_data.append(0)
                    elif "ACTIVE" in status_upper:
                        mapped_data.append(1)
                    elif "OPEN" in status_upper:
                        mapped_data.append(2)
                    else:
                        mapped_data.append(0)
                y_data = mapped_data

            label = f"{element_id}"
            legend_type = category
            element_type = ""
            if category == "Global":
                label = (
                    it.get("legend_label")
                    or it.get("y_label_with_unit")
                    or global_variable_legend_label(prop_internal)
                )
                legend_type = "global"
            elif layer:
                identifier = layer.customProperty("qgisred_identifier")
                element_type = self._elementTypeLabel(identifier, category)
                label = f"{element_type} {element_id}"
                legend_type = identifier or category
            else:
                element_type = self._elementTypeLabel("", category)

            series_entry = {
                "x": x_data,
                "y": y_data,
                "label": (it.get("legend_label") or label),
                "color": it.get("color") if isinstance(it.get("color"), QColor) else QColor(0, 120, 215),
                "is_stepped": bool(is_stepped),
                "y_categorical_labels": y_categorical_labels,
                "legend_type": legend_type,
                "element_type": element_type,
                "series_key": f"{category}:{layer_identifier}:{prop_internal}:{element_id}",
                "magnitude": (
                    global_axis_group_label()
                    if category == "Global"
                    else (y_label_with_unit or prop_display)
                ),
                "y_label_with_unit": y_label_with_unit,
                "line_style": it.get("line_style") or "solid",
                "line_width": it.get("line_width") or 2.0,
                "show_markers": bool(it.get("show_markers", False)),
                "marker_symbol": it.get("marker_symbol") or "circle",
                "marker_size": it.get("marker_size") or 6,
                "marker_color": it.get("marker_color") or it.get("color") or QColor(0, 120, 215),
                "marker_hollow": bool(it.get("marker_hollow", True)),
                "show_point_values": bool(it.get("show_point_values", False)),
                "visible": bool(it.get("visible", True)),
                "muted": bool(it.get("muted", False)),
                "highlighted": bool(it.get("highlighted", False)),
                "emphasis_mode": it.get("emphasis_mode") or "normal",
                "legend_font_family": it.get("legend_font_family") or "",
                "legend_font_size": it.get("legend_font_size") or 8,
                "y_axis": it.get("y_axis") or "",
            }
            display_decimals = it.get("y_display_decimals")
            if display_decimals is not None:
                series_entry["y_display_decimals"] = display_decimals
            series.append(series_entry)

        if not series:
            return

        translated_time = self.tr("Time")
        dock.updatePlotSeries(series, "", f"{translated_time} (h)", self.tr("Value"))
        self._updateTimeSeriesFieldData(dock, source)

    def _onTimeSeriesSeriesReordered(self, order_keys, dock=None):
        try:
            if dock is None:
                dock = self._resolveTimeSeriesDock()
            if not order_keys or dock is None or not dock.selection:
                return
            key_to_item = {}
            for it in dock.selection:
                li = it.get("layer_identifier") or ""
                eid = it.get("element_id") or ""
                cat = it.get("category") or ""
                prop = it.get("prop_internal") or ""
                key_to_item[f"{cat}:{li}:{prop}:{eid}"] = it
            new_sel = []
            for k in order_keys:
                if k in key_to_item:
                    new_sel.append(key_to_item[k])
            for it in dock.selection:
                li = it.get("layer_identifier") or ""
                eid = it.get("element_id") or ""
                cat = it.get("category") or ""
                prop = it.get("prop_internal") or ""
                k = f"{cat}:{li}:{prop}:{eid}"
                if k not in order_keys:
                    new_sel.append(it)
            dock.selection = new_sel
            self._renderTimeSeriesSelection(dock)
            with suppress(Exception):
                self._syncTimeSeriesHighlights(dock.lastLayer, dock.lastFeature, dock=dock)
        except Exception:
            return

    def _onTimeSeriesCurveSettingsChanged(self, settings, dock=None):
        try:
            if dock is None:
                dock = self._resolveTimeSeriesDock()
            if not settings or dock is None or not dock.selection:
                return

            key_to_item = {}
            for it in dock.selection:
                li = it.get("layer_identifier") or ""
                eid = it.get("element_id") or ""
                cat = it.get("category") or ""
                prop = it.get("prop_internal") or ""
                key_to_item[f"{cat}:{li}:{prop}:{eid}"] = it

            for cfg in settings or []:
                k = str((cfg or {}).get("series_key") or "")
                it = key_to_item.get(k)
                if it is None:
                    continue
                label = str((cfg or {}).get("label") or "").strip()
                if label:
                    it["legend_label"] = label
                color = (cfg or {}).get("color")
                qc = QColor(color)
                if qc.isValid():
                    it["color"] = qc
                it["line_style"] = (cfg or {}).get("line_style") or "solid"
                it["line_width"] = (cfg or {}).get("line_width") or 2.0
                it["show_markers"] = bool((cfg or {}).get("show_markers", False))
                it["marker_symbol"] = (cfg or {}).get("marker_symbol") or "circle"
                it["marker_size"] = (cfg or {}).get("marker_size") or 6
                marker_color = (cfg or {}).get("marker_color")
                marker_qc = QColor(marker_color)
                if marker_qc.isValid():
                    it["marker_color"] = marker_qc
                it["marker_hollow"] = bool((cfg or {}).get("marker_hollow", True))
                it["show_point_values"] = bool((cfg or {}).get("show_point_values", False))
                it["visible"] = bool((cfg or {}).get("visible", True))
                it["muted"] = bool((cfg or {}).get("muted", False))
                it["highlighted"] = bool((cfg or {}).get("highlighted", False))
                it["emphasis_mode"] = (cfg or {}).get("emphasis_mode") or "normal"
                it["legend_font_family"] = (cfg or {}).get("legend_font_family") or ""
                it["legend_font_size"] = (cfg or {}).get("legend_font_size") or 8
                it["y_axis"] = (cfg or {}).get("y_axis") or ""
            with suppress(Exception):
                self._syncTimeSeriesHighlights(dock.lastLayer, dock.lastFeature, dock=dock)
        except Exception:
            return

    def _onTimeSeriesSeriesRemoved(self, series_key: str, dock=None):
        try:
            k = str(series_key or "").strip()
            if not k:
                return
            if dock is None:
                dock = self._resolveTimeSeriesDock()
            if dock is None or not dock.selection:
                return

            key_to_keep = []
            for it in dock.selection:
                li = it.get("layer_identifier") or ""
                eid = it.get("element_id") or ""
                cat = it.get("category") or ""
                prop = it.get("prop_internal") or ""
                it_key = f"{cat}:{li}:{prop}:{eid}"
                if it_key != k:
                    key_to_keep.append(it)

            if len(key_to_keep) == len(dock.selection):
                return

            dock.selection = key_to_keep

            if not dock.selection:
                self._timeSeriesResetSelection(dock)
                self._clearTimeSeriesHighlight(dock)
                with suppress(Exception):
                    dock.updatePlotSeries([], "", "", "")
                return

            try:
                self._syncTimeSeriesHighlights(dock.lastLayer, dock.lastFeature, dock=dock)
            except Exception:
                self._syncTimeSeriesHighlights(dock=dock)
            self._renderTimeSeriesSelection(dock)
        except Exception:
            return

    def refreshTimeSeries(self):
        """Refresh plotted curves after new results or a change in the results time mode.

        Refreshes every open chart window. Does not react to the node/link
        magnitude selector: each curve keeps the magnitude chosen when it was
        added on the map.
        """
        self._refreshTimeSeriesFieldDataAvailability()
        for dock in (getattr(self, "timeSeriesDocks", None) or []):
            if getattr(dock, "selection", None):
                self._renderTimeSeriesSelection(dock)

    def _timeSeriesConfigExportCurves(self, dock=None):
        """Build the serializable curve list from the current selection.

        ``dock.selection`` is the source of truth for which curves are
        plotted plus their per-curve styling; the explicit Y axis lives on the
        plotted series, so it is matched back in by ``series_key``.
        """
        dock = dock if dock is not None else self.activeTimeSeriesDock
        yaxis_by_key = {}
        with suppress(Exception):
            for s in (dock.plot.series or []):
                key = str(s.get("series_key") or "")
                if key:
                    yaxis_by_key[key] = (s.get("y_axis") or "left")

        def _hex(value, fallback="#0078d7"):
            if isinstance(value, QColor):
                return value.name()
            text = str(value or "").strip()
            return text or fallback

        curves = []
        for it in (getattr(dock, "selection", None) or []):
            category = it.get("category") or ""
            layer_identifier = it.get("layer_identifier") or ""
            prop_internal = it.get("prop_internal") or ""
            element_id = it.get("element_id") or ""
            key = f"{category}:{layer_identifier}:{prop_internal}:{element_id}"
            color_hex = _hex(it.get("color"))
            curves.append({
                "category": category,
                "layer_identifier": layer_identifier,
                "element_id": element_id,
                "prop_internal": prop_internal,
                "prop_display": it.get("prop_display") or "",
                "y_label_with_unit": it.get("y_label_with_unit") or "",
                "is_stepped": bool(it.get("is_stepped", False)),
                "y_categorical_labels": it.get("y_categorical_labels"),
                "y_display_decimals": it.get("y_display_decimals"),
                "y_axis": yaxis_by_key.get(key, ""),
                "label": it.get("legend_label") or "",
                "color": color_hex,
                "line_style": it.get("line_style") or "solid",
                "line_width": float(it.get("line_width") or 2.0),
                "show_markers": bool(it.get("show_markers", False)),
                "marker_symbol": it.get("marker_symbol") or "circle",
                "marker_size": int(it.get("marker_size") or 6),
                "marker_color": _hex(it.get("marker_color"), color_hex),
                "marker_hollow": bool(it.get("marker_hollow", True)),
                "show_point_values": bool(it.get("show_point_values", False)),
                "visible": bool(it.get("visible", True)),
                "muted": bool(it.get("muted", False)),
                "highlighted": bool(it.get("highlighted", False)),
                "emphasis_mode": it.get("emphasis_mode") or "normal",
                "legend_font_family": it.get("legend_font_family") or "",
                "legend_font_size": int(it.get("legend_font_size") or 8),
            })
        return curves

    def _onTimeSeriesExportConfig(self, path, dock=None):
        from ..ui.analysis.timeseries_config_io import write_timeseries_config

        if dock is None:
            dock = self._resolveTimeSeriesDock()
        if dock is None or not path:
            return
        try:
            plot = dock.plot
            write_timeseries_config(
                path,
                self._timeSeriesConfigExportCurves(dock),
                plot._axis_cfg_x,
                plot._axis_cfg_y_left,
                plot._axis_cfg_y_right,
                plot._general_cfg,
                comment=getattr(dock, "_chartComment", "") or "",
            )
        except Exception:
            self.pushMessage(self.tr("The chart configuration could not be exported."), level=2)
            return
        self.pushMessage(self.tr("Chart configuration exported."), level=3)

    def _timeSeriesSelectionFromConfig(self, curves):
        """Rebuild ``timeSeriesSelection`` items from parsed curve dicts.

        Layers and features are resolved once per layer identifier so a config
        with many curves on the same layer stays O(features) rather than
        O(curves * features). Missing layers/features are tolerated (the data is
        read from the results file by element id, not from the layer).
        """
        needed_ids = {}
        for curve in curves:
            identifier = curve.get("layer_identifier") or ""
            if not identifier or identifier == "global":
                continue
            needed_ids.setdefault(identifier, set()).add(str(curve.get("element_id") or ""))

        layer_by_identifier = {}
        feature_by_identifier = {}
        if needed_ids:
            try:
                layers = QGISRedLayerUtils().getLayers()
            except Exception:
                layers = []
            for identifier, ids in needed_ids.items():
                layer = None
                for lyr in layers:
                    with suppress(Exception):
                        if lyr.customProperty("qgisred_identifier") == identifier:
                            layer = lyr
                            break
                layer_by_identifier[identifier] = layer
                feat_map = {}
                if layer is not None:
                    idField = QGISRedFieldUtils().getIdFieldName(layer)
                    with suppress(Exception):
                        for feat in layer.getFeatures():
                            fid_attr = str(feat.attribute(idField))
                            if fid_attr in ids:
                                feat_map[fid_attr] = feat
                                if len(feat_map) == len(ids):
                                    break
                feature_by_identifier[identifier] = feat_map

        selection = []
        for curve in curves:
            identifier = curve.get("layer_identifier") or ""
            element_id = str(curve.get("element_id") or "")
            category = curve.get("category") or ""
            is_global = (category == "Global") or (identifier == "global")

            layer = None
            feature = None
            feature_id = None
            if not is_global:
                layer = layer_by_identifier.get(identifier)
                feature = feature_by_identifier.get(identifier, {}).get(element_id)
                if feature is not None:
                    try:
                        feature_id = feature.id()
                    except Exception:
                        feature_id = None

            color = QColor(curve.get("color"))
            if not color.isValid():
                color = QColor(0, 120, 215)
            marker_color = QColor(curve.get("marker_color"))
            if not marker_color.isValid():
                marker_color = color

            item = {
                "layer": layer,
                "layer_identifier": identifier,
                "feature": feature,
                "feature_id": feature_id,
                "category": category,
                "element_id": element_id,
                "color": color,
                "prop_internal": curve.get("prop_internal") or "",
                "prop_display": curve.get("prop_display") or "",
                "y_label_with_unit": curve.get("y_label_with_unit") or "",
                "is_stepped": bool(curve.get("is_stepped", False)),
                "y_categorical_labels": curve.get("y_categorical_labels"),
                "legend_label": curve.get("label") or "",
                "line_style": curve.get("line_style") or "solid",
                "line_width": float(curve.get("line_width") or 2.0),
                "show_markers": bool(curve.get("show_markers", False)),
                "marker_symbol": curve.get("marker_symbol") or "circle",
                "marker_size": int(curve.get("marker_size") or 6),
                "marker_color": marker_color,
                "marker_hollow": bool(curve.get("marker_hollow", True)),
                "show_point_values": bool(curve.get("show_point_values", False)),
                "visible": bool(curve.get("visible", True)),
                "muted": bool(curve.get("muted", False)),
                "highlighted": bool(curve.get("highlighted", False)),
                "emphasis_mode": curve.get("emphasis_mode") or "normal",
                "legend_font_family": curve.get("legend_font_family") or "",
                "legend_font_size": int(curve.get("legend_font_size") or 8),
                "y_axis": (curve.get("y_axis") or "").strip().lower(),
            }
            decimals = curve.get("y_display_decimals")
            if decimals is not None:
                item["y_display_decimals"] = decimals
            selection.append(item)
        return selection

    def _onTimeSeriesImportConfig(self, path, dock=None):
        from ..ui.analysis.timeseries_config_io import read_timeseries_config

        if dock is None:
            dock = self._resolveTimeSeriesDock()
        if dock is None:
            return
        if not path or not os.path.isfile(path):
            self.pushMessage(self.tr("Configuration file not found."), level=1)
            return
        try:
            config = read_timeseries_config(path)
        except Exception:
            self.pushMessage(self.tr("The chart configuration could not be read."), level=2)
            return

        curves = config.get("curves") or []
        had_curves = bool(getattr(dock, "selection", None))

        plot = dock.plot
        plot._axis_cfg_x = config.get("axis_x")
        plot._axis_cfg_y_left = config.get("axis_y_left")
        plot._axis_cfg_y_right = config.get("axis_y_right")
        plot._general_cfg = config.get("general")

        if curves:
            selection = self._timeSeriesSelectionFromConfig(curves)
            self._clearTimeSeriesHighlight(dock)
            dock.selection = selection
            dock.selectionKey = None
            dock._chartComment = config.get("comment", "") or ""

            with suppress(Exception):
                self._syncTimeSeriesHighlights(dock=dock)
            self._renderTimeSeriesSelection(dock)
        elif not had_curves:
            dock._chartComment = config.get("comment", "") or ""
            with suppress(Exception):
                dock.updatePlotSeries([], "", "", "")

        with suppress(Exception):
            plot._updateMinimumWidthForTitle()
        with suppress(Exception):
            plot.update()
        with suppress(Exception):
            dock._updateClearToolbarVisibility()
            dock._updatePanAvailability()

        self.pushMessage(self.tr("Chart configuration imported."), level=3)
