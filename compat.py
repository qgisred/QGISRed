# -*- coding: utf-8 -*-
"""
compat.py — Dual QGIS 3.x / 4.x compatibility shim for QGISRed.

QGIS 3.x uses Qt5/PyQt5; QGIS 4.x uses Qt6/PyQt6.
This module centralises every API difference that cannot be solved by a
mechanical `from PyQt5.* → from qgis.PyQt.*` rename so that the rest of
the plugin code stays clean.

Usage in other plugin files:
    from .compat import sip, QAction, QVariantString, QGIS_WARNING, ...
    from ..compat import sip, ...   (from sub-packages)
"""

# ---------------------------------------------------------------------------
# sip — PyQt5 bundles it as PyQt5.sip; PyQt6 as PyQt6.sip.
# qgis.PyQt re-exports it in both versions.
# ---------------------------------------------------------------------------
try:
    from qgis.PyQt import sip
except ImportError:
    import sip  # noqa: F401  fallback bare import, re-exported for other plugin files

# ---------------------------------------------------------------------------
# QAction — moved from QtWidgets (Qt5) to QtGui (Qt6).
# ---------------------------------------------------------------------------
try:
    from qgis.PyQt.QtGui import QAction       # Qt6 / PyQt6
except ImportError:
    from qgis.PyQt.QtWidgets import QAction   # noqa: F401  Qt5 / PyQt5, re-exported for other plugin files

# QShortcut made the same move.
try:
    from qgis.PyQt.QtGui import QShortcut     # Qt6 / PyQt6
except ImportError:
    from qgis.PyQt.QtWidgets import QShortcut  # noqa: F401  Qt5 / PyQt5, re-exported for other plugin files

# ---------------------------------------------------------------------------
# QVariant type constants.
# In PyQt5 / QGIS 3, QVariant exposes .String, .Double, .Int, .LongLong.
# In PyQt6 / QGIS 4, those attributes are removed; use QMetaType.Type instead.
# ---------------------------------------------------------------------------
try:
    from qgis.PyQt.QtCore import QVariant as _QVariant
    QVariantString   = _QVariant.String
    QVariantDouble   = _QVariant.Double
    QVariantInt      = _QVariant.Int
    QVariantLongLong = _QVariant.LongLong
except AttributeError:
    # PyQt6: QVariant still exists but enum members are gone
    from qgis.PyQt.QtCore import QMetaType
    QVariantString   = QMetaType.Type.QString
    QVariantDouble   = QMetaType.Type.Double
    QVariantInt      = QMetaType.Type.Int
    QVariantLongLong = QMetaType.Type.LongLong

# ---------------------------------------------------------------------------
# QgsField type argument.
# QGIS >= 3.38 deprecates the QVariant.Type overload in favour of QMetaType.Type,
# but QGIS 3.28 only has the QVariant one and raises TypeError for the other. The
# accepted value is feature-tested instead of guessed from a version number.
# ---------------------------------------------------------------------------
try:
    from qgis.core import QgsField as _QgsField
    from qgis.PyQt.QtCore import QMetaType as _QMetaType
    _QgsField('probe', _QMetaType.Type.Double)
    FIELD_TYPE_STRING = _QMetaType.Type.QString
    FIELD_TYPE_DOUBLE = _QMetaType.Type.Double
    FIELD_TYPE_INT    = _QMetaType.Type.Int
except (ImportError, AttributeError, TypeError):
    FIELD_TYPE_STRING = QVariantString
    FIELD_TYPE_DOUBLE = QVariantDouble
    FIELD_TYPE_INT    = QVariantInt

# ---------------------------------------------------------------------------
# QgsMapLayer layer-type constants.
# QGIS 3: QgsMapLayer.RasterLayer / VectorLayer (flat enum)
# QGIS 4: QgsMapLayer.LayerType.RasterLayer / VectorLayer (scoped enum)
# ---------------------------------------------------------------------------
from qgis.core import QgsMapLayer as _QgsMapLayer

try:
    LAYER_TYPE_RASTER = _QgsMapLayer.RasterLayer
    LAYER_TYPE_VECTOR = _QgsMapLayer.VectorLayer
except AttributeError:
    LAYER_TYPE_RASTER = _QgsMapLayer.LayerType.RasterLayer
    LAYER_TYPE_VECTOR = _QgsMapLayer.LayerType.VectorLayer

# ---------------------------------------------------------------------------
# Qgis message-level constants.
# QGIS 3: Qgis.Info / Warning / Critical (flat)
# QGIS 4: Qgis.MessageLevel.Info / Warning / Critical (scoped)
# ---------------------------------------------------------------------------
from qgis.core import Qgis as _Qgis

