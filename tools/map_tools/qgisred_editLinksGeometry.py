import math
from contextlib import suppress
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QCursor, QColor
from qgis.core import QgsPointXY, QgsPoint, QgsFeatureRequest, QgsFeature, QgsGeometry, QgsProject, QgsVector
from qgis.core import QgsVectorLayerEditUtils, QgsSnappingConfig, QgsTolerance
from ...compat import SNAP_TYPE_BOTH, SNAP_MATCH_VERTEX, VERTEX_ICON_BOX, VERTEX_ICON_X, VERTEX_ICON_CROSS, VERTEX_ICON_CIRCLE, VERTEX_ICON_DOUBLE_TRIANGLE
from qgis.gui import QgsMapTool, QgsVertexMarker, QgsRubberBand, QgsMapCanvasSnappingUtils
try:
    from qgis.gui import Qgis
except Exception:
    with suppress(Exception):
        from qgis.core import Qgis  # Compatibility with QGis 3.4x

from ..utils.qgisred_filesystem_utils import QGISRedFileSystemUtils
from ..utils.qgisred_layer_utils import QGISRedLayerUtils
from ..utils.qgisred_styling_utils import create_combined_cursor


class QGISRedEditLinksGeometryTool(QgsMapTool):
    ownMainLayers = ["Pipes", "Valves", "Pumps", "ServiceConnections"]
    VERTEX_PICK_PIXELS = 12

    def __init__(self, button, iface, projectDirectory, netwName):
        QgsMapTool.__init__(self, iface.mapCanvas())
        self.iface = iface
        self.ProjectDirectory = projectDirectory
        self.NetworkName = netwName
        self.toolbarButton = button

        self._customCursor = create_combined_cursor(":/images/iconEditVertices.svg", iface, 24)

        self.snapper = None
        self.vertexMarker = QgsVertexMarker(self.iface.mapCanvas())
        self.vertexMarker.setColor(QColor(255, 87, 51))
        self.vertexMarker.setIconSize(15)
        self.vertexMarker.setIconType(VERTEX_ICON_BOX)  # or ICON_CROSS, ICON_X
        self.vertexMarker.setPenWidth(3)
        self.vertexMarker.hide()

        self.pipeSnapper = None
        self.pipeMarker = QgsVertexMarker(self.iface.mapCanvas())
        self.pipeMarker.setColor(QColor(143, 0, 255))
        self.pipeMarker.setIconSize(10)
        self.pipeMarker.setIconType(VERTEX_ICON_DOUBLE_TRIANGLE or VERTEX_ICON_X)
        self.pipeMarker.setPenWidth(3)
        self.pipeMarker.hide()

        self.mouseClicked = False
        self.pipeSnappedOn = False
        self.vertexIndex = -1
        self.clickedPoint = None
        self.objectSnapped = None
        self.pipeSnapped = None
        self.selectedFeature = None
        self.selectedLayer = None
        self.newPositionVector = QgsVector(0, 0)
        self.rubberBand = None
        self.newVertexMarker = QgsVertexMarker(self.iface.mapCanvas())
        self.newVertexMarker.setColor(QColor(55, 198, 5))
        self.newVertexMarker.setIconSize(15)
        self.newVertexMarker.setIconType(VERTEX_ICON_BOX)  # or ICON_CROSS, ICON_X
        self.newVertexMarker.setPenWidth(3)
        self.newVertexMarker.hide()

        self.segmentRubberBand = None
        self.insertMarker = QgsVertexMarker(self.iface.mapCanvas())
        self.insertMarker.setColor(QColor(55, 198, 5))
        self.insertMarker.setFillColor(QColor(55, 198, 5))
        self.insertMarker.setIconSize(14)
        self.insertMarker.setIconType(VERTEX_ICON_CROSS)
        self.insertMarker.setPenWidth(4)
        self.insertMarker.setZValue(100)
        self.insertMarker.hide()

        self.featureRubberBand = None
        self.vertexMarkers = []
        self.activeMarkerCount = 0
        self.hoveredFeatureId = None
        self.hoveredLayerId = None
        self.hoveredVertexIdx = -1

    def activate(self):
        self.iface.mapCanvas().setCursor(self._customCursor)

        self._connectedEditLayers = []
        for layer in self.getLayers():
            if layer.customProperty("qgisred_identifier"):
                layer.editingStarted.connect(self._deactivateDueToEdit)
                self._connectedEditLayers.append(layer)

        # Snapping
        self.snapper = QgsMapCanvasSnappingUtils(self.iface.mapCanvas())
        self.snapper.setMapSettings(self.iface.mapCanvas().mapSettings())
        config = QgsSnappingConfig(QgsProject.instance())
        config.setType(SNAP_TYPE_BOTH)
        config.setMode(QgsSnappingConfig.SnappingMode.AllLayers)  # All layers
        config.setTolerance(10)
        config.setUnits(QgsTolerance.UnitType.Pixels)
        config.setEnabled(True)
        self.snapper.setConfig(config)

        self.pipeSnapper = QgsMapCanvasSnappingUtils(self.iface.mapCanvas())
        self.pipeSnapper.setMapSettings(self.iface.mapCanvas().mapSettings())
        config = QgsSnappingConfig(QgsProject.instance())
        config.setType(SNAP_TYPE_BOTH)
        config.setMode(QgsSnappingConfig.SnappingMode.AllLayers)  # All layers
        config.setTolerance(10)
        config.setUnits(QgsTolerance.UnitType.Pixels)
        config.setEnabled(True)
        self.pipeSnapper.setConfig(config)

    def deactivate(self):
        self.newVertexMarker.hide()
        self.pipeMarker.hide()
        self._clearAllHighlights()
        self.toolbarButton.setChecked(False)
        for layer in getattr(self, "_connectedEditLayers", []):
            with suppress(Exception):
                layer.editingStarted.disconnect(self._deactivateDueToEdit)
        self._connectedEditLayers = []

    def _deactivateDueToEdit(self):
        if getattr(self, "_ownEditing", False):
            return
        self.iface.mapCanvas().unsetMapTool(self)

    def isZoomTool(self):
        return False

    def isTransient(self):
        return False

    def isEditTool(self):
        return True

    """Methods"""

    def getUniformedPath(self, path):
        return QGISRedFileSystemUtils().getUniformedPath(path)

    def getLayerPath(self, layer):
        return QGISRedFileSystemUtils().getLayerPath(layer)

    def generatePath(self, folder, fileName):
        return QGISRedFileSystemUtils().generatePath(folder, fileName)

    def getLayers(self):
        return QGISRedLayerUtils().getLayers()

    def _detectVertex(self, match, geometry, isServiceConnection, mouseCanvasPos):
        """Return (vertexIndex, endpointOnPipe); vertexIndex is -1 when no movable vertex is under the cursor.

        Picks by distance in pixels instead of trusting the snapper: with vertex and segment snapping
        QGIS may still return the segment match when the cursor is a few pixels from the vertex.
        """
        index = -1
        nearest = self.VERTEX_PICK_PIXELS
        for i, v in enumerate(geometry.vertices()):
            vertexPos = self.toCanvasCoordinates(QgsPointXY(v.x(), v.y()))
            distance = math.hypot(vertexPos.x() - mouseCanvasPos.x(), vertexPos.y() - mouseCanvasPos.y())
            if distance <= nearest:
                nearest = distance
                index = i
        if index < 0 and match.type() == SNAP_MATCH_VERTEX:
            index = match.vertexIndex()
        if index < 0:
            return -1, False
        isEndpoint = index == 0 or index == geometry.constGet().nCoordinates() - 1
        if isEndpoint:
            return (index, True) if isServiceConnection else (-1, False)
        return index, False

    def _newRubberBand(self):
        try:
            return QgsRubberBand(self.iface.mapCanvas(), Qgis.GeometryType.Line)
        except Exception:
            return QgsRubberBand(self.iface.mapCanvas(), False)

    def _styleVertexMarker(self, marker, highlighted):
        if highlighted:
            marker.setColor(QColor(255, 87, 51))
            marker.setFillColor(QColor(255, 87, 51, 80))
            marker.setIconSize(20)
            marker.setPenWidth(3)
        else:
            marker.setColor(QColor(120, 120, 120))
            marker.setFillColor(QColor(255, 255, 255, 200))
            marker.setIconSize(7)
            marker.setPenWidth(2)

    # Canvas items are created once and only shown/hidden afterwards: creating and removing them on every
    # hover change aborted QGIS natively (issue #186).
    def _buildFeatureHighlight(self, feature):
        geom = feature.geometry()
        if self.featureRubberBand is None:
            self.featureRubberBand = self._newRubberBand()
            self.featureRubberBand.setColor(QColor(255, 80, 80, 100))
            self.featureRubberBand.setWidth(5)
        self.featureRubberBand.setToGeometry(geom, None)
        self.featureRubberBand.show()
        count = 0
        for v in geom.vertices():
            if count == len(self.vertexMarkers):
                marker = QgsVertexMarker(self.iface.mapCanvas())
                marker.setIconType(VERTEX_ICON_CIRCLE)
                self.vertexMarkers.append(marker)
            marker = self.vertexMarkers[count]
            self._styleVertexMarker(marker, False)
            marker.setCenter(QgsPointXY(v.x(), v.y()))
            marker.show()
            count += 1
        for marker in self.vertexMarkers[count:]:
            marker.hide()
        self.activeMarkerCount = count

    def _updateHoverHighlight(self, layer, feature, isVertex, vertexIdx, snapMatch):
        featureId = feature.id()
        layerId = layer.id()
        if featureId != self.hoveredFeatureId or layerId != self.hoveredLayerId:
            self._clearAllHighlights()
            self.hoveredFeatureId = featureId
            self.hoveredLayerId = layerId
            self._buildFeatureHighlight(feature)

        if 0 <= self.hoveredVertexIdx < self.activeMarkerCount:
            self._styleVertexMarker(self.vertexMarkers[self.hoveredVertexIdx], False)
        self.hoveredVertexIdx = -1

        if isVertex:
            self._hideSegmentHighlight()
            if 0 <= vertexIdx < self.activeMarkerCount:
                self._styleVertexMarker(self.vertexMarkers[vertexIdx], True)
                self.hoveredVertexIdx = vertexIdx
            cursor = QCursor()
            cursor.setShape(Qt.CursorShape.SizeAllCursor)
            self.iface.mapCanvas().setCursor(cursor)
            if self.pipeSnappedOn:
                hint = self.tr("QGISRed: Drag to move the end point")
            else:
                hint = self.tr("QGISRed: Drag to move vertex · Right-click to delete")
            self.iface.mainWindow().statusBar().showMessage(hint)
        else:
            self.iface.mainWindow().statusBar().clearMessage()
            self._showSegmentHighlight(feature, snapMatch)

    def _clearAllHighlights(self):
        if self.featureRubberBand is not None:
            self.featureRubberBand.hide()
        for marker in self.vertexMarkers:
            marker.hide()
        self.activeMarkerCount = 0
        self.hoveredFeatureId = None
        self.hoveredLayerId = None
        self.hoveredVertexIdx = -1
        self._hideSegmentHighlight()
        self.iface.mainWindow().statusBar().clearMessage()
        self.iface.mapCanvas().setCursor(self._customCursor)

    def _showSegmentHighlight(self, feature, snapMatch):
        featureGeometry = feature.geometry()
        snapPoint = snapMatch.point()
        sp = QgsPointXY(snapPoint.x(), snapPoint.y())
        result = featureGeometry.closestSegmentWithContext(sp)
        afterVertex = result[2]
        if afterVertex <= 0:
            return
        p1 = featureGeometry.vertexAt(afterVertex - 1)
        p2 = featureGeometry.vertexAt(afterVertex)
        if p1.isEmpty() or p2.isEmpty():
            return
        if self.segmentRubberBand is None:
            self.segmentRubberBand = self._newRubberBand()
            self.segmentRubberBand.setColor(QColor(220, 50, 50, 160))
            self.segmentRubberBand.setWidth(4)
        self.segmentRubberBand.setToGeometry(QgsGeometry.fromPolyline([p1, p2]), None)
        self.segmentRubberBand.show()
        self.insertMarker.setCenter(sp)
        self.insertMarker.show()
        cursor = QCursor()
        cursor.setShape(Qt.CursorShape.PointingHandCursor)
        self.iface.mapCanvas().setCursor(cursor)

    def _hideSegmentHighlight(self):
        if self.segmentRubberBand is not None:
            self.segmentRubberBand.hide()
        self.insertMarker.hide()

    def createRubberBand(self, points):
        myPoints = points
        if isinstance(points[0], QgsPointXY):
            myPoints = []
            for p in points:
                myPoints.append(QgsPoint(p.x(), p.y()))
        if self.rubberBand is None:
            self.rubberBand = self._newRubberBand()
            self.rubberBand.setColor(QColor(55, 198, 5))
            self.rubberBand.setWidth(1)
            self.rubberBand.setLineStyle(Qt.PenStyle.DashLine)
        self.rubberBand.setToGeometry(QgsGeometry.fromPolyline(myPoints), None)
        self.rubberBand.show()
        self.newVertexMarker.setCenter(QgsPointXY(points[0].x(), points[0].y()))
        self.newVertexMarker.show()

    def updateRubberBand(self):
        newX = self.clickedPoint.x() + self.newPositionVector.x()
        newY = self.clickedPoint.y() + self.newPositionVector.y()
        self.rubberBand.movePoint(1, QgsPointXY(newX, newY))
        self.newVertexMarker.setCenter(QgsPointXY(newX, newY))

    def moveVertexLink(self, layer, feature, newPosition, vertexIndex):
        self._ownEditing = True
        try:
            layer.startEditing()
            layer.beginEditCommand("Update link geometry")
            try:
                edit_utils = QgsVectorLayerEditUtils(layer)
                edit_utils.moveVertex(newPosition.x(), newPosition.y(), feature.id(), vertexIndex)
            except Exception as e:
                layer.destroyEditCommand()
                layer.rollBack()
                raise e
            layer.endEditCommand()
            layer.commitChanges()
        finally:
            self._ownEditing = False

    def deleteVertexLink(self, layer, feature, vertexIndex):
        geometry = feature.geometry()
        # Removing a vertex from a two-point line makes QGIS drop the whole feature
        if vertexIndex < 0 or geometry.constGet().nCoordinates() <= 2:
            return
        self._ownEditing = True
        try:
            layer.startEditing()
            layer.beginEditCommand("Update link geometry")
            try:
                edit_utils = QgsVectorLayerEditUtils(layer)
                edit_utils.deleteVertex(feature.id(), vertexIndex)
            except Exception as e:
                layer.destroyEditCommand()
                layer.rollBack()
                raise e
            layer.endEditCommand()
            layer.commitChanges()
        finally:
            self._ownEditing = False

    def insertVertexLink(self, layer, feature, newPoint):
        # A non-positive index reaches native code as an out-of-range insert and can crash QGIS
        vertex = feature.geometry().closestSegmentWithContext(QgsPointXY(newPoint.x(), newPoint.y()))[2]
        if vertex <= 0:
            return
        self._ownEditing = True
        try:
            layer.startEditing()
            layer.beginEditCommand("Update link geometry")
            try:
                edit_utils = QgsVectorLayerEditUtils(layer)
                edit_utils.insertVertex(newPoint.x(), newPoint.y(), feature.id(), vertex)
            except Exception as e:
                layer.destroyEditCommand()
                layer.rollBack()
                raise e
            layer.endEditCommand()
            layer.commitChanges()
        finally:
            self._ownEditing = False

    """Events"""

    def canvasPressEvent(self, event):
        if self.objectSnapped is None or self.selectedFeature is None:
            self.clickedPoint = None
            return

        if event.button() == Qt.MouseButton.RightButton:
            self.mouseClicked = False
            self.clickedPoint = None

        if event.button() == Qt.MouseButton.LeftButton:
            if self.vertexIndex == -1:
                self.clickedPoint = self.objectSnapped.point()
                return
            vertex = self.selectedFeature.geometry().vertexAt(self.vertexIndex)
            self.clickedPoint = QgsPointXY(vertex.x(), vertex.y())
            self.mouseClicked = True
            self.createRubberBand([self.clickedPoint, self.clickedPoint])

    def canvasMoveEvent(self, event):
        self._processMove(event.pos())

    def _scheduleHoverRefresh(self):
        QTimer.singleShot(50, self._refreshHoverAtCursor)

    def _refreshHoverAtCursor(self):
        canvas = self.iface.mapCanvas()
        if canvas.mapTool() is not self:
            return
        canvasPos = canvas.mapFromGlobal(QCursor.pos())
        if canvas.rect().contains(canvasPos):
            self._processMove(canvasPos)

    def _processMove(self, canvasPos):
        mousePoint = self.toMapCoordinates(canvasPos)
        # Mouse not clicked
        if not self.mouseClicked:
            self.pipeSnappedOn = False
            matchSnapper = self.snapper.snapToMap(mousePoint)
            if matchSnapper.isValid():
                valid = False
                layer = matchSnapper.layer()
                snapLayerPath = self.getLayerPath(layer)
                for name in self.ownMainLayers:
                    layerPath = self.generatePath(self.ProjectDirectory, self.NetworkName + "_" + name + ".shp")
                    if snapLayerPath == layerPath:
                        valid = True
                if valid:
                    self.objectSnapped = matchSnapper
                    self.selectedLayer = layer

                    featureId = matchSnapper.featureId()
                    request = QgsFeatureRequest().setFilterFid(featureId)
                    nodes = list(layer.getFeatures(request))
                    if not nodes:
                        self.objectSnapped = None
                        self.selectedFeature = None
                        self.selectedLayer = None
                        self._clearAllHighlights()
                        return
                    self.selectedFeature = QgsFeature(nodes[0])
                    self.vertexIndex = -1
                    middleNode = False
                    if layer.geometryType() == 1:  # Line
                        self.vertexIndex, self.pipeSnappedOn = self._detectVertex(
                            matchSnapper, self.selectedFeature.geometry(), "ServiceConnections" in snapLayerPath, canvasPos
                        )
                        middleNode = self.vertexIndex != -1
                    self._updateHoverHighlight(layer, self.selectedFeature, middleNode, self.vertexIndex, self.objectSnapped)
                else:
                    self.objectSnapped = None
                    self.selectedFeature = None
                    self.selectedLayer = None
                    self._clearAllHighlights()
            else:
                self.objectSnapped = None
                self.selectedFeature = None
                self.selectedLayer = None
                self._clearAllHighlights()
        # Mouse clicked
        else:
            # Snap pipe layer
            if self.pipeSnappedOn:
                matchSnapper = self.pipeSnapper.snapToMap(mousePoint)
                if matchSnapper.isValid():
                    valid = False
                    layer = matchSnapper.layer()
                    snapLayerPath = self.getLayerPath(layer)
                    for name in self.ownMainLayers:
                        layerPath = self.generatePath(self.ProjectDirectory, self.NetworkName + "_Pipes.shp")
                        if snapLayerPath == layerPath:
                            valid = True
                    if valid:
                        self.pipeSnapped = matchSnapper
                        self.pipeMarker.setCenter(matchSnapper.point())
                        self.pipeMarker.show()
                    else:
                        self.pipeMarker.hide()
                else:
                    self.pipeMarker.hide()
                    self.pipeSnapped = None

            # # Update rubber band
            if self.objectSnapped is not None and self.rubberBand is not None:
                self.newPositionVector = QgsVector(mousePoint.x() - self.clickedPoint.x(), mousePoint.y() - self.clickedPoint.y())
                self.updateRubberBand()

    def canvasReleaseEvent(self, event):
        insertedPoint = None
        if self.mouseClicked:
            if event.button() == Qt.MouseButton.LeftButton:
                mousePoint = self.toMapCoordinates(event.pos())
                if self.pipeSnapped is not None:
                    mousePoint = self.pipeSnapped.point()
                self.mouseClicked = False
                if self.objectSnapped is not None:
                    self.moveVertexLink(self.selectedLayer, self.selectedFeature, mousePoint, self.vertexIndex)
        elif event.button() == Qt.MouseButton.RightButton:
            if self.objectSnapped is not None and self.vertexIndex != -1 and not self.pipeSnappedOn:
                self.deleteVertexLink(self.selectedLayer, self.selectedFeature, self.vertexIndex)
        elif event.button() == Qt.MouseButton.LeftButton:
            if self.objectSnapped is not None and self.vertexIndex == -1:
                insertedPoint = self.objectSnapped.point()
                self.insertVertexLink(self.selectedLayer, self.selectedFeature, insertedPoint)
        self.objectSnapped = None
        self.pipeSnapped = None
        self.selectedFeature = None
        self.selectedLayer = None
        self.vertexIndex = -1
        self.iface.mapCanvas().refresh()
        # Remove vertex marker and rubber band
        if self.rubberBand is not None:
            self.rubberBand.hide()
        self.newVertexMarker.hide()
        self.pipeMarker.hide()
        self._clearAllHighlights()
        self._scheduleHoverRefresh()
