# -*- coding: utf-8 -*-
"""Project management section for QGISRed (define project, open/create/import, settings, backup)."""

from contextlib import suppress
import os
import shutil
import unicodedata

from qgis.core import QgsSettings, QgsProject, QgsVectorLayer, QgsLayerTreeGroup, QgsLayerTreeLayer, QgsDataProvider
from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QMessageBox
from qgis.PyQt.QtGui import QIcon, QDesktopServices
from qgis.PyQt.QtCore import Qt, QTimer, QUrl
from ..compat import QAction

from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from ..tools.utils.qgisred_filesystem_utils import (
    DIR_ISSUES, DIR_QUERIES, DIR_RESULTS,
    DIR_CONNECTIVITY, DIR_HYDRAULIC_SECTORS,
    DIR_DEMAND_SECTORS, DIR_ISOLATED_SEGMENTS,
    DIR_AUXILIARY_LAYERS, DIR_DEMAND_BUILDER, OBSOLETE_SECTORS_SUBDIR, SECTORIZATIONS_SUBDIR,
    QGISRedFileSystemUtils, moveToRecycleBin,
)
from ..tools.utils.qgisred_identifier_utils import QGISRedIdentifierUtils
from ..tools.utils.qgisred_project_io import QGISRedProjectIO
from ..tools.utils.qgisred_project_utils import QGISRedProjectUtils
from ..tools.utils.qgisred_scenario_repository import activeScenarioName
from ..tools.utils.qgisred_reprojection_utils import QGISRedReprojectionUtils
from ..tools.utils.qgisred_close_guard import QGISRedCloseGuard
from ..tools.qgisred_dependencies import QGISRedDependencies as GISRed
from ..ui.general.qgisred_projectmanager_dialog import QGISRedProjectManagerDialog
from ..ui.general.qgisred_createproject_dialog import QGISRedCreateProjectDialog
from ..ui.project.qgisred_layermanagement_dialog import QGISRedLayerManagementDialog
from ..ui.project.qgisred_legends_dialog import QGISRedLegendsDialog
from ..ui.general.qgisred_import_dialog import QGISRedImportDialog
from ..ui.general.qgisred_loadproject_dialog import QGISRedImportProjectDialog
from ..ui.analysis.timeseries_actions import clear_all_timeseries


_TOOL_LAYER_IDENTIFIER_PREFIXES = (
    "qgisred_connectivity", "qgisred_hydraulicsectors", "qgisred_demandsectors",
    "qgisred_isolatedsegments", "qgisred_criticality", "qgisred_scenariocomparison", "qgisred_tree",
    "qgisred_demandbuilder",
    "qgisred_query_pipes_age", "qgisred_query_pipes_installyear",
)

# The sectorizations moved to Auxiliary Layers/Sectors in this version
SECTORS_MOVED_IN_VERSION = "0.19.4"