try:
    QGIS_INFO     = _Qgis.MessageLevel.Info
    QGIS_WARNING  = _Qgis.MessageLevel.Warning
    QGIS_CRITICAL = _Qgis.MessageLevel.Critical
    QGIS_SUCCESS  = _Qgis.MessageLevel.Success
except AttributeError:
    QGIS_INFO     = _Qgis.Info
    QGIS_WARNING  = _Qgis.Warning
    QGIS_CRITICAL = _Qgis.Critical
    QGIS_SUCCESS  = _Qgis.Success

# ---------------------------------------------------------------------------
# QgsWkbTypes geometry-type constants.
# QgsWkbTypes is removed in QGIS 4; use Qgis.GeometryType instead.
# ---------------------------------------------------------------------------
try:
    from qgis.core import QgsWkbTypes as _QgsWkbTypes
    WKB_LINE_GEOMETRY  = _QgsWkbTypes.LineGeometry
    WKB_POINT_GEOMETRY = _QgsWkbTypes.PointGeometry
    WKB_POLYGON_GEOMETRY = _QgsWkbTypes.PolygonGeometry
except (ImportError, AttributeError):
    WKB_LINE_GEOMETRY  = _Qgis.GeometryType.Line
    WKB_POINT_GEOMETRY = _Qgis.GeometryType.Point
    WKB_POLYGON_GEOMETRY = _Qgis.GeometryType.Polygon

# ---------------------------------------------------------------------------
# QStyle enum constants used by the custom combobox widget.
# QGIS 3 / Qt5: QStyle.CC_ComboBox / CE_ComboBoxLabel (flat)
# QGIS 4 / Qt6: QStyle.ComplexControl.CC_ComboBox /
#               QStyle.ControlElement.CE_ComboBoxLabel (scoped)
# ---------------------------------------------------------------------------
from qgis.PyQt.QtWidgets import QStyle as _QStyle

try:
    STYLE_CC_COMBOBOX      = _QStyle.CC_ComboBox
    STYLE_CE_COMBOBOXLABEL = _QStyle.CE_ComboBoxLabel
except AttributeError:
    STYLE_CC_COMBOBOX      = _QStyle.ComplexControl.CC_ComboBox
    STYLE_CE_COMBOBOXLABEL = _QStyle.ControlElement.CE_ComboBoxLabel

# ---------------------------------------------------------------------------
# QgsAttributeTableConfig column-type constants.
# QGIS 3: QgsAttributeTableConfig.Field / Actions (flat)
# QGIS 4: QgsAttributeTableConfig.Type.Field / Actions (scoped)
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# QPainter render-hint constants.
# QGIS 3 / Qt5: QPainter.Antialiasing (flat)
# QGIS 4 / Qt6: QPainter.RenderHint.Antialiasing (scoped)
# ---------------------------------------------------------------------------
from qgis.PyQt.QtGui import QPainter as _QPainter

try:
    PAINTER_ANTIALIASING = _QPainter.Antialiasing
except AttributeError:
    PAINTER_ANTIALIASING = _QPainter.RenderHint.Antialiasing

# ---------------------------------------------------------------------------
# QgsSnappingConfig snapping-type constants.
# QGIS 3: QgsSnappingConfig.Vertex / Segment (flat)
# QGIS 4: QgsSnappingConfig.SnappingType.Vertex / Segment (scoped)
# ---------------------------------------------------------------------------
from qgis.core import QgsSnappingConfig as _QgsSnap

try:
    SNAP_TYPE_VERTEX  = _QgsSnap.Vertex
    SNAP_TYPE_SEGMENT = _QgsSnap.Segment
    SNAP_TYPE_BOTH    = _QgsSnap.VertexAndSegment
except AttributeError:
    SNAP_TYPE_VERTEX  = _QgsSnap.SnappingType.Vertex
    SNAP_TYPE_SEGMENT = _QgsSnap.SnappingType.Segment
    SNAP_TYPE_BOTH    = _QgsSnap.SnappingType.VertexAndSegment

# QgsPointLocator snap-match type constants.
# QGIS 3: QgsPointLocator.Vertex / Edge (flat)
# QGIS 4: QgsPointLocator.Type.Vertex / Edge (scoped)
# ---------------------------------------------------------------------------
from qgis.core import QgsPointLocator as _QgsPointLocator

try:
    SNAP_MATCH_VERTEX = _QgsPointLocator.Type.Vertex
    SNAP_MATCH_EDGE   = _QgsPointLocator.Type.Edge
