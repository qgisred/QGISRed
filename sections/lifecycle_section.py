# -*- coding: utf-8 -*-
"""Lifecycle section for QGISRed (__init__, initGui, unload, dependencies, updates)."""

from contextlib import suppress
import os
import tempfile
import uuid
import json
import urllib.error
import urllib.request
import urllib.parse
import ssl

from qgis.core import Qgis, QgsProject, QgsMessageLog, QgsApplication, QgsTask, QgsSettings
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QLabel, QMessageBox, QMenu, QToolButton, QProgressDialog
from qgis.PyQt.QtCore import Qt, QTranslator, qVersion, QCoreApplication, QTimer
from ..compat import QAction, QGIS_INFO

from .. import resources3x  # noqa: F401  (registers Qt resources)
from ..tools.utils.qgisred_filesystem_utils import QGISRedFileSystemUtils
from ..tools.utils.qgisred_temp_folders import removeStaleTempFolders
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..tools.dependencies._canvas_guard import installCanvasGuard, mapCanvasesOf
from ..ui.queries.qgisred_element_explorer_dock import QGISRedElementExplorerDock
from ..ui.general.qgisred_news_dialog import QGISRedNewsDialog
from ..tools.utils.qgisred_stale_layer_manager import StaleLayerManager
from ..tools.utils.qgisred_styling_utils import QGISRedStylingUtils
from ..tools.utils.qgisred_highlight_manager import QGISRedHighlightManager
from ..tools.utils.qgisred_maptip import QGISRedMapTip

