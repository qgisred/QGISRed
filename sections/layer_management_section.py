# -*- coding: utf-8 -*-
"""Layer management section for QGISRed (open/remove layers, groups, metadata, processCsharpResult)."""

from contextlib import suppress
import os
import shutil

from qgis.core import QgsProject, QgsVectorLayer, QgsLayerTreeLayer, QgsLayerTreeGroup
from qgis.PyQt.QtWidgets import QApplication, QMessageBox
from qgis.PyQt.QtCore import Qt, QTimer

from ..tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from ..ui.digitaltwin import demand_sectors_data as ds_data
from ..tools.utils.qgisred_identifier_utils import QGISRedIdentifierUtils
from ..tools.utils.qgisred_filesystem_utils import (
    DIR_ISSUES, DIR_QUERIES, DIR_AUXILIARY_LAYERS, DIR_DEMAND_SECTORS,
    LAYER_TYPE_CONFIG, PLANNING_DEMAND_SECTORS_SUBDIR, QGISRedFileSystemUtils,
)
from ..tools.utils.qgisred_stale_layer_manager import (
    KIND_RESULTS, KIND_THEMATIC, KIND_TREE, KIND_CONNECTIVITY, KIND_DEMAND_SECTORS,
    KIND_ISOLATED_SEGMENTS, KIND_HYDRAULIC_SECTORS, TOOL_RERUN_BY_KIND,
)