except AttributeError:
    SNAP_MATCH_VERTEX = _QgsPointLocator.Vertex
    SNAP_MATCH_EDGE   = _QgsPointLocator.Edge

from qgis.core import QgsAttributeTableConfig as _QgsATC
from qgis.PyQt.QtWidgets import QDialog as _QDialog

try:
    ATCOL_TYPE_FIELD   = _QgsATC.Field
    ATCOL_TYPE_ACTION  = _QgsATC.Action
except AttributeError:
    ATCOL_TYPE_FIELD   = _QgsATC.Type.Field
    ATCOL_TYPE_ACTION  = _QgsATC.Type.Action

try:
    DIALOG_ACCEPTED = _QDialog.Accepted
    DIALOG_REJECTED = _QDialog.Rejected
except AttributeError:
    DIALOG_ACCEPTED = _QDialog.DialogCode.Accepted
    DIALOG_REJECTED = _QDialog.DialogCode.Rejected

# ---------------------------------------------------------------------------
# QLineEdit action position constants.
# QGIS 3 / Qt5: QLineEdit.LeadingPosition / TrailingPosition (flat)
# QGIS 4 / Qt6: QLineEdit.ActionPosition.LeadingPosition / TrailingPosition (scoped)
# ---------------------------------------------------------------------------
from qgis.PyQt.QtWidgets import QLineEdit as _QLineEdit

try:
    LINEEDIT_LEADING_POSITION  = _QLineEdit.LeadingPosition
    LINEEDIT_TRAILING_POSITION = _QLineEdit.TrailingPosition
except AttributeError:
    LINEEDIT_LEADING_POSITION  = _QLineEdit.ActionPosition.LeadingPosition
    LINEEDIT_TRAILING_POSITION = _QLineEdit.ActionPosition.TrailingPosition

# ---------------------------------------------------------------------------
# QStandardPaths standard location constants.
# QGIS 3 / Qt5: QStandardPaths.DownloadLocation (flat)
# QGIS 4 / Qt6: QStandardPaths.StandardLocation.DownloadLocation (scoped)
# ---------------------------------------------------------------------------
from qgis.PyQt.QtCore import QStandardPaths as _QStandardPaths

_std_location_ns = getattr(_QStandardPaths, 'StandardLocation', _QStandardPaths)
STD_LOCATION_DOWNLOAD = getattr(_std_location_ns, 'DownloadLocation', None)
STD_LOCATION_HOME     = getattr(_std_location_ns, 'HomeLocation', None)

# ---------------------------------------------------------------------------
# QgsVertexMarker icon type constants.
# QGIS 3: QgsVertexMarker.ICON_TRIANGLE / ICON_CROSS / … (flat)
# QGIS 4: QgsVertexMarker.IconType.ICON_TRIANGLE / … (scoped)
# ---------------------------------------------------------------------------
from qgis.gui import QgsVertexMarker as _QgsVertexMarker

_vertex_icon_ns = getattr(_QgsVertexMarker, 'IconType', _QgsVertexMarker)
VERTEX_ICON_TRIANGLE        = getattr(_vertex_icon_ns, 'ICON_TRIANGLE', None)
VERTEX_ICON_BOX             = getattr(_vertex_icon_ns, 'ICON_BOX', None)
VERTEX_ICON_X               = getattr(_vertex_icon_ns, 'ICON_X', None)
VERTEX_ICON_CIRCLE          = getattr(_vertex_icon_ns, 'ICON_CIRCLE', None)
VERTEX_ICON_CROSS           = getattr(_vertex_icon_ns, 'ICON_CROSS', None)
VERTEX_ICON_DOUBLE_TRIANGLE = getattr(_vertex_icon_ns, 'ICON_DOUBLE_TRIANGLE', None)

# ---------------------------------------------------------------------------
# QgsRubberBand icon type constants.
# QGIS 3: QgsRubberBand.ICON_CROSS (flat)
# QGIS 4: QgsRubberBand.IconType.ICON_CROSS (scoped)
# ---------------------------------------------------------------------------
from qgis.gui import QgsRubberBand as _QgsRubberBand

_rubberband_icon_ns = getattr(_QgsRubberBand, 'IconType', _QgsRubberBand)
RUBBERBAND_ICON_CROSS = getattr(_rubberband_icon_ns, 'ICON_CROSS', None)

