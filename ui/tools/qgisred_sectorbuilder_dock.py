# -*- coding: utf-8 -*-

import os
import shutil
import gc

from qgis.PyQt import uic
from contextlib import suppress

from qgis.PyQt.QtCore import Qt, QSize
from qgis.core import (
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer
)
from qgis.gui import QgsRubberBand
from ...compat import WKB_POINT_GEOMETRY
from ...tools.utils.qgisred_field_utils import QGISRedFieldUtils
from ...tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap
from ...tools.qgisred_dependencies import (
    QGISRedDependencies as GISRed
)
from qgis.PyQt.QtWidgets import (
    QDockWidget,
    QInputDialog,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QTreeWidgetItem,
    QApplication
)

from ...tools.utils.qgisred_highlight_manager import (
    QGISRedHighlightOwnerMixin
)
from ...tools.utils.qgisred_ui_utils import (
    QGISRedBanner,
    QGISRedUIUtils,
)


from .sector_builder_issues import (
    countBySeverity,
    idsFilter,
    onlyInformation,
    parseIssues,
)


FORM_CLASS, _ = uic.loadUiType(
    os.path.join(
        os.path.dirname(__file__),
        "qgisred_sectorbuilder_dock.ui"
    )
)


_ACCENT = "#3949AB"

_severityColors = {
    "Error": "#C62828",
    "Warning": "#EF6C00",
    "Information": "#1565C0",
}

# Where the element of an issue is looked for: first in the network, then in the theme itself
_networkLayers = {
    "Link": ("qgisred_pipes", "qgisred_valves", "qgisred_pumps"),
    "Node": ("qgisred_junctions", "qgisred_tanks", "qgisred_reservoirs"),
}

_themeFields = {
    "Link": ("LinkID",),
    "Node": ("NodeID",),
    "Frontier": ("FrontID",),
    "Sector": ("SectorID", "Sector1ID", "Sector2ID"),
}

_themeOrder = [
    "Frontiers",
    "Links",
    "Nodes",
    "MultiLinks",
    "MultiNodes",
    "Polygons",
]