class LayerManagementSection:
    """Open/remove layers, group management, processCsharpResult, metadata, blockLayers."""

    """Remove Layers"""

    def removeLayers(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        utils.removeLayers(self.ownMainLayers)
        utils.removeLayers(self.ownFiles, ".dbf")
        utils.removeLayers(self.especificComplementaryLayers)

    def removeIssuesLayers(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="Issues")
        utils.removeLayers(self.issuesLayers)

    def removeLayersAndIssuesLayers(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        utils.removeLayers(self.ownMainLayers)
        utils.removeLayers(self.ownFiles, ".dbf")
        utils.removeLayers(self.especificComplementaryLayers)
        issuesUtils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="Issues")
        issuesUtils.removeLayers(self.issuesLayers)

    def removeIssuesLayersFiles(self):
        issuesFolder = os.path.join(self.ProjectDirectory, DIR_ISSUES)
        if os.path.exists(issuesFolder):
            for fi in os.listdir(issuesFolder):
                if "_Issues." in fi:
                    os.remove(os.path.join(issuesFolder, fi))
        # Clean up any legacy files in the project root (pre-folder era)
        for fi in os.listdir(self.ProjectDirectory):
            if "_Issues." in fi:
                os.remove(os.path.join(self.ProjectDirectory, fi))

    def removeLayersConnectivity(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        utils.removeLayer("Connectivity_Links")
        self.removeEmptyQuerySubGroup("Connectivity")

    def removeLayersAndConnectivity(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        utils.removeLayers(self.ownMainLayers)
        utils.removeLayers(self.ownFiles, ".dbf")
        utils.removeLayers(self.especificComplementaryLayers)
        utils.removeLayer("Connectivity_Links")
        self.removeEmptyQuerySubGroup("Connectivity")

    def getSectorFolder(self):
        return os.path.join(self.ProjectDirectory, LAYER_TYPE_CONFIG[self.Sectors]["subdir"])

    def removeSectorLayers(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group=self.Sectors)
        utils.removeLayers([self.Sectors + "_Links", self.Sectors + "_Nodes"])
        sectorGroupName = self.getSectorGroupName()
        self.removeEmptyQuerySubGroup(sectorGroupName)

    """Open Layers"""

    def applyInputLayerSelection(self, selectedLayers, managedLayers, epsg, crs=None, originalCrs=None):
        """Apply the selection made in the layer-management dialog to the Inputs group.

        Only the difference is applied: an element that was checked and stays checked is
        never closed, so it keeps its style, visibility and selection, and `orderLayers`
        slots whatever is newly opened into the canonical position. `managedLayers` bounds
        what may be closed, so anything else sitting in the Inputs group is left alone.

        A CRS change is the exception: the DLL rewrites every shapefile, so nothing may
        stay open across it and every managed element is closed first.
        """
        self.specificEpsg = epsg
        self.specificCrs = crs
        self.specificOriginalCrs = originalCrs
        self.specificLayers = list(selectedLayers)
        self.layerOperationInProgress = True

        if epsg is None:
            selected = set(selectedLayers)
            self.layersToClose = [name for name in managedLayers if name not in selected]
        else:
            self.layersToClose = list(managedLayers)

        QGISRedLayerUtils().runTask(self.closeUnselectedInputLayers, self.openSpecificLayers)

    def closeUnselectedInputLayers(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        utils.removeLayers(self.layersToClose)
        if self.specificEpsg is not None:
            utils.removeLayers(self.ownFiles, ".dbf")

    def openSpecificLayers(self):
        if self.specificEpsg is not None:
            self.runChangeCrs()

        self.opendedLayers = False
        QGISRedLayerUtils().runTask(self.openSpecificLayersProcess, self.setExtent)

    def openSpecificLayersProcess(self):
        if not self.opendedLayers:
            self.opendedLayers = True
            # Open layers
            utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
            inputGroup = self.getInputGroup()
            utils.openElementsLayers(inputGroup, self.specificLayers)
            self.updateMetadata()
            self.layerOperationInProgress = False

    def openElementLayer(self, nameLayer):
        # Open layers
        self.layerOperationInProgress = True
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        inputGroup = self.getInputGroup()
        utils.openElementsLayers(inputGroup, [nameLayer])
        self.updateMetadata()
        self.layerOperationInProgress = False

    def openElementLayers(self, net="", folder=""):
        # Allow overriding project/network if provided
        if not net == "" and not folder == "":
            self.NetworkName = net
            self.ProjectDirectory = folder

        # Prepare for opening
        self.opendedLayers = False
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        inputGroup = utils.getOrCreateNestedGroup([self.NetworkName, "Inputs"])

        for layer_name in self.ownMainLayers + self.especificComplementaryLayers:
            utils.openElementsLayers(inputGroup, [layer_name])

        utils.removeEmptyLayersInGroup(inputGroup)
        # Reset any scenario‑specific list
        self.especificComplementaryLayers = []

        self.updateMetadata()

    def openInputLayers(self, projectDir, networkName):
        # Open layers
        utils = QGISRedLayerUtils(projectDir, networkName, self.iface)
        inputGroup = self.getInputGroup()
        utils.openElementsLayers(inputGroup, self.ownMainLayers)

    def openIssuesLayers(self):
        # Open layers
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="Issues")
        issuesGroup = utils.getOrCreateNestedGroup([self.NetworkName, "Issues"])
        utils.openIssuesLayers(issuesGroup, self.issuesLayers)

    def openConnectivityLayer(self):
        cfg = LAYER_TYPE_CONFIG["Connectivity"]
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="Connectivity")
        connGroup = utils.getOrCreateNestedGroup([self.NetworkName] + cfg["tree_path"])
        utils.openLayer(connGroup, "Connectivity_Links")

    def openSectorLayers(self):
        cfg = LAYER_TYPE_CONFIG[self.Sectors]
        sectorFolder = os.path.join(self.ProjectDirectory, cfg["subdir"])
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group=self.Sectors)
        if os.path.exists(os.path.join(sectorFolder, self.NetworkName + "_" + self.Sectors + "_Links.shp")):
            sectorGroup = utils.getOrCreateNestedGroup([self.NetworkName] + cfg["tree_path"])
            utils.openLayer(sectorGroup, self.Sectors + "_Links", **cfg["flags"])
            utils.openLayer(sectorGroup, self.Sectors + "_Nodes", **cfg["flags"])
            if self.Sectors == "HydraulicSectors":
                utils.openLayer(sectorGroup, "HydraulicSectors_IsolatedDemands", **cfg["flags"])
                utils.removeEmptyLayersInGroup(sectorGroup, exceptions=[])

    def openIsolatedSegmentsLayers(self):
        isoGroup = self.getIsolatedSegmentsGroup()
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="IsolatedSegments")
        utils.openLayer(isoGroup, "IsolatedSegments_Links")
        utils.openLayer(isoGroup, "IsolatedSegments_Nodes")
        utils.openLayer(isoGroup, "IsolatedSegments_IsolatedDemands")

    def getIsolatedSegmentsGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateNestedGroup([self.NetworkName] + LAYER_TYPE_CONFIG["IsolatedSegments"]["tree_path"])

    def getDemandBuilderGroup(self, applyVisibility=True):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateNestedGroup(
            [self.NetworkName] + LAYER_TYPE_CONFIG["DemandBuilder"]["tree_path"], applyVisibility
        )

    """Demand Builder auxiliary themes"""

    def getAuxiliaryThemesFolder(self):
        return os.path.join(self.ProjectDirectory, LAYER_TYPE_CONFIG["DemandBuilder"]["subdir"])

    def applyAuxiliaryLayerSelection(self, selectedPaths, managedPaths):
        """Load/unload auxiliary themes to match the layer-management table.

        Same difference-only rule as the input layers: a theme that was and stays checked
        is left alone. `managedPaths` bounds what may be closed, so anything else the
        Demands Manager put in that group survives.
        """
        self.layerOperationInProgress = True
        try:
            selected = {os.path.normcase(path) for path in selectedPaths}
            self.closeAuxiliaryThemes([p for p in managedPaths if os.path.normcase(p) not in selected])
            self.openAuxiliaryThemes(selectedPaths)
        finally:
            self.layerOperationInProgress = False

    def syncAuxiliaryThemes(self, paths, load):
        """Load or unload themes and record the result, for the live create/delete buttons.

        Writing the metadata here rather than leaving it to runLegendChanged is what lets a
        project with no .qgs find these layers again: the guard flag silences that signal
        during the operation, so nothing else would write it.
        """
        self.layerOperationInProgress = True
        try:
            if load:
                self.openAuxiliaryThemes(paths)
            else:
                self.closeAuxiliaryThemes(paths)
        finally:
            self.layerOperationInProgress = False
        self.updateMetadata()

    def uniformedPaths(self, paths):
        """Put paths in the same shape getLayerPath returns, so lookups can match.

        _findLayerByPath compares against getUniformedPath(), which resolves the real path;
        a path built with os.path.join is spelled differently on Windows and would never
        match — leaving the layer open and its shapefile locked.
        """
        fs = QGISRedFileSystemUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return [fs.getUniformedPath(path) for path in paths if path]

    def openAuxiliaryThemes(self, paths):
        """Open each theme in the Demand Builder group, identified by its *type*.

        Several themes share one identifier on purpose: they are the same kind of layer, so
        they take the same style and the legend editor treats them alike.
        """
        from ..tools.utils.qgisred_auxiliary_layers import parseBaseName

        paths = [path for path in self.uniformedPaths(paths) if os.path.exists(path)]
        if not paths:
            return

        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        identifiers = QGISRedIdentifierUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        # The layer manager loads what was asked for and nothing else: which groups the
        # user has ticked in the legend is theirs to decide.
        group = self.getDemandBuilderGroup(applyVisibility=False)

        for path in paths:
            baseName = os.path.splitext(os.path.basename(path))[0]
            existingLayer = utils._tryReloadExistingLayer(path)
            if existingLayer is not None:
                # The point labels follow a base demand column the user may just have renamed
                self._applyDemandBuilderStyle(existingLayer, baseName)
                continue

            layerType, _themeName = parseBaseName(baseName, self.NetworkName)

            vlayer = QgsVectorLayer(path, baseName, "ogr")
            if not vlayer.isValid():
                continue

            self._applyDemandBuilderStyle(vlayer, baseName)

            if layerType is not None:
                identifiers.setLayerIdentifier(vlayer, layerType.identifierToken)
                showName = identifiers.getAuxiliaryThemeName(baseName, self.NetworkName)
                if showName:
                    vlayer.setName(showName)

            QgsProject.instance().addMapLayer(vlayer, False)
            treeNode = QgsLayerTreeLayer(vlayer)
            if layerType is not None and layerType.showsFeatureCount:
                treeNode.setCustomProperty("showFeatureCount", True)
            group.addChildNode(treeNode)

    def closeAuxiliaryThemes(self, paths):
        if not paths:
            return
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        utils.stopRenderingForRemoval(self.iface)
        for path in self.uniformedPaths(paths):
            layer = utils._findLayerByPath(path)
            if layer is not None:
                QgsProject.instance().removeMapLayer(layer.id())

    def openDemandBuilderLayers(self):
        """Open what the Demand Builder just wrote, and only that.

        The DLL reports every layer it touched after the "^" of its result — the ones it
        created and the ones it updated, wherever they live, which is not always this
        project's folder. So the list is taken at its word instead of sweeping the folder:
        sweeping would also pull in the user's own themes, including the ones they had
        deliberately unloaded from the layer manager.
        """
        from ..tools.utils.qgisred_auxiliary_layers import parseBaseName

        paths_to_open = []

        extra_paths = getattr(
            self,
            "_demandBuilderExtraPaths",
            []
        )

        for path in extra_paths:
            if not path:
                continue

            normalized_path = os.path.normpath(path)

            if (
                os.path.isfile(normalized_path)
                and normalized_path.lower().endswith(".shp")
            ):
                paths_to_open.append(normalized_path)

        if not paths_to_open:
            self._demandBuilderExtraPaths = []
            return

        demand_builder_group = self.getDemandBuilderGroup()

        identifiers = QGISRedIdentifierUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        )

        unique_paths = []
        seen_paths = set()

        for path in paths_to_open:
            normalized_key = os.path.normcase(
                os.path.realpath(path)
            )

            if normalized_key in seen_paths:
                continue

            seen_paths.add(normalized_key)
            unique_paths.append(path)

        for path in unique_paths:
            if not os.path.exists(path):
                continue

            utils = QGISRedLayerUtils(
                self.ProjectDirectory,
                self.NetworkName,
                self.iface,
                group="DemandBuilder"
            )

            display_name = os.path.splitext(
                os.path.basename(path)
            )[0]

            existing_layer = utils._tryReloadExistingLayer(path)

            if existing_layer is not None:
                self._applyDemandBuilderStyle(existing_layer)

                if not existing_layer.customProperty(
                    "qgisred_identifier"
                ):
                    identifiers.setLayerIdentifier(
                        existing_layer,
                        display_name
                    )

                continue

            vector_layer = QgsVectorLayer(
                path,
                display_name,
                "ogr"
            )

            if not vector_layer.isValid():
                continue

            self._applyDemandBuilderStyle(vector_layer)

            identifiers.setLayerIdentifier(
                vector_layer,
                display_name
            )

            translated_name = (
                identifiers.getAuxiliaryThemeName(
                    display_name,
                    self.NetworkName
                )
                or identifiers.getTranslatedNameForIdentifier(
                    vector_layer.customProperty(
                        "qgisred_identifier"
                    )
                )
            )

            if translated_name:
                vector_layer.setName(translated_name)

            QgsProject.instance().addMapLayer(
                vector_layer,
                False
            )

            treeNode = QgsLayerTreeLayer(vector_layer)
            layerType, _themeName = parseBaseName(display_name, self.NetworkName)
            if layerType is not None and layerType.showsFeatureCount:
                treeNode.setCustomProperty("showFeatureCount", True)
            demand_builder_group.insertChildNode(0, treeNode)

        self._demandBuilderExtraPaths = []

    def getDemandSectorsGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateNestedGroup(
            [self.NetworkName, "Auxiliary Layers", "DemandSectors"]
        )

    def getPlanningDemandSectorsGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateNestedGroup(
            [self.NetworkName, "Auxiliary Layers", "Sectors", "Planning Demand Sectors"]
        )

    def getDemandSectorizationGroup(self, sectorizationName):
        demandSectorsGroup = self.getDemandSectorsGroup()

        sectorizationGroup = demandSectorsGroup.findGroup(sectorizationName)
        if sectorizationGroup is None:
            sectorizationGroup = demandSectorsGroup.addGroup(sectorizationName)

        return sectorizationGroup

    def openDemandSectorTheme(self, sectorizationName, themeName):
        self._openSectorTheme(
            os.path.join(
                self.ProjectDirectory,
                "Auxiliary Layers",
                "DemandSectors",
                sectorizationName,
                f"{sectorizationName}_{themeName}.shp"
            ),
            os.path.join(DIR_AUXILIARY_LAYERS, DIR_DEMAND_SECTORS, sectorizationName),
            themeName,
            lambda: self.getDemandSectorizationGroup(sectorizationName)
        )

    def openPlanningDemandSectorTheme(self, themeName):
        sectorization = ds_data.SECTORIZATION
        self._openSectorTheme(
            os.path.join(self.ProjectDirectory, PLANNING_DEMAND_SECTORS_SUBDIR, f"{sectorization}_{themeName}.shp"),
            PLANNING_DEMAND_SECTORS_SUBDIR,
            themeName,
            self.getPlanningDemandSectorsGroup
        )

    def _openSectorTheme(self, shpFile, subdir, themeName, findGroup):
        shpPath = QGISRedFileSystemUtils(self.ProjectDirectory, self.NetworkName, self.iface).getUniformedPath(shpFile)

        if not os.path.exists(shpPath):
            return

        sectorizationGroup = findGroup()

        utils = QGISRedLayerUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface,
            subdir=subdir
        )

        identifiers = QGISRedIdentifierUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        )

        displayName = os.path.splitext(
            os.path.basename(shpPath)
        )[0]

        reloaded_layer = utils._tryReloadExistingLayer(
            shpPath
        )

        if reloaded_layer is not None:
            self._applyDemandSectorBuilderStyle(
                reloaded_layer,
                themeName
            )

            if not reloaded_layer.customProperty(
                "qgisred_identifier"
            ):
                identifiers.setLayerIdentifier(
                    reloaded_layer,
                    displayName
                )

            return

        legendName = identifiers.getTranslatedNameForIdentifier(
            "qgisred_demandsectors_" + themeName.lower()
        ) or displayName

        vlayer = QgsVectorLayer(
            shpPath,
            legendName,
            "ogr"
        )

        if not vlayer.isValid():
            return

        self._applyDemandSectorBuilderStyle(
            vlayer,
            themeName
        )

        identifiers.setLayerIdentifier(
            vlayer,
            displayName
        )

        QgsProject.instance().addMapLayer(
            vlayer,
            False
        )

        sectorizationGroup.insertChildNode(
            self._demandSectorThemePosition(sectorizationGroup, themeName),
            QgsLayerTreeLayer(vlayer)
        )

    @staticmethod
    def _demandSectorThemePosition(group, themeName):
        earlier = {"qgisred_demandsectors_" + theme.lower()
                   for theme in ds_data.LEGEND_ORDER[:ds_data.LEGEND_ORDER.index(themeName)]}
        position = 0
        for index, child in enumerate(group.children()):
            layer = child.layer() if hasattr(child, "layer") else None
            if layer is not None and layer.customProperty("qgisred_identifier") in earlier:
                position = index + 1
        return position

    def openTreeLayers(self):
        treeGroup = self.getTreeGroup()
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface, group="Trees")
        utils.openTreeLayer(treeGroup, "Links", self.treeName, link=True)
        utils.openTreeLayer(treeGroup, "Nodes", self.treeName)

    def getTreeGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        groupName = QGISRedLayerUtils.treeGroupName(self.treeName)
        return utils.getOrCreateNestedGroup([self.NetworkName, "Queries", "Trees", groupName])

    """Groups"""

    def runLegendChanged(self, *args):
        # Guard against calls during shutdown
        if self.isUnloading:
            return
        if not self.layerOperationInProgress:
            # Validations
            self.defineCurrentProject()
            if self.ProjectDirectory == self.TemporalFolder:
                return

            if not self.checkDependencies():
                return

            self.updateMetadata()

    _RESULTS_ID = "qgisred_results"
    _ALTERNATIVE_TO_RESULTS_IDS = ("qgisred_queries", "qgisred_issues")

    def runGroupVisibilityChanged(self, node):
        """Keep Results and Queries/Issues mutually exclusive when the user ticks a group.

        Programmatic openings are left alone: they already arrange visibility themselves
        and run under layerOperationInProgress.
        """
        if self.isUnloading or self.layerOperationInProgress or self._groupExclusionRunning:
            return
        if not isinstance(node, QgsLayerTreeGroup) or not node.itemVisibilityChecked():
            return
        identifier = node.customProperty("qgisred_identifier")
        if identifier == self._RESULTS_ID:
            toHide = self._ALTERNATIVE_TO_RESULTS_IDS
        elif identifier in self._ALTERNATIVE_TO_RESULTS_IDS:
            toHide = (self._RESULTS_ID,)
        else:
            return
        parent = node.parent()
        if parent is None:
            return
        self._groupExclusionRunning = True
        try:
            for sibling in parent.children():
                if isinstance(sibling, QgsLayerTreeGroup) and sibling.customProperty("qgisred_identifier") in toHide:
                    sibling.setItemVisibilityChecked(False)
        finally:
            self._groupExclusionRunning = False

    def runLayerOrderChanged(self, *args):
        """Re-apply the backdrop render order once the layer tree has settled.

        Deferred a turn on purpose: layersAdded fires from addMapLayer, and the plugin
        adds the tree node itself right afterwards, so reading the tree now would miss
        the layer that caused the call. The pending flag collapses a batch of layers
        arriving together — opening a project, say — into a single pass.
        """
        if self.isUnloading or self._backdropOrderPending:
            return
        self._backdropOrderPending = True
        QTimer.singleShot(0, self.applyBackdropRenderOrder)

    def applyBackdropRenderOrder(self):
        self._backdropOrderPending = False
        if self.isUnloading:
            return
        with suppress(Exception):
            QGISRedLayerUtils.applyBackdropRenderOrder()

    def activeInputGroup(self):
        # Guard against calls during shutdown
        if self.isUnloading:
            return
        if self.ResultDockwidget is None:
            return
        with suppress(Exception):
            utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
            group = utils.getOrCreateGroup("Inputs")
            if group is not None:
                group.setItemVisibilityChecked(not self.ResultDockwidget.isVisible())
            group = utils.getOrCreateGroup("Results")
            if group is not None:
                group.setItemVisibilityChecked(self.ResultDockwidget.isVisible())

    def getInputGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateGroup("Inputs")

    def getQueryGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateGroup("Queries")

    def getIssuesGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        return utils.getOrCreateGroup("Issues")

    def removeEmptyIssuesGroup(self):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        root = QgsProject.instance().layerTreeRoot()
        issuesGroup = utils._findGroupByNameRecursive(root, "Issues")
        if issuesGroup is not None:
            if len(issuesGroup.findLayers()) == 0:
                parent = issuesGroup.parent()
                if parent is not None:
                    parent.removeChildNode(issuesGroup)

    def getSectorGroupName(self):
        return LAYER_TYPE_CONFIG.get(self.Sectors, {"tree_path": ["Sectors"]})["tree_path"][-1]

    def removeEmptyQuerySubGroup(self, name):
        utils = QGISRedLayerUtils(self.ProjectDirectory, self.NetworkName, self.iface)
        root = QgsProject.instance().layerTreeRoot()
        querySubGroup = utils._findGroupByNameRecursive(root, name)
        if querySubGroup is not None:
            if len(querySubGroup.findLayers()) == 0:
                parent = querySubGroup.parent()
                if parent is not None:
                    parent.removeChildNode(querySubGroup)
        queryGroup = utils._findGroupByNameRecursive(root, "Queries")
        if queryGroup is not None:
            if len(queryGroup.findLayers()) == 0 and len(queryGroup.children()) == 0:
                parent = queryGroup.parent()
                if parent is not None:
                    parent.removeChildNode(queryGroup)

    """Others"""

    def processCsharpResult(self, b, message, layerType="issues"):
        # Action
        self.hasToOpenNewLayers = False
        self.hasToOpenIssuesLayers = False
        self.hasToOpenSectorLayers = False
        self.hasToOpenConnectivityLayers = False
        self.hasToOpenIsolatedSegmentsLayers = False
        self.hasToOpenDemandBuilderLayers = False
        self.hasToOpenTreeLayers = False
        self._demandBuilderExtraPaths = []
        self._demandBuilderNewBaseDemandFieldName = ""

        def parse_extra_parts(result):
            parts = result.split("^")
            extra_paths = []
            base_demand_field = ""

            if len(parts) > 1:
                extra_paths = [
                    p for p in parts[1].split(";")
                    if p.strip()
                ]

            for part in parts[2:]:
                if part.startswith("baseDemandField="):
                    base_demand_field = part.split("=", 1)[1].strip()

            return extra_paths, base_demand_field

        if b == "True":
            if message != "":
                self.pushMessage(self.tr(message), level=3, duration=5)

        elif b == "False" or b == "Cancelled":
            pass

        elif b == "commit":
            self.hasToOpenNewLayers = True

        elif b.startswith("commit^"):
            self.hasToOpenNewLayers = True

            for part in b.split("^")[1:]:
                if part.startswith("baseDemandField="):
                    self._demandBuilderNewBaseDemandFieldName = (
                        part.split("=", 1)[1].strip()
                    )

        elif b == "shps":
            if layerType == "sectors":
                self.hasToOpenSectorLayers = True
            elif layerType == "connectivity":
                self.hasToOpenConnectivityLayers = True
            elif layerType == "isolatedSegments":
                self.hasToOpenIsolatedSegmentsLayers = True
            elif layerType == "tree":
                self.hasToOpenTreeLayers = True
            elif layerType == "demandBuilder":
                self.hasToOpenDemandBuilderLayers = True
            else:
                self.hasToOpenIssuesLayers = True

        elif b.startswith("commit/shps"):
            self.hasToOpenNewLayers = True

            if layerType == "sectors":
                self.hasToOpenSectorLayers = True
            elif layerType == "connectivity":
                self.hasToOpenConnectivityLayers = True
            elif layerType == "isolatedSegments":
                self.hasToOpenIsolatedSegmentsLayers = True
            elif layerType == "tree":
                self.hasToOpenTreeLayers = True
            elif layerType == "demandBuilder":
                self.hasToOpenDemandBuilderLayers = True
                (
                    self._demandBuilderExtraPaths,
                    self._demandBuilderNewBaseDemandFieldName
                ) = parse_extra_parts(b)
            else:
                self.hasToOpenIssuesLayers = True

        else:
            self.pushMessage(b, level=2, duration=5)

        if (
            self.hasToOpenNewLayers
            or self.hasToOpenIssuesLayers
            or self.hasToOpenSectorLayers
            or self.hasToOpenConnectivityLayers
            or self.hasToOpenIsolatedSegmentsLayers
            or self.hasToOpenTreeLayers
            or self.hasToOpenDemandBuilderLayers
        ):
            self.layerOperationInProgress = True
            self.runOpenTemporaryFiles()
        else:
            self.layerOperationInProgress = False

        self.setSelectedFeaturesById()
        self._staleLayerManager.forceCheck()

    def onStaleIndicatorClicked(self, layerId, kind):
        """Act on a click on the legend's outdated-layer warning.

        Deferred by one turn of the event loop: clicked() is emitted from inside the layer
        tree view's mouse handler, and both actions rebuild the very nodes it is handling.
        """
        QTimer.singleShot(0, lambda: self._runStaleIndicatorAction(layerId, kind))

    def _staleIndicatorRunner(self, kind, layerId):
        if kind == KIND_THEMATIC:
            return lambda: self._rebuildStaleThematicMap(layerId)
        if kind == KIND_TREE:
            return lambda: self.runAutoTree(layerId)
        method, arguments = TOOL_RERUN_BY_KIND[kind]
        return lambda: getattr(self, method)(*arguments)

    def _staleIndicatorActions(self, layerId):
        """Per warning kind: the confirmation to ask, and what runs when the user accepts."""
        # Kept as literal self.tr() calls rather than a table of strings so pylupdate5 can
        # still extract them.
        prompts = {
            KIND_RESULTS: (
                self.tr("Outdated results"),
                self.tr(
                    "These results no longer match the network: the inputs have changed since "
                    "the simulation was run.\n\nDo you want to run the simulation again?")),
            KIND_THEMATIC: (
                self.tr("Outdated thematic map"),
                self.tr(
                    "This thematic map was built with project settings that have changed since."
                    "\n\nDo you want to rebuild it now?")),
            KIND_TREE: (
                self.tr("Outdated tree"),
                self.tr(
                    "This tree no longer matches the network: the inputs have changed since "
                    "it was computed.\n\nDo you want to compute a new tree?")),
            KIND_CONNECTIVITY: (
                self.tr("Outdated connectivity check"),
                self.tr(
                    "This connectivity check no longer matches the network: the inputs have "
                    "changed since it was run.\n\nDo you want to check connectivity again?")),
            KIND_ISOLATED_SEGMENTS: (
                self.tr("Outdated isolated segments"),
                self.tr(
                    "These isolated segments no longer match the network: the inputs have "
                    "changed since they were computed.\n\nDo you want to compute them again?")),
            KIND_HYDRAULIC_SECTORS: (
                self.tr("Outdated hydraulic sectors"),
                self.tr(
                    "These hydraulic sectors no longer match the network: the inputs have "
                    "changed since they were checked.\n\nDo you want to check them again?")),
        }
        return {kind: (title, question, self._staleIndicatorRunner(kind, layerId))
                for kind, (title, question) in prompts.items()}

    def _runStaleIndicatorAction(self, layerId, kind):
        if kind == KIND_DEMAND_SECTORS:
            self.runDemandSectors()
            return
        action = self._staleIndicatorActions(layerId).get(kind)
        if action is None:
            return
        title, question, run = action

        reply = QMessageBox.question(
            self.iface.mainWindow(),
            title,
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        run()

    def _rebuildStaleThematicMap(self, layerId):
        layer = QgsProject.instance().mapLayer(layerId)
        identifier = layer.customProperty("qgisred_identifier") if layer is not None else None
        if not identifier or not str(identifier).startswith("qgisred_query_"):
            return
        if self.runRebuildThematicMaps([identifier]):
            self._staleLayerManager.forceCheck()

    def runOpenTemporaryFiles(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        activeLayerId = self.iface.activeLayer().id() if self.iface.activeLayer() else None

        if self.hasToOpenIssuesLayers:
            issuesFolder = os.path.join(self.ProjectDirectory, DIR_ISSUES)
            if not os.path.exists(issuesFolder):
                os.mkdir(issuesFolder)
            for fi in os.listdir(self.ProjectDirectory):
                if "_Issues." in fi:
                    src = os.path.join(self.ProjectDirectory, fi)
                    dst = os.path.join(issuesFolder, fi)
                    # Overwrite in-place so existing QGIS handles remain valid
                    shutil.copy2(src, dst)
                    os.remove(src)

        self.readOptions(self.ProjectDirectory, self.NetworkName)

        if self.hasToOpenNewLayers:
            self.openElementLayers()
            self.setExtent()
            self.openNewLayers = False

        if self.hasToOpenIssuesLayers:
            self.openIssuesLayers()
            self.hasToOpenIssuesLayers = False

        if self.hasToOpenConnectivityLayers:
            connFolder = os.path.join(self.ProjectDirectory, LAYER_TYPE_CONFIG["Connectivity"]["subdir"])
            os.makedirs(connFolder, exist_ok=True)
            for fi in os.listdir(self.ProjectDirectory):
                if fi.startswith(self.NetworkName) and "Connectivity" in fi:
                    src = os.path.join(self.ProjectDirectory, fi)
                    dst = os.path.join(connFolder, fi)
                    shutil.copy2(src, dst)
                    os.remove(src)
            self.openConnectivityLayer()
            self.hasToOpenConnectivityLayers = False

        if self.hasToOpenSectorLayers:
            sectorFolder = self.getSectorFolder()
            os.makedirs(sectorFolder, exist_ok=True)
            for fi in os.listdir(self.ProjectDirectory):
                if fi.startswith(self.NetworkName) and "Sectors" in fi:
                    src = os.path.join(self.ProjectDirectory, fi)
                    dst = os.path.join(sectorFolder, fi)
                    # Overwrite in-place so existing QGIS handles remain valid
                    shutil.copy2(src, dst)
                    os.remove(src)
            self.openSectorLayers()
            self.hasToOpenSectorLayers = False

        if self.hasToOpenIsolatedSegmentsLayers:
            isoFolder = os.path.join(self.ProjectDirectory, LAYER_TYPE_CONFIG["IsolatedSegments"]["subdir"])
            os.makedirs(isoFolder, exist_ok=True)
            for fi in os.listdir(self.ProjectDirectory):
                if fi.startswith(self.NetworkName) and "IsolatedSegments" in fi:
                    src = os.path.join(self.ProjectDirectory, fi)
                    dst = os.path.join(isoFolder, fi)
                    shutil.copy2(src, dst)
                    os.remove(src)
            self.openIsolatedSegmentsLayers()
            self.hasToOpenIsolatedSegmentsLayers = False

        if self.hasToOpenDemandBuilderLayers:
            isoFolder = os.path.join(self.ProjectDirectory, LAYER_TYPE_CONFIG["DemandBuilder"]["subdir"])
            os.makedirs(isoFolder, exist_ok=True)
            auxFolder = os.path.join(self.ProjectDirectory, "_aux_DemandBuilder")
            if os.path.isdir(auxFolder):
                extraByName = {
                    os.path.splitext(os.path.basename(p))[0]: os.path.dirname(p)
                    for p in self._demandBuilderExtraPaths
                }
                for fi in os.listdir(auxFolder):
                    dstDir = extraByName.get(os.path.splitext(fi)[0])
                    if dstDir:
                        shutil.copy2(os.path.join(auxFolder, fi), os.path.join(dstDir, fi))
                shutil.rmtree(auxFolder)
            # Old code to remove...
            for fi in os.listdir(self.ProjectDirectory):
                if fi.startswith(self.NetworkName) and "DemandBuilder" in fi:
                    src = os.path.join(self.ProjectDirectory, fi)
                    dst = os.path.join(isoFolder, fi)
                    shutil.copy2(src, dst)
                    os.remove(src)
            # --------
            self.openDemandBuilderLayers()
            self.hasToOpenDemandBuilderLayers = False

        if self.hasToOpenTreeLayers:
            treeFolder = os.path.join(self.ProjectDirectory, DIR_QUERIES, "Trees")
            os.makedirs(treeFolder, exist_ok=True)

            auxTreeFolder = os.path.join(self.ProjectDirectory, "_aux_Trees")

            if os.path.isdir(auxTreeFolder):
                for fi in os.listdir(auxTreeFolder):
                    src = os.path.join(auxTreeFolder, fi)
                    dst = os.path.join(treeFolder, fi)
                    shutil.copy2(src, dst)

                shutil.rmtree(auxTreeFolder)

            self.openTreeLayers()
            self.hasToOpenTreeLayers = False

        if activeLayerId:
            activeLayer = QgsProject.instance().mapLayer(activeLayerId)
            if activeLayer:
                self.iface.setActiveLayer(activeLayer)

        QApplication.restoreOverrideCursor()
        self.layerOperationInProgress = False
        self.updateMetadata()

    def getComplementaryLayersOpened(self):
        complementary = []
        inputGroup = self.getInputGroup()
        if inputGroup is None:
            return complementary
        for child in inputGroup.children():
            layer = child.layer() if hasattr(child, "layer") else None
            if layer is None:
                continue
            rutaLayer = self.getLayerPath(layer)
            layerName = os.path.splitext(os.path.basename(rutaLayer))[0].replace(self.NetworkName + "_", "")
            if layerName not in self.ownMainLayers:
                complementary.append(layerName)
        return complementary

    def blockLayers(self, readonly):
        layers = self.getLayers()
        for layer in layers:
            # Skip non-vector layers (like rasters or annotation layers)
            if not layer or not isinstance(layer, QgsVectorLayer):
                continue

            identifier = layer.customProperty("qgisred_identifier")
            if identifier and identifier.startswith("qgisred_query_"):
                layer.setReadOnly(True)
                continue

            layer.setReadOnly(readonly)