class ProjectManagementSection:
    """Define/validate project, open/create/import/close project, settings, CRS, backup."""

    def defineCurrentProject(self):
        """Identifying the QGISRed current project"""
        self.NetworkName = "Network"
        self.ProjectDirectory = self.TemporalFolder
        layerName = "Pipes"
        layers = self.getLayers()
        for layer in layers:
            layerUri = self.getLayerPath(layer)
            if "_" + layerName in layerUri:
                self.ProjectDirectory = os.path.dirname(layerUri)
                fileNameWithoutExt = os.path.splitext(os.path.basename(layerUri))[0]
                self.NetworkName = fileNameWithoutExt.replace("_" + layerName, "")

    def isOpenedProject(self, push_fn=None):
        if push_fn is None:
            def push_fn(msg, level=0, duration=5):
                return self.pushMessage(msg, level=level, duration=duration)
        layers = self.getLayers()
        for layer in layers:
            if layer.isEditable():
                push_fn(
                    self.tr("Some layer is in Edit Mode. Please, commit it before continuing."), level=1, duration=5
                )
                return False
        qgsFilename = QgsProject.instance().fileName()
        if not qgsFilename == "":
            if QgsProject.instance().isDirty():
                # Save and continue
                push_fn(
                    self.tr("The project has changes. Please save them before continuing."), level=1, duration=5
                )
                return False
            else:
                # Close project and continue?
                reply = QMessageBox.question(
                    self.iface.mainWindow(),
                    self.tr("Open project"),
                    self.tr("Do you want to close the current project and continue?"),
                    QMessageBox.StandardButton.Yes,
                    QMessageBox.StandardButton.No,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    # QgsProject.instance().clear()
                    return True
                else:
                    return False
        else:
            if len(self.iface.mapCanvas().layers()) > 0:
                # Close files and continue?
                reply = QMessageBox.question(
                    self.iface.mainWindow(),
                    self.tr("Open layers"),
                    self.tr("Do you want to close the current layers and continue?"),
                    QMessageBox.StandardButton.Yes,
                    QMessageBox.StandardButton.No,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    # QgsProject.instance().clear()
                    return True
                else:
                    return False
        return True

    def validateProject(self, action):
        # Validates dependencies and project, unchecks action on failure
        if not self.checkDependencies():
            action.setChecked(False)
            return False
        self.defineCurrentProject()
        if not self.isValidProject() or self.isLayerOnEdition():
            action.setChecked(False)
            return False
        return True

    def isValidProject(self, silent=False):
        if self.ProjectDirectory == self.TemporalFolder:
            if not silent:
                self.pushMessage(self.tr("No valid project is opened"), level=1, duration=5)
            return False
        pipesPath = self.generatePath(self.ProjectDirectory, self.NetworkName + "_Pipes.shp")
        # Multiple layers may share the same shapefile (e.g. a Thematic Map view of Pipes).
        # The project is valid as long as at least one of them carries the qgisred_identifier.
        found_any = False
        for layer in self.getLayers():
            if os.path.normcase(self.getLayerPath(layer)) == os.path.normcase(pipesPath):
                found_any = True
                if layer.customProperty("qgisred_identifier"):
                    return True
        if found_any:
            if not silent:
                self.pushMessage(
                    self.tr("Please, open the project from the QGISRed project manager"),
                    level=1, duration=5
                )
            return False
        return True

    def isLayerOnEdition(self):
        layers = self.getLayers()
        for layer in layers:
            # Skip non-vector layers (like rasters or annotation layers)
            if not isinstance(layer, QgsVectorLayer):
                continue

            if layer.customProperty("qgisred_identifier") and layer.isEditable():
                self.pushMessage(self.tr("Some layer is in Edit Mode. Please, commit it before continuing."), level=1)
                return True

        return False

    def completeStoredCrs(self, projectDirectory=None, networkName=None):
        projectDirectory = projectDirectory or self.ProjectDirectory
        networkName = networkName or self.NetworkName
        stored = QGISRedProjectUtils.readStoredCrs(projectDirectory, networkName)
        if stored[2]:
            return
        crs = QGISRedProjectUtils.crsOfProjectFiles(projectDirectory, networkName)
        if crs is None:
            return
        epsg, *rest = QGISRedProjectUtils.crsMetadata(crs)
        GISRed.SetCrs(projectDirectory, networkName, epsg or stored[0], *rest)

    def runOpenedQgisProject(self):
        if self._loading_project:
            return
        # Reset the unloading flag since we're opening a new project
        self.isUnloading = False
        self.defineCurrentProject()
        if self.ProjectDirectory == self.TemporalFolder:
            return

        self.readOptions(self.ProjectDirectory, self.NetworkName)
        # Completing the CRS makes the libraries save the metadata, which stamps the current version
        metadataVersion = QGISRedProjectUtils.readStoredVersion(self.ProjectDirectory, self.NetworkName)
        self.completeStoredCrs()

        identifiers = QGISRedIdentifierUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        # Enforce group identifiers first so findGroupByIdentifier works inside
        # _collectOpenSnapshot() even for projects saved before group ids were persisted.
        identifiers.enforceGroupIdentifiers()

        # Snapshot which layers lack a QGISRed identifier BEFORE assignLayerIdentifiers
        # runs — this is how we detect old projects where identifiers were never saved.
        style_snapshot = self._collectOpenSnapshot(metadataVersion)
        identifiers.assignLayerIdentifiers()

        QGISRedProjectIO().addProjectToGplFile(self.gplFile, self.NetworkName, self.ProjectDirectory)

        identifiers.renameLayersToLocale()

        QTimer.singleShot(0, lambda: self._post_qgz_open(style_snapshot))

    def suggestQgsProjectFilename(self):
        """If a valid QGISRed project is open and the QGIS project has no filename yet,
        set the last project directory so the native Save As dialog opens there by default."""
        if self.ProjectDirectory != self.TemporalFolder and not QgsProject.instance().fileName():
            from qgis.core import QgsSettings
            QgsSettings().setValue("UI/lastProjectDir", self.ProjectDirectory)

    def clearQGisProject(self):
        QgsProject.instance().clear()

    def runSaveProject(self):
        self.defineCurrentProject()
        if not self.ProjectDirectory == self.TemporalFolder:
            self.updateMetadata()
            self.pushMessage(self.tr("Map project saved"), level=0, duration=5)

    def runClearedProject(self):
        self.closeDemandSectorsDialog()
        # Set flag to prevent DLL calls during shutdown
        self.isUnloading = False

        # Invalidate the DLL instance
        self.gisredDll = None

        with suppress(Exception):
            GISRed.ScenarioCacheInvalidate()

        # Deactivate all map tools to prevent callbacks during cleanup
        with suppress(Exception):
            if hasattr(self, 'myMapTools'):
                for tool_name, tool in list(self.myMapTools.items()):
                    with suppress(Exception):
                        if tool is not None:
                            if self.iface.mapCanvas().mapTool() is tool:
                                self.iface.mapCanvas().unsetMapTool(tool)
                            tool.deactivate()
                self.myMapTools.clear()

        # Disconnect and close all dock widgets
        self.cleanupDocks()

        # Time series: selection and QgsHighlight overlays survive project clear unless reset here.
        with suppress(Exception):
            clear_all_timeseries(self)

    """Read/Write methods"""

    def readOptions(self, folder="", network=""):
        if folder == "" and network == "":
            self.defineCurrentProject()
        units = "LPS"
        headloss = "D-W"
        qualityModel = "Chemical"
        concentrationUnits = "mg/L"
        statistics = "None"
        chemicalLabel = ""
        traceNode = ""
        if self.ProjectDirectory == "Temporal Folder":
            self.setActiveScenario()
            return
        dbf = QgsVectorLayer(os.path.join(self.ProjectDirectory, self.NetworkName + "_Options.dbf"), "Options", "ogr")
        for feature in dbf.getFeatures():
            attrs = feature.attributes()
            # QGIS may return DBF attributes as QVariant; QgsProject.writeEntry expects native types.

            def _as_str(v):
                try:
                    if v is None:
                        return ""
                    s = str(v)
                    return "" if s == "NULL" else s
                except Exception:
                    return ""
            if attrs[1].upper() == "UNITS":
                units = _as_str(attrs[2])
            if attrs[0].upper() == "HYDRAULICS" and attrs[1].upper() == "HEADLOSS":
                headloss = _as_str(attrs[2])
            if attrs[1].upper() == "QUALITY TYPE":
                qualityModel = _as_str(attrs[2])
            if attrs[1].upper() == "CONCENTRATION UNITS":
                concentrationUnits = _as_str(attrs[2])
            if attrs[1].upper() == "STATISTIC":
                statistics = _as_str(attrs[2])
            if attrs[1].upper() == "CHEMICAL LABEL":
                chemicalLabel = _as_str(attrs[2])
            if attrs[1].upper() == "TRACEID":
                traceNode = _as_str(attrs[2])

        QgsProject.instance().writeEntry("QGISRed", "project_units", units)
        QgsProject.instance().writeEntry("QGISRed", "project_headloss", headloss)
        QgsProject.instance().writeEntry("QGISRed", "project_qualitymodel", qualityModel)
        QgsProject.instance().writeEntry("QGISRed", "project_concentrationunits", concentrationUnits)
        QgsProject.instance().writeEntry("QGISRed", "project_statistics", statistics)
        QgsProject.instance().writeEntry("QGISRed", "project_chemicallabel", chemicalLabel)
        QgsProject.instance().writeEntry("QGISRed", "project_tracenode", traceNode)

        del dbf

        self.setUnits()

    def setUnits(self):
        units = QgsProject.instance().readEntry("QGISRed", "project_units", "LPS")[0]
        headloss = QgsProject.instance().readEntry("QGISRed", "project_headloss", "D-W")[0]
        self.unitsAction.setText("QGISRed: " + units + " | " + headloss)
        self.setActiveScenario()

    def setActiveScenario(self):
        """Shows in the status bar the scenario of the repository that the project holds, if it has one."""
        name = ""
        if getattr(self, "ProjectDirectory", "") not in ("", "Temporal Folder"):
            name = activeScenarioName(self.ProjectDirectory, self.NetworkName)
        self.scenarioLabel.setText(self.tr("Scenario: {}").format(name))
        self.scenarioLabel.setVisible(name != "")
        self.watchScenarioResultGroups()

    def updateMetadata(self, layersNames="", project="", net=""):
        if not self.checkDependencies():
            return

        # Validations
        if project == "" and net == "":  # Comes from ProjectManager
            self.defineCurrentProject()
            if not self.isValidProject(silent=True):
                return
            project = self.ProjectDirectory
            net = self.NetworkName

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        if layersNames == "":
            qgsFilename = QgsProject.instance().fileName()
            if qgsFilename:
                GISRed.UpdateMetadata(project, net, os.path.relpath(qgsFilename, project))
            else:
                groupsStr = self._buildGroupsString(net)
                if groupsStr:
                    GISRed.UpdateMetadata(project, net, groupsStr)
        else:
            GISRed.UpdateMetadata(project, net, layersNames)
        QApplication.restoreOverrideCursor()

    def _buildGroupsString(self, net):
        from ..ui.analysis.qgisred_results_data import NO_VARIABLE_METADATA_TAG
        root = QgsProject.instance().layerTreeRoot()
        net_group = next(
            (c for c in root.children() if isinstance(c, QgsLayerTreeGroup) and c.name() == net),
            None,
        )
        if net_group is None:
            return ""

        parts = []

        def collect_group(group, path_prefix=""):
            direct_layers = []
            in_results = path_prefix == "Results" or path_prefix.startswith("Results/")
            for child in group.children():
                if isinstance(child, QgsLayerTreeLayer):
                    layer = child.layer()
                    identifier = layer.customProperty("qgisred_identifier") if layer else None
                    if layer and identifier and layer.providerType() != "memory":
                        path = self.getLayerPath(layer)
                        name = os.path.splitext(os.path.basename(path))[0]
                        prefix = net + "_"
                        if name.startswith(prefix):
                            name = name[len(prefix):]
                        if in_results:
                            parts_name = name.rsplit("_", 1)
                            if len(parts_name) == 2 and parts_name[1] in ("Node", "Link"):
                                scenario, layer_type = parts_name
                                variable = QgsProject.instance().readEntry(
                                    "QGISRed", f"results_{scenario}_{layer_type}", ""
                                )[0]
                            else:
                                layer_type, variable = None, ""
                            if variable == NO_VARIABLE_METADATA_TAG:
                                variable = ""
                            if not variable and layer_type in ("Node", "Link"):
                                name = name + "_" + NO_VARIABLE_METADATA_TAG
                            elif variable:
                                stat_val = QgsProject.instance().readEntry(
                                    "QGISRed", "project_statistics", "NONE"
                                )[0]
                                is_stats = stat_val.strip().upper() not in ("NONE", "")
                                name = name + "_" + variable + ("_Stats" if is_stats else "")
                        # Tree layer names may contain non-ASCII (accents, hyphens) that
                        # the DLL cannot write correctly — sanitize to ASCII-only
                        if identifier in ("qgisred_tree_links", "qgisred_tree_nodes"):
                            name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
                            name = name.replace("-", "_")
                        direct_layers.append(name)
            # XML tags must be ASCII-only and locale-independent: use canonical English name
            canonical = QGISRedLayerUtils.getCanonicalGroupName(group)
            tag = unicodedata.normalize("NFKD", canonical).encode("ascii", "ignore").decode("ascii")
            tag = tag.replace(": ", "_").replace(" ", "").replace(":", "_").replace("-", "_")
            current_path = (path_prefix + "/" if path_prefix else "") + tag
            if direct_layers:
                parts.append("[" + current_path + "]" + ";".join(direct_layers))
            for child in group.children():
                if isinstance(child, QgsLayerTreeGroup):
                    collect_group(child, current_path)

        for child in net_group.children():
            if isinstance(child, QgsLayerTreeGroup):
                collect_group(child)

        return "?".join(parts)

    def reprojectProjectFiles(self):
        """Move every shapefile of the project to the new CRS. Returns False if some could not be moved."""
        original = getattr(self, "specificOriginalCrs", None)
        target = getattr(self, "specificCrs", None)
        if original is None or target is None or not original.isValid():
            return True

        paths = QGISRedReprojectionUtils.projectShapefiles(self.ProjectDirectory, self.NetworkName)
        changed, errors = QGISRedReprojectionUtils.reprojectInPlace(paths, target, original)
        if errors:
            names = ", ".join(os.path.basename(path) for path, _ in errors)
            self.pushMessage(self.tr("The layers could not be reprojected: {}").format(names), level=2, duration=10)
            return False

        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        for path in changed:
            layer = utils._tryReloadExistingLayer(path)
            if layer is not None:
                layer.setCrs(target)
        QgsProject.instance().setCrs(target)
        return True

    def runChangeCrs(self):
        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        if not self.reprojectProjectFiles():
            QApplication.restoreOverrideCursor()
            return
        crs = getattr(self, "specificCrs", None)
        if crs is not None:
            _, metersPerMapUnit, crsWkt, crsName = QGISRedProjectUtils.crsMetadata(crs)
        else:
            metersPerMapUnit = QGISRedProjectUtils.metersPerMapUnitForEpsg(self.specificEpsg)
            crsWkt = crsName = ""
        resMessage = GISRed.ChangeCrs(
            self.ProjectDirectory, self.NetworkName, self.specificEpsg, metersPerMapUnit, crsWkt, crsName
        )
        QApplication.restoreOverrideCursor()

        if resMessage == "True":
            pass
        elif resMessage == "False":
            self.pushMessage(self.tr("Some issues occurred in the process"), level=1, duration=5)
        else:
            self.pushMessage(resMessage, level=2, duration=5)

    """Main methods"""

    def runProjectManager(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        # show the dialog
        dlg = QGISRedProjectManagerDialog()
        dlg.config(self.iface, self.ProjectDirectory, self.NetworkName, self)

        # if we need to create project
        self.opendedLayers = False
        self.especificComplementaryLayers = []
        self.selectedIds = {}

        # Run the dialog event loop
        dlg.exec()
        result = dlg.ProcessDone
        if result:
            self.NetworkName = dlg.NetworkName
            self.ProjectDirectory = dlg.ProjectDirectory

    def runCanOpenProject(self):
        if not self.checkDependencies():
            return

        self.defineCurrentProject()
        if self.ProjectDirectory == self.TemporalFolder:
            self.runOpenProject()
        else:
            valid = self.isOpenedProject()
            if valid:
                QGISRedLayerUtils().runTask(self.clearQGisProject, self.runOpenProject)

    def runOpenProject(self):
        if not self.checkDependencies():
            return

        if not self.ProjectDirectory == self.TemporalFolder:
            QgsProject.instance().clear()
            self.defineCurrentProject()

        self.opendedLayers = False
        self.especificComplementaryLayers = []
        self.selectedIds = {}

        dlg = QGISRedImportProjectDialog()
        icon_path = ":/images/iconOpenProject.svg"
        dlg.setWindowIcon(QIcon(icon_path))
        dlg.setWindowTitle(self.tr("QGISRed: Open project"))
        # Run the dialog event loop
        dlg.exec()
        result = dlg.ProcessDone
        if result:
            self.NetworkName = dlg.NetworkName
            self.ProjectDirectory = dlg.ProjectDirectory
            # Write .gql file
            QGISRedProjectIO().addProjectToGplFile(self.gplFile, self.NetworkName, self.ProjectDirectory)
            # Open files — guard against runLegendChanged firing isValidProject() before
            # identifiers are assigned (layers load before enforceAllIdentifiers runs)
            self.layerOperationInProgress = True
            self._loading_project = True
            try:
                # Result layers are styled by unit system and quality model while they open
                self.readOptions(self.ProjectDirectory, self.NetworkName)
                io = QGISRedProjectIO(self.ProjectDirectory, self.NetworkName, self.iface)
                loaded_qgis = io.openProjectInQgis()
                # Collect snapshot before enforceAllIdentifiers so old-project detection
                # (identifier absence) still works correctly.
                snapshot = self._collectOpenSnapshot() if loaded_qgis else None
                if not loaded_qgis:
                    self._migrateLayersToSubfolders()
                QGISRedIdentifierUtils(self.ProjectDirectory, self.NetworkName, self.iface).enforceAllIdentifiers()
                self.completeStoredCrs()
            finally:
                self._loading_project = False
                self.layerOperationInProgress = False

            if loaded_qgis and snapshot is not None:
                self._post_qgz_open(snapshot)

            self.readOptions()
            self.suggestQgsProjectFilename()

    def runCanCreateProject(self):
        if not self.checkDependencies():
            return

        self.defineCurrentProject()
        if self.ProjectDirectory == self.TemporalFolder:
            self.runCreateProject()
        else:
            valid = self.isOpenedProject()
            if valid:
                QGISRedLayerUtils().runTask(self.clearQGisProject, self.runCreateProject)

    def runCreateProject(self):
        if not self.checkDependencies():
            return

        if not self.ProjectDirectory == self.TemporalFolder:
            QgsProject.instance().clear()
            self.defineCurrentProject()

        self.opendedLayers = False
        self.especificComplementaryLayers = []
        self.selectedIds = {}
        dlg = QGISRedCreateProjectDialog()
        dlg.config(self.iface, self.ProjectDirectory, self.NetworkName, self)
        dlg.exec()
        self.readOptions()
        self.suggestQgsProjectFilename()

    def runCanImportData(self):
        if not self.checkDependencies():
            return

        self.defineCurrentProject()
        if self.ProjectDirectory == self.TemporalFolder:
            self.runImport()
        else:
            valid = self.isOpenedProject()
            if valid:
                QGISRedLayerUtils().runTask(self.clearQGisProject, self.runImport)

    def runImport(self):
        if not self.checkDependencies():
            return
        self.defineCurrentProject()
        if not self.ProjectDirectory == self.TemporalFolder:
            if self.isLayerOnEdition():
                return
        # show the dialog
        dlg = QGISRedImportDialog()
        dlg.config(self.iface, self.ProjectDirectory, self.NetworkName, self)

        # Run the dialog event loop
        dlg.exec()
        self.suggestQgsProjectFilename()

    def runSummary(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.Summary(self.ProjectDirectory, self.NetworkName)
        QApplication.restoreOverrideCursor()

        # Message
        if resMessage == "True":
            pass
        elif resMessage == "False":
            self.pushMessage(self.tr("Some issues occurred in the process"), level=1, duration=5)
        else:
            self.pushMessage(resMessage, level=2, duration=5)

    def runCanAddData(self):
        if not self.checkDependencies():
            return

        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return
        self.runImport()

    def runLayerManagement(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return
        # show the dialog
        dlg = QGISRedLayerManagementDialog()
        dlg.config(self.iface, self.ProjectDirectory, self.NetworkName, self)
        # Run the dialog event loop
        dlg.exec()

    def runLegends(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return
        # The open editor keeps live project connections: a second one would double them
        if getattr(self, "legendsDialog", None) is not None:
            self.legendsDialog.raise_()
            self.legendsDialog.activateWindow()
            return

        self.legendsDialog = QGISRedLegendsDialog(self.iface.mainWindow())
        self.legendsDialog.config(self.iface, self.ProjectDirectory, self.NetworkName, self)
        self.legendsDialog.show()

    def runSettings(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        if not self.isValidProject():
            return
        if self.isLayerOnEdition():
            return

        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        resMessage = GISRed.EditSettings(self.ProjectDirectory, self.NetworkName)
        QApplication.restoreOverrideCursor()

        # Message
        if resMessage == "True":
            self.pushMessage(self.tr("Project options updated"), level=0, duration=5)
        elif resMessage == "False":
            warningMessage = self.tr("Some issues occurred in the process")
            self.pushMessage(warningMessage, level=1, duration=5)
        elif resMessage == "Cancelled":
            pass
        else:
            self.pushMessage(resMessage, level=2, duration=5)

    def runDefaultValues(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        validProject = self.isValidProject(silent=True)
        if validProject and self.isLayerOnEdition():
            return

        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        projectDir = self.ProjectDirectory if validProject else ""
        resMessage = GISRed.DefaultValues(projectDir, self.NetworkName)
        QApplication.restoreOverrideCursor()

        if resMessage == "False":
            self.pushMessage(self.tr("Some issues occurred in the process"), level=1, duration=5)
            return
        self.processCsharpResult(resMessage, "")
        resultsDock = getattr(self, "ResultDockwidget", None)
        if validProject and resultsDock is not None:
            resultsDock._reloadResultsWithNewDecimals()

    def runMaterials(self):
        if not self.checkDependencies():
            return
        # Validations
        self.defineCurrentProject()
        validProject = self.isValidProject(silent=True)
        if validProject and self.isLayerOnEdition():
            return

        # Process
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        projectDir = self.ProjectDirectory if validProject else ""
        resMessage = GISRed.Materials(projectDir, self.NetworkName)
        QApplication.restoreOverrideCursor()

        if resMessage == "False":
            self.pushMessage(self.tr("Some issues occurred in the process"), level=1, duration=5)
            return
        self.processCsharpResult(resMessage, "")

    def runSaveActionProject(self):
        self.defineCurrentProject()
        if self.ProjectDirectory != self.TemporalFolder and not QgsProject.instance().fileName():
            from qgis.PyQt.QtWidgets import QFileDialog
            suggested = os.path.join(self.ProjectDirectory, self.NetworkName + ".qgz")
            path, _ = QFileDialog.getSaveFileName(
                None, self.tr("Save QGIS project"), suggested, self.tr("QGIS projects (*.qgz *.qgs)")
            )
            if path:
                QgsProject.instance().write(path)
        else:
            self.iface.mainWindow().findChild(QAction, "mActionSaveProject").trigger()

    def runExportProjectFor(self, projectDirectory, networkName, report, parent):
        """Exports one project to a portable ZIP. Invoked from the Project Manager's Export button.

        projectDirectory/networkName let this run on any project in the Project Manager list, not
        only the open one. report(text, level, duration) and parent are required because the caller
        is a modal dialog: messages have to go to its own banner and the sub-dialogs have to be
        parented to it, or they would appear behind it.
        """
        from ..tools.utils.qgisred_project_export import QGISRedProjectPackage, REASON_QGZ_OUTSIDE
        from ..ui.general.qgisred_exportproject_dialog import QGISRedExportProjectDialog
        from ..compat import DIALOG_ACCEPTED

        package = QGISRedProjectPackage(projectDirectory, networkName, self.iface)
        plan = self._inspectForExportBusy(package)

        if REASON_QGZ_OUTSIDE in plan.blockingReasons:
            report(
                self.tr(
                    "The QGIS project file is not in the project folder nor in its parent folder (%1). "
                    "Use the Move option to relocate it before exporting."
                ).replace("%1", plan.qgisPath or ""),
                2, 10,
            )
            return False

        # A missing .qgz is not worth a modal question: the dialog says so in its banner.
        if plan.qgisPath is not None:
            proceed, wasSaved = self._saveOpenProjectBeforeExport(plan, parent)
            if not proceed:
                return False
            if wasSaved:
                plan = self._inspectForExportBusy(package)  # the .qgz changed on disk

        dlg = QGISRedExportProjectDialog(plan, package, parent)
        if dlg.exec() != DIALOG_ACCEPTED:
            return False

        zipPath = dlg.zipPath
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok, reason, _manifest = package.exportToZip(
                zipPath, includeExternal=dlg.includeExternalData,
                includeGroups=dlg.includeGroups, plan=plan,
                externalSources=dlg.externalSources,
            )
        finally:
            QApplication.restoreOverrideCursor()

        if not ok:
            report(self.tr("The project could not be exported:") + " " + str(reason), 2, 10)
            return False

        if dlg.openFolder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(zipPath)))
        report(self.tr("Zip file stored in:") + " " + zipPath, 3, 5)
        return True

    def _inspectForExportBusy(self, package):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return package.inspectForExport()
        finally:
            QApplication.restoreOverrideCursor()

    def _saveOpenProjectBeforeExport(self, plan, parent):
        """Offers to save the QGIS project when the one being exported is open and dirty.

        Returns (proceed, wasSaved). Without this the export would silently package the last saved
        state of the map, which is the likeliest source of "my layers are missing".
        """
        openedFile = QgsProject.instance().fileName()
        if not openedFile or not plan.qgisPath:
            return True, False
        if os.path.normcase(os.path.realpath(openedFile)) != os.path.normcase(os.path.realpath(plan.qgisPath)):
            return True, False
        if not QgsProject.instance().isDirty():
            return True, False

        request = QMessageBox.question(
            parent,
            self.tr("QGISRed"),
            self.tr("The QGIS project has unsaved changes. Do you want to save it before exporting?"),
            QMessageBox.StandardButtons(
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel
            ),
        )
        if request == QMessageBox.StandardButton.Cancel:
            return False, False
        if request == QMessageBox.StandardButton.Yes:
            QgsProject.instance().write()
            return True, True
        return True, False

    def _getPluginVersion(self):
        """Read the plugin version from metadata.txt."""
        return QGISRedFileSystemUtils().getPluginVersion()

    def _writePluginVersionToProject(self):
        """Persist the current plugin version in the QGIS project file."""
        version = self._getPluginVersion()
        if version:
            QgsProject.instance().writeEntry("QGISRed", "plugin_version", version)

    def _collectOpenSnapshot(self, metadataVersion=None):
        """Collect which layers need style updates BEFORE assignLayerIdentifiers() runs.

        Returns a dict with:
          - inputs_to_restyle:  list of (layer_id, style_name) for Inputs layers to restyle
          - results_no_id:      True if any Results layer has no identifier (old project, cleanup needed)
          - results_with_id:    list of layer_ids for Results layers that need NullRule applied

        Detection logic:
          - Inputs are restyled whenever the saved plugin_version differs from the current one
            (covers both "no version" and "version outdated" cases), all of them for a project
            saved before SELECTIVE_RESTYLE_FROM_VERSION and, from then on, only the families
            whose reset a later release forced (QGISRedStylingUtils.familiesToRestyle).
          - Results: if a version was previously saved, all results layers get null style applied;
            otherwise fall back to the per-layer identifier check (backward compatibility).
        """
        saved_version = QgsProject.instance().readEntry("QGISRed", "plugin_version", "")[0]
        current_version = self._getPluginVersion()
        has_version = bool(saved_version)
        version_changed = saved_version != current_version
        # The version of the project is the one in its metadata, which the libraries stamp on every save;
        # a project they have not saved since then only has the one of its QGIS project file.
        if metadataVersion is None:
            metadataVersion = QGISRedProjectUtils.readStoredVersion(self.ProjectDirectory, self.NetworkName)
        snapshot = {"inputs_to_restyle": [], "results_no_id": False, "results_with_id": [],
                    "saved_version": metadataVersion or saved_version}

        if version_changed:
            from ..tools.utils.qgisred_styling_utils import QGISRedStylingUtils

            families = QGISRedStylingUtils.familiesToRestyle(saved_version)
            inputs_group = QGISRedLayerUtils.findGroupByIdentifier("qgisred_inputs")
            if inputs_group:
                prefix_lower = (self.NetworkName + "_").lower()
                for tree_item in inputs_group.findLayers():
                    layer = tree_item.layer()
                    if not layer:
                        continue
                    uri = layer.dataProvider().dataSourceUri()
                    filename = os.path.splitext(os.path.basename(uri.split("|")[0]))[0].lower()
                    if filename.startswith(prefix_lower):
                        element_name = filename[len(prefix_lower):]
                        if families is None or element_name.replace("_", "") in families:
                            snapshot["inputs_to_restyle"].append((layer.id(), element_name))

        results_group = QGISRedLayerUtils.findGroupByIdentifier("qgisred_results")
        if results_group:
            for tree_item in results_group.findLayers():
                layer = tree_item.layer()
                if not layer or layer.customProperty("qgisred_identifier") == "qgisred_featuredvalues":
                    continue
                if has_version:
                    snapshot["results_with_id"].append(layer.id())
                else:
                    if not layer.customProperty("qgisred_identifier"):
                        snapshot["results_no_id"] = True
                    else:
                        snapshot["results_with_id"].append(layer.id())

        return snapshot

    def removeOldResultLayers(self):
        """Detect old-format result layers/files, prompt the user, remove from QGIS and optionally delete files."""
        import re
        results_dir = os.path.join(self.ProjectDirectory, DIR_RESULTS)
        pattern = re.compile(r'^' + re.escape(self.NetworkName) + r'_[^_]+_(Node|Link)_', re.IGNORECASE)

        if not os.path.isdir(results_dir):
            return
        old_files = [f for f in os.listdir(results_dir) if pattern.match(f.split('.')[0])]
        if not old_files:
            return

        reply = QMessageBox.question(
            self.iface.mainWindow(),
            self.tr("Old simulation results found"),
            self.tr(
                "Result layers from a previous version of QGISRed have been detected."
                "They will be removed from QGIS and you will need to run the simulation again.\n\n"
                "Do you also want to delete the result files from disk?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        project = QgsProject.instance()
        layers_to_remove = []
        for layer in project.mapLayers().values():
            uri = layer.dataProvider().dataSourceUri()
            fname = os.path.basename(uri.split("|")[0])
            if pattern.match(fname.split('.')[0]):
                layers_to_remove.append(layer.id())
        if layers_to_remove:
            QGISRedLayerUtils.stopRenderingForRemoval(self.iface)
        for layer_id in layers_to_remove:
            project.removeMapLayer(layer_id)

        if layers_to_remove:
            results_group = QGISRedLayerUtils.findGroupByIdentifier("qgisred_results")
            if results_group and not results_group.children():
                results_group.parent().removeChildNode(results_group)

        if reply == QMessageBox.StandardButton.Yes:
            QTimer.singleShot(0, self._deleteOldResultFiles)

    def _deleteOldResultFiles(self):
        """Delete shapefile-family files from Results/ matching old format NetworkName_Scenario_(Node|Link)_Variable."""
        import re
        results_dir = os.path.join(self.ProjectDirectory, DIR_RESULTS)
        if not os.path.isdir(results_dir):
            return
        pattern = re.compile(r'^' + re.escape(self.NetworkName) + r'_[^_]+_(Node|Link)_', re.IGNORECASE)
        for fname in os.listdir(results_dir):
            base = fname.split('.')[0]
            if pattern.match(base):
                with suppress(OSError):
                    os.remove(os.path.join(results_dir, fname))

    @staticmethod
    def _savedBeforeSectorsMoved(savedVersion):
        """A project is asked about its old sector layers once: saving it stamps the current version."""
        from ..tools.utils.qgisred_styling_utils import QGISRedStylingUtils
        return not savedVersion or QGISRedStylingUtils._compareVersions(savedVersion, SECTORS_MOVED_IN_VERSION) < 0

    def _obsoleteSectorsFolder(self):
        return os.path.join(self.ProjectDirectory, OBSOLETE_SECTORS_SUBDIR)

    def _hasObsoleteSectorLayers(self):
        """True when the folder the sectorizations were written to before still holds a shapefile."""
        if not self.ProjectDirectory or self.ProjectDirectory == self.TemporalFolder:
            return False
        for _, _, files in os.walk(self._obsoleteSectorsFolder()):
            if any(name.lower().endswith(".shp") for name in files):
                return True
        return False

    def removeObsoleteSectorLayers(self):
        """Offers to take the sector layers of a previous version out of the project and into the recycle bin."""
        if getattr(self, "isUnloading", False) or not self._hasObsoleteSectorLayers():
            return

        reply = QMessageBox.question(
            self.iface.mainWindow(),
            self.tr("Obsolete sector layers found"),
            self.tr(
                "This project has sector layers written by a previous version of QGISRed, which are obsolete. "
                "You can generate them again with the sector builder or with the demand sectors tool.\n\n"
                "Do you want to remove them from the project and move their files to the recycle bin?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        folder = os.path.normcase(os.path.normpath(self._obsoleteSectorsFolder()))
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        layerIds = []
        groups = []
        for layer in project.mapLayers().values():
            source = layer.source().split("|")[0]
            if not source or not self._isUnderFolder(os.path.normcase(os.path.normpath(source)), folder):
                continue
            layerIds.append(layer.id())
            node = root.findLayer(layer.id())
            if node is not None and node.parent() is not None:
                groups.append(node.parent())

        if layerIds:
            QGISRedLayerUtils.stopRenderingForRemoval(self.iface)
        for layerId in layerIds:
            project.removeMapLayer(layerId)
        for group in groups:
            self._removeGroupWhileEmpty(group, root)

        # The files stay open until the event loop destroys the layers.
        QTimer.singleShot(0, self._recycleObsoleteSectorFiles)

    @staticmethod
    def _removeGroupWhileEmpty(group, root):
        while group is not None and group is not root and not group.children():
            parent = group.parent()
            if parent is None:
                return
            parent.removeChildNode(group)
            group = parent

    def _recycleObsoleteSectorFiles(self):
        if moveToRecycleBin([self._obsoleteSectorsFolder()]):
            self.pushMessage(
                self.tr("The obsolete sector layers could not be moved to the recycle bin."), level=1, duration=10)

    def _migrateLayersToSubfolders(self):
        """Silently migrate layers that are not yet in their correct deep subfolder.

        Handles two generations of old projects:
          - Gen 1 (very old): query/issues layers sitting in the project root.
          - Gen 2 (intermediate): query layers sitting flat in Queries/ instead of
            Queries/{Type}/.

        For each misplaced layer:
          1. Copy all sidecar files to the correct subfolder.
          2. Update the layer's datasource so QGIS releases the old file handle.
          3. Defer deletion of the old files via QTimer (same pattern as
             _deleteOldResultFiles) to guarantee the OGR handle is released first.
        """
        if not self.ProjectDirectory or self.ProjectDirectory == self.TemporalFolder:
            return

        netPrefix = self.NetworkName + "_"
        queries_norm = os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, DIR_QUERIES)))
        root_norm = os.path.normcase(os.path.normpath(self.ProjectDirectory))
        options = QgsDataProvider.ProviderOptions()

        def _target_rel(base, layer_dir_norm):
            """Return target path relative to ProjectDirectory, or None if already correct."""
            # Issues: root → Issues/
            if base.startswith(netPrefix) and base.endswith("_Issues"):
                issues_norm = os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, DIR_ISSUES)))
                if layer_dir_norm != issues_norm:
                    return DIR_ISSUES
            # Connectivity: root or Issues/ → Issues/Connectivity/
            if base == self.NetworkName + "_Connectivity_Links":
                target = os.path.join(DIR_ISSUES, DIR_CONNECTIVITY)
                target_norm = os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, target)))
                if layer_dir_norm != target_norm:
                    return target
            # HydraulicSectors (includes IsolatedDemands_HydraulicSectors)
            if base.startswith(netPrefix) and "HydraulicSectors" in base:
                target = os.path.join(DIR_ISSUES, DIR_HYDRAULIC_SECTORS)
                target_norm = os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, target)))
                if layer_dir_norm != target_norm:
                    return target
            # DemandSectors
            if base.startswith(netPrefix) and "DemandSectors" in base:
                target = os.path.join(DIR_AUXILIARY_LAYERS, DIR_DEMAND_SECTORS)
                if layer_dir_norm != target_norm:
                    return target
            # IsolatedSegments
            if base.startswith(netPrefix) and "_IsolatedSegments_" in base:
                target = os.path.join(DIR_QUERIES, DIR_ISOLATED_SEGMENTS)
                target_norm = os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, target)))
                if layer_dir_norm != target_norm:
                    return target
            # DemandBuilder: root or Queries/ flat → Auxiliary Layers/DemandBuilder/
            if base.startswith(netPrefix) and "_DemandBuilder_" in base:
                target = os.path.join(DIR_AUXILIARY_LAYERS, DIR_DEMAND_BUILDER)
                target_norm = os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, target)))
                if layer_dir_norm != target_norm:
                    return target
            # Trees: root or Queries/ flat → Queries/Trees/
            if base.startswith(netPrefix) and "_Tree_" in base:
                target = os.path.join(DIR_QUERIES, "Trees")
                target_norm = os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, target)))
                if layer_dir_norm != target_norm:
                    return target
            return None

        old_files_to_delete = []

        for layer in QgsProject.instance().mapLayers().values():
            uri = layer.dataProvider().dataSourceUri().split("|")[0]
            if not uri:
                continue
            layer_dir = os.path.dirname(uri)
            layer_dir_norm = os.path.normcase(os.path.normpath(layer_dir))

            # Only migrate layers inside the project root or the flat Queries/ dir
            if layer_dir_norm not in (root_norm, queries_norm):
                continue

            base = os.path.splitext(os.path.basename(uri))[0]
            rel_target = _target_rel(base, layer_dir_norm)
            if rel_target is None:
                continue

            dest_dir = os.path.join(self.ProjectDirectory, rel_target)
            os.makedirs(dest_dir, exist_ok=True)

            sidecars = [f for f in os.listdir(layer_dir) if os.path.splitext(f)[0] == base]

            for fname in sidecars:
                shutil.copy2(os.path.join(layer_dir, fname), os.path.join(dest_dir, fname))

            new_uri = os.path.join(dest_dir, os.path.basename(uri))
            layer.setDataSource(new_uri, layer.name(), "ogr", options)

            for fname in sidecars:
                old_files_to_delete.append(os.path.join(layer_dir, fname))

        if old_files_to_delete:
            QTimer.singleShot(0, lambda files=old_files_to_delete: self._deleteMigratedFiles(files))

    def _deleteMigratedFiles(self, paths):
        """Delete root-level files that were migrated to a subfolder."""
        for path in paths:
            with suppress(OSError):
                os.remove(path)

    def _post_qgz_open(self, snapshot):
        """Common post-processing after a project with QGZ is loaded.

        Handles version writes, layer migration, style updates, result layer cleanup,
        and NullStyle application. Called directly in scenarios 1 & 2 (safe context),
        and deferred via QTimer in scenario 3 (inside readProject signal handler —
        deferring avoids a crash in QGIS 4 when setLegend() is called during the signal).

        ``snapshot`` must be collected (via _collectOpenSnapshot) BEFORE
        enforceAllIdentifiers/assignLayerIdentifiers runs, so that old-project detection
        (layer has no identifier yet) still works correctly.
        """
        if self.ProjectDirectory == self.TemporalFolder:
            self.defineCurrentProject()
        self._writePluginVersionToProject()
        self._migrateLayersToSubfolders()
        QGISRedProjectIO(self.ProjectDirectory, self.NetworkName, self.iface)._renameGroupsToLocale()
        identifiers = QGISRedIdentifierUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        identifiers.renameLayersToLocale()
        identifiers.translateResultMapTips()
        identifiers.labelResultClassesWithUnit()
        identifiers.translateResultStatusClasses()

        from ..tools.utils.qgisred_styling_utils import QGISRedStylingUtils

        styling = QGISRedStylingUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        )

        project = QgsProject.instance()

        for treeLayer in project.layerTreeRoot().findLayers():
            layer = treeLayer.layer()
            identifier = layer.customProperty("qgisred_identifier") if layer is not None else None
            if identifier and identifier.startswith(_TOOL_LAYER_IDENTIFIER_PREFIXES):
                styling.translateRendererLabels(layer)
            if identifier:
                styling.translateMapTip(layer)
                styling.translateValveTypeLabel(layer)
            if identifier == "qgisred_query_pipes_age":
                # The ages follow the language the project is opened in
                QGISRedStylingUtils.labelAgesWithUnit(layer)
                layer.legendChanged.emit()

        for layer_id, style_name in snapshot["inputs_to_restyle"]:
            layer = project.mapLayer(layer_id)

            if layer:
                styling.setStyle(layer, style_name)
                layer.triggerRepaint()

        if snapshot["results_no_id"]:
            self.removeOldResultLayers()
        else:
            for layer_id in snapshot["results_with_id"]:
                layer = project.mapLayer(layer_id)

                if layer:
                    styling.applyNullStyle(layer)
                    layer.triggerRepaint()

        # DemandBuilder layers need the QGIS project tree and providers
        # to be fully restored before they are reconciled.
        QTimer.singleShot(500, self._restyle_demand_builder_layers_after_project_load)
        QTimer.singleShot(500, self._restyle_demand_sector_layers_after_project_load)
        if self._savedBeforeSectorsMoved(snapshot.get("saved_version", "")):
            QTimer.singleShot(500, self.removeObsoleteSectorLayers)

    def _restyle_demand_builder_layers_after_project_load(self):
        """Reapply styles only to DemandBuilder layers already loaded in QGIS."""
        if self.isUnloading:
            return

        if (
            not self.ProjectDirectory
            or self.ProjectDirectory == self.TemporalFolder
        ):
            return

        demand_builder_folder = os.path.normcase(
            os.path.normpath(
                os.path.join(
                    self.ProjectDirectory,
                    DIR_AUXILIARY_LAYERS,
                    DIR_DEMAND_BUILDER
                )
            )
        )

        for layer in QgsProject.instance().mapLayers().values():
            if not isinstance(layer, QgsVectorLayer):
                continue

            source_path = layer.source().split("|")[0]

            if not source_path:
                continue

            normalized_source = os.path.normcase(
                os.path.normpath(source_path)
            )

            try:
                common_path = os.path.commonpath(
                    [normalized_source, demand_builder_folder]
                )
            except ValueError:
                continue

            if common_path != demand_builder_folder:
                continue

            self._applyDemandBuilderStyle(layer)

        if self.iface:
            self.iface.mapCanvas().refresh()

    @staticmethod
    def _isUnderFolder(normalizedPath, normalizedFolder):
        try:
            return os.path.commonpath([normalizedPath, normalizedFolder]) == normalizedFolder
        except ValueError:
            return False

    def _restyle_demand_sector_layers_after_project_load(self):
        """Reapply styles only to Demand Sectors layers already loaded in QGIS."""
        if self.isUnloading:
            return

        if (
            not self.ProjectDirectory
            or self.ProjectDirectory == self.TemporalFolder
        ):
            return

        demand_sectors_folders = [
            os.path.normcase(os.path.normpath(os.path.join(self.ProjectDirectory, subdir)))
            for subdir in (SECTORIZATIONS_SUBDIR,)
        ]

        for layer in QgsProject.instance().mapLayers().values():
            if not isinstance(layer, QgsVectorLayer):
                continue

            source_path = layer.source().split("|")[0]

            if not source_path:
                continue

            normalized_source = os.path.normcase(
                os.path.normpath(source_path)
            )

            if not any(self._isUnderFolder(normalized_source, folder) for folder in demand_sectors_folders):
                continue

            filename = os.path.splitext(
                os.path.basename(source_path)
            )[0]

            theme_name = filename.rsplit("_", 1)[-1]

            if theme_name.lower() not in (
                "nodes",
                "links",
                "multinodes",
                "multilinks",
                "frontiers"
            ):
                continue

            self._applySectorBuilderStyle(
                layer,
                theme_name
            )

        if self.iface:
            self.iface.mapCanvas().refresh()

    def runCloseProject(self):
        self._leaveCurrentProject()

    def installCloseGuard(self):
        self._guardedActions = []
        mainWindow = self.iface.mainWindow()
        handlers = (
            (("mActionNewProject", "mActionFileClose", "mActionCloseProject"),
             self._leaveCurrentProject, lambda: self.iface.newProject(True)),
            (("mActionOpenProject",), self._openProjectAskingToSave, self._chooseAndOpenProject),
        )
        for names, handler, nativeEquivalent in handlers:
            for name in names:
                action = mainWindow.findChild(QAction, name)
                if action is None:
                    continue
                # QGIS connects its own slot, which prompts to save before we can intervene,
                # so it has to be replaced rather than listened to.
                with suppress(TypeError):
                    action.triggered.disconnect()
                action.triggered.connect(handler)
                self._guardedActions.append((action, handler, nativeEquivalent))
        self._closeGuard = QGISRedCloseGuard(self._confirmWindowClose, mainWindow)
        mainWindow.installEventFilter(self._closeGuard)

    def removeCloseGuard(self):
        for action, handler, nativeEquivalent in getattr(self, "_guardedActions", []):
            with suppress(TypeError, RuntimeError):
                action.triggered.disconnect(handler)
                action.triggered.connect(lambda checked=False, run=nativeEquivalent: run())
        self._guardedActions = []
        guard = getattr(self, "_closeGuard", None)
        if guard is not None:
            with suppress(RuntimeError):
                self.iface.mainWindow().removeEventFilter(guard)
            self._closeGuard = None

    def _leaveCurrentProject(self, checked=False):
        decision = self._askSaveQgisredMap()
        if decision is False:
            return
        self.iface.newProject(decision is None)

    def _openProjectAskingToSave(self, checked=False):
        decision = self._askSaveQgisredMap()
        if decision is False:
            return
        if decision is None and QgsProject.instance().isDirty() and not self.iface.newProject(True):
            return
        self._chooseAndOpenProject()

    def _chooseAndOpenProject(self):
        settings = QgsSettings()
        fullPath, _ = QFileDialog.getOpenFileName(
            self.iface.mainWindow(),
            self.tr("Open Project"),
            settings.value("UI/lastProjectDir", ""),
            self.tr("QGIS files (*.qgz *.qgs *.QGZ *.QGS)"),
        )
        if not fullPath:
            return
        settings.setValue("UI/lastProjectDir", os.path.dirname(fullPath))
        self.iface.addProject(fullPath)

    def _confirmWindowClose(self):
        return self._askSaveQgisredMap() is not False

    def _askSaveQgisredMap(self):
        """None: not a QGISRed project, QGIS handles it. True: go ahead. False: cancelled."""
        project = QgsProject.instance()
        with suppress(Exception):
            self.defineCurrentProject()
        isQgisredProject = getattr(self, "ProjectDirectory", self.TemporalFolder) != self.TemporalFolder
        if not isQgisredProject:
            return None
        if not project.isDirty():
            return True

        box = QMessageBox(self.iface.mainWindow())
        box.setWindowTitle(self.tr("QGISRed"))
        box.setWindowIcon(QIcon(":/images/qgisred.svg"))
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(self.tr("Do you want to save the map of the current project?"))
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        request = box.exec()
        if request == QMessageBox.StandardButton.Cancel:
            return False
        if request == QMessageBox.StandardButton.Yes:
            self.iface.actionSaveProject().trigger()
            if project.isDirty():
                return False
        else:
            project.setDirty(False)
        return True