# ---------------------------------------------------------------------------
# QgsLayerTreeNode node-type constants.
# QGIS 3: QgsLayerTreeNode.NodeLayer / NodeGroup (flat)
# QGIS 4: QgsLayerTreeNode.NodeType.NodeLayer / NodeGroup (scoped)
# ---------------------------------------------------------------------------
from qgis.core import QgsLayerTreeNode as _QgsLTN  # noqa: E402  placed next to the constants it defines, by design

try:
    NODE_TYPE_LAYER = _QgsLTN.NodeLayer
    NODE_TYPE_GROUP = _QgsLTN.NodeGroup
except AttributeError:
    NODE_TYPE_LAYER = _QgsLTN.NodeType.NodeLayer
    NODE_TYPE_GROUP = _QgsLTN.NodeType.NodeGroup

# ---------------------------------------------------------------------------
# Render-unit constants (label/symbol size and distance units).
# QGIS 3: QgsUnitTypes.RenderPoints / RenderMillimeters / RenderPixels
# QGIS 4: Qgis.RenderUnit.RenderPoints / RenderMillimeters / RenderPixels
# ---------------------------------------------------------------------------
try:
    RENDER_UNIT_POINTS       = _Qgis.RenderUnit.RenderPoints
    RENDER_UNIT_MILLIMETERS  = _Qgis.RenderUnit.RenderMillimeters
    RENDER_UNIT_PIXELS       = _Qgis.RenderUnit.RenderPixels
except AttributeError:
    from qgis.core import QgsUnitTypes as _QgsUnitTypes
    RENDER_UNIT_POINTS       = _QgsUnitTypes.RenderPoints
    RENDER_UNIT_MILLIMETERS  = _QgsUnitTypes.RenderMillimeters
    RENDER_UNIT_PIXELS       = _QgsUnitTypes.RenderPixels

# ---------------------------------------------------------------------------
# QgsStyle entity constant (what kind of item a style database tag is asked about).
# QGIS 3: QgsStyle.ColorrampEntity (flat)
# QGIS 4: QgsStyle.StyleEntity.ColorrampEntity (scoped)
# ---------------------------------------------------------------------------
from qgis.core import QgsStyle as _QgsStyle

try:
    STYLE_ENTITY_COLORRAMP = _QgsStyle.ColorrampEntity
except AttributeError:
    STYLE_ENTITY_COLORRAMP = _QgsStyle.StyleEntity.ColorrampEntity

# ---------------------------------------------------------------------------
# QgsTextBackgroundSettings enum constants (label background shape/size).
# QGIS 3: QgsTextBackgroundSettings.ShapeRectangle / SizeBuffer (flat)
# QGIS 4: QgsTextBackgroundSettings.ShapeType.ShapeRectangle /
#         QgsTextBackgroundSettings.SizeType.SizeBuffer (scoped)
# ---------------------------------------------------------------------------
from qgis.core import QgsTextBackgroundSettings as _QgsTextBackgroundSettings

try:
    TEXT_BG_SHAPE_RECTANGLE = _QgsTextBackgroundSettings.ShapeRectangle
    TEXT_BG_SIZE_BUFFER     = _QgsTextBackgroundSettings.SizeBuffer
except AttributeError:
    TEXT_BG_SHAPE_RECTANGLE = _QgsTextBackgroundSettings.ShapeType.ShapeRectangle
    TEXT_BG_SIZE_BUFFER     = _QgsTextBackgroundSettings.SizeType.SizeBuffer

# ---------------------------------------------------------------------------
# Qt pen join style (used for the label buffer outline).
# Qt5: Qt.RoundJoin (flat)
# Qt6: Qt.PenJoinStyle.RoundJoin (scoped)
# ---------------------------------------------------------------------------
from qgis.PyQt.QtCore import Qt as _Qt

try:
    PEN_JOIN_ROUND = _Qt.PenJoinStyle.RoundJoin
except AttributeError:
    PEN_JOIN_ROUND = _Qt.RoundJoin

# ---------------------------------------------------------------------------
# QgsPalLayerSettings property and placement constants.
# QGIS 3: QgsPalLayerSettings.Color / Line / AroundPoint / OverPoint (flat)
# QGIS 4: QgsPalLayerSettings.Property.Color /
#         QgsPalLayerSettings.Placement.Line / AroundPoint / OverPoint (scoped)
# ---------------------------------------------------------------------------
from qgis.core import QgsPalLayerSettings as _QgsPalLayerSettings

try:
    PAL_PROPERTY_COLOR = _QgsPalLayerSettings.Property.Color
except AttributeError:
    PAL_PROPERTY_COLOR = _QgsPalLayerSettings.Color

try:
    PAL_PROPERTY_LABEL_DISTANCE = _QgsPalLayerSettings.Property.LabelDistance
