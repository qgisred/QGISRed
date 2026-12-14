# -*- coding: utf-8 -*-
"""Longitudinal profiles section for QGISRed."""

import os
from contextlib import suppress

from qgis.core import QgsMessageLog

from ..compat import QGIS_WARNING
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..tools.utils.qgisred_field_utils import QGISRedFieldUtils
from ..ui.analysis import profile_field_data
from ..ui.analysis import timeseries_field_data as field_data
from ..tools.utils.qgisred_network_graph import build_adjacency_from_meta
from ..tools.utils.qgisred_profile_path import (
    ProfilePathError,
    ProfileRepeatedNodeError,
    build_profile_path,
    cumulative_distances,
    sample_node_variable,
    cumulative_link_losses,
    reference_nodes_from_path,
    add_pass_node,
    remove_pass_node,
    flow_direction_along_path,
    envelope_points,
    node_distance,
)
from ..tools.utils.qgisred_profile_plot_utils import (
    format_profile_value,
    profile_variable_color_hex,
    label_with_unit,
    joined_labels,
    PROFILE_VARIABLE_UNIT_FIELDS,
    PROFILE_DISTANCE_UNIT_FIELD,
    MAIN_PATH_KEY,
)

_NODE_LAYER_IDENTIFIERS = ("qgisred_junctions", "qgisred_tanks", "qgisred_reservoirs")
_LINK_LAYER_IDENTIFIERS = ("qgisred_pipes", "qgisred_pumps", "qgisred_valves")

_PATH_HIGHLIGHT_RGB = (0, 184, 196)


class ProfileState:
    def __init__(self):
        self.reference_nodes = []
        self.path = None
        self.branches = []
        self.current_branch = None
        self.distances = []
        self.adjacency = None
        self.link_lengths = {}
        self.node_elev = {}
        self.node_types = {}
        self.link_types = {}
        self.link_endpoints = {}
        self.report_start = 0
        self.report_step = 3600
        self.stat_cache = None
        self.link_stat_cache = None
        self.show_symbols = False
        self.envelope_mode = "off"
        self.highlights = []
        self.markers = []
        self.dock = None


_PROFILE_STATE_FIELDS = {
    "_profileReferenceNodes": "reference_nodes",
    "_profilePath": "path",
    "_profileBranches": "branches",
    "_profileCurrentBranch": "current_branch",
    "_profileDistances": "distances",
    "_profileAdjacency": "adjacency",
    "_profileLinkLengths": "link_lengths",
    "_profileNodeElev": "node_elev",
    "_profileNodeTypes": "node_types",
    "_profileLinkTypes": "link_types",
    "_profileLinkEndpoints": "link_endpoints",
    "_profileReportStart": "report_start",
    "_profileReportStep": "report_step",
    "_profileStatCache": "stat_cache",
    "_profileLinkStatCache": "link_stat_cache",
    "_profileShowSymbols": "show_symbols",
    "_profileEnvelopeMode": "envelope_mode",
    "_profileHighlights": "highlights",
    "_profileMarkers": "markers",
}


def _profile_state_property(field):
    def getter(self):
        state = getattr(self, "_activeProfile", None)
        if state is None:
            return getattr(ProfileState(), field)
        return getattr(state, field)

    def setter(self, value):
        state = getattr(self, "_activeProfile", None)
        if state is not None:
            setattr(state, field, value)

    return property(getter, setter)