# Sentinel for "the /PythonPlugins/QGISRed setting does not exist" — a plain None/False default
# would be indistinguishable from a real stored value of None/False. Shared between unload()
# and _offerToRemoveDependencies(), which must compare against the very same object.
_SETTING_MISSING = object()
_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LifecycleSection:
    """Plugin lifecycle: __init__, tr, action builders, initGui, cleanupDocks, unload,
    setCulture, getVersion, checkDependencies, checkForNews, runNewsDialog,
    removeTempFolders."""

    def __init__(self, iface):
        """Constructor.
        :param iface: An interface instance that will be passed to this class
            which provides the hook by which you can manipulate the QGIS
            application at run time.
        :type iface: QgisInterface
        """
        # Save reference to the QGIS interface
        self.iface = iface
        self.isUnloading = False  # Flag to prevent DLL calls during shutdown
        # Set True by aboutToQuit (see initGui). Read in unload() to tell a real QGIS shutdown
        # apart from a plain disable/uninstall/Plugin-Reloader reload, none of which fire it.
        self._qgisIsQuitting = False

        # initialize plugin directory (sections/ is one level below the plugin root)
        self.plugin_dir = os.path.dirname(os.path.dirname(__file__))
        # initialize locale
        locale = QgsApplication.locale()[0:2]
        locale_path = os.path.join(self.plugin_dir, "i18n", "qgisred_{}.qm".format(locale))

        if os.path.exists(locale_path):
            self.translator = QTranslator()
            self.translator.load(locale_path)

            if qVersion() > "4.3.3":
                QCoreApplication.installTranslator(self.translator)

        self.iface.initializationCompleted.connect(self.updateCheckables)
        # Declare instance attributes
        self.actions = []
        # Menu
        self.qgisredmenu = QMenu("&QGISRed", self.iface.mainWindow().menuBar())
        actions = self.iface.mainWindow().menuBar().actions()
        lastAction = actions[-1]
        self.iface.mainWindow().menuBar().insertMenu(lastAction, self.qgisredmenu)
        # Toolbar
        self.toolbar = self.iface.addToolBar("QGISRed")
        self.toolbar.setObjectName("QGISRed")
        # Status Bar
        self.unitsButton = QToolButton()
        self.unitsButton.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        icon = QIcon(":/images/iconGeneralMenu.svg")
        self.unitsAction = QAction(icon, "QGISRed: LPS | H-W", None)
        self.unitsAction.setToolTip(self.tr("Click to change it"))
        self.unitsAction.triggered.connect(self.runAnalysisOptions)
        self.actions.append(self.unitsAction)
        self.unitsButton.setDefaultAction(self.unitsAction)
        self.iface.mainWindow().statusBar().addWidget(self.unitsButton)
        # The scenario of the repository that the project holds; hidden while the project has none
        self.scenarioLabel = QLabel()
        self.iface.mainWindow().statusBar().addWidget(self.scenarioLabel)
        self.scenarioLabel.hide()

        # News system state (populated by checkForNews, reused by runNewsDialog)
        self._latestNewsId = None
        self._latestNewsTitle = None
        self._latestNewsHtml = None
        self._newsTask = None

    # All contexts that pylupdate5 assigns to section classes (since they are not QObject
    # subclasses, self.tr() always resolves here via MRO instead of using the class name).
    _SECTION_CONTEXTS = [
        "QGISRed",
        "MenuSection",
        "LifecycleSection",
        "AnalysisSection",
        "DebugValidationSection",
        "DigitalTwinSection",
        "LayerManagementSection",
        "NetworkEditingSection",
        "ProjectManagementSection",
        "ToolsSection",
        "UtilsSection",
        "ProfileSection",
        "CriticalitySection",
        "ScenarioComparisonSection",
        "FlowPathsSection",
        "FeaturedValuesSection",
    ]

    def tr(self, message):
        """Get the translation for a string using Qt translation API.
        We implement this ourselves since we do not inherit QObject.
        Searches all section contexts because pylupdate5 assigns each class its own
        context, but self.tr() always resolves to this method via Python's MRO.
        :param message: String for translation.
        :type message: str, QString
        :returns: Translated version of message.
        :rtype: QString
        """
        # noinspection PyTypeChecker,PyArgumentList,PyCallByClass
        for ctx in self._SECTION_CONTEXTS:
            result = QCoreApplication.translate(ctx, message)
            if result != message:
                return result
        return message

    def _make_action(self, icon_path, text, callback, checkable=False, enabled_flag=True, parent=None):
        """Create a QAction, connect its callback and register it in self.actions."""
        action = QAction(QIcon(icon_path), text, parent)
        action.triggered.connect(callback)
        action.setEnabled(enabled_flag)
        action.setCheckable(checkable)
        self.actions.append(action)
        return action

    def setup_dropdown_button(self, action, button, toolbar):
        """Configure *button* (QToolButton) as a dropdown and add it as a widget to *toolbar*.
        Creates a fresh QMenu for the button. The header action itself is NOT added
        to the popup menu (the arrow opens the children, not itself).
        """
        menu = QMenu()
        button.setMenu(menu)
        button.setDefaultAction(action)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        toolbar.addWidget(button)

    def add_to_group(self, action, submenu, toolbar=None):
        """Add *action* to *submenu* (menubar entry) and optionally to a floating *toolbar*."""
        submenu.addAction(action)
        if toolbar is not None:
            toolbar.addAction(action)

    def add_to_dropdown(self, action, button):
        """Append *action* to the popup menu of an existing QToolButton.
        Can be called multiple times to register the same action in several dropdowns.
        """
        menu = button.menu()
        if menu is None:
            menu = QMenu()
            button.setMenu(menu)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        menu.addAction(action)
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)

    def add_simple_action(self, icon_path, text, callback, menu, toolbar, checkable=False, enabled_flag=True, parent=None):
        """Create an action and add it directly to *menu* and *toolbar* (no dropdowns)."""
        action = self._make_action(icon_path, text, callback, checkable=checkable, enabled_flag=enabled_flag, parent=parent)
        menu.addAction(action)
        toolbar.addAction(action)
        return action

    def initGui(self):
        """Create the menu entries and toolbar icons inside the QGIS GUI."""
        installCanvasGuard(lambda: mapCanvasesOf(self.iface))
        self.addGeneralMenu()
        self.addProjectMenu()
        self.addEditMenu()
        self.addDebugMenu()
        self.addToolsMenu()
        self.addQueriesMenu()
        self.addAnalysisMenu()
        self.addDigitalTwinMenu()

        self.addInfoMenu()

        # Connecting QGis Events
        QgsProject.instance().projectSaved.connect(self.runSaveProject)
        QgsProject.instance().cleared.connect(self.runClearedProject)
        QgsProject.instance().layersRemoved.connect(self.runLegendChanged)
        QgsProject.instance().layersAdded.connect(self.runLegendChanged)
        # Separate from runLegendChanged: the render order has to be kept up whether or
        # not the project is one of ours, and it does not depend on the DLL being there.
        QgsProject.instance().layersAdded.connect(self.runLayerOrderChanged)
        QgsProject.instance().layersRemoved.connect(self.runLayerOrderChanged)
        QgsProject.instance().layersWillBeRemoved.connect(self._onLayersWillBeRemoved)
        QgsProject.instance().readProject.connect(self.runOpenedQgisProject)
        QgsProject.instance().layerTreeRoot().visibilityChanged.connect(self.runGroupVisibilityChanged)

        # MapTools
        self.myMapTools = {}

        # QGISRed dependencies
        QGISRedFileSystemUtils().copyDependencies()
        self.removeTempFolders()
        # QGISRed news
        QTimer.singleShot(2000, self.checkForNews)

        self.gplFolder = QGISRedFileSystemUtils().getQGISRedFolder()
        try:  # create directory if does not exist
            os.stat(self.gplFolder)
        except Exception:
            os.mkdir(self.gplFolder)
        self.gplFile = os.path.join(self.gplFolder, "qgisredprojectlist.gpl")

        self.KeyTemp = uuid.uuid4().hex

        # Issue layers
        self.issuesLayers = []
        for name in self.ownMainLayers:
            self.issuesLayers.append(name + "_Issues")
        for name in self.complementaryLayers:
            self.issuesLayers.append(name + "_Issues")

        # Open layers options
        self.hasToOpenConnectivityLayers = False
        self.hasToOpenIssuesLayers = False
        self.hasToOpenSectorLayers = False
        self.hasToOpenIsolatedSegmentsLayers = False
        self.hasToOpenTreeLayers = False
        self.selectedIds = {}

        self.zoomToFullExtent = False
        self.layerOperationInProgress = False
        self._loading_project = False
        self._backdropOrderPending = False
        self._groupExclusionRunning = False

        with suppress(Exception):
            if QgsProject.instance().mapLayers():
                self.defineCurrentProject()

        self._staleLayerManager = StaleLayerManager(
            self.iface,
            lambda: (getattr(self, "NetworkName", ""), getattr(self, "ProjectDirectory", "")),
            self.onStaleIndicatorClicked,
        )

        # Single arbiter of which dock may show highlights on the canvas. It
        # needs the plugin's live map tools to tell an editing tool (which
        # suspends every highlight) from a native pan/zoom (which does not).
        self.highlightManager = QGISRedHighlightManager(
            self.iface,
            lambda: list((getattr(self, "myMapTools", None) or {}).values())
        )

        self.setCulture()
        # QgsMessageLog.logMessage("Culture set to " + definedCulture, "QGISRed", level=0)

        with suppress(Exception):
            QGISRedStylingUtils.ensureStyleDatabase()
        with suppress(Exception):
            QGISRedStylingUtils.registerStyleDatabaseInProject()
        # Opening or clearing a project resets the project style settings, so the
        # style database has to be registered again on both events.
        QgsProject.instance().readProject.connect(QGISRedStylingUtils.registerStyleDatabaseInProject)
        QgsProject.instance().cleared.connect(QGISRedStylingUtils.registerStyleDatabaseInProject)

        QgsMessageLog.logMessage(self.tr("Loaded sucssesfully"), "QGISRed", level=QGIS_INFO)

        # If a project is already open when the plugin loads, trigger the open handler now
        # (readProject won't fire again for an already-loaded project)
        if QgsProject.instance().fileName():
            QTimer.singleShot(0, self.runOpenedQgisProject)

        self._mapTip = QGISRedMapTip(self.iface)
        self.installCloseGuard()

        # Only a real QGIS quit fires this signal before unload() runs; a plain
        # disable/uninstall/Plugin-Reloader reload never does (see _offerToRemoveDependencies).
        with suppress(Exception):
            QgsApplication.instance().aboutToQuit.connect(self._onAboutToQuit)

    def _onAboutToQuit(self):
        self._qgisIsQuitting = True

    def cleanupDocks(self):
        """Disconnects signals and removes all plugin docks to ensure a clean state."""
        with suppress(Exception):
            self._resetResultsEvolutionMapState()
        with suppress(Exception):
            self.resetFlowPaths()
        with suppress(Exception):
            self.closeFeaturedValues()
        # Drops the focusChanged / mapToolSet connections and the whole owner
        # registry in one go; the docks recreated afterwards register again.
        with suppress(Exception):
            self.endPendingSelect()
        with suppress(Exception):
            self.highlightManager.shutdown()
        docks_to_clean = []
        if self.ResultDockwidget is not None:
            self.disconnectElementExplorerFromResultsDock()
            with suppress(Exception):
                self.ResultDockwidget.visibilityChanged.disconnect(self.activeInputGroup)
                with suppress(Exception):
                    self.ResultDockwidget.visibilityChanged.disconnect(self._arrangeDocksIfVisible)
                with suppress(Exception):
                    self.ResultDockwidget.visibilityChanged.disconnect(self._onResultsDockVisibilityForEvolution)
                if hasattr(self, 'refreshTimeSeries'):
                    with suppress(Exception):
                        self.ResultDockwidget.simulationFinished.disconnect(self.refreshTimeSeries)
                    with suppress(Exception):
                        self.ResultDockwidget.simulationFinished.disconnect(self.updateMetadata)
                    with suppress(Exception):
                        self.ResultDockwidget.resultPropertyChanged.disconnect(self.refreshTimeSeries)
                    with suppress(Exception):
                        self.ResultDockwidget.resultPropertyChanged.disconnect(self.updateMetadata)
                    with suppress(Exception):
                        self.ResultDockwidget.statisticsModeChanged.disconnect(self._onStatisticsModeChanged)
            with suppress(Exception):
                self.ResultDockwidget.timeTextChanged.disconnect(self._onProfileTimeChanged)
            with suppress(Exception):
                self.ResultDockwidget.resultPropertyChanged.disconnect(self._onProfileTimeChanged)
            docks_to_clean.append(('ResultDockwidget', self.ResultDockwidget))
            self.ResultDockwidget = None

        for ts_dock in list(getattr(self, 'timeSeriesDocks', None) or []):
            with suppress(Exception):
                ts_dock.visibilityChanged.disconnect(self.timeSeriesDockVisibilityChanged)
            with suppress(Exception):
                ts_dock.destroyed.disconnect(self._onTimeSeriesDockDestroyed)
            ts_dock.closeHandler = None
            docks_to_clean.append(('timeSeriesDock', ts_dock))
        self.timeSeriesDocks = []
        self._activeTimeSeriesDock = None

        for state in list(getattr(self, '_profiles', None) or []):
            with suppress(Exception):
                self._clearHighlightForState(state)
            dock = getattr(state, 'dock', None)
            if dock is None:
                continue
            with suppress(Exception):
                dock.destroyed.disconnect(self._onProfileDockDestroyed)
            dock.closeHandler = None
            docks_to_clean.append(('profileDock', dock))
        self._profiles = []
        self._activeProfile = None
        self._profileTimeConnected = False

        if getattr(self, 'criticalityDock', None) is not None:
            with suppress(Exception):
                self._removeCriticalitySelection()
            docks_to_clean.append(('criticalityDock', self.criticalityDock))
            self.criticalityDock = None
        if getattr(self, '_criticalityPickWatched', False):
            with suppress(Exception):
                self.iface.mapCanvas().mapToolSet.disconnect(self._onCriticalityMapToolSet)
            self._criticalityPickWatched = False

        if getattr(self, 'sectorBuilderDock', None) is not None:
            docks_to_clean.append(('sectorBuilderDock', self.sectorBuilderDock))
            self.sectorBuilderDock = None

        if hasattr(self, 'statisticsDock') and self.statisticsDock is not None:
            docks_to_clean.append(('statisticsDock', self.statisticsDock))
            self.statisticsDock = None

        if hasattr(self, 'queriesByPropertiesDock') and self.queriesByPropertiesDock is not None:
            docks_to_clean.append(('queriesByPropertiesDock', self.queriesByPropertiesDock))
            self.queriesByPropertiesDock = None

        # Also clean up Element Explorer if instance exists
        eeDock = QGISRedElementExplorerDock._instance
        if eeDock is not None:
            docks_to_clean.append(('elementExplorerDock', eeDock))

        for name, dock in docks_to_clean:
            with suppress(Exception):
                dock.close()
                self.iface.removeDockWidget(dock)
                dock.setParent(None)
                dock.deleteLater()

        # Clear Element Explorer singleton reference explicitly
        if eeDock is not None:
            QGISRedElementExplorerDock._instance = None

    def _onLayersWillBeRemoved(self, layers):
        from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils

        project = QgsProject.instance()
        for item in layers or []:
            layer = project.mapLayer(item) if isinstance(item, str) else item
            if layer is not None and layer.customProperty("qgisred_identifier"):
                QGISRedLayerUtils.clearNativeIdentifyResults(self.iface)
                return

    def unload(self):
        """Removes the plugin menu item and icon from QGIS GUI."""
        self.closeDemandSectorsDialog()
        if not self._qgisIsQuitting:
            # Not a real quit, so this is either a plain disable or a real uninstall (unload()
            # alone cannot tell them apart — see _offerToRemoveDependencies). Deferred so the
            # check runs after QGIS has finished whatever it was doing to get here. Captured
            # now, before anything else runs: disable/uninstall change this value (to False, or
            # remove it) as part of the very same call that reaches unload(); a hot reload
            # (Plugin Reloader) never touches it, whatever its value happens to be right now.
            valueBeforeUnload = QgsSettings().value("/PythonPlugins/QGISRed", _SETTING_MISSING)
            with suppress(Exception):
                QTimer.singleShot(0, lambda: self._offerToRemoveDependencies(valueBeforeUnload))

        with suppress(Exception):
            self._staleLayerManager.stop()

        # Set flag to prevent DLL calls during shutdown
        self.isUnloading = False

        # Invalidate the DLL instance immediately
        self.gisredDll = None

        # Deactivate all map tools to prevent callbacks during shutdown
        with suppress(Exception):
            if hasattr(self, 'myMapTools'):
                for tool_name, tool in list(self.myMapTools.items()):
                    with suppress(Exception):
                        if tool is not None:
                            if self.iface.mapCanvas().mapTool() is tool:
                                self.iface.mapCanvas().unsetMapTool(tool)
                            tool.deactivate()
                self.myMapTools.clear()

        with suppress(Exception):
            self._mapTip.stop()

        with suppress(Exception):
            self.removeCloseGuard()

        with suppress(Exception):
            if self._newsTask is not None:
                task, self._newsTask = self._newsTask, None
                task.cancel()

        # Disconnect signal handlers to prevent callbacks during cleanup
        with suppress(Exception):
            QgsProject.instance().projectSaved.disconnect(self.runSaveProject)
        with suppress(Exception):
            QgsProject.instance().cleared.disconnect(self.runClearedProject)
        with suppress(Exception):
            QgsProject.instance().layersRemoved.disconnect(self.runLegendChanged)
        with suppress(Exception):
            QgsProject.instance().layersAdded.disconnect(self.runLegendChanged)
        with suppress(Exception):
            QgsProject.instance().layersAdded.disconnect(self.runLayerOrderChanged)
        with suppress(Exception):
            QgsProject.instance().layersRemoved.disconnect(self.runLayerOrderChanged)
        with suppress(Exception):
            QgsProject.instance().layersWillBeRemoved.disconnect(self._onLayersWillBeRemoved)
        with suppress(Exception):
            QgsProject.instance().readProject.disconnect(self.runOpenedQgisProject)
        with suppress(Exception):
            QgsProject.instance().layerTreeRoot().visibilityChanged.disconnect(self.runGroupVisibilityChanged)
        with suppress(Exception):
            QgsProject.instance().readProject.disconnect(QGISRedStylingUtils.registerStyleDatabaseInProject)
        with suppress(Exception):
            QgsProject.instance().cleared.disconnect(QGISRedStylingUtils.registerStyleDatabaseInProject)
        try:
            QGISRedStylingUtils.unregisterStyleDatabaseFromProject()
        except Exception as error:
            QgsMessageLog.logMessage(
                "unregisterStyleDatabaseFromProject failed during unload: %s" % error,
                "QGISRed", Qgis.MessageLevel.Warning)

        installCanvasGuard(None)
        with suppress(Exception):
            GISRed.ScenarioCacheInvalidate()
        with suppress(Exception):
            GISRed.TemporalFolderRelease()

        # Cleanup Docks
        self.cleanupDocks()

        for action in self.actions:
            self.iface.removeToolBarIcon(action)

        # remove the toolbar
        del self.toolbar
        del self.generalToolbar
        del self.infoToolbar
        del self.projectToolbar
        del self.editionToolbar
        del self.debugToolbar
        del self.toolsToolbar
        del self.analysisToolbar
        del self.dtToolbar
        del self.queriesToolbar

        # remove statusbar label
        self.iface.mainWindow().statusBar().removeWidget(self.unitsButton)
        self.iface.mainWindow().statusBar().removeWidget(self.scenarioLabel)

        # remove menus
        if self.generalMenu:
            self.generalMenu.menuAction().setVisible(False)
        if self.projectMenu:
            self.projectMenu.menuAction().setVisible(False)
        if self.editionMenu:
            self.editionMenu.menuAction().setVisible(False)
        if self.debugMenu:
            self.debugMenu.menuAction().setVisible(False)
        if self.toolsMenu:
            self.toolsMenu.menuAction().setVisible(False)
        if self.analysisMenu:
            self.analysisMenu.menuAction().setVisible(False)
        if self.dtMenu:
            self.dtMenu.menuAction().setVisible(False)
        if self.queriesMenu:
            self.queriesMenu.menuAction().setVisible(False)
        if self.qgisredmenu:
            self.qgisredmenu.menuAction().setVisible(False)

    def setCulture(self):
        ui_language = QgsApplication.locale()
        with suppress(Exception):
            GISRed.SetCulture(ui_language)

    def getVersion(self, filename, what):
        try:
            return GISRed.GetVersion()
        except Exception:
            return ""

    def getInstallerFileName(self):
        """Return the dependencies zip filename (same extension on every OS)."""
        return "QGISRed_Dependencies_{}.zip".format(self.DependenciesVersion)

    def getDependenciesFolder(self):
        """Return the per-OS/architecture subfolder under /files/dependencies/ on the server."""
        import sys
        import platform
        if sys.platform == "win32":
            return "windows"
        if sys.platform == "darwin":
            arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
            return "mac-{}".format(arch)
        return "linux"

    def _isUnsupportedPlatform(self):
        """True on platforms no dependencies zip is published for (Linux ARM64)."""
        import sys
        import platform
        return sys.platform.startswith("linux") and platform.machine().lower() in ("aarch64", "arm64")

    def _dependenciesInstalled(self, gisredDir):
        """Return True when the native library is present and reports the required version.

        The version comes from the native library itself (GetVersion(), loaded from the temp
        copy made by copyDependencies()), not from the file on disk — correct only as long as
        that temp copy is refreshed first; _installDependenciesZip() does so before calling
        this. Without the refresh it would still report the previous version: an already
        loaded library keeps being served from memory after the file underneath it changes."""
        import sys
        if sys.platform == "win32":
            libName = "GISRed.QGISRed.dll"
        elif sys.platform == "darwin":
            libName = "GISRed.QGISRed.dylib"
        else:
            libName = "GISRed.QGISRed.so"
        libPath = os.path.join(gisredDir, libName)
        if not os.path.isfile(libPath):
            return False
        return self.getVersion(libPath, "FileVersion") == self.DependenciesVersion

    def _uninstallLegacyWindowsMsi(self):
        """Windows only: uninstall any MSI-registered QGISRed product still around from the
        old .msi-based installers (WPF and the short-lived Avalonia one) — they all share this
        UpgradeCode. Harmless no-op if none is installed."""
        import sys
        if sys.platform != "win32":
            return
        import ctypes
        import subprocess  # nosec B404 — fixed executable (msiexec), ProductCode just enumerated below, no user input
        upgradeCode = "{FCACE4D5-A762-4399-BA7E-42D5BDAAEA4E}"
        msi = ctypes.windll.msi
        index = 0
        buf = ctypes.create_unicode_buffer(39)
        while msi.MsiEnumRelatedProductsW(upgradeCode, 0, index, buf) == 0:
            productCode = buf.value
            with suppress(Exception):
                subprocess.run(  # nosec B603 B607 — fixed executable and flags, productCode from MsiEnumRelatedProductsW
                    ["msiexec.exe", "/x", productCode, "/qn"],
                    check=False, timeout=120,
                )
            index += 1

    def _removeExistingDependencies(self):
        """Uninstall any leftover legacy MSI (Windows) and wipe the extracted DLLs + defaults.
        Shared by a fresh install (about to extract a new zip) and by the user explicitly
        choosing to remove the dependencies (see _offerToRemoveDependencies)."""
        self._uninstallLegacyWindowsMsi()
        fsUtils = QGISRedFileSystemUtils()
        dllFolder = fsUtils.getGISRedDllFolder()
        fsUtils.removeFolder(dllFolder)
        # getGISRedDllFolder() is the per-architecture subfolder (dlls/x64, dlls/osx...), so
        # its parent "dlls" folder is left behind, empty, unless removed separately here. Only
        # deleted if genuinely empty: never touches sibling user data (materials/, project
        # list...) that lives next to it under the same per-user QGISRed folder.
        dllParent = os.path.dirname(dllFolder)
        with suppress(Exception):
            if os.path.isdir(dllParent) and not os.listdir(dllParent):
                os.rmdir(dllParent)
        fsUtils.removeFolder(fsUtils.getDefaultsFolder())

    def _installDependenciesZip(self, localFile, gisredDir, progress=None):
        """Wipe any previous dependencies (DLLs + defaults) and extract the freshly downloaded
        zip in their place. Returns whether the result looks correctly installed.

        progress: optional QProgressDialog already shown by the caller, updated with the
        current step so the (synchronous, can take several seconds) uninstall/extract/copy
        sequence does not look like QGIS has simply frozen."""
        import sys
        import time
        import zipfile

        def _step(value, text):
            if progress is not None:
                progress.setValue(value)
                progress.setLabelText(text)
                QCoreApplication.processEvents()
                # Several of these steps can finish in well under a blink (e.g. extracting on
                # an SSD) — hold each label on screen for a moment so it reads as a sequence of
                # steps instead of a flash nobody has time to actually read.
                time.sleep(0.3)

        _step(65, self.tr("Removing previous dependencies…"))
        self._removeExistingDependencies()
        fsUtils = QGISRedFileSystemUtils()
        installFolder = fsUtils.getQGISRedInstallFolder()
        os.makedirs(installFolder, exist_ok=True)
        _step(80, self.tr("Extracting files…"))
        with zipfile.ZipFile(localFile) as zf:
            zf.extractall(installFolder)
        if sys.platform != "win32" and os.path.isdir(gisredDir):
            # A zip does not reliably carry the executable bit for .so/.dylib files.
            for name in os.listdir(gisredDir):
                path = os.path.join(gisredDir, name)
                if os.path.isfile(path):
                    with suppress(Exception):
                        os.chmod(path, 0o755)  # nosec B103 — rwxr-xr-x on a shared library this user just extracted into their own per-user folder, needed to dlopen() it at all
        _step(95, self.tr("Finishing up…"))
        # Refresh the temp copy native calls (GetVersion() included) actually load from, before
        # checking whether the install succeeded — see the note on _dependenciesInstalled().
        fsUtils.copyDependencies()
        if progress is not None:
            progress.setValue(100)
        return self._dependenciesInstalled(gisredDir)

    def _offerToRemoveDependencies(self, valueBeforeUnload):
        """Runs on the next event-loop tick after a non-quit unload(). QGIS writes
        /PythonPlugins/QGISRed to False right after calling unload() on a plain disable, and
        removes the key entirely at the end of a real uninstall — both land here with time to
        have happened already. A hot reload (e.g. Plugin Reloader) never touches that key at
        all, so comparing against its value right before unload() ran (not against a fixed
        True/False) tells them apart regardless of what that value happened to be."""
        valueNow = QgsSettings().value("/PythonPlugins/QGISRed", _SETTING_MISSING)
        if valueNow == valueBeforeUnload:
            return
        if os.path.isdir(_PLUGIN_DIR):
            return
        box =QMessageBox(self.iface.mainWindow())
        box.setWindowTitle(self.tr("QGISRed dependencies"))
        box.setWindowIcon(QIcon(":/images/qgisred.svg"))
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(self.tr("Do you also want to remove the QGISRed dependencies?"))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        request = box.exec()
        if request == QMessageBox.StandardButton.Yes:
            with suppress(Exception):
                self._removeExistingDependencies()

    def checkDependencies(self):
        if self._isUnsupportedPlatform():
            QMessageBox.information(
                self.iface.mainWindow(),
                self.tr("QGISRed dependencies"),
                self.tr("QGISRed is not available for Linux ARM64 yet. If you need it, please let us know in GitHub."),
            )
            return False
        gisredDir = QGISRedFileSystemUtils().getGISRedDllFolder()
        valid = self._dependenciesInstalled(gisredDir)
        if not valid:
            installer = self.getInstallerFileName()
            folder = self.getDependenciesFolder()
            link = "https://qgisred.upv.es/files/dependencies/" + folder + "/" + installer
            request = QMessageBox.question(
                self.iface.mainWindow(),
                self.tr("QGISRed dependencies"),
                self.tr(
                    "QGISRed plugin requires some dependencies (v{}). Do you want to install them now?").format(self.DependenciesVersion),
                QMessageBox.StandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No),
            )
            if request == QMessageBox.StandardButton.Yes:
                if not link.startswith("https://"):
                    return valid
                _ctx = ssl.create_default_context()
                fd, localFile = tempfile.mkstemp(suffix=os.path.splitext(installer)[1], prefix="QGISRed_")
                os.close(fd)

                # No cancel button: half-finished (old deps wiped, new ones half-extracted)
                # is worse than just waiting. A determinate 0-100 range (download takes the
                # first 60) rather than an indeterminate (0, 0) "busy" bar: Qt's indeterminate
                # mode only starts animating on the next timer tick, so it renders with no
                # visible bar at all until then.
                progress = QProgressDialog(self.iface.mainWindow())
                progress.setWindowTitle(self.tr("QGISRed dependencies"))
                progress.setWindowIcon(QIcon(":/images/qgisred.svg"))
                progress.setMinimumWidth(380)  # the label text changes per step and can get long (e.g. French)
                progress.setLabelText(self.tr("Downloading dependencies…"))
                progress.setRange(0, 100)
                progress.setValue(0)
                progress.setCancelButton(None)
                progress.setWindowModality(Qt.WindowModality.WindowModal)
                progress.setMinimumDuration(0)
                progress.show()
                # A new top-level window needs a few event-loop passes before its contents are
                # first painted, and the download below blocks this thread: with a single pass
                # the dialog stayed an empty white box (no label, no bar) for the whole download.
                for _ in range(3):
                    progress.repaint()
                    QCoreApplication.processEvents()
                try:
                    try:
                        with urllib.request.urlopen(link, context=_ctx) as response:  # nosec B310 — link validated startswith("https://") above
                            total = int(response.headers.get("Content-Length") or 0)
                            done = 0
                            with open(localFile, "wb") as f:
                                while True:
                                    chunk = response.read(65536)
                                    if not chunk:
                                        break
                                    f.write(chunk)
                                    done += len(chunk)
                                    if total:
                                        progress.setValue(int(60 * done / total))
                                    # Keep the dialog painted and the bar moving during the download.
                                    QCoreApplication.processEvents()
                    except Exception as error:
                        progress.close()
                        QgsMessageLog.logMessage(
                            "Dependencies download failed: %s" % error,
                            "QGISRed", level=Qgis.MessageLevel.Warning)
                        if isinstance(error, urllib.error.HTTPError) and error.code == 404:
                            # The release for this operating system has not been published (or the version is wrong)
                            text = self.tr(
                                "The QGISRed dependencies (v{}) are not available yet for this operating system (HTTP 404). Please check for a newer QGISRed version, and if the problem persists, report the issue in GitHub.").format(self.DependenciesVersion)
                        else:
                            text = self.tr("The QGISRed dependencies could not be downloaded. Please try again later, and if the problem persists, report the issue in GitHub.")
                        QMessageBox.warning(self.iface.mainWindow(), self.tr("QGISRed dependencies"), text)
                        return valid
                    try:
                        installed = self._installDependenciesZip(localFile, gisredDir, progress)
                    except Exception as error:
                        installed = False
                        QgsMessageLog.logMessage(
                            "Dependencies install failed: %s" % error,
                            "QGISRed", level=Qgis.MessageLevel.Warning)
                    progress.close()
                    if installed:
                        valid = self.checkDependencies()
                        if valid:
                            self.setCulture()
                    else:
                        QMessageBox.warning(
                            self.iface.mainWindow(),
                            self.tr("QGISRed dependencies"),
                            self.tr("The installation of the QGISRed dependencies failed. Please try again, and if the problem persists, report the issue in GitHub."),
                        )
                finally:
                    with suppress(Exception):
                        os.remove(localFile)

        return valid

    _NEWS_BASE_URL = "https://qgisred.upv.es/files/news/"

    @staticmethod
    def _localNewsFolder(language):
        """The news/ folder only exists in a development checkout: MakeZip.bat leaves it out of the release."""
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "news", language)

    def _fetchNews(self, force):
        """Return the news (id, title, html), or None if there is nothing new to show. Runs off the GUI thread.

        A local news/<language>/news.json takes precedence over the server, so a draft can be
        previewed before it is uploaded.
        """
        locale = QgsApplication.locale()[0:2]
        language = locale if locale in ("es", "fr", "pt") else "en"
        localFolder = self._localNewsFolder(language)
        localJson = os.path.join(localFolder, "news.json")
        isLocal = os.path.isfile(localJson)
        news_url = self._NEWS_BASE_URL + language + "/news.json"
        _ctx = ssl.create_default_context()

        if isLocal:
            with open(localJson, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            with urllib.request.urlopen(news_url, timeout=10, context=_ctx) as response:  # nosec B310 — news_url is a hardcoded https:// constant
                data = json.loads(response.read().decode("utf-8"))
        news_id = data.get("id", "")
        title = data.get("title", self.tr("QGISRed news"))
        html_url = data.get("html_url", "")
        if not news_id or not html_url:
            return None

        # Check if this id was already seen (skip when forced from toolbar)
        if not force:
            seen_file = os.path.join(QGISRedFileSystemUtils().getQGISRedFolder(), "seenNews.dat")
            seen_ids = []
            if os.path.exists(seen_file):
                with open(seen_file, "r", encoding="utf-8") as f:
                    seen_ids = [line.strip() for line in f if line.strip()]
            if news_id in seen_ids:
                return None

        if isLocal:
            with open(os.path.join(localFolder, os.path.basename(html_url)), "r", encoding="utf-8") as f:
                return news_id, title, f.read()

        # Resolve html_url relative to the news JSON URL
        resolved_html_url = urllib.parse.urljoin(news_url, html_url)
        if not resolved_html_url.startswith("https://"):
            return None
        with urllib.request.urlopen(resolved_html_url, timeout=10, context=_ctx) as response:  # nosec B310 — validated startswith("https://") above
            html_content = response.read().decode("utf-8")

        return news_id, title, html_content

    def checkForNews(self, force=False):
        """Fetch the news in a task, then show the dialog if the id is new.

        The download must not run on the GUI thread. It fires two seconds after every
        plugin load, and when the server cannot be reached the socket blocks for the whole
        timeout — which froze the entire QGIS window for ten seconds on each refresh.
        """
        if self._newsTask is not None:
            if force:
                self.pushMessage(self.tr("Checking for QGISRed news…"), level=0, duration=3)
            return

        def fetch(_task):
            # Never let the task raise: QGIS reports a failed task with a banner. The
            # outcome is reported back instead, because a forced check has to tell the user
            # why nothing opened, while the automatic one at startup stays quiet.
            try:
                return {"news": self._fetchNews(force)}
            except Exception:
                return {"unreachable": True}

        def finished(exception, result=None):
            task, self._newsTask = self._newsTask, None
            if task is None:
                return  # unload() dropped the task
            if exception is not None or not result or result.get("unreachable"):
                if force:
                    self.pushMessage(
                        self.tr("QGISRed news are not available: the server could not be reached."),
                        level=1,
                        duration=5,
                    )
                return
            news = result.get("news")
            if not news:
                if force:
                    self.pushMessage(self.tr("There are no QGISRed news to show."), level=0, duration=5)
                return
            self._latestNewsId, self._latestNewsTitle, self._latestNewsHtml = news
            self.runNewsDialog(force=force)

        flags = QgsTask.Flag.Hidden | QgsTask.Flag.Silent
        with suppress(Exception):
            self._newsTask = QgsTask.fromFunction(self.tr("QGISRed news"), fetch, on_finished=finished, flags=flags)
            QgsApplication.taskManager().addTask(self._newsTask)

    def runNewsDialog(self, force=False):
        """Open the news dialog. force=True: skip seen-ids check and hide the 'don't show' checkbox."""
        if self._latestNewsHtml is None:
            if not force:
                return
            self.checkForNews(force=True)
            return

        dlg = QGISRedNewsDialog(
            self._latestNewsHtml,
            self._latestNewsTitle or self.tr("QGISRed news"),
            self._latestNewsId or "",
            show_dont_ask=not force,
            parent=self.iface.mainWindow(),
        )
        dlg.exec()
        if dlg.dontShowAgain() and self._latestNewsId:
            seen_file = os.path.join(QGISRedFileSystemUtils().getQGISRedFolder(), "seenNews.dat")
            with open(seen_file, "a", encoding="utf-8") as f:
                f.write(self._latestNewsId + "\n")

    def removeTempFolders(self):
        with suppress(Exception):
            removeStaleTempFolders()
        legacyRegistry = os.path.join(QGISRedFileSystemUtils().getQGISRedFolder(), "dllTempFolders.dat")
        with suppress(OSError):
            os.remove(legacyRegistry)