except AttributeError:
    PAL_PROPERTY_LABEL_DISTANCE = _QgsPalLayerSettings.LabelDistance

try:
    PAL_PROPERTY_SHOW = _QgsPalLayerSettings.Property.Show
    PAL_PROPERTY_PRIORITY = _QgsPalLayerSettings.Property.Priority
    PAL_PROPERTY_ALWAYS_SHOW = _QgsPalLayerSettings.Property.AlwaysShow
except AttributeError:
    PAL_PROPERTY_SHOW = _QgsPalLayerSettings.Show
    PAL_PROPERTY_PRIORITY = _QgsPalLayerSettings.Priority
    PAL_PROPERTY_ALWAYS_SHOW = _QgsPalLayerSettings.AlwaysShow

try:
    PAL_PLACEMENT_LINE        = _QgsPalLayerSettings.Placement.Line
    PAL_PLACEMENT_AROUND_POINT = _QgsPalLayerSettings.Placement.AroundPoint
    PAL_PLACEMENT_OVER_POINT  = _QgsPalLayerSettings.Placement.OverPoint
except AttributeError:
    PAL_PLACEMENT_LINE        = _QgsPalLayerSettings.Line
    PAL_PLACEMENT_AROUND_POINT = _QgsPalLayerSettings.AroundPoint
    PAL_PLACEMENT_OVER_POINT  = _QgsPalLayerSettings.OverPoint

# ---------------------------------------------------------------------------
# QgsSymbolLayer data-defined property constants.
# QGIS 3: QgsSymbolLayer.PropertySize / PropertyFillColor / … (flat)
# QGIS 4: QgsSymbolLayer.Property.Size / FillColor / … (scoped)
# ---------------------------------------------------------------------------
from qgis.core import QgsSymbolLayer as _QgsSymbolLayer

try:
    SL_PROP_SIZE = _QgsSymbolLayer.PropertySize
except AttributeError:
    SL_PROP_SIZE = _QgsSymbolLayer.Property.Size

try:
    SL_PROP_NAME = _QgsSymbolLayer.PropertyName
except AttributeError:
    SL_PROP_NAME = _QgsSymbolLayer.Property.Name

try:
    SL_PROP_FILL_COLOR = _QgsSymbolLayer.PropertyFillColor
except AttributeError:
    SL_PROP_FILL_COLOR = _QgsSymbolLayer.Property.FillColor

try:
    SL_PROP_STROKE_COLOR = _QgsSymbolLayer.PropertyStrokeColor
except AttributeError:
    SL_PROP_STROKE_COLOR = _QgsSymbolLayer.Property.StrokeColor

try:
    SL_PROP_STROKE_WIDTH = _QgsSymbolLayer.PropertyStrokeWidth
except AttributeError:
    SL_PROP_STROKE_WIDTH = _QgsSymbolLayer.Property.StrokeWidth

try:
    SL_PROP_WIDTH = _QgsSymbolLayer.PropertyWidth
except AttributeError:
    SL_PROP_WIDTH = _QgsSymbolLayer.Property.Width

try:
    PAL_PROPERTY_OFFSET_XY = _QgsPalLayerSettings.Property.OffsetXY
    PAL_PROPERTY_SHAPE_FILL_COLOR = _QgsPalLayerSettings.Property.ShapeFillColor
    PAL_PROPERTY_SHAPE_STROKE_COLOR = _QgsPalLayerSettings.Property.ShapeStrokeColor
except AttributeError:
    PAL_PROPERTY_OFFSET_XY = _QgsPalLayerSettings.OffsetXY
    PAL_PROPERTY_SHAPE_FILL_COLOR = _QgsPalLayerSettings.ShapeFillColor
    PAL_PROPERTY_SHAPE_STROKE_COLOR = _QgsPalLayerSettings.ShapeStrokeColor

try:
    PAL_QUADRANT_LEFT = _Qgis.LabelQuadrantPosition.Left
    PAL_QUADRANT_RIGHT = _Qgis.LabelQuadrantPosition.Right
except AttributeError:
    try:
        PAL_QUADRANT_LEFT = _QgsPalLayerSettings.QuadrantPosition.QuadrantLeft
        PAL_QUADRANT_RIGHT = _QgsPalLayerSettings.QuadrantPosition.QuadrantRight
    except AttributeError:
        PAL_QUADRANT_LEFT = _QgsPalLayerSettings.QuadrantLeft
        PAL_QUADRANT_RIGHT = _QgsPalLayerSettings.QuadrantRight