class ProfileSection:
    # Identifies the profile panels in the highlight arbiter.
    PROFILE_HIGHLIGHT_KEY = "profile"

    def runProfile(self):
        button = getattr(self, "profileButton", None)
        if button is not None and not button.isChecked():
            # The checkable action was toggled off: hide the profile panels.
            self._hideProfiles()
            return
        if not self.checkDependencies():
            self._setProfileButtonChecked(False)
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            self._setProfileButtonChecked(False)
            return
        self._ensureResultsDockVisibleForTimeSeries()
        out_path = self._outFilePath()
        if not os.path.exists(out_path):
            self.pushMessage(self.tr("Run a simulation first to build a longitudinal profile."), level=1)
            self._setProfileButtonChecked(False)
            return

        if not getattr(self, "_profiles", None):
            self._createProfilePanel(out_path)
        else:
            dock = self._activeDock() or self._profiles[0].dock
            for state in list(self._profiles):
                if state.dock is not None and state.dock is not dock:
                    with suppress(Exception):
                        state.dock.show()
            self._activateProfile(dock)
            dock.show()
            dock.raise_()
            dock.setEditMode(True)
            self._drawProfileHighlight()
            self._refreshProfileFieldDataAvailability()
        self._setProfileButtonChecked(True)

    def newProfilePanel(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        out_path = self._outFilePath()
        if not os.path.exists(out_path):
            self.pushMessage(self.tr("Run a simulation first to build a longitudinal profile."), level=1)
            return
        self._createProfilePanel(out_path)

    def _createProfilePanel(self, out_path):
        from ..ui.analysis.qgisred_profile_dock import QGISRedProfileDock
        from qgis.PyQt.QtCore import Qt

        if not isinstance(getattr(self, "_profiles", None), list):
            self._profiles = []
        state = ProfileState()
        dock = QGISRedProfileDock(self.iface)
        self._profileDockCounter = int(getattr(self, "_profileDockCounter", 0)) + 1
        counter = self._profileDockCounter
        base_title = dock.windowTitle() or self.tr("QGISRed: Longitudinal profile")
        dock.setWindowTitle("%s %d" % (base_title, counter))
        dock.setObjectName("QGISRedProfileDock%d" % counter)
        dock._state = state
        state.dock = dock
        self._profiles.append(state)

        self._wireProfileDock(dock)
        dock.destroyed.connect(self._onProfileDockDestroyed)
        dock.closeHandler = self._onProfileDockCloseRequested
        with suppress(Exception):
            base = os.path.splitext(os.path.basename(out_path))[0]
            dock._defaultConfigPath = os.path.join(
                os.path.dirname(out_path), base + "_Profile_Config.cfg")
        with suppress(Exception):
            self._initResultsDock()
            if not getattr(self, "_profileTimeConnected", False):
                self.ResultDockwidget.timeTextChanged.connect(self._onProfileTimeChanged)
                with suppress(Exception):
                    self.ResultDockwidget.resultPropertyChanged.connect(self._onProfileTimeChanged)
                self._profileTimeConnected = True
        self._registerProfileHighlightOwner()

        self._setActiveProfileDock(dock)
        with suppress(Exception):
            dock.setQualityDisplayName(self._profileQualityLabel())
        self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        dock.clearPlot()
        dock.show()
        dock.raise_()
        dock.setEditMode(True)
        self._setProfileButtonChecked(True)
        self._refreshProfileFieldDataAvailability()

    def _wireProfileDock(self, dock):
        dock.editModeToggled.connect(lambda on, d=dock: self._onProfileEditToggled(d, on))
        dock.clearRequested.connect(lambda d=dock: self._onProfileClearRequested(d))
        dock.variableChanged.connect(lambda key, d=dock: self._onProfileVariableChanged(d, key))
        dock.secondaryVariableChanged.connect(lambda key, d=dock: self._onProfileVariableChanged(d, key))
        dock.symbolsToggled.connect(lambda checked, d=dock: self._onProfileSymbolsToggled(d, checked))
        dock.envelopeModeChanged.connect(lambda mode, d=dock: self._onProfileEnvelopeModeChanged(d, mode))
        dock.fieldDataToggled.connect(lambda checked, d=dock: self._onProfileFieldDataToggled(d, checked))
        dock.exportConfigRequested.connect(lambda path, d=dock: self._onProfileExportConfig(d, path))
        dock.importConfigRequested.connect(lambda path, d=dock: self._onProfileImportConfig(d, path))
        dock.newPanelRequested.connect(self.newProfilePanel)
        dock.curveDeleteRequested.connect(lambda label, d=dock: self._onProfileCurveDelete(d, label))
        dock.plot.cursorNodeIdChanged.connect(lambda nid, d=dock: self._onProfileHoverNodeId(d, nid))
        dock.activated.connect(lambda d=dock: self._onProfileDockActivated(d))
        dock.visibilityChanged.connect(lambda vis, d=dock: self._onProfileDockVisibility(d, vis))

    def _setActiveProfileDock(self, dock):
        state = getattr(dock, "_state", None)
        if state is None or getattr(self, "_activeProfile", None) is state:
            return
        self._activeProfile = state
        self._restyleProfileDocks()

    def _activateProfile(self, dock):
        self._setActiveProfileDock(dock)

    def _activeDock(self):
        state = getattr(self, "_activeProfile", None)
        return state.dock if state is not None else None

    def _setProfileButtonChecked(self, checked):
        # The ribbon button reflects "profile mode active"; it is driven by the
        # dock lifecycle, NOT linked to the canvas map tool, so zooming/panning
        # or reorganizing docks does not toggle it off.
        button = getattr(self, "profileButton", None)
        if button is None:
            return
        with suppress(Exception):
            if button.isChecked() != bool(checked):
                button.setChecked(bool(checked))

    def _anyProfileDockVisible(self):
        for state in getattr(self, "_profiles", []) or []:
            dock = state.dock
            if dock is None:
                continue
            with suppress(Exception):
                if dock.isVisible():
                    return True
        return False

    def _hideProfiles(self):
        # Tell the arbiter first, so it stops considering profiles the owner of
        # the canvas while the panels are away.
        manager = getattr(self, "highlightManager", None)
        if manager is not None:
            with suppress(Exception):
                manager.suspend(manager.ownerByKey(self.PROFILE_HIGHLIGHT_KEY))
        self._deactivateProfileMapTool()
        self._clearProfileMapHover()
        for state in list(getattr(self, "_profiles", []) or []):
            with suppress(Exception):
                self._clearHighlightForState(state)
            dock = state.dock
            if dock is not None:
                with suppress(Exception):
                    dock.hide()
        self._setProfileButtonChecked(False)

    def _registerProfileHighlightOwner(self):
        """Publish the profile panels to the highlight arbiter as one subject.

        All open profile docks share the canvas: opening a second panel must not
        erase the first one's path, so they register as a single family owner
        rather than one owner per dock.
        """
        manager = getattr(self, "highlightManager", None)
        if manager is None or manager.ownerByKey(self.PROFILE_HIGHLIGHT_KEY) is not None:
            return
        from ..tools.utils.qgisred_highlight_manager import QGISRedDelegatedHighlightOwner

        manager.register(QGISRedDelegatedHighlightOwner(
            self.PROFILE_HIGHLIGHT_KEY,
            lambda: [s.dock for s in (getattr(self, "_profiles", None) or []) if s.dock is not None],
            self._cedeProfileFocus,
            self._reclaimProfileFocus,
            ownedTools=lambda: [getattr(self, "myMapTools", {}).get("Profile")],
            accent=lambda _active: self._restyleProfileDocks(),
        ))

    def _syncActiveProfileToVisible(self):
        active = getattr(self, "_activeProfile", None)
        if active is not None and active.dock is not None:
            with suppress(Exception):
                if active.dock.isVisible() and not active.dock.visibleRegion().isEmpty():
                    return
        for state in getattr(self, "_profiles", []) or []:
            dock = state.dock
            if dock is None:
                continue
            with suppress(Exception):
                if dock.isVisible() and not dock.visibleRegion().isEmpty():
                    self._setActiveProfileDock(dock)
                    return

    def _restyleProfileDocks(self):
        from ..tools.utils.qgisred_ui_utils import QGISRedUIUtils

        active_dock = self._activeDock()
        ceded = getattr(self, "_profileFocusCeded", False)
        docks = [s.dock for s in (getattr(self, "_profiles", []) or []) if s.dock is not None]
        multiple = len(docks) > 1
        for dock in docks:
            is_active = (not ceded) and (dock is active_dock or not multiple)
            with suppress(Exception):
                accent = "#00838F" if is_active else "#B0BEC5"
                QGISRedUIUtils.applyDockStyle(dock, accent, backgroundColor="white")

    def _onProfileDockActivated(self, dock):
        """The user clicked into a profile panel: make it the current one and
        ask the arbiter to hand the canvas back to the profile family."""
        if dock is None:
            return
        self._setActiveProfileDock(dock)
        self._pendingProfileDock = dock
        manager = getattr(self, "highlightManager", None)
        owner = manager.ownerByKey(self.PROFILE_HIGHLIGHT_KEY) if manager is not None else None
        if owner is None:
            self._reclaimProfileFocus()
            return
        if manager.activeOwner() is owner and not manager.isSuspended(owner):
            # Already ours — only the map tool has to follow the new dock.
            self._rearmProfileMapTool(dock)
            return
        manager.activate(owner)

    def _cedeProfileFocus(self):
        if getattr(self, "_profileFocusCeded", False) or not getattr(self, "_profiles", None):
            return
        self._profileFocusCeded = True
        self._deactivateProfileMapTool()
        self._clearProfileMapHover()
        for state in list(self._profiles):
            self._clearHighlightForState(state)
        self._restyleProfileDocks()
        self._setProfileButtonChecked(False)

    def _reclaimProfileFocus(self):
        if not getattr(self, "_profiles", None):
            return
        dock = getattr(self, "_pendingProfileDock", None) or self._activeDock()
        self._pendingProfileDock = None
        if dock is not None:
            self._setActiveProfileDock(dock)
        if getattr(self, "_profileFocusCeded", False):
            self._profileFocusCeded = False
            self._restyleProfileDocks()
            self._redrawAllProfileHighlights()
            self._setProfileButtonChecked(True)
        self._rearmProfileMapTool(dock)

    def _redrawAllProfileHighlights(self):
        saved = getattr(self, "_activeProfile", None)
        for state in list(getattr(self, "_profiles", []) or []):
            self._activeProfile = state
            with suppress(Exception):
                self._drawProfileHighlight()
        self._activeProfile = saved

    def _rearmProfileMapTool(self, dock):
        with suppress(Exception):
            self._onProfileEditToggled(dock, dock.isEditMode())

    def _clearHighlightForState(self, state):
        if state is None:
            return
        for band in state.highlights or []:
            with suppress(Exception):
                band.reset()
                self.iface.mapCanvas().scene().removeItem(band)
        for marker in state.markers or []:
            with suppress(Exception):
                self.iface.mapCanvas().scene().removeItem(marker)
        state.highlights = []
        state.markers = []

    def _onProfileDockDestroyed(self, obj=None):
        states = list(getattr(self, "_profiles", []) or [])
        gone = next((s for s in states if s.dock is obj), None)
        self._clearHighlightForState(gone)
        remaining = [s for s in states if s.dock is not obj]
        self._profiles = remaining
        active = getattr(self, "_activeProfile", None)
        if active is None or active is gone or active not in remaining:
            self._activeProfile = remaining[-1] if remaining else None
        if not remaining:
            self._setProfileButtonChecked(False)
        self._restyleProfileDocks()

    def _profileDockHasContent(self, dock):
        state = getattr(dock, "_state", None)
        if state is not None and (state.reference_nodes or state.path or state.branches):
            return True
        return bool(str(getattr(dock, "_chartComment", "") or "").strip())

    def _onProfileDockCloseRequested(self, dock):
        if not self._profileDockHasContent(dock):
            self._deleteProfileDock(dock)
            return True
        choice = self._askChartCloseChoice(dock)
        if choice == "cancel":
            return False
        if choice == "delete":
            self._deleteProfileDock(dock)
        return True

    def _deleteProfileDock(self, dock):
        state = getattr(dock, "_state", None)
        with suppress(Exception):
            dock.destroyed.disconnect(self._onProfileDockDestroyed)
        dock.closeHandler = None
        dock._state = None
        was_active = state is not None and getattr(self, "_activeProfile", None) is state
        if was_active:
            self._deactivateProfileMapTool()
        self._clearHighlightForState(state)
        self._clearProfileMapHover()
        self._profiles = [s for s in (getattr(self, "_profiles", None) or []) if s is not state]
        if was_active:
            self._activeProfile = None
            for other in self._profiles:
                shown = False
                with suppress(Exception):
                    shown = other.dock.isVisible() and not other.dock.visibleRegion().isEmpty()
                if shown:
                    self._setActiveProfileDock(other.dock)
                    self._rearmProfileMapTool(other.dock)
                    break
        if not self._profiles:
            self._profileDockCounter = 0
        if not self._anyProfileDockVisible():
            self._setProfileButtonChecked(False)
        self._restyleProfileDocks()
        with suppress(Exception):
            self.iface.removeDockWidget(dock)
        with suppress(Exception):
            dock.deleteLater()

    def _setProfileMapTool(self, kind, callback, context_callback=None, cursor=":/images/iconProfile.svg",
                           double_click_callback=None):
        from ..tools.map_tools.qgisred_selectPoint import QGISRedSelectPointTool, SelectPointType

        self._deactivateProfileMapTool()
        point_type = SelectPointType.TwoPoints if kind == "two" else SelectPointType.Point
        self.myMapTools["Profile"] = QGISRedSelectPointTool(
            None, self, callback, point_type, cursor=cursor,
            move_callback=self._profileHoverOnMap, context_callback=context_callback,
            show_snap_marker=False, double_click_callback=double_click_callback,
        )
        self.iface.mapCanvas().setMapTool(self.myMapTools["Profile"])

    def _deactivateProfileMapTool(self):
        tool = getattr(self, "myMapTools", {}).get("Profile")
        if tool is not None and self.iface.mapCanvas().mapTool() is tool:
            self.iface.mapCanvas().unsetMapTool(tool)

    def _profileHoverOnMap(self, point):
        dock = self._activeDock()
        if dock is None:
            return
        node_id = None
        with suppress(Exception):
            node_id = self._resolveProfileNode(point)
        self._showProfileMapHover(node_id)
        distance = self._profileNodeTreeDistance(node_id) if node_id else None
        with suppress(Exception):
            dock.plot.setCursorDistance(distance, node_id)

    def _onProfileHoverNodeId(self, dock, node_id):
        self._activateProfile(dock)
        self._showProfileMapHover(node_id if node_id else None, from_chart=True)

    def _showProfileMapHover(self, node_id, from_chart=False):
        if (node_id == getattr(self, "_profileHoverNodeId", None)
                and from_chart == getattr(self, "_profileHoverFromChart", False)):
            return
        self._clearProfileMapHover()
        if not node_id:
            return
        geoms = self._profileNodeGeometries({node_id})
        if not geoms:
            return
        with suppress(Exception):
            from qgis.gui import QgsVertexMarker
            from qgis.core import QgsPointXY
            from qgis.PyQt.QtGui import QColor
            from ..compat import VERTEX_ICON_CIRCLE

            marker = QgsVertexMarker(self.iface.mapCanvas())
            # Blue circle for the node under the cursor, whether the hover comes
            # from the chart or from the map (a single, consistent highlight).
            marker.setColor(QColor(25, 118, 210))
            marker.setPenWidth(2 if from_chart else 3)
            marker.setIconSize(20)
            marker.setIconType(VERTEX_ICON_CIRCLE)
            marker.setCenter(QgsPointXY(geoms[0].asPoint()))
            self._profileHoverMarker = marker
            self._profileHoverNodeId = node_id
            self._profileHoverFromChart = from_chart

    def _clearProfileMapHover(self):
        marker = getattr(self, "_profileHoverMarker", None)
        if marker is not None:
            with suppress(Exception):
                self.iface.mapCanvas().scene().removeItem(marker)
            self._profileHoverMarker = None
        self._profileHoverNodeId = None

    def _onProfileEditToggled(self, dock, on):
        self._activateProfile(dock)
        self._deactivateProfileMapTool()
        self._profileEditSeq = None
        self._profileExtendAtStart = False
        self._profileMoveSource = None
        self._profileCurrentBranch = None
        if on:
            if not (getattr(self, "_profileReferenceNodes", []) or []):
                self._profileEditSeq = "main"
            self._setProfileMapTool("one", self._profileEditLeftClick, self._profileEditRightClick,
                                    cursor=":/images/pencil.svg",
                                    double_click_callback=self._profileEditDoubleClick)
            self._suspendMapTipsWhileEditing(self.myMapTools.get("Profile"))
        else:
            self._setProfileMapTool("one", self._profileTrackingClick, self._profileTrackingContext,
                                    cursor=":/images/iconProfile.svg")

    def _suspendMapTipsWhileEditing(self, tool):
        # While a path is being traced the results map-tips pop up on every node
        # and get in the way. Turn "Show Map Tips" off and disable it for as long
        # as the edit tool is on the canvas; however the tool leaves (edit off,
        # another map tool picked, panel hidden, plugin unloaded) the button is
        # put back exactly as the user had it.
        if tool is None:
            return
        action = None
        with suppress(Exception):
            action = self.iface.actionMapTips()
        if action is None:
            return
        if getattr(self, "_profileSavedMapTips", None) is None:
            self._profileSavedMapTips = (action.isChecked(), action.isEnabled())
        with suppress(Exception):
            action.setChecked(False)
            action.setEnabled(False)
        self._hideProfileMapTip()
        # Not tool.deactivated: the select-point tool deactivates/reactivates
        # itself on every click to reset. Only a real canvas tool change counts.
        self._profileMapTipsTool = tool
        if not getattr(self, "_profileMapTipsWatching", False):
            with suppress(Exception):
                self.iface.mapCanvas().mapToolSet.connect(self._onMapToolSetWhileEditing)
                self._profileMapTipsWatching = True

    def _onMapToolSetWhileEditing(self, new_tool, _old_tool=None):
        if new_tool is not None and new_tool is getattr(self, "_profileMapTipsTool", None):
            return
        self._restoreMapTipsAfterEditing()

    def _restoreMapTipsAfterEditing(self):
        if getattr(self, "_profileMapTipsWatching", False):
            with suppress(Exception):
                self.iface.mapCanvas().mapToolSet.disconnect(self._onMapToolSetWhileEditing)
            self._profileMapTipsWatching = False
        self._profileMapTipsTool = None
        saved = getattr(self, "_profileSavedMapTips", None)
        if saved is None:
            return
        self._profileSavedMapTips = None
        checked, enabled = saved
        with suppress(Exception):
            action = self.iface.actionMapTips()
            action.setEnabled(enabled)
            action.setChecked(checked)

    def _profileTrackingClick(self, _point):
        self._syncActiveProfileToVisible()

    def _profileTrackingContext(self, _point):
        return

    def _onProfileClearRequested(self, dock):
        self._activateProfile(dock)
        self._profileReferenceNodes = []
        self._profilePath = None
        self._profileBranches = []
        self._profileCurrentBranch = None
        self._profileShowSymbols = False
        self._profileEnvelopeMode = "off"
        self._clearProfileHighlight()
        dock.clearPlot()
        dock.resetControls()
        self._onProfileEditToggled(dock, dock.isEditMode())

    def _onProfileVariableChanged(self, dock, _key):
        self._activateProfile(dock)
        self._redrawProfile()

    def _onProfileEnvelopeModeChanged(self, dock, mode):
        self._activateProfile(dock)
        self._profileEnvelopeMode = mode or "off"
        self._redrawProfile()

    def _profileDocks(self):
        return [state.dock for state in (getattr(self, "_profiles", None) or []) if state.dock is not None]

    def _refreshProfileFieldDataAvailability(self):
        docks = self._profileDocks()
        if not docks:
            return
        available = False
        with suppress(Exception):
            available = field_data.has_stored_data(self.featuredValuesSignals(reload=True))
        for dock in docks:
            with suppress(Exception):
                dock.setFieldDataAvailable(available)

    def refreshProfileFieldData(self):
        self._refreshProfileFieldDataAvailability()
        if any(dock.fieldDataRequested() for dock in self._profileDocks()):
            self._onProfileTimeChanged()

    def _onProfileFieldDataToggled(self, dock, checked):
        self._activateProfile(dock)
        dock._fieldDataUndated = False
        dock._fieldDataShown = 0
        self._redrawProfile()
        if checked and dock.plot._series and not dock._fieldDataShown and not dock._fieldDataUndated:
            self.pushMessage(self.tr("There are no field data for the plotted profiles."), level=0, duration=5)

    def _attachProfileFieldData(self, dock, series):
        shown = 0
        undated = False
        if dock.fieldDataRequested():
            measured = profile_field_data.measured_elements(self.featuredValuesSignals())
            requests = profile_field_data.build_requests(series, measured, self._profileVariableUnit)
            if requests:
                elapsed = float(self._profileCurrentTimeSeconds())
                step = float(self.fieldDataCalculationStep(elapsed))
                try:
                    answer = GISRed.GetFieldDataElementValues(
                        self.ProjectDirectory, self.NetworkName, requests, repr(elapsed), repr(step))
                except Exception as exc:
                    answer = str(exc)
                if not answer.startswith(profile_field_data.OK):
                    QgsMessageLog.logMessage("Field data profiles: {}".format(answer), "QGISRed", QGIS_WARNING)
                values, undated = profile_field_data.parse_values(answer)
                shown = profile_field_data.attach(series, values)
        if undated and not getattr(dock, "_fieldDataUndated", False):
            self.pushMessage(
                self.tr("The dated field data are ignored because the model has no dated simulation period."), level=1, duration=8)
        dock._fieldDataUndated = undated
        dock._fieldDataShown = shown

    def _profileStats(self):
        cache = getattr(self, "_profileStatCache", None)
        if cache is not None:
            return cache
        from ..ui.analysis.qgisred_results_binary import getOut_StatNodesProperties

        out_path = self._outFilePath()
        cache = (
            getOut_StatNodesProperties(out_path, "Maximum"),
            getOut_StatNodesProperties(out_path, "Minimum"),
        )
        self._profileStatCache = cache
        return cache

    def _profileLinkStats(self):
        cache = getattr(self, "_profileLinkStatCache", None)
        if cache is not None:
            return cache
        from ..ui.analysis.qgisred_results_binary import getOut_StatLinksProperties

        out_path = self._outFilePath()
        cache = (
            getOut_StatLinksProperties(out_path, "Maximum"),
            getOut_StatLinksProperties(out_path, "Minimum"),
        )
        self._profileLinkStatCache = cache
        return cache

    @staticmethod
    def _linkLossStat(stat, link_id):
        entry = stat.get(link_id) or {}
        headloss = entry.get("HeadLoss") or {}
        value = headloss.get("Value")
        return float(value) if value is not None else 0.0

    def _lossEnvelopePoints(self, links, distances, nodes, stat_max, stat_min):
        # Accumulated head loss has no per-node statistic: build the band by
        # accumulating the per-link maximum (and minimum) head loss over the
        # whole simulation, mirroring how the current-time curve accumulates the
        # per-link loss. The band starts at 0 at the first node of the segment.
        max_losses = {lid: self._linkLossStat(stat_max, lid) for lid in links}
        min_losses = {lid: self._linkLossStat(stat_min, lid) for lid in links}
        cum_max = cumulative_link_losses(links, max_losses)
        cum_min = cumulative_link_losses(links, min_losses)
        count = min(len(nodes), len(distances), len(cum_max), len(cum_min))
        max_points = [(distances[i], cum_max[i]) for i in range(count)]
        min_points = [(distances[i], cum_min[i]) for i in range(count)]
        return max_points, min_points

    def _profileEnvelopeActive(self, key):
        mode = getattr(self, "_profileEnvelopeMode", "off")
        return mode != "off" and key in ("Head", "Pressure", "Quality", "HeadLoss")

    def _applyProfileEnvelope(self, dock, key, secondary_key, nodes, links, distances):
        envelopes = []
        primary = self._buildEnvelopeEntry(key, nodes, links, distances, "left")
        if primary is not None:
            envelopes.append(primary)
        if (secondary_key and secondary_key != key
                and not (key == "Head" and secondary_key == "Elevation")):
            secondary = self._buildEnvelopeEntry(secondary_key, nodes, links, distances, "right")
            if secondary is not None:
                envelopes.append(secondary)
        if not envelopes:
            dock.clearEnvelope()
            return
        dock.setEnvelope(envelopes)

    def _buildEnvelopeEntry(self, key, nodes, links, distances, axis):
        if not self._profileEnvelopeActive(key):
            return None
        if key == "HeadLoss":
            stat_max, stat_min = self._profileLinkStats()
            max_points, min_points = self._lossEnvelopePoints(links, distances, nodes, stat_max, stat_min)
        else:
            stat_max, stat_min = self._profileStats()
            max_points, min_points = envelope_points(nodes, distances, stat_max, stat_min, key)
        var_display = self._profileVariableDisplay(key)
        return {
            "max": max_points,
            "min": min_points,
            "mode": self._profileEnvelopeMode,
            "color": self._profileVariableColor(key),
            "axis": axis,
            "labels": {
                "max": "{0} · {1}".format(self.tr("Maxima"), var_display),
                "min": "{0} · {1}".format(self.tr("Minima"), var_display),
                "band": "{0} · {1}".format(self.tr("Envelope"), var_display),
            },
        }

    def _profileStableSegments(self, include_branches):
        segments = []
        main = getattr(self, "_profilePath", None)
        if main and main["nodes"]:
            segments.append((main["nodes"], main["links"], self._profileDistances))
        if include_branches:
            for branch in getattr(self, "_profileBranches", []) or []:
                branch_path = branch.get("path")
                if branch_path and branch_path["nodes"]:
                    segments.append((branch_path["nodes"], branch_path["links"], branch["distances"]))
        return segments

    def _profileStableAxisPoints(self, key, segments):
        if key == "HeadLoss":
            stat_max, stat_min = self._profileLinkStats()
            points = []
            for seg_nodes, seg_links, seg_distances in segments:
                max_points, min_points = self._lossEnvelopePoints(
                    seg_links, seg_distances, seg_nodes, stat_max, stat_min)
                points.extend((d, v) for d, v in max_points if v is not None)
                points.extend((d, v) for d, v in min_points if v is not None)
            return points or None
        if key not in ("Head", "Pressure", "Quality"):
            return None
        stat_max, stat_min = self._profileStats()
        points = []
        for seg_nodes, seg_links, seg_distances in segments:
            max_points, min_points = envelope_points(seg_nodes, seg_distances, stat_max, stat_min, key)
            points.extend((d, v) for d, v in max_points if v is not None)
            points.extend((d, v) for d, v in min_points if v is not None)
        return points or None

    def _applyProfileStableRanges(self, dock, key, secondary_key):
        left_segments = self._profileStableSegments(include_branches=True)
        left = self._profileStableAxisPoints(key, left_segments) or []
        if key == "Head":
            elev = getattr(self, "_profileNodeElev", {})
            for seg_nodes, seg_links, seg_distances in left_segments:
                for i, node in enumerate(seg_nodes):
                    value = elev.get(node)
                    if value is not None:
                        left.append((seg_distances[i], float(value)))
        right = None
        if secondary_key and secondary_key != key:
            right = self._profileStableAxisPoints(
                secondary_key, self._profileStableSegments(include_branches=False))
        dock.setStableRanges(left or None, right)

    def _onProfileSymbolsToggled(self, dock, checked):
        self._activateProfile(dock)
        self._profileShowSymbols = bool(checked)
        self._redrawProfile()

    def _profileLinkFlows(self):
        return {lid: props.get("Flow") for lid, props in self._profileLinkProperties().items()}

    def _applyProfileSymbols(self, dock, nodes, links):
        if not getattr(self, "_profileShowSymbols", False):
            dock.clearSymbols()
            return
        symbols = {MAIN_PATH_KEY: self._profilePathSymbols(nodes, links)}
        for i, branch in enumerate(getattr(self, "_profileBranches", []) or []):
            branch_path = branch.get("path")
            if branch_path and branch_path["nodes"]:
                symbols["branch_{}".format(i)] = self._profilePathSymbols(
                    branch_path["nodes"], branch_path["links"])
        dock.setSymbols(symbols)

    def _profilePathSymbols(self, nodes, links):
        node_kind_map = {0: "junction", 1: "reservoir", 2: "tank"}
        node_types = getattr(self, "_profileNodeTypes", {})
        link_types = getattr(self, "_profileLinkTypes", {})
        node_kinds = [node_kind_map.get(node_types.get(n), "junction") for n in nodes]
        try:
            flows = self._profileLinkFlows()
            directions = flow_direction_along_path(
                nodes, links, getattr(self, "_profileLinkEndpoints", {}), flows
            )
        except Exception:
            directions = [0] * len(links)
        link_info = []
        for i, lid in enumerate(links):
            link_type = link_types.get(lid, 1)
            if link_type == 2:
                kind = "pump"
            elif link_type >= 3:
                kind = "valve"
            else:
                kind = "pipe"
            link_info.append({"kind": kind, "direction": directions[i] if i < len(directions) else 0})
        return {"nodes": node_kinds, "links": link_info}

    def _onProfileTimeChanged(self, _text=None):
        saved = getattr(self, "_activeProfile", None)
        for state in list(getattr(self, "_profiles", []) or []):
            self._activeProfile = state
            self._redrawProfile()
        self._activeProfile = saved

    def _onProfileDockVisibility(self, dock, visible):
        state = getattr(dock, "_state", None)
        if state is None:
            return
        if visible:
            self._setActiveProfileDock(dock)
            with suppress(Exception):
                self._drawProfileHighlight()
            return

        from qgis.PyQt.QtCore import QTimer

        def _apply_hidden():
            # A dock reorganize (tabify/move) hides then re-shows the dock. Defer
            # the teardown one event-loop tick so a transient hide doesn't tear
            # down the tool or toggle the button off.
            with suppress(Exception):
                if dock.isVisible():
                    return
            if self._activeDock() is dock:
                self._deactivateProfileMapTool()
            self._clearHighlightForState(state)
            self._clearProfileMapHover()
            if not self._anyProfileDockVisible():
                self._setProfileButtonChecked(False)

        QTimer.singleShot(0, _apply_hidden)

    def _onProfileExportConfig(self, dock, path):
        from ..ui.analysis.profile_config_io import write_profile_config

        self._activateProfile(dock)
        if dock is None or not path:
            return
        plot = dock.plot
        profile = {
            "variable": dock.currentVariableKey(),
            "secondary_variable": dock.currentSecondaryVariableKey(),
            "reference_nodes": list(getattr(self, "_profileReferenceNodes", []) or []),
            "branches": [
                {"reference_nodes": list(b.get("reference_nodes", []) or []), "offset": b.get("offset", 0.0)}
                for b in (getattr(self, "_profileBranches", []) or [])
            ],
            "options": {
                "show_symbols": bool(getattr(self, "_profileShowSymbols", False)),
                "show_labels": bool(dock.btnLabels.isChecked()),
                "envelope_mode": getattr(self, "_profileEnvelopeMode", "off"),
            },
        }
        try:
            write_profile_config(
                path, profile, plot._axis_cfg_x, plot._axis_cfg_y,
                plot._general_cfg, plot._curve_overrides, comment=dock.comment(),
                axis_y_right=plot._axis_cfg_y_right)
        except Exception:
            self.pushMessage(self.tr("The profile configuration could not be exported."), level=2)
            return
        self.pushMessage(self.tr("Profile configuration exported."), level=3)

    def _onProfileImportConfig(self, dock, path):
        from ..ui.analysis.profile_config_io import read_profile_config
        from ..ui.analysis.profile_chart_settings import clone_axis, clone_general

        self._activateProfile(dock)
        if dock is None or not path:
            return
        try:
            config = read_profile_config(path)
        except Exception:
            self.pushMessage(self.tr("The profile configuration could not be imported."), level=2)
            return

        dock.setVariableKey(config.get("variable") or "Head")
        dock.setSecondaryVariableKey(config.get("secondary_variable") or "")
        self._profileReferenceNodes = list(config.get("reference_nodes", []) or [])
        self._profileBranches = []
        self._profileCurrentBranch = None
        self._profileStatCache = None
        self._profileLinkStatCache = None

        try:
            self._recomputeProfileStructure()
        except ProfilePathError:
            self.pushMessage(self.tr("The saved profile does not match the current network."), level=2)
            return

        for branch_cfg in config.get("branches", []) or []:
            refs = list(branch_cfg.get("reference_nodes", []) or [])
            if len(refs) < 2:
                continue
            offset = self._profileNodeTreeDistance(refs[0])
            if offset is None:
                offset = branch_cfg.get("offset", 0.0)
            branch = {"reference_nodes": refs, "offset": offset, "path": None, "distances": None}
            with suppress(ProfilePathError):
                self._recomputeBranch(branch)
                self._profileBranches.append(branch)

        plot = dock.plot
        plot._axis_cfg_x = clone_axis(config["axis_x"])
        plot._axis_cfg_y = clone_axis(config["axis_y"])
        with suppress(Exception):
            plot._axis_cfg_y_right = clone_axis(config["axis_y_right"])
        plot._general_cfg = clone_general(config["general"])
        plot._curve_overrides = config.get("curve_overrides", {}) or {}

        options = config.get("options", {}) or {}
        self._profileShowSymbols = bool(options.get("show_symbols"))
        self._profileEnvelopeMode = options.get("envelope_mode", "off") or "off"
        dock.setComment(config.get("comment", ""))
        dock.setSymbolsChecked(self._profileShowSymbols)
        dock.setLabelsChecked(bool(options.get("show_labels")))
        dock.setEnvelopeModeState(self._profileEnvelopeMode)

        self._redrawProfile()
        self.pushMessage(self.tr("Profile configuration imported."), level=3)

    def _profileEditLeftClick(self, point):
        self._syncActiveProfileToVisible()
        node_id = self._resolveProfileNode(point)
        if node_id is None:
            self.pushMessage(self.tr("No network node found at this location."), level=1)
            return
        seq = getattr(self, "_profileEditSeq", None)
        if seq == "move":
            source = getattr(self, "_profileMoveSource", None)
            self._profileMoveSource = None
            self._profileEditSeq = None
            if source is not None and source != node_id:
                self._applyProfileMove(source, node_id)
            return
        if seq == "branch":
            self._profileAppendBranchNode(node_id)
            return
        if seq == "main":
            self._profileAppendMainNode(node_id)
            return
        # Idle (no active sequence): a single left-click on a declared pass node
        # starts a move — the next click marks the free destination node.
        if seq is None and self._profileClassifyNode(node_id) in (
                "origin", "terminal", "through", "bifurcation"):
            self._profileStartMove(node_id)

    def _profileEditDoubleClick(self, point, button):
        from qgis.PyQt.QtCore import Qt

        self._syncActiveProfileToVisible()
        node_id = self._resolveProfileNode(point)
        if button == Qt.MouseButton.LeftButton:
            self._profileHandleDoubleClickNode(node_id)
        elif button == Qt.MouseButton.RightButton:
            self._profileHandleRightDoubleClickNode(node_id)

    def _profileHandleDoubleClickNode(self, node_id):
        # Left double-click shortcuts (editing on, not mid-tracing):
        #  - on an intermediate node: declare it as a pass node,
        #  - on a declared pass node: delete it and rebuild the path.
        if getattr(self, "_profileEditSeq", None) in ("main", "branch"):
            return
        if node_id is None:
            return
        # Cancel a move the first click of the double may have armed.
        self._profileEditSeq = None
        self._profileMoveSource = None
        role = self._profileClassifyNode(node_id)
        if role == "intermediate_path":
            self._applyProfileAdd(node_id)
        elif role in ("origin", "terminal", "through", "bifurcation"):
            self._applyProfileRemove(node_id)

    def _profileHandleRightDoubleClickNode(self, node_id):
        # Right double-click shortcuts on a declared pass node (same gating as the
        # context menu): an end node extends the path, an interior node starts a
        # branch. Only acts if the first right-click had deferred a context menu.
        if not getattr(self, "_profileContextPending", False):
            return
        self._profileContextPending = False
        self._profileContextToken = getattr(self, "_profileContextToken", 0) + 1  # cancel pending menu
        if node_id is None or not getattr(self, "_profileContextShortcuts", True):
            return
        role = self._profileClassifyNode(node_id)
        if role in ("origin", "terminal"):
            if self._profileNodeHasFreeLink(node_id):
                self._profileStartExtend(node_id)
        elif role in ("through", "bifurcation"):
            if self._profileNodeDegree(node_id) > 2 and self._profileNodeHasFreeLink(node_id):
                self._profileStartBranch(node_id)

    def _profileEditRightClick(self, point):
        self._syncActiveProfileToVisible()
        seq = getattr(self, "_profileEditSeq", None)
        if seq == "move":
            self._profileMoveSource = None
            self._profileEditSeq = None
            return
        node_id = self._resolveProfileNode(point) if point is not None else None
        if self._profileSequenceHasNodes(seq):
            self._profileFinishSequence()
            # A right-click on a profile node also opens its menu, so a forgotten
            # close doesn't swallow the click. Deferred like any other menu: a
            # right double-click (the usual way to close a trace) cancels it and
            # only closes the trace, without the extend/branch shortcut.
            if node_id is not None and self._profileClassifyNode(node_id):
                self._deferProfileContextMenu(node_id, shortcuts=False)
            return
        role = self._profileClassifyNode(node_id) if node_id else None
        if role in ("origin", "terminal", "through", "bifurcation"):
            # On a pass node, defer the menu so a double right-click (extend /
            # start branch) can be caught first. Other targets open it at once.
            self._deferProfileContextMenu(node_id)
        else:
            self._profileShowContextMenu(node_id)

    def _deferProfileContextMenu(self, node_id, shortcuts=True):
        from qgis.PyQt.QtCore import QTimer
        from qgis.PyQt.QtWidgets import QApplication

        # Keep the results map-tip from popping up during the deferral window.
        self._hideProfileMapTip()
        self._profilePendingContextNode = node_id
        self._profileContextPending = True
        self._profileContextShortcuts = shortcuts
        self._profileContextToken = getattr(self, "_profileContextToken", 0) + 1
        token = self._profileContextToken
        with suppress(Exception):
            QTimer.singleShot(QApplication.doubleClickInterval(),
                              lambda: self._profileShowPendingContextMenu(token))

    def _profileShowPendingContextMenu(self, token):
        if token != getattr(self, "_profileContextToken", None):
            return  # superseded by a double right-click or a newer right-click
        self._profileContextPending = False
        self._profileShowContextMenu(getattr(self, "_profilePendingContextNode", None))

    def _profileSequenceHasNodes(self, seq):
        if seq == "main":
            return bool(getattr(self, "_profileReferenceNodes", []) or [])
        if seq == "branch":
            return getattr(self, "_profileCurrentBranch", None) is not None
        return False

    def _profileShowContextMenu(self, node_id):
        from qgis.PyQt.QtWidgets import QMenu
        from qgis.PyQt.QtGui import QCursor

        role = self._profileClassifyNode(node_id)
        if not role:
            return
        entries = self._profileMenuEntries(role, node_id)
        if not entries:
            return
        menu = QMenu()
        mapping = {}
        for label, handler in entries:
            action = menu.addAction(label)
            mapping[action] = handler
        # The results map-tip is a top-level ToolTip window that would otherwise
        # paint over the menu; hide it before opening the menu.
        self._hideProfileMapTip()
        chosen = menu.exec(QCursor.pos())
        if chosen is not None and chosen in mapping:
            mapping[chosen]()

    def _hideProfileMapTip(self):
        with suppress(Exception):
            map_tip = getattr(self, "_mapTip", None)
            if map_tip is not None:
                map_tip.hide()

    def _profileMenuEntries(self, role, node_id):
        extend = (self.tr("Extend path"), lambda: self._profileStartExtend(node_id))
        branch = (self.tr("Create branch"), lambda: self._profileStartBranch(node_id))
        declare = (self.tr("Declare pass node"), lambda: self._profileDeclarePoint(node_id))
        move = (self.tr("Move pass node"), lambda: self._profileStartMove(node_id))
        remove = (self.tr("Delete pass node"), lambda: self._profileRemovePoint(node_id))
        start = (self.tr("Start new path here"), lambda: self._profileStartMain(node_id))
        if role == "start":
            return [start]
        if role == "intermediate_path":
            return [declare]
        if role not in ("origin", "terminal", "through", "bifurcation"):
            return []

        # Connectivity-driven options for declared pass nodes:
        #  - Extend is offered at an endpoint (origin/terminal) only when a
        #    converging line is still free. A connectivity-1 endpoint has its only
        #    line used, so it cannot extend (only move/delete).
        #  - Create branch is offered only at an interior node whose connectivity
        #    is > 2 and that still has a free converging line (a branch needs a
        #    line not already on a path). Connectivity 1/2 nodes never branch.
        #  - Move is always available. Delete is available except for a branch
        #    origin (a bifurcation anchors a branch and cannot be removed).
        degree = self._profileNodeDegree(node_id)
        has_free_link = self._profileNodeHasFreeLink(node_id)

        entries = []
        if role in ("origin", "terminal"):
            if has_free_link:
                entries.append(extend)
        elif role in ("through", "bifurcation"):
            if degree > 2 and has_free_link:
                entries.append(branch)
        entries.append(move)
        if role != "bifurcation":
            entries.append(remove)
        return entries

    def _profileClassifyNode(self, node_id):
        main = getattr(self, "_profilePath", None)
        tree_exists = bool(main and main["nodes"])
        if not tree_exists:
            return "start" if node_id else None
        if not node_id:
            return None
        path_target, _pb = self._profileTargetForNode(node_id, "path")
        if path_target is None:
            return None
        declared_target, _db = self._profileTargetForNode(node_id, "declared")
        if declared_target is None:
            return "intermediate_path"
        if node_id == main["nodes"][0]:
            return "origin"
        if self._isBranchOrigin(node_id):
            return "bifurcation"
        if self._profileIsTerminalWaypoint(node_id):
            return "terminal"
        return "through"

    def _profileIsTerminalWaypoint(self, node_id):
        main = getattr(self, "_profilePath", None)
        if main and main["nodes"]:
            if node_id == main["nodes"][-1] and node_id != main["nodes"][0]:
                return True
        for branch in getattr(self, "_profileBranches", []) or []:
            branch_path = branch.get("path")
            if branch_path and branch_path["nodes"] and node_id == branch_path["nodes"][-1]:
                return True
        return False

    def _profileStartMain(self, node_id):
        self._profileEditSeq = "main"
        self._profileExtendAtStart = False
        self.pushMessage(self.tr("Click nodes to trace the path; right-click to finish."), level=3)
        self._profileAppendMainNode(node_id)

    def _profileStartExtend(self, node_id):
        main = getattr(self, "_profilePath", None)
        if main and main["nodes"] and node_id in (main["nodes"][0], main["nodes"][-1]):
            self._profileEditSeq = "main"
            self._profileExtendAtStart = (node_id == main["nodes"][0])
            self.pushMessage(self.tr("Click nodes to trace the path; right-click to finish."), level=3)
            return
        for branch in getattr(self, "_profileBranches", []) or []:
            branch_path = branch.get("path")
            if branch_path and branch_path["nodes"] and node_id == branch_path["nodes"][-1]:
                self._profileCurrentBranch = branch
                self._profileEditSeq = "branch"
                self.pushMessage(self.tr("Click nodes to build the branch; right-click to finish."), level=3)
                return

    def _profileStartBranch(self, node_id):
        tree_distance = self._profileNodeTreeDistance(node_id)
        if tree_distance is None:
            return
        # Rule 3: a branch needs connectivity > 2 and a converging line still free
        # (the menu already enforces this; guard defensively).
        if self._profileNodeDegree(node_id) <= 2 or not self._profileNodeHasFreeLink(node_id):
            return
        if not isinstance(getattr(self, "_profileBranches", None), list):
            self._profileBranches = []
        branch = {"reference_nodes": [node_id], "offset": tree_distance, "path": None, "distances": None}
        self._profileBranches.append(branch)
        self._profileCurrentBranch = branch
        self._profileEditSeq = "branch"
        with suppress(ProfilePathError):
            self._recomputeBranch(branch)
        self.pushMessage(self.tr("Click nodes to build the branch; right-click to finish."), level=3)
        self._redrawProfile()

    def _profileStartMove(self, node_id):
        self._profileEditSeq = "move"
        self._profileMoveSource = node_id
        self.pushMessage(self.tr("Click the destination node for the pass point."), level=3)

    def _profileDeclarePoint(self, node_id):
        self._applyProfileAdd(node_id)

    def _profileRemovePoint(self, node_id):
        self._applyProfileRemove(node_id)

    def _profileAllPathNodes(self):
        """Every node currently on the profile (main path and all branch paths)."""
        nodes = set()
        main = getattr(self, "_profilePath", None)
        if main and main.get("nodes"):
            nodes.update(main["nodes"])
        for branch in getattr(self, "_profileBranches", []) or []:
            branch_path = branch.get("path")
            if branch_path and branch_path.get("nodes"):
                nodes.update(branch_path["nodes"])
        return nodes

    def _profileNodeDegree(self, node_id):
        """Connectivity of a node: number of lines converging on it."""
        adjacency = getattr(self, "_profileAdjacency", None) or {}
        return len(adjacency.get(node_id, []))

    def _profileUsedLinks(self):
        """Every link already part of a profile path (main path or branches)."""
        used = set()
        main = getattr(self, "_profilePath", None)
        if main:
            used.update(main.get("links") or [])
        for branch in getattr(self, "_profileBranches", []) or []:
            branch_path = branch.get("path")
            if branch_path:
                used.update(branch_path.get("links") or [])
        return used

    def _profileNodeHasFreeLink(self, node_id):
        """True if a line converging on the node is not yet part of any path."""
        adjacency = getattr(self, "_profileAdjacency", None) or {}
        used = self._profileUsedLinks()
        return any(lid not in used for lid, _neighbor in adjacency.get(node_id, []))

    def _profileAppendMainNode(self, node_id):
        refs = getattr(self, "_profileReferenceNodes", []) or []
        at_start = getattr(self, "_profileExtendAtStart", False)
        if refs and (refs[0] if at_start else refs[-1]) == node_id:
            return
        if node_id in self._profileAllPathNodes():
            self.pushMessage(
                self.tr("That node is already part of the current path and cannot be repeated."),
                level=1,
            )
            return
        if at_start:
            refs.insert(0, node_id)
        else:
            refs.append(node_id)
        self._profileReferenceNodes = refs
        try:
            self._recomputeProfileStructure()
        except ProfilePathError as ex:
            if at_start:
                refs.pop(0)
            else:
                refs.pop()
            self._profileReferenceNodes = refs
            if isinstance(ex, ProfileRepeatedNodeError):
                self.pushMessage(
                    self.tr("That node cannot be added because reaching it would pass again through "
                            "a node already in the path. Pick a different node."),
                    level=1,
                )
            else:
                self.pushMessage(
                    self.tr("Selected node is not connected to the previous one along the network."),
                    level=1,
                )
            return
        self._redrawProfile()

    def _profileAppendBranchNode(self, node_id):
        current = getattr(self, "_profileCurrentBranch", None)
        if current is None:
            return
        origin = (current.get("reference_nodes") or [None])[0]
        if node_id != origin and node_id in self._profileAllPathNodes():
            self.pushMessage(
                self.tr("That node is already part of the current path and cannot be repeated."),
                level=1,
            )
            return
        current["reference_nodes"].append(node_id)
        try:
            self._recomputeBranch(current)
        except ProfilePathError as ex:
            current["reference_nodes"].pop()
            if isinstance(ex, ProfileRepeatedNodeError):
                self.pushMessage(
                    self.tr("That node cannot be added because reaching it would pass again through "
                            "a node already in the path. Pick a different node."),
                    level=1,
                )
            else:
                self.pushMessage(
                    self.tr("Selected node is not connected to the branch along the network."),
                    level=1,
                )
            return
        self._redrawProfile()

    def _profileFinishSequence(self):
        current = getattr(self, "_profileCurrentBranch", None)
        if current is not None and len(current.get("reference_nodes") or []) < 2:
            self._profileBranches = [
                b for b in (getattr(self, "_profileBranches", []) or []) if b is not current
            ]
        self._profileEditSeq = None
        self._profileExtendAtStart = False
        self._profileMoveSource = None
        self._profileCurrentBranch = None
        self._redrawProfile()

    def _profileNodeTreeDistance(self, node):
        main_path = getattr(self, "_profilePath", None)
        if main_path and main_path["nodes"]:
            distance = node_distance(main_path["nodes"], self._profileDistances, node)
            if distance is not None:
                return distance
        for branch in getattr(self, "_profileBranches", []) or []:
            branch_path = branch.get("path")
            if branch_path and branch_path["nodes"]:
                distance = node_distance(branch_path["nodes"], branch["distances"], node)
                if distance is not None:
                    return distance
        return None

    def _recomputeBranch(self, branch):
        self._rebuildProfilePaths()

    @staticmethod
    def _originOffset(origin, built):
        for nodes, distances in built:
            distance = node_distance(nodes, distances, origin)
            if distance is not None:
                return distance
        return None

    def _rebuildProfilePaths(self):
        adjacency = getattr(self, "_profileAdjacency", None)
        if adjacency is None:
            raise ProfilePathError("No network topology available")
        link_lengths = getattr(self, "_profileLinkLengths", {})
        main = build_profile_path(adjacency, getattr(self, "_profileReferenceNodes", []) or [])
        main_distances = cumulative_distances(main["links"], link_lengths)
        used_links = set(main["links"])
        used_nodes = set(main["nodes"])
        built = [(main["nodes"], main_distances)]
        results = []
        for branch in getattr(self, "_profileBranches", []) or []:
            refs = branch.get("reference_nodes") or []
            if not refs:
                raise ProfilePathError("Empty branch")
            origin = refs[0]
            offset = self._originOffset(origin, built)
            if offset is None:
                raise ProfilePathError("Branch origin is not on the profile")
            path = build_profile_path(
                adjacency, refs,
                excluded_links=used_links,
                excluded_nodes=used_nodes - {origin},
            )
            for node in path["nodes"]:
                if node != origin and node in used_nodes:
                    raise ProfileRepeatedNodeError("Branch reuses an already declared node")
            distances = [offset + d for d in cumulative_distances(path["links"], link_lengths)]
            results.append((branch, path, offset, distances))
            used_links |= set(path["links"])
            used_nodes |= set(path["nodes"])
            built.append((path["nodes"], distances))
        self._profilePath = main
        self._profileDistances = main_distances
        for branch, path, offset, distances in results:
            branch["path"] = path
            branch["offset"] = offset
            branch["distances"] = distances

    def _profileTargetForNode(self, node_id, mode):
        if mode == "declared":
            if node_id in (getattr(self, "_profileReferenceNodes", []) or []):
                return ("main", None)
            for branch in getattr(self, "_profileBranches", []) or []:
                if node_id in (branch.get("reference_nodes") or []):
                    return ("branch", branch)
        else:
            main_path = getattr(self, "_profilePath", None)
            if main_path and node_id in main_path["nodes"]:
                return ("main", None)
            for branch in getattr(self, "_profileBranches", []) or []:
                branch_path = branch.get("path")
                if branch_path and node_id in branch_path["nodes"]:
                    return ("branch", branch)
        return (None, None)

    def _applyProfileAdd(self, node_id):
        target, branch = self._profileTargetForNode(node_id, "path")
        if target == "main":
            path = getattr(self, "_profilePath", None)
            if not path or not path["nodes"]:
                return
            try:
                new_path = add_pass_node(path, node_id)
            except ProfilePathError:
                self.pushMessage(self.tr("Pick an intermediate node of the current profile path."), level=1)
                return
            self._profilePath = new_path
            self._profileReferenceNodes = reference_nodes_from_path(new_path)
            self._profileDistances = cumulative_distances(new_path["links"], getattr(self, "_profileLinkLengths", {}))
            self._redrawProfile()
        elif target == "branch":
            with suppress(ProfilePathError):
                new_bp = add_pass_node(branch["path"], node_id)
                branch["path"] = new_bp
                branch["reference_nodes"] = reference_nodes_from_path(new_bp)
                local = cumulative_distances(new_bp["links"], getattr(self, "_profileLinkLengths", {}))
                branch["distances"] = [branch["offset"] + d for d in local]
                self._redrawProfile()
        else:
            self.pushMessage(self.tr("Pick an intermediate node of the current profile path."), level=1)

    def _isBranchOrigin(self, node_id):
        for b in getattr(self, "_profileBranches", []) or []:
            refs = b.get("reference_nodes") or []
            if refs and refs[0] == node_id:
                return True
        return False

    def _applyProfileRemove(self, node_id):
        if self._isBranchOrigin(node_id):
            self.pushMessage(
                self.tr("This point starts a branch and cannot be removed. Trim the branch from its far end first."),
                level=1,
            )
            return
        if self._trimBranchFromEnd(node_id):
            return
        target, branch = self._profileTargetForNode(node_id, "declared")
        if target == "main":
            previous = list(getattr(self, "_profileReferenceNodes", []) or [])
            self._profileReferenceNodes = remove_pass_node(previous, node_id)
            try:
                self._recomputeProfileStructure()
            except ProfilePathError:
                self._profileReferenceNodes = previous
                with suppress(ProfilePathError):
                    self._recomputeProfileStructure()
                return
            self._redrawProfile()
        elif target == "branch":
            refs = list(branch.get("reference_nodes") or [])
            if len(refs) <= 2:
                self._profileBranches = [b for b in (getattr(self, "_profileBranches", []) or []) if b is not branch]
            else:
                branch["reference_nodes"] = [n for n in refs if n != node_id]
                try:
                    self._rebuildProfilePaths()
                except ProfilePathError:
                    branch["reference_nodes"] = refs
                    with suppress(ProfilePathError):
                        self._rebuildProfilePaths()
                    return
            self._redrawProfile()
        else:
            self.pushMessage(self.tr("Pick a declared profile point to remove."), level=1)

    def _trimBranchFromEnd(self, node_id):
        """Removing the end node of a branch removes the whole branch, back to
        the nearest sub-branch hanging from it or, if none, to its origin. A
        branch extended from its end is one branch, so the extension and what was
        there before go together. The main path is not affected.

        Returns True if node_id was a branch end and the trim was applied.
        """
        branches = list(getattr(self, "_profileBranches", []) or [])
        branch = next(
            (b for b in branches
             if b.get("path") and len(b["path"]["nodes"]) > 1 and node_id == b["path"]["nodes"][-1]),
            None,
        )
        if branch is None:
            return False

        sub_origins = {(b.get("reference_nodes") or [None])[0] for b in branches if b is not branch}
        nodes = branch["path"]["nodes"]
        is_ref = branch["path"]["is_reference"]
        stop = next((i for i in range(len(nodes) - 2, 0, -1) if nodes[i] in sub_origins), None)

        previous_refs = list(branch.get("reference_nodes") or [])
        if stop is None:
            self._profileBranches = [b for b in branches if b is not branch]
        else:
            branch["reference_nodes"] = [n for i, n in enumerate(nodes) if i < stop and is_ref[i]] + [nodes[stop]]
        try:
            self._rebuildProfilePaths()
        except ProfilePathError:
            self._profileBranches = branches
            branch["reference_nodes"] = previous_refs
            with suppress(ProfilePathError):
                self._rebuildProfilePaths()
            return True
        self._redrawProfile()
        return True

    def _applyProfileMove(self, node_id, new_node_id):
        if node_id == new_node_id:
            return
        main_refs = list(getattr(self, "_profileReferenceNodes", []) or [])
        branches = getattr(self, "_profileBranches", []) or []
        in_main = node_id in main_refs
        in_branch = any(node_id in (b.get("reference_nodes") or []) for b in branches)
        if not in_main and not in_branch:
            self.pushMessage(self.tr("Only declared profile points can be moved."), level=1)
            return

        # Rule 4: a pass node that anchors a branch can only move to a node with
        # equal or higher connectivity (so it can still host the branch). The
        # no-overlap requirement is enforced by the rebuild below.
        if self._isBranchOrigin(node_id) and \
                self._profileNodeDegree(new_node_id) < self._profileNodeDegree(node_id):
            self.pushMessage(
                self.tr("A branching point can only be moved to a node with the same or higher connectivity."),
                level=1,
            )
            return

        prev_main = main_refs
        prev_branch_refs = [list(b.get("reference_nodes") or []) for b in branches]

        self._profileReferenceNodes = [new_node_id if n == node_id else n for n in main_refs]
        for b in branches:
            refs = b.get("reference_nodes") or []
            if node_id in refs:
                b["reference_nodes"] = [new_node_id if n == node_id else n for n in refs]

        try:
            self._rebuildProfilePaths()
        except ProfilePathError:
            self._profileReferenceNodes = prev_main
            for b, refs in zip(branches, prev_branch_refs):
                b["reference_nodes"] = refs
            with suppress(ProfilePathError):
                self._rebuildProfilePaths()
            self.pushMessage(
                self.tr("The point cannot be moved there without reusing already declared pipes or nodes."),
                level=1,
            )
            return
        self._redrawProfile()

    def _branchHasDerivations(self, branch):
        branch_nodes = set((branch.get("path") or {}).get("nodes") or [])
        if not branch_nodes:
            branch_nodes = set(branch.get("reference_nodes") or [])
        origin = (branch.get("reference_nodes") or [None])[0]
        branch_nodes.discard(origin)
        for other in getattr(self, "_profileBranches", []) or []:
            if other is branch:
                continue
            other_origin = (other.get("reference_nodes") or [None])[0]
            if other_origin in branch_nodes:
                return True
        return False

    def _onProfileCurveDelete(self, dock, label):
        self._activateProfile(dock)
        branches = getattr(self, "_profileBranches", []) or []
        for i in range(len(branches)):
            if label == (self.tr("Branch") + " " + str(i + 1)):
                if self._branchHasDerivations(branches[i]):
                    self.pushMessage(
                        self.tr("This branch has derivations. Remove them first from their far ends."),
                        level=1,
                    )
                    return
                self._profileBranches = [b for j, b in enumerate(branches) if j != i]
                self._redrawProfile()
                return
        sec_key = dock.currentSecondaryVariableKey()
        if sec_key and label == self._profileVariableDisplay(sec_key):
            dock.setSecondaryVariableKey("")
            self._redrawProfile()

    def _resolveProfileNode(self, point):
        from qgis.core import QgsRectangle

        tolerance = self.iface.mapCanvas().getCoordinateTransform().mapUnitsPerPixel() * 10
        rect = QgsRectangle(point.x() - tolerance, point.y() - tolerance,
                            point.x() + tolerance, point.y() + tolerance)
        for identifier in _NODE_LAYER_IDENTIFIERS:
            layer = self._profileLayerByIdentifier(identifier)
            if layer is None:
                continue
            idField = QGISRedFieldUtils().getIdFieldName(layer)
            for feature in layer.getFeatures(rect):
                return str(feature.attribute(idField))
        return None

    def _profileLayerByIdentifier(self, identifier):
        from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils

        for layer in QGISRedLayerUtils().getLayers():
            if layer.customProperty("qgisred_identifier") == identifier:
                return layer
        return None

    def _profileMetadata(self):
        from ..ui.analysis.qgisred_results_binary import getOut_Metadata

        out_path = self._outFilePath()
        if not os.path.exists(out_path):
            return None
        with open(out_path, "rb") as f:
            return getOut_Metadata(f, include_lengths=True, include_geometry=True)

    def _recomputeProfileStructure(self):
        meta = self._profileMetadata()
        if not meta:
            raise ProfilePathError("No results metadata available")
        adjacency = build_adjacency_from_meta(meta)
        self._profileAdjacency = adjacency
        self._profileLinkLengths = {
            meta["link_ids"][i]: (meta["link_lengths"][i] if meta["link_lengths"] else 0.0)
            for i in range(len(meta["link_ids"]))
        }
        self._profileNodeElev = {
            meta["node_ids"][i]: (meta["node_elevations"][i] if meta["node_elevations"] else 0.0)
            for i in range(len(meta["node_ids"]))
        }
        node_ids = meta["node_ids"]
        self._profileNodeTypes = {
            node_ids[i]: meta["node_types"][i] for i in range(len(node_ids))
        }
        self._profileLinkTypes = {
            meta["link_ids"][i]: meta["link_types"][i] for i in range(len(meta["link_ids"]))
        }
        self._profileLinkEndpoints = {
            meta["link_ids"][i]: (node_ids[meta["link_from"][i]], node_ids[meta["link_to"][i]])
            for i in range(len(meta["link_ids"]))
            if 0 <= meta["link_from"][i] < len(node_ids) and 0 <= meta["link_to"][i] < len(node_ids)
        }
        self._profileReportStart = meta["report_start"]
        self._profileReportStep = meta["report_step"]

        self._rebuildProfilePaths()

    def _profileTimeSource(self):
        source = getattr(self, "_profileSourceCache", None)
        if source is None:
            with suppress(Exception):
                source = self._getTimeSeriesSource()
            self._profileSourceCache = source
        return source

    def _profileCurrentTimeSeconds(self):
        dock = getattr(self, "ResultDockwidget", None)
        index = 0
        if dock is not None:
            with suppress(Exception):
                index = max(0, dock.cbTimes.currentIndex())
        source = self._profileTimeSource()
        if source:
            times = source.get("times") or []
            if 0 <= index < len(times):
                return times[index]
        report_start = getattr(self, "_profileReportStart", 0)
        report_step = getattr(self, "_profileReportStep", 3600)
        return report_start + index * report_step

    def _profileTimeText(self):
        dock = getattr(self, "ResultDockwidget", None)
        if dock is not None:
            with suppress(Exception):
                text = dock.cbTimes.currentText()
                if text and text.strip():
                    return text.strip()
        with suppress(Exception):
            from ..ui.analysis.qgisred_results_data import seconds_to_time_str_no_seconds
            return seconds_to_time_str_no_seconds(int(self._profileCurrentTimeSeconds()))
        return ""

    def _profileNodeValues(self, key):
        if key == "Elevation":
            return dict(getattr(self, "_profileNodeElev", {}))
        source = self._profileTimeSource()
        seconds = self._profileCurrentTimeSeconds()
        if source and source.get("kind") == "hyd":
            from ..ui.analysis.qgisred_results_hyd import getHyd_TimeNodesProperties

            data = getHyd_TimeNodesProperties(source["hyd_path"], source["out_path"], seconds)
        else:
            from ..ui.analysis.qgisred_results_binary import getOut_TimeNodesProperties

            data = getOut_TimeNodesProperties(self._outFilePath(), seconds)
        return {nid: props.get(key) for nid, props in data.items()}

    def _profileLinkProperties(self):
        source = self._profileTimeSource()
        seconds = self._profileCurrentTimeSeconds()
        if source and source.get("kind") == "hyd":
            from ..ui.analysis.qgisred_results_hyd import getHyd_TimeLinksProperties

            return getHyd_TimeLinksProperties(source["hyd_path"], source["out_path"], seconds)
        from ..ui.analysis.qgisred_results_binary import getOut_TimeLinksProperties

        return getOut_TimeLinksProperties(self._outFilePath(), seconds)

    def _profileLinkLosses(self):
        return {lid: (props.get("HeadLoss") or 0.0) for lid, props in self._profileLinkProperties().items()}

    def _redrawProfile(self):
        dock = self._activeDock()
        path = getattr(self, "_profilePath", None)
        self._profileSourceCache = None
        if dock is None:
            return
        with suppress(Exception):
            dock.setQualityDisplayName(self._profileQualityLabel())
        if not path or not path["nodes"]:
            dock.clearPlot()
            self._drawProfileHighlight()
            return

        nodes = path["nodes"]
        links = path["links"]
        is_reference = path["is_reference"]
        distances = self._profileDistances
        reference_indices = {i for i, r in enumerate(is_reference) if r}
        key = dock.currentVariableKey()

        node_id_strs = [str(n) for n in nodes]
        series = []
        if key == "HeadLoss":
            losses = self._profileLinkLosses()
            values = cumulative_link_losses(links, losses)
            points = [(distances[i], values[i]) for i in range(len(nodes))]
            series.append({
                "label": self.tr("Accumulated head loss"),
                "display_label": self._profileVariableDisplayWithUnit("HeadLoss"),
                "points": points,
                "reference_indices": reference_indices,
                "node_ids": node_id_strs,
                "color": self._profileVariableColor("HeadLoss"),
                "fill": False,
                "symbols_mode": "full",
            })
            y_label = self._profileVariableDisplayWithUnit("HeadLoss")
        else:
            node_values = self._profileNodeValues(key)
            samples = sample_node_variable(nodes, distances, node_values, is_reference)
            points = [(s["distance"], s["value"]) for s in samples]
            series.append({
                "label": self._profileVariableDisplay(key),
                "display_label": self._profileVariableDisplayWithUnit(key),
                "points": points,
                "reference_indices": reference_indices,
                "node_ids": node_id_strs,
                "color": self._profileVariableColor(key),
                "fill": key == "Elevation",
                "symbols_mode": "full",
                "variable": key,
            })
            if key == "Head":
                elevation_samples = sample_node_variable(
                    nodes, distances, getattr(self, "_profileNodeElev", {}), is_reference
                )
                elevation_points = [(s["distance"], s["value"]) for s in elevation_samples]
                series.append({
                    "label": self.tr("Elevation"),
                    "display_label": self._profileVariableDisplayWithUnit("Elevation"),
                    "points": elevation_points,
                    "reference_indices": reference_indices,
                    "node_ids": node_id_strs,
                    "color": self._profileVariableColor("Elevation"),
                })
                y_label = label_with_unit(
                    joined_labels([
                        self._profileVariableDisplay("Elevation"),
                        self._profileVariableDisplay("Head"),
                    ]),
                    self._profileVariableUnit("Head"),
                )
            else:
                y_label = self._profileVariableDisplayWithUnit(key)

        secondary_key = dock.currentSecondaryVariableKey()
        y_right_label = ""
        if secondary_key and secondary_key != key and not (key == "Head" and secondary_key == "Elevation"):
            with suppress(Exception):
                sec_points = self._profileVariablePoints(secondary_key, nodes, links, distances, is_reference)
                series.append({
                    "label": self._profileVariableDisplay(secondary_key),
                    "display_label": self._profileVariableDisplayWithUnit(secondary_key),
                    "points": sec_points,
                    "reference_indices": reference_indices,
                    "node_ids": node_id_strs,
                    "color": self._profileVariableColor(secondary_key),
                    "y_axis": "right",
                    "variable": secondary_key,
                    "fill": False,
                    "deletable": True,
                    "symbols_mode": "arrows",
                })
                y_right_label = self._profileVariableDisplayWithUnit(secondary_key)

        with suppress(Exception):
            self._pushProfileTable(dock, series, nodes, distances, key)
        for s in series:
            s["path_key"] = MAIN_PATH_KEY
            s["path_label"] = self.tr("Main path")
        with suppress(Exception):
            self._appendProfileBranchSeries(series, key)
        with suppress(Exception):
            self._attachProfileFieldData(dock, series)
        time_text = self._profileTimeText()
        if time_text:
            title = self.tr("Longitudinal profiles at {0}").format(time_text)
        else:
            title = self.tr("Longitudinal profiles")
        dock.setSeries(series, title, self._profileDistanceDisplay(), y_label, y_right_label)
        self._drawProfileHighlight()
        with suppress(Exception):
            self._applyProfileStableRanges(dock, key, secondary_key)
        with suppress(Exception):
            self._applyProfileEnvelope(dock, key, secondary_key, nodes, links, distances)
        with suppress(Exception):
            self._applyProfileSymbols(dock, nodes, links)

    def _profileVariablePoints(self, key, nodes, links, distances, is_reference):
        if key == "HeadLoss":
            losses = self._profileLinkLosses()
            values = cumulative_link_losses(links, losses)
            return [(distances[i], values[i]) for i in range(len(nodes))]
        node_values = self._profileNodeValues(key)
        samples = sample_node_variable(nodes, distances, node_values, is_reference)
        return [(s["distance"], s["value"]) for s in samples]

    def _profileVariableLabel(self, key):
        return {
            "Elevation": "Elevation",
            "Head": "Head",
            "Pressure": "Pressure",
            "Quality": "Quality",
            "HeadLoss": "Accumulated head loss",
        }.get(key, key)

    def _profileQualityLabel(self):
        dock = getattr(self, "ResultDockwidget", None)
        with suppress(Exception):
            name = getattr(dock, "lbl_quality", "") if dock is not None else ""
            if name:
                return name
        with suppress(Exception):
            from ..tools.utils.qgisred_project_utils import QGISRedProjectUtils
            name = QGISRedProjectUtils.getQualityDisplayName()
            if name:
                return name
        return self.tr("Quality")

    def _profileVariableDisplay(self, key):
        if key == "Quality":
            return self._profileQualityLabel()
        # Literal tr() calls on purpose: pylupdate5 cannot see strings passed through a variable and marks them obsolete.
        names = {
            "Elevation": self.tr("Elevation"),
            "Head": self.tr("Head"),
            "Pressure": self.tr("Pressure"),
            "HeadLoss": self.tr("Accumulated head loss"),
        }
        return names.get(key, self.tr(self._profileVariableLabel(key)))

    def _profileVariableUnit(self, key):
        field = PROFILE_VARIABLE_UNIT_FIELDS.get(key)
        if not field:
            return ""
        with suppress(Exception):
            return QGISRedFieldUtils().getUnitAbbreviation(field[0], field[1]) or ""
        return ""

    def _profileDistanceUnit(self):
        with suppress(Exception):
            return QGISRedFieldUtils().getUnitAbbreviation(
                PROFILE_DISTANCE_UNIT_FIELD[0], PROFILE_DISTANCE_UNIT_FIELD[1]
            ) or ""
        return ""

    def _profileDistanceDisplay(self):
        return label_with_unit(self.tr("Distance"), self._profileDistanceUnit())

    def _profileVariableDisplayWithUnit(self, key):
        return label_with_unit(self._profileVariableDisplay(key), self._profileVariableUnit(key))

    def _pushProfileTable(self, dock, series, nodes, distances, key):
        headers = [self.tr("Id"), self._profileDistanceDisplay()] + [
            s.get("display_label") or s["label"] for s in series
        ]
        add_envelope = self._profileEnvelopeActive(key)
        stat_max, stat_min = ({}, {})
        loss_max = loss_min = None
        if add_envelope:
            headers += [self.tr("Maximum"), self.tr("Max. time"), self.tr("Minimum"), self.tr("Min. time")]
            if key == "HeadLoss":
                # Accumulated loss has no per-node stat: use the accumulated max/min band.
                links = (getattr(self, "_profilePath", {}) or {}).get("links") or []
                lstat_max, lstat_min = self._profileLinkStats()
                max_points, min_points = self._lossEnvelopePoints(links, distances, nodes, lstat_max, lstat_min)
                loss_max = [v for _d, v in max_points]
                loss_min = [v for _d, v in min_points]
            else:
                stat_max, stat_min = self._profileStats()
        rows = []
        for i, node in enumerate(nodes):
            row = [str(node), format_profile_value(distances[i])]
            for s in series:
                value = s["points"][i][1] if i < len(s["points"]) else None
                row.append(format_profile_value(value))
            if add_envelope and key == "HeadLoss":
                row += [
                    format_profile_value(loss_max[i] if loss_max and i < len(loss_max) else None),
                    "-",
                    format_profile_value(loss_min[i] if loss_min and i < len(loss_min) else None),
                    "-",
                ]
            elif add_envelope:
                mx = stat_max.get(node, {}).get(key, {})
                mn = stat_min.get(node, {}).get(key, {})
                row += [
                    format_profile_value(mx.get("Value")),
                    self._formatStatTime(mx.get("Time")),
                    format_profile_value(mn.get("Value")),
                    self._formatStatTime(mn.get("Time")),
                ]
            rows.append(row)
        dock.setTableData(headers, rows)

    def _formatStatTime(self, seconds):
        if seconds is None or seconds < 0:
            return "-"
        from ..ui.analysis.qgisred_results_data import seconds_to_time_str_no_seconds

        dock = getattr(self, "ResultDockwidget", None)
        start_date = getattr(dock, "_startDate", None)
        if start_date is not None and getattr(dock, "civilMode", False):
            from ..ui.analysis.timeseries_time_utils import format_civil_time

            with suppress(Exception):
                return format_civil_time(
                    seconds / 3600.0,
                    dock._startClockSeconds,
                    include_seconds=False,
                    am_pm=bool(getattr(dock, "amPmFormat", False)),
                    start_date=start_date,
                )
        with suppress(Exception):
            return seconds_to_time_str_no_seconds(int(seconds))
        return "-"

    def _profileVariableColor(self, key):
        from qgis.PyQt.QtGui import QColor

        hex_color = profile_variable_color_hex(key)
        return QColor(hex_color) if hex_color else None

    def _appendProfileBranchSeries(self, series, key):
        branches = getattr(self, "_profileBranches", []) or []
        if not branches:
            return
        node_values = None
        losses = None
        if key == "HeadLoss":
            losses = self._profileLinkLosses()
        else:
            node_values = self._profileNodeValues(key)
        for i, branch in enumerate(branches):
            branch_path = branch.get("path")
            if not branch_path or len(branch_path["nodes"]) < 2:
                continue
            branch_nodes = branch_path["nodes"]
            branch_distances = branch["distances"]
            branch_is_reference = branch_path["is_reference"]
            reference_indices = {j for j, r in enumerate(branch_is_reference) if r}
            if key == "HeadLoss":
                values = cumulative_link_losses(branch_path["links"], losses)
                points = [(branch_distances[j], values[j]) for j in range(len(branch_nodes))]
            else:
                samples = sample_node_variable(branch_nodes, branch_distances, node_values, branch_is_reference)
                points = [(s["distance"], s["value"]) for s in samples]
            branch_label = self.tr("Branch") + " " + str(i + 1)
            branch_key = "branch_{}".format(i)
            series.append({
                "label": branch_label,
                "readout_label": self._profileVariableDisplayWithUnit(key),
                "points": points,
                "reference_indices": reference_indices,
                "node_ids": [str(n) for n in branch_nodes],
                "color": self._profileVariableColor(key),
                "fill": key == "Elevation",
                "deletable": True,
                "path_key": branch_key,
                "path_label": branch_label,
                "symbols_mode": "full",
                "variable": key,
            })
            if key == "Head":
                elev_samples = sample_node_variable(
                    branch_nodes, branch_distances, getattr(self, "_profileNodeElev", {}), branch_is_reference
                )
                elev_points = [(s["distance"], s["value"]) for s in elev_samples]
                series.append({
                    "label": self.tr("Elevation"),
                    "display_label": self._profileVariableDisplayWithUnit("Elevation"),
                    "points": elev_points,
                    "reference_indices": reference_indices,
                    "node_ids": [str(n) for n in branch_nodes],
                    "color": self._profileVariableColor("Elevation"),
                    "path_key": branch_key,
                    "path_label": branch_label,
                })

    def _drawProfileHighlight(self):
        from qgis.gui import QgsRubberBand, QgsVertexMarker
        from qgis.core import Qgis, QgsPointXY
        from qgis.PyQt.QtGui import QColor
        from ..compat import VERTEX_ICON_CIRCLE

        self._clearProfileHighlight()
        if getattr(self, "_profileFocusCeded", False):
            return
        dock = self._activeDock()
        if dock is not None and not dock.isVisible():
            return
        path = getattr(self, "_profilePath", None)
        if not path or not path["nodes"]:
            return

        canvas = self.iface.mapCanvas()
        link_ids = {str(lid) for lid in path["links"]}
        reference_ids = {
            path["nodes"][i] for i in range(len(path["nodes"])) if path["is_reference"][i]
        }
        for branch in getattr(self, "_profileBranches", []) or []:
            branch_path = branch.get("path")
            if branch_path and branch_path["nodes"]:
                link_ids |= {str(lid) for lid in branch_path["links"]}
                reference_ids |= {
                    branch_path["nodes"][j]
                    for j in range(len(branch_path["nodes"]))
                    if branch_path["is_reference"][j]
                }

        if link_ids:
            band = None
            for identifier in _LINK_LAYER_IDENTIFIERS:
                layer = self._profileLayerByIdentifier(identifier)
                if layer is None:
                    continue
                idField = QGISRedFieldUtils().getIdFieldName(layer)
                for feature in layer.getFeatures():
                    if str(feature.attribute(idField)) not in link_ids:
                        continue
                    if band is None:
                        band = QgsRubberBand(canvas, Qgis.GeometryType.Line)
                        band.setColor(QColor(_PATH_HIGHLIGHT_RGB[0], _PATH_HIGHLIGHT_RGB[1],
                                             _PATH_HIGHLIGHT_RGB[2], 220))
                        band.setWidth(5)
                        self._profileHighlights.append(band)
                    band.addGeometry(feature.geometry(), layer)

        node_geoms = self._profileNodeGeometries(reference_ids)
        for geom in node_geoms:
            marker = QgsVertexMarker(canvas)
            marker.setColor(QColor(255, 127, 0))
            marker.setIconSize(18)
            marker.setIconType(VERTEX_ICON_CIRCLE)
            marker.setPenWidth(3)
            marker.setCenter(QgsPointXY(geom.asPoint()))
            self._profileMarkers.append(marker)

    def _profileNodeGeometries(self, node_ids):
        geoms = []
        remaining = set(node_ids)
        for identifier in _NODE_LAYER_IDENTIFIERS:
            if not remaining:
                break
            layer = self._profileLayerByIdentifier(identifier)
            if layer is None:
                continue
            idField = QGISRedFieldUtils().getIdFieldName(layer)
            for feature in layer.getFeatures():
                fid = str(feature.attribute(idField))
                if fid in remaining:
                    geoms.append(feature.geometry())
                    remaining.discard(fid)
        return geoms

    def _clearProfileHighlight(self):
        for band in getattr(self, "_profileHighlights", []) or []:
            with suppress(Exception):
                band.reset()
                self.iface.mapCanvas().scene().removeItem(band)
        for marker in getattr(self, "_profileMarkers", []) or []:
            with suppress(Exception):
                self.iface.mapCanvas().scene().removeItem(marker)
        self._profileHighlights = []
        self._profileMarkers = []
        self._clearProfileMapHover()


for _attr, _field in _PROFILE_STATE_FIELDS.items():
    setattr(ProfileSection, _attr, _profile_state_property(_field))