class QGISRedSectorBuilderDock(
        QGISRedHighlightOwnerMixin, QDockWidget, FORM_CLASS):

    highlightOwnerKey = "sectorBuilder"
    highlightActiveAccent = _ACCENT

    def __init__(self, parent=None):
        super(QGISRedSectorBuilderDock, self).__init__(parent)

        self.setupUi(self)
        self.setObjectName("QGISRedSectorBuilderDock")

        self.iface = None
        self.canvas = None

        self.ProjectDirectory = ""
        self.NetworkName = ""
        self.applyThemeStyle = None
        self.isLayerOnEdition = None

        # The issues of the last check, and what is drawn on the map for the chosen one
        self._issuesSectorization = ""
        self._issuesTheme = ""
        self._highlighted = []
        self._bands = []
        self._skipClick = None

        self.banner = QGISRedBanner.inject(self, self.rootLayout)

        self._buildIssuesPanel()
        self._applyStyle()

        self._connectSignals()

        self.watchDockActivation()
        self.applyHighlightAccent(True)

    # ----------------------------------------------------------
    # Public API
    # ----------------------------------------------------------

    def config(
        self,
        iface,
        projectDirectory,
        networkName,
        applyThemeStyle=None,
        isLayerOnEdition=None):

        self.iface = iface
        self.canvas = iface.mapCanvas()

        self.ProjectDirectory = projectDirectory
        self.NetworkName = networkName
        self.applyThemeStyle = applyThemeStyle
        # The dock stays open while the user works: every action asks again
        self.isLayerOnEdition = isLayerOnEdition

        self._clearIssues()
        self._loadSectorizations()

    # ----------------------------------------------------------
    # Setup
    # ----------------------------------------------------------

    def _buildIssuesPanel(self):

        self.lblIssues = QLabel(self.gbCheckTheme)
        self.lblIssues.setWordWrap(True)

        self.lwIssues = QListWidget(self.gbCheckTheme)
        self.lwIssues.setWordWrap(True)
        self.lwIssues.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.lwIssues.setResizeMode(QListView.ResizeMode.Adjust)
        self.lwIssues.setAlternatingRowColors(True)
        self.lwIssues.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.lwIssues.setIconSize(QSize(10, 10))
        self.lwIssues.setMinimumHeight(120)
        self.lwIssues.setToolTip(
            self.tr("Click an issue to see it on the map.")
        )

        self.checkThemeGrid.addWidget(self.lblIssues, 1, 0, 1, 3)
        self.checkThemeGrid.addWidget(self.lwIssues, 2, 0, 1, 3)

        self.lblIssues.hide()
        self.lwIssues.hide()

    def _applyStyle(self):

        # On the contents, not on the dock: the style of the dock itself is its accent
        self.dockContents.setStyleSheet(
            "QGroupBox { font-weight: bold; }"
            "QComboBox {"
            " background-color: white;"
            "}"
        )

        for combo in (
            self.cbSectorization,
            self.cbFromTheme,
            self.cbToTheme,
            self.cbCheckTheme,
            self.cbSourceTheme,
        ):
            QGISRedUIUtils.applyComboStyle(combo)

        header = self.twCurrentThemes.header()
        header.setStretchLastSection(True)
        self.twCurrentThemes.setColumnWidth(0, 130)

    # ----------------------------------------------------------
    # Loading
    # ----------------------------------------------------------

    def _loadSectorizations(self):

        previousSectorization = (
            self.cbSectorization.currentText().strip()
        )

        self.cbSectorization.blockSignals(True)
        self.cbSectorization.clear()

        sectorizationsFolder = os.path.join(
            self.ProjectDirectory,
            "Auxiliary Layers",
            "DemandSectors"
        )

        sectorizations = []

        if os.path.isdir(sectorizationsFolder):

            sectorizations = sorted(
                [
                    folderName
                    for folderName in os.listdir(sectorizationsFolder)
                    if os.path.isdir(
                        os.path.join(
                            sectorizationsFolder,
                            folderName
                        )
                    )
                ],
                key=str.lower
            )

        self.cbSectorization.addItems(sectorizations)
        self.cbSectorization.blockSignals(False)

        if previousSectorization:
            self._selectComboText(
                self.cbSectorization,
                previousSectorization
            )

        if (
            self.cbSectorization.currentIndex() < 0 and
            self.cbSectorization.count() > 0
        ):
            self.cbSectorization.setCurrentIndex(0)

        self._refreshCurrentThemes()
        self._updateControls()

    def _refreshCurrentThemes(self):

        previouslySelectedTheme = (
            self._selectedCurrentTheme()
        )

        self.twCurrentThemes.clear()

        sectorization = self._currentSectorization()

        if not sectorization:
            self._refreshCombos({})
            self._updateControls()
            return

        result = self._callBuilderMethod(
            "GetDemandSectorThemes",
            projectDirectory=self.ProjectDirectory,
            networkName=self.NetworkName,
            sectorizationName=sectorization
        )

        themeStatuses = self._extractThemeStatuses(
            result
        )

        for theme in _themeOrder:

            item = QTreeWidgetItem(
                self.twCurrentThemes
            )

            item.setText(0, theme)

            status = themeStatuses.get(
                theme.lower(),
                "missing"
            )

            self._setThemeItemStatus(
                item,
                status
            )

        self._refreshCombos(themeStatuses)

        if previouslySelectedTheme:
            self._selectTreeTheme(
                previouslySelectedTheme
            )

        if (
            not self.twCurrentThemes.selectedItems() and
            self.twCurrentThemes.topLevelItemCount() > 0
        ):
            firstItem = (
                self.twCurrentThemes.topLevelItem(0)
            )

            self.twCurrentThemes.setCurrentItem(
                firstItem
            )

        self._updateControls()

    def _extractThemeStatuses(self, result):

        statuses = {}

        if isinstance(result, str):

            resultText = result.strip()

            status, separator, payload = (
                resultText.partition("^")
            )

            if (
                separator and
                status.strip().lower() == "success"
            ):

                for item in payload.split("|"):

                    item = item.strip()

                    if not item:
                        continue

                    themeName, hasStatus, themeStatus = (
                        item.partition("=")
                    )

                    if not themeName:
                        continue

                    if hasStatus:
                        statuses[
                            themeName.strip().lower()
                        ] = self._normaliseThemeStatus(
                            themeStatus.strip()
                        )
                    else:
                        statuses[
                            themeName.strip().lower()
                        ] = "filled"

        return statuses

    def _refreshCombos(
            self,
            themeStatuses=None):

        if themeStatuses is None:
            themeStatuses = {}

        previousFrom = (
            self.cbFromTheme.currentText().strip()
        )

        previousTo = (
            self.cbToTheme.currentText().strip()
        )

        previousCheck = (
            self.cbCheckTheme.currentText().strip()
        )

        previousSource = (
            self.cbSourceTheme.currentText().strip()
        )

        filledThemes = []
        existingThemes = []
        destinationThemes = []

        for theme in _themeOrder:

            status = self._normaliseThemeStatus(
                themeStatuses.get(
                    theme.lower(),
                    "missing"
                )
            )

            if status == "filled":
                filledThemes.append(theme)

            if status != "missing":
                existingThemes.append(theme)

            if status in ("missing", "empty"):
                destinationThemes.append(theme)

        self._fillThemeCombo(
            self.cbFromTheme,
            filledThemes,
            previousFrom
        )

        self._fillThemeCombo(
            self.cbToTheme,
            destinationThemes,
            previousTo
        )

        self._fillThemeCombo(
            self.cbCheckTheme,
            existingThemes,
            previousCheck
        )

        self._fillThemeCombo(
            self.cbSourceTheme,
            filledThemes,
            previousSource
        )

    def _fillThemeCombo(
            self,
            combo,
            themes,
            previousText=""):

        combo.blockSignals(True)
        combo.clear()

        for theme in themes:
            combo.addItem(theme, theme)

        combo.blockSignals(False)

        if previousText:
            self._selectComboText(
                combo,
                previousText
            )

        if (
            combo.currentIndex() < 0 and
            combo.count() > 0
        ):
            combo.setCurrentIndex(0)

        # ----------------------------------------------------------
    # Signals
    # ----------------------------------------------------------

    def _connectSignals(self):

        for button, handler in (
            (self.btCreateSectorization, self._onCreateSectorization),
            (self.btDeleteSectorization, self._onDeleteSectorization),
            (self.btCreateTheme, self._onCreateTheme),
            (self.btDeleteTheme, self._onDeleteTheme),
            (self.btCreateComplete, self._onCreateComplete),
            (self.btCheckTheme, self._onCheck),
            (self.btUpdateThemes, self._onUpdate),
        ):
            button.clicked.connect(self._unlessEditing(handler))

        self.cbSectorization.currentIndexChanged.connect(
            self._onSectorizationChanged
        )

        self.twCurrentThemes.itemSelectionChanged.connect(
            self._onThemeSelectionChanged
        )

        self.lwIssues.currentItemChanged.connect(
            self._onIssueChanged
        )

        self.lwIssues.itemClicked.connect(
            self._onIssueClicked
        )

    def _unlessEditing(self, handler):

        def run(*_):
            if callable(self.isLayerOnEdition) and self.isLayerOnEdition():
                return

            handler()

        return run

    # ----------------------------------------------------------
    # Sectorization selection
    # ----------------------------------------------------------

    def _onSectorizationChanged(self, index=-1):

        self._clearIssues()
        self._refreshCurrentThemes()
        self._updateControls()

    # ----------------------------------------------------------
    # Create sectorization
    # ----------------------------------------------------------

    def _onCreateSectorization(self):

        name, accepted = QInputDialog.getText(
            self,
            self.tr("Create sectorization"),
            self.tr("Sectorization name:")
        )

        if not accepted:
            return

        name = name.strip()

        if not name:
            self._showWarning(
                self.tr("Create sectorization"),
                self.tr("The sectorization name cannot be empty.")
            )
            return

        existingNames = [
            self.cbSectorization.itemText(index).strip()
            for index in range(self.cbSectorization.count())
        ]

        if any(
            existing.lower() == name.lower()
            for existing in existingNames
        ):
            self._showWarning(
                self.tr("Create sectorization"),
                self.tr(
                    "A sectorization with this name already exists."
                )
            )
            return

        result = self._callBuilderMethod(
            "CreateDemandSectorization",
            sectorizationName=name
        )

        resultText = str(result or "").strip()

        status, separator, payload = resultText.partition("^")

        if status.strip().lower() != "success":

            errorMessage = (
                payload.strip()
                if separator
                else resultText
            )

            self._showError(
                self.tr("Create sectorization"),
                errorMessage
            )
            return

        createdSectorizationName = payload.strip()

        if not createdSectorizationName:
            createdSectorizationName = name

        self._loadSectorizations()

        self._selectComboText(
            self.cbSectorization,
            createdSectorizationName
        )

        self._openSectorizationGroup(
            createdSectorizationName
        )

        self._refreshCurrentThemes()

    # ----------------------------------------------------------
    # Delete sectorization
    # ----------------------------------------------------------

    def _onDeleteSectorization(self):

        sectorization = self._currentSectorization()

        if not sectorization:
            self._showWarning(
                self.tr("Delete sectorization"),
                self.tr("Select a sectorization first.")
            )
            return

        reply = QMessageBox.question(
            self,
            self.tr("Delete sectorization"),
            self.tr(
                'The sectorization "%s" and all its themes '
                "will be deleted.\n\nContinue?"
            ) % sectorization,
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        sectorizationsFolder = os.path.abspath(
            os.path.join(
                self.ProjectDirectory,
                "Auxiliary Layers",
                "DemandSectors"
            )
        )

        sectorizationFolder = os.path.abspath(
            os.path.join(
                sectorizationsFolder,
                sectorization
            )
        )

        try:
            if os.path.commonpath(
                    [sectorizationsFolder, sectorizationFolder]
            ) != sectorizationsFolder:
                raise ValueError(
                    self.tr("Invalid sectorization folder.")
                )

            project = QgsProject.instance()

            demandSectorsGroup = self.getDemandSectorsGroup()

            sectorizationGroup = (
                demandSectorsGroup.findGroup(
                    sectorization
                )
            )

            if sectorizationGroup is not None:
                layerIds = [
                    layerNode.layerId()
                    for layerNode in sectorizationGroup.findLayers()
                ]

                if layerIds:
                    project.removeMapLayers(layerIds)

                demandSectorsGroup.removeChildNode(
                    sectorizationGroup
                )

            if not os.path.isdir(sectorizationFolder):
                raise FileNotFoundError(
                    self.tr(
                        'The sectorization folder "%s" does not exist.'
                    ) % sectorization
                )

            shutil.rmtree(sectorizationFolder)

        except Exception as exception:
            self._showError(
                self.tr("Delete sectorization"),
                str(exception)
            )
            return

        self._showInfo(
            self.tr("Delete sectorization"),
            self.tr(
                'The sectorization "%s" was deleted successfully.'
            ) % sectorization
        )

        self._loadSectorizations()

    # ----------------------------------------------------------
    # Create theme
    # ----------------------------------------------------------

    def _onCreateTheme(self):

        sectorization = self._currentSectorization()
        theme = self._selectedCurrentTheme()

        if not sectorization:
            self._showWarning(
                self.tr("Create sector theme"),
                self.tr("Select a sectorization first.")
            )
            return

        if not theme:
            self._showWarning(
                self.tr("Create sector theme"),
                self.tr("Select a theme in the current themes list.")
            )
            return

        status = self._selectedCurrentThemeStatus()

        if status and status.lower() != "missing":
            self._showWarning(
                self.tr("Create sector theme"),
                self.tr(
                    'The theme "%s" already exists in the selected '
                    "sectorization."
                ) % theme
            )
            return

        result = self._callBuilderMethod(
            "CreateRemoveDemandSectorTheme",
            sectorizationName=sectorization,
            themeType=theme,
            createTheme=True
        )

        if not self._operationSucceeded(result):
            self._showOperationResult(
                self.tr("Create sector theme"),
                result,
                errorByDefault=True
            )
            return

        resultText = str(result or "").strip()

        status, separator, payload = resultText.partition("^")
        action, actionSeparator, shpPath = payload.partition("^")

        shpPath = shpPath.strip()

        if (
            status.strip().lower() != "success" or
            action.strip().lower() != "create" or
            not actionSeparator or
            not shpPath
        ):
            self._showError(
                self.tr("Create sector theme"),
                self.tr(
                    "The sector theme was created, but its file path "
                    "could not be obtained."
                )
            )
            self._refreshCurrentThemes()
            self._selectTreeTheme(theme)
            return

        layerName = f"{sectorization}_{theme}"

        project = QgsProject.instance()

        normalisedShpPath = os.path.normcase(
            os.path.abspath(shpPath)
        )

        existingLayer = None

        for projectLayer in project.mapLayers().values():

            projectLayerPath = (
                projectLayer.source().split("|")[0]
            )

            normalisedProjectLayerPath = os.path.normcase(
                os.path.abspath(projectLayerPath)
            )

            if normalisedProjectLayerPath == normalisedShpPath:
                existingLayer = projectLayer
                break

        if existingLayer is None:

            layer = QgsVectorLayer(
                shpPath,
                layerName,
                "ogr"
            )

            if not layer.isValid():
                self._showError(
                    self.tr("Create sector theme"),
                    self.tr(
                        'The theme "%s" was created, but it could not '
                        "be loaded into the QGIS project."
                    ) % theme
                )
                self._refreshCurrentThemes()
                self._selectTreeTheme(theme)
                return

            project.addMapLayer(
                layer,
                False
            )

            sectorizationGroup = (
                self.getDemandSectorizationGroup(
                    sectorization
                )
            )

            sectorizationGroup.addLayer(layer)
            sectorizationGroup.setExpanded(True)

            if self.iface is not None:
                self.iface.layerTreeView().setCurrentLayer(
                    layer
                )

        self._showInfo(
            self.tr("Create sector theme"),
            self.tr(
                'The theme "%s" was created successfully.'
            ) % theme
        )

        self._refreshCurrentThemes()
        self._selectTreeTheme(theme)

        if self.canvas is not None:
            self.canvas.refresh()

    # ----------------------------------------------------------
    # Delete theme
    # ----------------------------------------------------------

    def _onDeleteTheme(self):

        sectorization = self._currentSectorization()
        theme = self._selectedCurrentTheme()

        if not sectorization:
            self._showWarning(
                self.tr("Delete sector theme"),
                self.tr("Select a sectorization first.")
            )
            return

        if not theme:
            self._showWarning(
                self.tr("Delete sector theme"),
                self.tr("Select a theme in the current themes list.")
            )
            return

        status = self._selectedCurrentThemeStatus()

        if not status or status.lower() == "missing":
            self._showWarning(
                self.tr("Delete sector theme"),
                self.tr(
                    'The theme "%s" does not exist in the selected '
                    "sectorization."
                ) % theme
            )
            return

        reply = QMessageBox.question(
            self,
            self.tr("Delete sector theme"),
            self.tr(
                'The theme "%s" will be removed from the '
                'sectorization "%s".\n\nContinue?'
            ) % (theme, sectorization),
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        result = self._callBuilderMethod(
            "CreateRemoveDemandSectorTheme",
            sectorizationName=sectorization,
            themeType=theme,
            createTheme=False
        )

        if not self._operationSucceeded(result):
            self._showOperationResult(
                self.tr("Delete sector theme"),
                result,
                errorByDefault=True
            )
            return

        resultText = str(result or "").strip()

        status, separator, payload = resultText.partition("^")
        action, actionSeparator, basePath = payload.partition("^")

        basePath = basePath.strip()

        if (
            status.strip().lower() != "success" or
            action.strip().lower() != "remove" or
            not actionSeparator or
            not basePath
        ):
            self._showError(
                self.tr("Delete sector theme"),
                self.tr(
                    "The sector theme could not be deleted because "
                    "its file path could not be obtained."
                )
            )
            return

        project = QgsProject.instance()

        normalisedBasePath = os.path.normcase(
            os.path.abspath(basePath)
        )

        layerIdsToRemove = []

        for projectLayer in project.mapLayers().values():

            layerSource = (
                projectLayer.source().split("|")[0]
            )

            layerBasePath = os.path.splitext(
                layerSource
            )[0]

            normalisedLayerBasePath = os.path.normcase(
                os.path.abspath(layerBasePath)
            )

            if normalisedLayerBasePath == normalisedBasePath:
                layerIdsToRemove.append(
                    projectLayer.id()
                )

        if layerIdsToRemove:
            project.removeMapLayers(
                layerIdsToRemove
            )

        project.removeMapLayers(layerIdsToRemove)

        QApplication.processEvents()
        gc.collect()

        try:
            folder = os.path.dirname(basePath)
            fileName = os.path.basename(basePath)

            matchingFiles = [
                os.path.join(folder, currentFileName)
                for currentFileName in os.listdir(folder)
                if os.path.splitext(currentFileName)[0].lower() ==
                fileName.lower()
            ]

            for filePath in matchingFiles:
                os.remove(filePath)

        except Exception as exception:
            self._showError(
                self.tr("Delete sector theme"),
                str(exception)
            )
            return

        self._showInfo(
            self.tr("Delete sector theme"),
            self.tr(
                'The theme "%s" was deleted successfully.'
            ) % theme
        )

        self._refreshCurrentThemes()
        self._selectTreeTheme(theme)

        if self.canvas is not None:
            self.canvas.refresh()

    # ----------------------------------------------------------
    # Create / Complete
    # ----------------------------------------------------------

    def _onCreateComplete(self):

        sectorization = self._currentSectorization()
        fromTheme = self.cbFromTheme.currentData()
        toTheme = self.cbToTheme.currentData()

        if not sectorization:
            self._showWarning(
                self.tr("Create or complete sector theme"),
                self.tr("Select a sectorization first.")
            )
            return

        if not fromTheme:
            fromTheme = self.cbFromTheme.currentText().strip()

        if not toTheme:
            toTheme = self.cbToTheme.currentText().strip()

        if not fromTheme or not toTheme:
            self._showWarning(
                self.tr("Create or complete sector theme"),
                self.tr("Select both the source and destination themes.")
            )
            return

        if fromTheme.lower() == toTheme.lower():
            self._showWarning(
                self.tr("Create or complete sector theme"),
                self.tr(
                    "The source and destination themes must be different."
                )
            )
            return

        reply = QMessageBox.question(
            self,
            self.tr("Create or complete sector theme"),
            self.tr(
                'The theme "%s" will be created or completed using '
                '"%s" as the source theme.\n\nContinue?'
            ) % (toTheme, fromTheme),
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        result = self._callBuilderMethod(
            "CreateCompleteDemandSectorTheme",
            sectorizationName=sectorization,
            sourceThemeType=fromTheme,
            destinationThemeType=toTheme
        )

        if not self._operationSucceeded(result):
            self._showOperationResult(
                self.tr("Create or complete sector theme"),
                result,
                errorByDefault=True,
                theme=fromTheme
            )
            return

        resultText = str(result or "").strip()

        status, separator, shpPath = resultText.partition("^")

        shpPath = shpPath.strip()

        if (
            not separator or
            status.strip().lower() != "success" or
            not shpPath
        ):
            self._showError(
                self.tr("Create or complete sector theme"),
                self.tr(
                    "The sector theme was generated, but its file path "
                    "could not be obtained."
                )
            )
            return

        project = QgsProject.instance()

        normalisedShpPath = os.path.normcase(
            os.path.abspath(shpPath)
        )

        layerIdsToRemove = []

        for projectLayer in project.mapLayers().values():

            layerSource = projectLayer.source().split("|")[0]

            normalisedLayerSource = os.path.normcase(
                os.path.abspath(layerSource)
            )

            if normalisedLayerSource == normalisedShpPath:
                layerIdsToRemove.append(
                    projectLayer.id()
                )

        if layerIdsToRemove:
            project.removeMapLayers(layerIdsToRemove)

            QApplication.processEvents()
            gc.collect()

        layer = self.openDemandSectorTheme(
            sectorization,
            toTheme,
            shpPath
        )

        if layer is None:
            self._showError(
                self.tr(
                    "Create or complete sector theme"
                ),
                self.tr(
                    'The theme "%s" was generated, but it could not '
                    "be loaded into the QGIS project."
                ) % toTheme
            )

            self._refreshCurrentThemes()
            self._selectTreeTheme(toTheme)
            return

        if self.iface is not None:
            self.iface.layerTreeView().setCurrentLayer(
                layer
            )

        self._showInfo(
            self.tr("Create or complete sector theme"),
            self.tr(
                'The theme "%s" was created or completed successfully.'
            ) % toTheme
        )

        self._refreshCurrentThemes()
        self._selectTreeTheme(toTheme)

        if self.canvas is not None:
            self.canvas.refresh()

    # ----------------------------------------------------------
    # Check theme
    # ----------------------------------------------------------

    def _onCheck(self):

        sectorization = self._currentSectorization()
        theme = self.cbCheckTheme.currentData()

        if not theme:
            theme = self.cbCheckTheme.currentText().strip()

        if not sectorization:
            self._showWarning(
                self.tr("Check sector theme"),
                self.tr("Select a sectorization first.")
            )
            return

        if not theme:
            self._showWarning(
                self.tr("Check sector theme"),
                self.tr("Select a theme to check.")
            )
            return

        result = self._callBuilderMethod(
            "CheckDemandSectorTheme",
            sectorizationName=sectorization,
            themeType=theme
        )

        self._showOperationResult(
            self.tr("Check sector theme"),
            result,
            errorByDefault=not self._operationSucceeded(result),
            theme=theme
        )

        self._refreshCurrentThemes()
        self._selectTreeTheme(theme)

    # ----------------------------------------------------------
    # Update themes
    # ----------------------------------------------------------

    def _onUpdate(self):

        sectorization = self._currentSectorization()
        sourceTheme = self.cbSourceTheme.currentData()

        if not sourceTheme:
            sourceTheme = self.cbSourceTheme.currentText().strip()

        if not sectorization:
            self._showWarning(
                self.tr("Update sector themes"),
                self.tr("Select a sectorization first.")
            )
            return

        if not sourceTheme:
            self._showWarning(
                self.tr("Update sector themes"),
                self.tr("Select a source theme.")
            )
            return

        reply = QMessageBox.question(
            self,
            self.tr("Update sector themes"),
            self.tr(
                'The remaining sector themes will be updated '
                'using "%s" as the source theme.\n\n'
                "Existing sector information may be replaced.\n\n"
                "Continue?"
            ) % sourceTheme,
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        result = self._callBuilderMethod(
            "UpdateDemandSectorThemesFromSource",
            sectorizationName=sectorization,
            sourceThemeType=sourceTheme
        )

        if not self._operationSucceeded(result):
            self._showOperationResult(
                self.tr("Update sector themes"),
                result,
                errorByDefault=True,
                theme=sourceTheme
            )
            return

        self._showOperationResult(
            self.tr("Update sector themes"),
            result
        )

        self._refreshProjectLayers()
        self._refreshCurrentThemes()

    # ----------------------------------------------------------
    # Theme selection
    # ----------------------------------------------------------

    def _onThemeSelectionChanged(self):

        theme = self._selectedCurrentTheme()

        if theme:
            self._selectComboText(self.cbCheckTheme, theme)

        self._updateControls()

        # ----------------------------------------------------------
    # Current values
    # ----------------------------------------------------------

    def _currentSectorization(self):

        if self.cbSectorization.currentIndex() < 0:
            return ""

        return self.cbSectorization.currentText().strip()

    def _selectedCurrentThemeItem(self):

        selectedItems = self.twCurrentThemes.selectedItems()

        if not selectedItems:
            return None

        return selectedItems[0]

    def _selectedCurrentTheme(self):

        item = self._selectedCurrentThemeItem()

        if item is None:
            return ""

        return item.text(0).strip()

    def _selectedCurrentThemeStatus(self):

        item = self._selectedCurrentThemeItem()

        if item is None:
            return ""

        # The text of the column is translated: the status itself is kept as data
        return str(item.data(1, Qt.ItemDataRole.UserRole) or "").strip()

    # ----------------------------------------------------------
    # Selection helpers
    # ----------------------------------------------------------

    def _selectComboText(
            self,
            combo,
            text):

        if combo is None:
            return False

        text = str(text or "").strip()

        if not text:
            combo.setCurrentIndex(-1)
            return False

        for index in range(combo.count()):

            itemText = combo.itemText(index).strip()
            itemData = combo.itemData(index)

            if itemText.lower() == text.lower():
                combo.setCurrentIndex(index)
                return True

            if (
                itemData is not None and
                str(itemData).strip().lower() == text.lower()
            ):
                combo.setCurrentIndex(index)
                return True

        return False

    def _selectTreeTheme(self, theme):

        theme = str(theme or "").strip()

        if not theme:
            self.twCurrentThemes.clearSelection()
            return False

        for index in range(
                self.twCurrentThemes.topLevelItemCount()):

            item = self.twCurrentThemes.topLevelItem(index)

            if item.text(0).strip().lower() != theme.lower():
                continue

            self.twCurrentThemes.setCurrentItem(item)
            item.setSelected(True)
            self.twCurrentThemes.scrollToItem(item)

            return True

        return False

    # ----------------------------------------------------------
    # Controls state
    # ----------------------------------------------------------

    def _updateControls(self):

        hasSectorization = bool(
            self._currentSectorization()
        )

        selectedTheme = self._selectedCurrentTheme()
        selectedStatus = self._normaliseThemeStatus(
            self._selectedCurrentThemeStatus()
        )

        hasSelectedTheme = bool(selectedTheme)

        themeExists = (
            hasSelectedTheme and
            selectedStatus != "missing"
        )

        themeIsMissing = (
            hasSelectedTheme and
            selectedStatus == "missing"
        )

        self.btDeleteSectorization.setEnabled(
            hasSectorization
        )

        self.twCurrentThemes.setEnabled(
            hasSectorization
        )

        self.btCreateTheme.setEnabled(
            hasSectorization and
            themeIsMissing
        )

        self.btDeleteTheme.setEnabled(
            hasSectorization and
            themeExists
        )

        self.cbFromTheme.setEnabled(
            hasSectorization
        )

        self.cbToTheme.setEnabled(
            hasSectorization
        )

        self.btCreateComplete.setEnabled(
            hasSectorization and
            self.cbFromTheme.count() > 0 and
            self.cbToTheme.count() > 0
        )

        self.cbCheckTheme.setEnabled(
            hasSectorization
        )

        self.btCheckTheme.setEnabled(
            hasSectorization and
            self.cbCheckTheme.count() > 0
        )

        self.cbSourceTheme.setEnabled(
            hasSectorization
        )

        self.btUpdateThemes.setEnabled(
            hasSectorization and
            self.cbSourceTheme.count() > 0
        )

    # ----------------------------------------------------------
    # Theme status
    # ----------------------------------------------------------

    def _normaliseThemeStatus(self, status):

        status = str(status or "").strip().lower()

        if status in (
            "filled",
            "complete",
            "completed",
            "sectorized",
            "sectorised",
            "valid",
            "ok",
        ):
            return "filled"

        if status in (
            "empty",
            "incomplete",
            "not filled",
            "notfilled",
        ):
            return "empty"

        if status in (
            "missing",
            "not found",
            "notfound",
            "does not exist",
            "none",
            "",
        ):
            return "missing"

        return status

    def _themeStatusText(self, status):

        status = self._normaliseThemeStatus(status)

        if status == "filled":
            return self.tr("Filled")

        if status == "empty":
            return self.tr("Empty")

        if status == "missing":
            return self.tr("Missing")

        return str(status or "")

    def _setThemeItemStatus(
            self,
            item,
            status):

        normalisedStatus = self._normaliseThemeStatus(
            status
        )

        item.setText(
            1,
            self._themeStatusText(normalisedStatus)
        )

        if normalisedStatus == "filled":
            colour = QColor(40, 140, 70)

        elif normalisedStatus == "empty":
            colour = QColor(190, 125, 15)

        else:
            colour = QColor(170, 55, 55)

        item.setForeground(1, colour)

        item.setData(
            1,
            Qt.ItemDataRole.UserRole,
            normalisedStatus
        )

    # ----------------------------------------------------------
    # Result handling
    # ----------------------------------------------------------

    def _operationSucceeded(self, result):

        if result is None:
            return False

        if isinstance(result, bool):
            return result

        if isinstance(result, int):
            return result >= 0

        if isinstance(result, str):

            text = result.strip().lower()

            if not text:
                return True

            # The DLL answers "Status^message", with the message in the language of the user
            status, separator, _ = text.partition("^")

            if separator:
                return status != "error"

            failureWords = (
                "error",
                "failed",
                "failure",
                "exception",
                "invalid",
                "not possible",
                "cannot",
            )

            return not any(
                word in text
                for word in failureWords
            )

        if isinstance(result, dict):

            for key in (
                "success",
                "Success",
                "succeeded",
                "Succeeded",
                "ok",
                "Ok",
            ):
                if key in result:
                    return bool(result[key])

            for key in (
                "error",
                "Error",
                "exception",
                "Exception",
            ):
                if result.get(key):
                    return False

            return True

        for attributeName in (
            "Success",
            "success",
            "Succeeded",
            "succeeded",
            "Ok",
            "ok",
        ):

            if hasattr(result, attributeName):
                return bool(
                    getattr(result, attributeName)
                )

        for attributeName in (
            "Error",
            "error",
            "Exception",
            "exception",
        ):

            if (
                hasattr(result, attributeName) and
                getattr(result, attributeName)
            ):
                return False

        return True

    def _resultMessage(self, result):

        if result is None:
            return ""

        if isinstance(result, str):
            text = result.strip()

            _, separator, message = text.partition("^")

            if separator:
                return message.strip()

            return text

        if isinstance(result, dict):

            for key in (
                "message",
                "Message",
                "description",
                "Description",
                "error",
                "Error",
            ):
                value = result.get(key)

                if value:
                    return str(value).strip()

            return ""

        for attributeName in (
            "Message",
            "message",
            "Description",
            "description",
            "Error",
            "error",
        ):

            if not hasattr(result, attributeName):
                continue

            value = getattr(result, attributeName)

            if value:
                return str(value).strip()

        return ""

    def _showOperationResult(
            self,
            title,
            result,
            errorByDefault=False,
            theme=""):

        issues = parseIssues(result)

        if issues is not None:
            self._presentIssues(title, theme, issues)
            return

        if theme:
            self._clearIssues()

        success = self._operationSucceeded(result)
        message = self._resultMessage(result)

        if not message:

            if success:
                message = self.tr(
                    "The operation was completed successfully."
                )

            else:
                message = self.tr(
                    "The operation could not be completed."
                )

        if success and not errorByDefault:
            self._showInfo(title, message)
            return

        self._showError(title, message)

    # ----------------------------------------------------------
    # Issues of a theme
    # ----------------------------------------------------------

    def _presentIssues(self, title, theme, issues):

        if not issues or onlyInformation(issues):
            self._clearIssues()
            self._showInfo(
                title,
                " ".join(issue["description"] for issue in issues) or
                self.tr("The operation was completed successfully.")
            )
            return

        self._showIssues(theme, issues)

        if title != self.tr("Check sector theme"):
            self._showError(
                title,
                self.tr(
                    'The theme "%s" has issues: they are listed '
                    'under "Check theme".'
                ) % theme
            )

    def _showIssues(self, theme, issues):

        self._clearIssues()

        self._issuesSectorization = self._currentSectorization()
        self._issuesTheme = theme

        counts = countBySeverity(issues)

        self.lblIssues.setText(
            "<b>%s</b>: %s" % (theme, self._issuesSummary(counts))
        )

        for issue in issues:

            item = QListWidgetItem(self._issueText(issue))
            item.setIcon(self._severityIcon(issue["severity"]))
            item.setToolTip(issue["description"])
            item.setData(Qt.ItemDataRole.UserRole, issue)

            self.lwIssues.addItem(item)

        self.lblIssues.show()
        self.lwIssues.show()

        # The list takes the room left in the dock
        self.rootLayout.setStretchFactor(self.gbCheckTheme, 1)

    def _clearIssues(self):

        self._removeHighlights()

        self._issuesSectorization = ""
        self._issuesTheme = ""
        self._skipClick = None

        self.lwIssues.blockSignals(True)
        self.lwIssues.clear()
        self.lwIssues.blockSignals(False)

        self.lwIssues.hide()
        self.lblIssues.hide()

        self.rootLayout.setStretchFactor(self.gbCheckTheme, 0)

    def _issuesSummary(self, counts):

        parts = []

        for severity, one, many in (
            ("Error", self.tr("1 error"), self.tr("%d errors")),
            ("Warning", self.tr("1 warning"), self.tr("%d warnings")),
            ("Information", self.tr("1 note"), self.tr("%d notes")),
        ):
            count = counts.get(severity, 0)

            if not count:
                continue

            parts.append(
                '<span style="color:%s">%s</span>' % (
                    _severityColors[severity],
                    one if count == 1 else many % count
                )
            )

        return ", ".join(parts)

    def _issueText(self, issue):

        ids = ", ".join(issue["ids"])

        if not ids:
            return issue["description"]

        if issue["element"] == "Record":
            ids = self.tr("Record %s") % ids

        return "%s: %s" % (ids, issue["description"])

    def _severityIcon(self, severity):

        pixmap = QPixmap(10, 10)
        pixmap.fill(QColor(0, 0, 0, 0))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_severityColors[severity]))
        painter.drawEllipse(1, 1, 8, 8)
        painter.end()

        return QIcon(pixmap)

    def _onIssueChanged(self, current, previous=None):

        # A click on another issue also arrives as a click: it is answered here
        self._skipClick = current

        if current is not None:
            self._locateIssue(current)

    def _onIssueClicked(self, item):

        if self._skipClick is item:
            self._skipClick = None
            return

        # A click on the issue that was already the current one
        self._locateIssue(item)

    def _locateIssue(self, item):

        issue = item.data(Qt.ItemDataRole.UserRole)

        self._removeHighlights()

        geometries = self._issueGeometries(issue)

        if not geometries:

            if issue["ids"]:
                self._showWarning(
                    self.tr("Check sector theme"),
                    self.tr("The element could not be found on the map.")
                )

            return

        self._highlighted = geometries
        self.redrawMapHighlights()
        self.notifyHighlightDrawn()
        self._showOnMap(geometries)

    def _issueGeometries(self, issue):

        element = issue["element"]
        ids = issue["ids"]

        if not element or not ids or self.canvas is None:
            return []

        geometries = []

        fieldUtils = QGISRedFieldUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        )

        for layer in self._networkLayersOf(element):

            # Each kind of element has its own id field: PipeID, TankID...
            idField = fieldUtils.getIdFieldName(layer)

            if layer.fields().indexFromName(idField) < 0:
                continue

            geometries.extend(
                self._geometriesOf(layer, idsFilter((idField,), ids))
            )

        if geometries:
            return geometries

        layer, loaded = self._themeLayer()

        if layer is None:
            return []

        if element == "Record":
            numbers = [int(number) - 1 for number in ids if number.isdigit()]
            request = QgsFeatureRequest().setFilterFids(numbers)
        else:
            fields = [
                field
                for field in _themeFields[element]
                if layer.fields().indexFromName(field) >= 0
            ]

            if not fields:
                return []

            request = QgsFeatureRequest().setFilterExpression(
                idsFilter(fields, ids)
            )

        geometries = self._geometriesOf(layer, request)

        if not loaded:
            # Opened only to read it: the files must not stay in use
            del layer

        return geometries

    def _networkLayersOf(self, element):

        identifiers = _networkLayers.get(element, ())

        return [
            layer
            for layer in QgsProject.instance().mapLayers().values()
            if layer.customProperty("qgisred_identifier") in identifiers
        ]

    def _themeLayer(self):
        """The layer of the theme the issues are about, and whether it is one of the project."""

        path = os.path.join(
            self.ProjectDirectory,
            "Auxiliary Layers",
            "DemandSectors",
            self._issuesSectorization,
            "%s_%s.shp" % (self._issuesSectorization, self._issuesTheme)
        )

        wanted = os.path.normcase(os.path.abspath(path))

        for layer in QgsProject.instance().mapLayers().values():

            source = layer.source().split("|")[0]

            if os.path.normcase(os.path.abspath(source)) == wanted:
                return layer, True

        if not os.path.isfile(path):
            return None, False

        layer = QgsVectorLayer(path, "issues", "ogr")

        if not layer.isValid():
            return None, False

        return layer, False

    def _geometriesOf(self, layer, request):
        """The geometries of the features picked by the request (or expression), in the CRS of the map."""

        if isinstance(request, str):
            request = QgsFeatureRequest().setFilterExpression(request)

        transform = QgsCoordinateTransform(
            layer.crs(),
            self.canvas.mapSettings().destinationCrs(),
            QgsProject.instance()
        )

        geometries = []

        for feature in layer.getFeatures(request):

            if not feature.hasGeometry():
                continue

            geometry = QgsGeometry(feature.geometry())

            with suppress(Exception):
                geometry.transform(transform)

            geometries.append(geometry)

        return geometries

    def _showOnMap(self, geometries):

        extent = QgsRectangle()
        extent.setNull()

        for geometry in geometries:
            extent.combineExtentWith(geometry.boundingBox())

        if extent.isNull():
            return

        current = self.canvas.extent()
        size = max(extent.width(), extent.height())
        currentSize = max(current.width(), current.height())

        if size <= 0:
            # A single point: bring it to the middle, at the scale the user has
            if not current.contains(extent.center()):
                self.canvas.setCenter(extent.center())

        elif not current.contains(extent) or size < currentSize / 8:
            extent.scale(2.5)
            self.canvas.setExtent(extent)

        self.canvas.refresh()

    # ----------------------------------------------------------
    # Highlights on the map
    # ----------------------------------------------------------

    def canActivate(self):
        return bool(self._highlighted)

    def clearMapHighlights(self):

        for band in self._bands:
            with suppress(Exception):
                band.reset()
                self.canvas.scene().removeItem(band)

        self._bands = []

    def redrawMapHighlights(self):

        self.clearMapHighlights()

        if self.canvas is None:
            return

        for geometry in self._highlighted:

            band = QgsRubberBand(self.canvas, geometry.type())

            colour = QColor(_ACCENT)
            colour.setAlpha(210)
            band.setColor(colour)

            fill = QColor(_ACCENT)
            fill.setAlpha(60)
            band.setFillColor(fill)

            band.setWidth(5)

            if geometry.type() == WKB_POINT_GEOMETRY:
                band.setIcon(QgsRubberBand.IconType.ICON_CIRCLE)
                band.setIconSize(16)

            band.setToGeometry(geometry, None)

            self._bands.append(band)

    def _removeHighlights(self):

        self._highlighted = []
        self.clearMapHighlights()

    def closeEvent(self, event):

        self._removeHighlights()
        super(QGISRedSectorBuilderDock, self).closeEvent(event)

    # ----------------------------------------------------------
    # Messages
    # ----------------------------------------------------------

    def _showInfo(
            self,
            title,
            message):

        if self.banner is not None:

            for methodName in (
                "showInfo",
                "showMessage",
                "info",
            ):

                method = getattr(
                    self.banner,
                    methodName,
                    None
                )

                if not callable(method):
                    continue

                try:
                    method(message)
                    return

                except TypeError:
                    try:
                        method(title, message)
                        return
                    except TypeError:
                        pass

        QMessageBox.information(
            self,
            title,
            message
        )

    def _showWarning(
            self,
            title,
            message):

        if self.banner is not None:

            for methodName in (
                "showWarning",
                "warning",
            ):

                method = getattr(
                    self.banner,
                    methodName,
                    None
                )

                if not callable(method):
                    continue

                try:
                    method(message)
                    return

                except TypeError:
                    try:
                        method(title, message)
                        return
                    except TypeError:
                        pass

        QMessageBox.warning(
            self,
            title,
            message
        )

    def _showError(
            self,
            title,
            message):

        if self.banner is not None:

            for methodName in (
                "showError",
                "error",
            ):

                method = getattr(
                    self.banner,
                    methodName,
                    None
                )

                if not callable(method):
                    continue

                try:
                    method(message)
                    return

                except TypeError:
                    try:
                        method(title, message)
                        return
                    except TypeError:
                        pass

        QMessageBox.critical(
            self,
            title,
            message
        )

    # ----------------------------------------------------------
    # Project refresh
    # ----------------------------------------------------------

    def _refreshProjectLayers(self):

        project = QgsProject.instance()

        for layer in project.mapLayers().values():

            try:
                layer.reload()
            except Exception as exception:
                print(
                    "Could not reload layer "
                    f"{layer.name()}: {exception}"
                )

            try:
                layer.triggerRepaint()
            except Exception as exception:
                print(
                    "Could not repaint layer "
                    f"{layer.name()}: {exception}"
                )

        if self.canvas is not None:

            try:
                self.canvas.refresh()
            except Exception as exception:
                print(
                    "Could not refresh map canvas: "
                    f"{exception}"
                )

    # ----------------------------------------------------------
    # Builder API
    # ----------------------------------------------------------

    # ----------------------------------------------------------
    # Sector Builder API
    # ----------------------------------------------------------

    def _callBuilderMethod(self, methodName, **arguments):

        try:

            if methodName == "CreateDemandSectorization":

                return GISRed.CreateDemandSectorization(
                    self.ProjectDirectory,
                    self.NetworkName,
                    arguments.get("sectorizationName", "")
                )

            if methodName == "GetDemandSectorThemes":

                return GISRed.GetDemandSectorThemes(
                    self.ProjectDirectory,
                    self.NetworkName,
                    arguments.get("sectorizationName", "")
                )

            if methodName == "CreateRemoveDemandSectorTheme":

                return GISRed.CreateRemoveDemandSectorTheme(
                    self.ProjectDirectory,
                    self.NetworkName,
                    arguments.get("sectorizationName", ""),
                    arguments.get(
                        "themeType",
                        arguments.get("themeName", "")
                    )
                )

            if methodName == "CheckDemandSectorTheme":

                return GISRed.CheckDemandSectorTheme(
                    self.ProjectDirectory,
                    self.NetworkName,
                    arguments.get("sectorizationName", ""),
                    arguments.get(
                        "themeType",
                        arguments.get("themeName", "")
                    )
                )

            if methodName == "CreateCompleteDemandSectorTheme":

                return GISRed.CreateCompleteDemandSectorTheme(
                    self.ProjectDirectory,
                    self.NetworkName,
                    arguments.get("sectorizationName", ""),
                    arguments.get(
                        "sourceThemeType",
                        arguments.get("fromTheme", "")
                    ),
                    arguments.get(
                        "destinationThemeType",
                        arguments.get("toTheme", "")
                    )
                )

            if methodName == "UpdateDemandSectorThemesFromSource":

                return GISRed.UpdateDemandSectorThemesFromSource(
                    self.ProjectDirectory,
                    self.NetworkName,
                    arguments.get("sectorizationName", ""),
                    arguments.get(
                        "sourceThemeType",
                        arguments.get("sourceTheme", "")
                    )
                )

            return {
                "success": False,
                "message": self.tr(
                    'The Sector Builder method "%s" '
                    "is not available."
                ) % methodName,
            }

        except Exception as exception:

            return {
                "success": False,
                "message": str(exception),
            }

    def _openSectorizationGroup(self, sectorizationName):

        sectorizationName = str(
            sectorizationName or ""
        ).strip()

        if not sectorizationName:
            return

        sectorizationGroup = self.getDemandSectorizationGroup(
            sectorizationName
        )

        sectorizationGroup.setExpanded(True)

        parentGroup = sectorizationGroup.parent()

        while parentGroup is not None:

            if hasattr(parentGroup, "setExpanded"):
                parentGroup.setExpanded(True)

            parentGroup = parentGroup.parent()

        if self.iface is not None:

            layerTreeView = self.iface.layerTreeView()

            layerTreeView.setCurrentNode(
                sectorizationGroup
            )

    def getDemandSectorsGroup(self):

        utils = QGISRedLayerUtils(
            self.ProjectDirectory,
            self.NetworkName,
            self.iface
        )

        return utils.getOrCreateNestedGroup(
            [
                self.NetworkName,
                "Auxiliary Layers",
                "DemandSectors"
            ]
        )

    def openDemandSectorTheme(
        self,
        sectorizationName,
        themeName,
        shpPath):

        shpPath = str(shpPath or "").strip()

        if not shpPath or not os.path.isfile(shpPath):
            return None

        layerName = (
            f"{sectorizationName}_{themeName}"
        )

        layer = QgsVectorLayer(
            shpPath,
            layerName,
            "ogr"
        )

        if not layer.isValid():
            return None

        project = QgsProject.instance()

        project.addMapLayer(
            layer,
            False
        )

        sectorizationGroup = (
            self.getDemandSectorizationGroup(
                sectorizationName
            )
        )

        sectorizationGroup.addLayer(layer)
        sectorizationGroup.setExpanded(True)

        if callable(self.applyThemeStyle):
            self.applyThemeStyle(
                layer,
                themeName
            )

        layer.triggerRepaint()

        return layer

    def getDemandSectorizationGroup(self, sectorizationName):
        demandSectorsGroup = self.getDemandSectorsGroup()

        sectorizationGroup = (
            demandSectorsGroup.findGroup(
                sectorizationName
            )
        )

        if sectorizationGroup is None:

            sectorizationGroup = (
                demandSectorsGroup.addGroup(
                    sectorizationName
                )
            )

        return sectorizationGroup