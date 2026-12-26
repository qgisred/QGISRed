# -*- coding: utf-8 -*-

from contextlib import contextmanager, suppress
import os
import re
import json
import random
import math
import statistics
import xml.etree.ElementTree as ET  # nosec B405 — parses a local settings file written by this plugin

from qgis.PyQt.QtGui import QIcon, QColor, QKeySequence
from qgis.PyQt.QtWidgets import QDialog, QMessageBox, QHeaderView, QLineEdit, QAbstractItemView, QLabel
from qgis.PyQt.QtWidgets import QCheckBox, QApplication, QProgressDialog, QWidget, QHBoxLayout, QMenu
from qgis.PyQt.QtWidgets import QToolButton, QAbstractSpinBox
from qgis.PyQt.QtCore import Qt, QTimer, QEvent
from qgis.PyQt import uic
from ...compat import (
    QShortcut, QVariantInt, QVariantDouble, QVariantLongLong,
    QGIS_INFO, QGIS_WARNING,
    SL_PROP_SIZE, SL_PROP_WIDTH, SL_PROP_FILL_COLOR, SL_PROP_STROKE_COLOR, SL_PROP_STROKE_WIDTH,
    PAL_PROPERTY_COLOR,
)

from qgis.core import QgsProject, QgsVectorLayer, QgsMessageLog, QgsGraduatedSymbolRenderer
from qgis.core import QgsCategorizedSymbolRenderer, QgsRendererRange, QgsRendererCategory, QgsSymbol
from qgis.core import QgsLayerTreeGroup, QgsLayerTreeLayer, QgsGradientColorRamp, QgsClassificationJenks
from qgis.core import QgsClassificationPrettyBreaks, QgsStyle, QgsPresetSchemeColorRamp, QgsProperty
from qgis.core import QgsRuleBasedRenderer, QgsMapLayerStyle, QgsRandomColorRamp, QgsSingleSymbolRenderer, NULL
from qgis.core import QgsLineSymbol, QgsMarkerSymbol, QgsFillSymbol, QgsIconUtils
from qgis.gui import QgsStyleManagerDialog
from qgis.utils import iface

from ...compat import WKB_LINE_GEOMETRY, WKB_POINT_GEOMETRY
from ...tools.utils.qgisred_styling_utils import (
    _NULL_RULE_LABEL, CONNECTIVITY_STYLE_NAME, ISSUE_CLASS_VALUES, ISSUE_LAYER_IDENTIFIERS, QGISRedStylingUtils,
)
from ...tools.utils.qgisred_styling_utils import RAMP_KINDS, PALETTE_KINDS, RAMP_KIND_TWO_COLORS, RAMP_KIND_THREE_COLORS
from ...tools.utils.qgisred_styling_utils import RAMP_KIND_MORE_COLORS, PALETTE_KIND_SPAN, PALETTE_KIND_SEQUENTIAL
from ...tools.utils.qgisred_styling_utils import PALETTE_KIND_LABELED, FRAME_DARKEN_FACTOR
from ...tools.utils.qgisred_styling_utils import STYLE_LIBRARY_DEFAULT, STYLE_LIBRARY_OWNER, UNIT_SEPARATOR
from ...tools.utils.qgisred_styling_utils import DEMAND_BUILDER_UNCATEGORIZED
from ...tools.utils.qgisred_legend_rule_utils import (
    OPEN_RANGE_BOUND as _OPEN_RANGE_BOUND,
    formatExpressionNumber,
    parseCategoricalRuleFilter,
    parseRangeFilter as _parseRangeFilter,
    scaleNumericLiterals,
    unwrapClassAttribute as _unwrapClassAttribute,
)
from ...tools.utils.qgisred_ui_utils import QGISRedUIUtils, QGISRedBanner
from ...tools.utils.qgisred_identifier_utils import QGISRedIdentifierUtils
from ...tools.utils.qgisred_auxiliary_layers import parseLayerPath, DEMAND_BUILDER_STYLE_NAMES
from ...tools.utils.qgisred_source_types import getSourceTypeName
from ...tools.utils.qgisred_field_utils import QGISRedFieldUtils, resolve_layer_id
from ...tools.utils.qgisred_layer_utils import QGISRedLayerUtils
from ...tools.utils.qgisred_project_utils import QGISRedProjectUtils
from ...tools.utils.qgisred_filesystem_utils import QGISRedFileSystemUtils, DIR_RESULTS
from ..analysis.qgisred_results_data import resultStyleName, resultVariableUnit
from ..analysis.qgisred_results_rendering import apply_junction_size, read_node_base_sizes
from .qgisred_custom_dialogs import QGISRedRangeEditDialog, QGISRedSymbolColorSelector
from .qgisred_custom_dialogs import QGISRedColorRampSelector, QGISRedRowSelectionFilter
from .qgisred_custom_dialogs import QGISRedPaletteEmulator, QGISRedSizePaletteEmulator
from .qgisred_custom_dialogs import QGISRedSaveStrategyDialog, QGISRedSizeLineEdit, QGISRedSizePercentSpinBox
from .qgisred_custom_dialogs import QGISRedOpacityPercentSpinBox

formClass, _ = uic.loadUiType(os.path.join(os.path.dirname(__file__), "qgisred_legends_dialog.ui"))

# Flannery-like exponent used by the shipped proportional size themes (e.g. JunctionTotalBaseDemands)
PROPORTIONAL_SIZE_EXPONENT = 0.57


def substituteCapturedGroup(expr, pattern, newText):
    """Replace group 1 of every match of pattern inside expr with newText.

    Leaves the rest of the expression untouched, so wrapper constructs like
    coalesce(...) or with_variable(...) survive. Returns (newExpr, changed).
    """
    if not expr:
        return expr, False
    compiled = re.compile(pattern) if isinstance(pattern, str) else pattern
    parts = []
    last = 0
    changed = False
    for match in compiled.finditer(expr):
        start, end = match.span(1)
        if start < 0:
            continue
        parts.append(expr[last:start])
        parts.append(newText)
        last = end
        changed = True
    if not changed:
        return expr, False
    parts.append(expr[last:])
    return "".join(parts), True


# The shipped input styles (defaults/layerStyles/*.qml.bak) declare every editable color and
# size as a named variable at the top of their expressions, e.g.
# with_variable('openPipeColor', '#0f1291', ...). The editor rewrites only those declared
# values; the status rules and the fixed colors stay exactly as shipped.
def styleVariablePattern(name, isText):
    """Regex whose group 1 is the literal declared by with_variable('name', <literal>, ...)."""
    literal = r"'([^']*)'" if isText else r"(-?\d+(?:\.\d+)?)"
    return re.compile(r"with_variable\(\s*'" + re.escape(name) + r"'\s*,\s*" + literal)


def meterStyleVariable(meterType, suffix):
    """Variable the Meters style declares for one type: energySensorMeterColor, flowmeterMeterSize, ..."""
    return meterType[0].lower() + meterType[1:] + "Meter" + suffix


def elementSizePattern(elementType):
    """Regex capturing the size an expression draws one element type with, in the forms the
    shipped styles use: ='PUMP', 6, 0)   = 'JUNCTION' THEN 3"""
    quoted = "'" + re.escape(elementType) + "'"
    number = r"(\d+(?:\.\d+)?)"
    return re.compile(
        r"=\s*" + quoted + r"\s*,\s*" + number + r"\s*,\s*0\s*\)"
        r"|=\s*" + quoted + r"\s+THEN\s+" + number
    )


def scaleCapturedNumbers(expr, pattern, factor):
    """Multiply by factor the number every match of pattern captures; the rest of expr stays."""
    def scaleMatch(match):
        start, end = match.span(match.lastindex)
        scaled = formatExpressionNumber(float(match.group(match.lastindex)) * factor)
        return expr[match.start():start] + scaled + expr[end:match.end()]

    return pattern.sub(scaleMatch, expr)


def softenColor(color, lightening=0.45):
    """A paler shade of the color: same hue, lightness pulled towards white (a fill under a colored stroke)."""
    hue, saturation, lightness, alpha = color.getHslF()
    return QColor.fromHslF(hue, saturation, lightness + (1.0 - lightness) * lightening, alpha)


# The shipped Isolation Valves fill expression (defaults/layerStyles/IsolationValves.qml.bak),
# restored on symbols that lost it (older builds applied flat colors over the expression).
ISOLATION_VALVE_FILL_TEMPLATE = (
    "with_variable('openIsolationValveColor', '#12b425', with_variable('closedIsolationValveColor', '#ff1313', "
    "with_variable('lossIsolationValveColor', '#f6b912', with_variable('unavailableIsolationValveColor', '#7d8b8f', "
    'if("Available" != 0, '
    "if(coalesce(attribute($currentfeature,'IniStatus'),attribute($currentfeature,'Status')) = 'CLOSED', "
    '@closedIsolationValveColor, if("LossCoeff" = 0, @openIsolationValveColor, @lossIsolationValveColor)), '
    "@unavailableIsolationValveColor)))))"
)


class QGISRedLegendsDialog(QDialog, formClass):
    FIELD_TYPE_NUMERIC = "numeric"
    FIELD_TYPE_CATEGORICAL = "categorical"
    FIELD_TYPE_UNKNOWN = "unknown"
    FIELD_TYPE_SINGLE = "single"

    WARN_CLASSES = 50
    MAX_CLASSES = 1000

    # Edits the user made since the layer was shown or its legend type switched
    hasUserEdits = False

    # Same size used by QGISRED_COMBO_STYLE, so every input matches the comboboxes
    CONTROL_FONT_SIZE = "8pt"

    # Pixels of the color swatch in the table (the symbol preview draws inside it)
    COLOR_SWATCH_SIZE = (44, 26)
    # A single-symbol layer has one row, so it can afford a swatch tall enough to draw
    # tank, pump and valve icons at the size the map draws them.
    COLOR_SWATCH_SIZE_SINGLE = (44, 40)
    COLOR_COLUMN_WIDTH = 54
    COLOR_COLUMN_WIDTH_WITH_OPACITY = 120
    DEFAULT_FILL_OPACITY_PERCENT = 40

    ALLOWED_GROUP_IDENTIFIERS = [
        "qgisred_thematicmaps",
        "qgisred_results",
        "qgisred_inputs",
        "qgisred_issues",
        "qgisred_connectivity",
        "qgisred_hydraulicsectors",
        "qgisred_demandsectors",
        "qgisred_isolatedsegments",
        "qgisred_demandbuilder"
    ]

    # The Demand Builder themes the Legend Editor edits, always as categorized legends; the
    # isolated-demands connections are a single symbol (SINGLE_EDITABLE_QUERY_IDENTIFIERS)
    DEMANDS_BUILDER_EDITABLE_IDENTIFIERS = {
        "qgisred_demandbuilder_consumptionpoints",
        "qgisred_demandbuilder_demandlinks",
        "qgisred_demandbuilder_sectors",
    }

    QUERIES_GROUP_PREFIXES = (
        "qgisred_connectivity",
        "qgisred_hydraulicsectors",
        "qgisred_demandsectors",
        "qgisred_isolatedsegments",
    )

    # Thematic maps are listed in this order; any other map follows alphabetically
    THEMATIC_MAPS_LAYER_ORDER = (
        "qgisred_query_pipes_diameter",
        "qgisred_query_pipes_length",
        "qgisred_query_pipes_material",
        "qgisred_query_pipes_installyear",
        "qgisred_query_pipes_age",
        "qgisred_query_pipes_roughness",
        "qgisred_query_junctions_elevation",
        "qgisred_query_junctions_totalbasedemand",
    )

    # Query layers editable as a single symbol but restricted to size changes only.
    # Their colors are driven by data-defined expressions (Status/ElemType/...),
    # so a generic color edit would be invisible yet destructive.
    SIZE_ONLY_QUERY_IDENTIFIERS = {
        "qgisred_tree_nodes",
        "qgisred_hydraulicsectors_isolateddemands",
    }

    # Exception among the size-only layers: Tree nodes also take a color, applied
    # to the outer circle's stroke only (the star and element icons keep theirs).
    TREE_NODES_IDENTIFIER = "qgisred_tree_nodes"

    # Query layers editable as a single symbol (color and size)
    SINGLE_EDITABLE_QUERY_IDENTIFIERS = {
        "qgisred_connectivity_links",
        "qgisred_demandbuilder_isolateddemandsserviceconnections",
    }

    # Isolated Segments layers ship a legend with fixed classes: links and nodes by Status, isolated
    # demands by element type; the issue layers by severity. The editor lists exactly these classes,
    # each with its color and a percent of its sizes. A legend without them is the style of an older
    # version.
    FIXED_LEGEND_CLASSES = {
        "qgisred_isolatedsegments_links": ("NOW CLOSED", "TO CLOSE", "TO OPEN", "ISOLATED", "TO RECOVER"),
        "qgisred_isolatedsegments_nodes": (
            "NOW CLOSED", "TO CLOSE", "TO OPEN", "ISOLATED", "TO RECOVER", "INCIDENCE",
        ),
        "qgisred_isolatedsegments_isolateddemands": ("JUNCTION", "CONNECTION"),
        **dict.fromkeys(ISSUE_LAYER_IDENTIFIERS, ISSUE_CLASS_VALUES),
    }
    # The class of the incidence point: a star colored on its fill, while circles are on their stroke
    INCIDENCE_CLASS = "INCIDENCE"

    # Every singleSymbol query layer the dialog takes: the ones it can edit, and the Isolated
    # Segments layers, which get their shipped legend back. The layers-panel gate must accept
    # exactly what the group enumeration lists.
    EDITABLE_QUERY_IDENTIFIERS = (
        SIZE_ONLY_QUERY_IDENTIFIERS | SINGLE_EDITABLE_QUERY_IDENTIFIERS | frozenset(FIXED_LEGEND_CLASSES)
    )

    # Layer-identifier prefixes of every query family the dialog handles (thematic maps included)
    QUERY_LAYER_IDENTIFIER_PREFIXES = (
        "qgisred_connectivity",
        "qgisred_hydraulicsectors",
        "qgisred_demandsectors",
        "qgisred_isolatedsegments",
        "qgisred_tree",
        "qgisred_demandbuilder",
        "qgisred_query",
    )

    # Tool outputs whose classes come with their data: the editor neither adds nor removes them
    TOOL_CLASS_IDENTIFIER_PREFIXES = (
        "qgisred_connectivity",
        "qgisred_hydraulicsectors",
        "qgisred_demandsectors",
        "qgisred_isolatedsegments",
        "qgisred_tree",
    )

    # Meter types gating the stacked SvgMarker layers in the Meters style
    METER_TYPES = (
        "Countermeter",
        "DifferentialManometer",
        "EnergySensor",
        "Flowmeter",
        "LevelSensor",
        "Manometer",
        "QualitySensor",
        "StatusSensor",
        "Tachometer",
        "ValveOpening",
    )

    SOURCE_TYPES = ("MASS", "FLOWPACED", "CONCEN", "SETPOINT")

    # Style variables the color swatch writes the picked color into, per input layer and
    # selector variant (None: the layer has no selector, or its "All" variant); the swatch
    # shows the first one. Meters use meterStyleVariable(type, "Color").
    INPUT_COLOR_VARIABLES = {
        "qgisred_pipes": {None: ("openPipeColor",), "line": ("openPipeColor",), "marker": ("openPipeColor",)},
        "qgisred_pumps": {None: ("openPumpColor",), "line": ("openPumpColor",), "marker": ("openPumpColor",)},
        "qgisred_valves": {None: ("openValveColor",), "line": ("openValveColor",), "marker": ("openValveColor",)},
        "qgisred_junctions": {
            "positive": ("positiveDemandJunctionColor",),
            "negative": ("negativeDemandJunctionColor",),
        },
        "qgisred_demands": {None: ("positiveDemandColor",)},
        "qgisred_isolationvalves": {None: ("openIsolationValveColor",)},
        # All: the line and the circle stroke share this one, the circle fill gets a softer shade of it
        "qgisred_serviceconnections": {
            None: ("activeServiceConnectionColor",),
            "line": ("activeServiceConnectionColor",),
            "circle": ("activeDemandServiceConnectionColor",),
        },
        # All types: one uniform color for every type
        "qgisred_sources": {
            None: ("massSourceColor", "flowpacedSourceColor", "concenSourceColor", "setpointSourceColor"),
            "MASS": ("massSourceColor",),
            "FLOWPACED": ("flowpacedSourceColor",),
            "CONCEN": ("concenSourceColor",),
            "SETPOINT": ("setpointSourceColor",),
        },
    }

    # Size variables the size cell scales together, per selector variant; the cell
    # shows the first one. Meters use meterStyleVariable(type, "Size").
    INPUT_SIZE_VARIABLES = {
        "qgisred_pipes": {"marker": ("cvPipeSize",)},
        "qgisred_junctions": {
            None: (
                "junctionSize", "negativeDemandJunctionSize",
                "emitterJunctionSize", "negativeDemandEmitterJunctionSize",
            ),
            "positive": ("junctionSize", "emitterJunctionSize"),
            "negative": ("negativeDemandJunctionSize", "negativeDemandEmitterJunctionSize"),
        },
        "qgisred_demands": {None: ("demandSize", "negativeDemandSize")},
        "qgisred_sources": {
            None: ("massSourceSize", "flowpacedSourceSize", "concenSourceSize", "setpointSourceSize"),
            "MASS": ("massSourceSize",),
            "FLOWPACED": ("flowpacedSourceSize",),
            "CONCEN": ("concenSourceSize",),
            "SETPOINT": ("setpointSourceSize",),
        },
    }

    # Tree nodes selector variants and the SimpleMarker shape each one edits
    TREE_NODE_MARKERS = {"junction": "circle", "root": "star_diamond"}
    # The size a Tree nodes layer draws for its node type: if("NodeType" = 'ROOT', 6, 0)
    TREE_NODE_SIZE_PATTERN = re.compile(r"'\w+'\s*,\s*(\d+(?:\.\d+)?)\s*,\s*0\s*\)")

    # Query layers drawing several element types with one symbol, each symbol layer gated
    # on the type its size expression names: the selector edits one element type at a time
    ELEMENT_TYPES = {
        "qgisred_hydraulicsectors_isolateddemands": ("JUNCTION", "CONNECTION"),
    }
    # Elements drawn in one fixed color, which the swatch edits (True: the marker's stroke);
    # every other element takes its color from the Status of each feature
    ELEMENT_FIXED_COLORS = {
        ("qgisred_hydraulicsectors_isolateddemands", None): True,
    }

    # Link layers drawn as a line plus a marker on it (check valve, pump and valve icons)
    LINK_LAYER_IDENTIFIERS = frozenset({"qgisred_pipes", "qgisred_pumps", "qgisred_valves"})

    # Layers offering a selector (see inputVariantItems); on its "All" entry the size cell
    # shows a percent of the sizes the layer is drawn with
    VARIANT_SELECTOR_IDENTIFIERS = (
        LINK_LAYER_IDENTIFIERS
        | frozenset(ELEMENT_TYPES)
        | frozenset({
            "qgisred_serviceconnections", "qgisred_junctions", "qgisred_sources", "qgisred_meters",
            TREE_NODES_IDENTIFIER,
        })
    )

    # Node layers drawn as a frame SVG over a water SVG: the color edits the water half
    WATER_MARKER_IDENTIFIERS = frozenset({"qgisred_reservoirs", "qgisred_tanks"})

    INPUT_LAYER_IDENTIFIERS = frozenset({
        "qgisred_pipes", "qgisred_pumps", "qgisred_valves",
        "qgisred_junctions", "qgisred_reservoirs", "qgisred_tanks",
        "qgisred_sources", "qgisred_serviceconnections",
        "qgisred_isolationvalves", "qgisred_meters", "qgisred_demands"
    })

    # ============================================================
    # INITIALIZATION
    # ============================================================

    def __init__(self, parent=None):
        super(QGISRedLegendsDialog, self).__init__(parent)
        self.setupUi(self)
        self.initializeProperties()
        self.initializeUi()
        self.connectSignals()
        self.loadInitialState()

        from qgis.PyQt.QtWidgets import QComboBox
        for combo in self.findChildren(QComboBox):
            QGISRedUIUtils.applyComboStyle(combo)
        self.lockOptionsColumnWidths()
        self.resizeToFitContents()

    def lockOptionsColumnWidths(self):
        """The wizard keeps one width for graduated and categorized legends, so the table does too.

        Interval Range is left out: it only shows for fixed intervals, and would widen every legend.
        """
        labels = (self.labelClass, self.labelClassOrder, self.labelMode, self.labelBorder, self.labelSizes,
                  self.labelSizeValue, self.labelSpinMin, self.labelColors, self.labelFillOpacity)
        self.optionsGrid.setColumnMinimumWidth(0, max(label.sizeHint().width() for label in labels))

        def width(widget):
            # A minimum width set in the .ui wins over a narrower size hint
            return max(widget.sizeHint().width(), widget.minimumWidth())

        spacing = max(self.classControlsLayout.spacing(), 0)
        classButtons = width(self.btClassPlus) + width(self.btClassMinus)
        countText = self.tr("(%1 classes)").replace("%1", "000")
        categorizedClassesRow = (width(self.cbClasses) + classButtons + 3 * spacing
                                 + self.labelClassCount.fontMetrics().horizontalAdvance(countText))
        graduatedClassesRow = width(self.leClassCount) + classButtons + 2 * spacing
        rowWidths = [categorizedClassesRow, graduatedClassesRow]
        rowWidths += [width(widget) for widget in (self.cbClassOrder, self.cbMode, self.cbSizes)]
        self.optionsGrid.setColumnMinimumWidth(1, max(rowWidths))

    def resizeToFitContents(self):
        # The scroll area adjusts to its contents, so the dialog's own size hint
        # already accounts for the full editor content plus header and buttons.
        hint = self.sizeHint()
        self.resize(max(self.width(), hint.width() + 4), max(self.height(), hint.height() + 4))

    def initializeProperties(self):
        self.currentFieldType = self.FIELD_TYPE_UNKNOWN
        self.currentFieldName = None
        self.currentLayer = None
        self.pluginFolder = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        self.factorPreviewAnchors = {}
        self.originalRenderer = None
        self._workingRenderer = None
        self._sourceRuleRenderer = None
        self._syncedSiblingIds = set()
        self.availableUniqueValues = []
        self.usedUniqueValues = []
        self.addClassBeforeSelection = False
        self.layerTreeViewConnection = None
        self.layerTreeRoot = None
        self.style = None
        self.lastValidLayerId = None
        self.lastValidLayerIdentifier = None
        self.layerListRefreshPending = False
        self.restoredLegacyStyle = False
        self.initialRenderers = {}
        self.isClosing = False
        self.closeResult = QDialog.DialogCode.Rejected
        self.hasAppliedChanges = False
        self.appliedLayerIds = set()
        self.hasUnappliedEdits = False
        self.lastGroupIndex = -1
        self.lastVariantIndex = 0

        self.parentPlugin = None
        self.qgisInterface = None
        self.projectDirectory = ""
        self.networkName = ""
        self.utils = None
        self.fieldUtils = None
        self.fsUtils = None
        self.paletteEmulator = QGISRedPaletteEmulator(self)
        self.sizePaletteEmulator = QGISRedSizePaletteEmulator(self)
        self.previousClassificationMode = None
        self.previousSizeMode = None
        self.discardProportionalSizes = False

    # ============================================================
    # RESULTS LAYER DETECTION AND VALUE EXTRACTION
    # ============================================================

    def isResultsLayer(self):
        """Check if the current layer is a results layer."""
        if not self.currentLayer:
            return False
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        if not identifier:
            return False
        return identifier.startswith("qgisred_link_") or identifier.startswith("qgisred_node_")

    def isLinkResultLayer(self):
        """Check if current layer is a Link result layer."""
        if not self.currentLayer:
            return False
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        return identifier and identifier.startswith("qgisred_link_")

    def isNodeResultLayer(self):
        """Check if current layer is a Node result layer."""
        if not self.currentLayer:
            return False
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        return identifier and identifier.startswith("qgisred_node_")

    def isInputLayer(self):
        """Check if the current layer is an input (model element) layer."""
        if not self.currentLayer:
            return False
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        if not identifier:
            return False
        return identifier in self.INPUT_LAYER_IDENTIFIERS

    def isSizeOnlyQueryLayer(self):
        """Check if the current layer is a query layer editable for size only."""
        if not self.currentLayer:
            return False
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        return identifier in self.SIZE_ONLY_QUERY_IDENTIFIERS

    def isSingleEditableQueryLayer(self):
        """Check if the current layer is a query layer editable as a single symbol (color and size)."""
        if not self.currentLayer:
            return False
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        return identifier in self.SINGLE_EDITABLE_QUERY_IDENTIFIERS

    def hasToolDefinedClasses(self):
        if not self.currentLayer:
            return False
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        return bool(identifier) and str(identifier).startswith(self.TOOL_CLASS_IDENTIFIER_PREFIXES)

    def isQueryLayer(self, layer):
        """Check whether the layer belongs to one of the query families by identifier prefix."""
        identifier = layer.customProperty("qgisred_identifier") if layer else None
        return bool(identifier) and identifier.startswith(self.QUERY_LAYER_IDENTIFIER_PREFIXES)

    def getResultFieldMapping(self):
        """Map layer identifier to field name in the 'All' shapefile."""
        mapping = {
            "qgisred_link_flow": "Flow",
            "qgisred_link_velocity": "Velocity",
            "qgisred_link_headloss": "HeadLoss",
            "qgisred_link_unitheadloss": "UnitHeadLo",
            "qgisred_link_status": "Status",
            "qgisred_link_frictionfactor": "FricFactor",
            "qgisred_link_reactionrate": "ReactRate",
            "qgisred_link_quality": "Quality",
            "qgisred_node_demand": "Demand",
            "qgisred_node_head": "Head",
            "qgisred_node_pressure": "Pressure",
            "qgisred_node_quality": "Quality",
        }
        if not self.currentLayer:
            return None
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        return mapping.get(identifier)

    def getResultsAllShapefilePath(self):
        """Get path to the corresponding 'All' shapefile for results layers."""
        if not self.projectDirectory or not self.networkName:
            return None

        resultsDir = os.path.join(self.projectDirectory, DIR_RESULTS)

        if self.isLinkResultLayer():
            return os.path.join(resultsDir, f"{self.networkName}_Base_Link_All.shp")
        elif self.isNodeResultLayer():
            return os.path.join(resultsDir, f"{self.networkName}_Base_Node_All.shp")
        return None

    def loadResultsAllLayer(self):
        """Load the 'All' shapefile as a temporary QgsVectorLayer."""
        shapefilePath = self.getResultsAllShapefilePath()
        if not shapefilePath or not os.path.exists(shapefilePath):
            return None

        layer = QgsVectorLayer(shapefilePath, "temp_results_all", "ogr")
        return layer if layer.isValid() else None

    def getResultsNumericValues(self):
        """Get numeric values from the 'All' shapefile for results layers."""
        allLayer = self.loadResultsAllLayer()
        if not allLayer:
            return []

        fieldName = self.getResultFieldMapping()
        if not fieldName:
            del allLayer
            return []

        fieldIdx = allLayer.fields().indexOf(fieldName)
        if fieldIdx < 0:
            del allLayer
            return []

        values = []
        for feature in allLayer.getFeatures():
            with suppress(Exception):
                val = float(feature[fieldName])
                values.append(val)

        del allLayer
        return sorted(values)

    def getResultsUniqueValues(self):
        """Get unique values from the 'All' shapefile for categorical results."""
        allLayer = self.loadResultsAllLayer()
        if not allLayer:
            return []

        fieldName = self.getResultFieldMapping()
        if not fieldName:
            del allLayer
            return []

        fieldIdx = allLayer.fields().indexOf(fieldName)
        if fieldIdx < 0:
            del allLayer
            return []

        values = set()
        for feature in allLayer.getFeatures():
            value = feature[fieldName]
            values.add(str(value) if value is not None else "NULL")

        specialValues = ["NULL", "#NA"]
        regularValues = [v for v in values if v not in specialValues]
        foundSpecials = [v for v in specialValues if v in values]

        del allLayer
        return sorted(regularValues) + foundSpecials

    def config(self, qgisInterface, projectDirectory, networkName, parentPlugin):
        self.parentPlugin = parentPlugin
        self.qgisInterface = qgisInterface
        self.projectDirectory = projectDirectory
        self.networkName = networkName
        self.utils = QGISRedIdentifierUtils(projectDirectory, networkName, qgisInterface)
        self.fieldUtils = QGISRedFieldUtils(projectDirectory, networkName, qgisInterface)
        self.fsUtils = QGISRedFileSystemUtils(projectDirectory, networkName, qgisInterface)

        if self.currentLegendLayer():
            self.onLayerChanged(self.currentLegendLayer())

    # ============================================================
    # UI INITIALIZATION
    # ============================================================

    def initializeUi(self):
        self.configureWindow()
        self.setupAppearanceWarning()
        self.setupTableView()
        self.setupClassCountField()
        self.setupClassesScopeCombo()
        self.setupClassOrderCombo()
        self.setupAddClassMenu()
        self.setupInputRestrictionNotice()
        self.populateClassificationModes()
        self.populateLegendTypes()
        self.populateGroups()
        self.setupVariantCombo()
        self.loadStyleDatabase()
        self.setupAdvancedUi()
        self.applyConsistentStyling()
        self.setupStyleMenus()
        self.setupStyleLibrarySelector()
        self.setupTooltips()
        self.hideIntervalControls()
        self.installEventFilter(self)
        self.setupDeleteShortcut()

    # Row 3 of dialogLayout: right below the caption and above the classes table, which is where
    # the warning has always been shown.
    APPEARANCE_WARNING_ROW = 3

    def setupAppearanceWarning(self):
        """Places the shared QGISRedBanner where the hand-built warning widget used to live."""
        self.appearanceWarningBanner = QGISRedBanner(self)
        self.dialogLayout.insertWidget(self.APPEARANCE_WARNING_ROW, self.appearanceWarningBanner)
        # Outcomes of Save, Load and Add all values, so they need no message box
        self.noticeBanner = QGISRedBanner(self)
        self.dialogLayout.insertWidget(self.APPEARANCE_WARNING_ROW + 1, self.noticeBanner)

    def showNotice(self, text, level=0):
        self.noticeBanner.pushMessage(self.tr("Legend"), text, level=level, duration=8)

    def setupDeleteShortcut(self):
        shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.tableView)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.removeSelectedClassesByKey)

    def removeSelectedClassesByKey(self):
        if self.btClassMinus.isEnabled() and self.btClassMinus.isVisible():
            self.removeClass()

    def configureWindow(self):
        self.setWindowIcon(QIcon(":/images/iconLegends.svg"))
        self.setWindowTitle(self.tr("QGISRed: Legend editor"))
        # Owned by the QGIS window instead of always on top: it still stays above QGIS, and the
        # questions QGIS asks (removing a group, for one) are no longer hidden behind it
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint)
        # Its owner would otherwise keep every closed editor alive
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.btClassPlus.setIcon(QIcon(":/images/iconClassAdd.svg"))
        self.btClassMinus.setIcon(QIcon(":/images/iconClassRemove.svg"))

    def setupTableView(self):
        self.tableView.setColumnCount(5)
        self.tableView.setHorizontalHeaderLabels(["", self.tr("Color"), self.tr("Size (mm)"), self.tr("Value"), self.tr("Legend")])
        self.rowSelectionFilter = QGISRedRowSelectionFilter(self.tableView)

        header = self.tableView.horizontalHeader()
        # The headers of a selected row would turn bold, which reads as a state the table does not have
        header.setHighlightSections(False)

        # Visibility checkbox
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.tableView.setColumnWidth(0, 30)

        # Color
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tableView.setColumnWidth(1, self.COLOR_COLUMN_WIDTH)

        # Size
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tableView.setColumnWidth(2, 75)

        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)  # Value
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)  # Legend

        self.tableView.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tableView.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tableView.setAlternatingRowColors(False)
        self.tableView.verticalHeader().setVisible(False)
        self.tableView.setShowGrid(True)
        self.applyTableStylesheet()

    def applyTableStylesheet(self):
        stylesheet = """
            QTableWidget {background-color: white;gridline-color: #d0d0d0;
            selection-background-color: #3399ff;selection-color: white;border: 1px solid #d0d0d0;
            font-size: %(fontSize)s;}
            QTableWidget::item {border-bottom: 1px solid #d0d0d0;padding: 0px;}
            QTableWidget::item:selected {background-color: #3399ff;}
            QHeaderView::section {background-color: #f0f0f0;padding: 4px;border: 1px solid #d0d0d0;
            font-size: %(fontSize)s;}
        """ % {"fontSize": self.CONTROL_FONT_SIZE}
        self.tableView.setStyleSheet(stylesheet)

    def setupClassCountField(self):
        self.leClassCount.setMinimum(0)
        self.leClassCount.setMaximum(self.MAX_CLASSES)
        self.leClassCount.valueChanged.connect(self.onClassCountChanged)
        self.classCountRowVisible = False
        self.setClassCountEditable(False)

    def setupClassesScopeCombo(self):
        """Categorized legends: the classes shown now, or one class for every value of the layer."""
        # Plural in the languages that agree with "classes" (Actuales, Todas)
        self.cbClasses.addItem(self.tr("Current", "classes"), "current")
        self.cbClasses.addItem(self.tr("All", "classes"), "all")
        self.cbClasses.setToolTip(
            self.tr("Current: the classes shown in the table.\nAll: a class for every value of the layer.")
        )
        self.cbClasses.currentIndexChanged.connect(self.onClassesScopeChanged)

    def currentClassesScope(self):
        classesCombo = getattr(self, "cbClasses", None)
        return classesCombo.currentData() if classesCombo is not None else "current"

    def setClassesScope(self, scope):
        """Selects Current or All without adding classes."""
        index = self.cbClasses.findData(scope)
        if index < 0 or index == self.cbClasses.currentIndex():
            return
        self.cbClasses.blockSignals(True)
        self.cbClasses.setCurrentIndex(index)
        self.cbClasses.blockSignals(False)

    def syncClassesScopeToValues(self):
        """All once every value of the layer has its class, Current while some are missing."""
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.setClassesScope("current" if self.availableUniqueValues else "all")

    def onClassesScopeChanged(self, _index=None):
        if self.currentClassesScope() != "all":
            return
        if self.availableUniqueValues:
            self.classifyMissingUniqueValues()
        # Values left out (limit reached, adding cancelled) mean the classes are not all there
        if self.availableUniqueValues:
            self.setClassesScope("current")

    def setupClassOrderCombo(self):
        # "none" keeps the classes in the order the table shows them
        self.cbClassOrder.addItem(self.tr("Current"), "none")
        self.cbClassOrder.addItem(self.tr("Ascending"), "ascending")
        self.cbClassOrder.addItem(self.tr("Descending"), "descending")
        self.cbClassOrder.setToolTip(self.tr("Order of the classes: as they are now, or sorted by their values"))
        self.cbClassOrder.currentIndexChanged.connect(self.onClassOrderChanged)

    def onClassOrderChanged(self, _index=None):
        self.sortTableRowsByClassOrder()
        self.updateButtonStates()

    def setClassOrderSilently(self, classOrder):
        """Selects an order without sorting the table again."""
        index = self.cbClassOrder.findData(classOrder)
        if index < 0 or index == self.cbClassOrder.currentIndex():
            return
        self.cbClassOrder.blockSignals(True)
        self.cbClassOrder.setCurrentIndex(index)
        self.cbClassOrder.blockSignals(False)

    def setupAddClassMenu(self):
        """Main click adds below the selection; the arrow opens the other insert options."""
        addMenu = QMenu(self)
        addMenu.addAction(self.tr("Add class below the selection"), self.onAddClassClicked)
        addMenu.addAction(self.tr("Add class above the selection"), self.addClassAboveSelection)
        self.actionAddOtherValues = addMenu.addAction(self.tr('Add "Other values" class'), self.ensureOtherValuesCategory)
        self.btClassPlus.setMenu(addMenu)
        self.btClassPlus.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)

    def setupInputRestrictionNotice(self):
        self.labelInputRestriction = QLabel(self)
        self.labelInputRestriction.setWordWrap(True)
        self.labelInputRestriction.setMaximumWidth(260)
        self.labelInputRestriction.setText(self.tr("Single symbol layer: no size or color classes."))
        font = self.labelInputRestriction.font()
        font.setItalic(True)
        self.labelInputRestriction.setFont(font)
        self.labelInputRestriction.setVisible(False)
        self.optionsPanelLayout.insertWidget(0, self.labelInputRestriction)

    def setupVariantCombo(self):
        self.cbVariant.currentIndexChanged.connect(self.onVariantChanged)
        self.labelVariant.setVisible(False)
        self.cbVariant.setVisible(False)

    def inputVariantItems(self, identifier):
        """(label, [(text, data)]) of the selector for input layers with several editable variants, or None."""
        if identifier == "qgisred_meters":
            names = self.meterTypeNames()
            return self.tr("Meter type"), [(self.tr("All types"), None)] + [(names[t], t) for t in self.METER_TYPES]
        if identifier == "qgisred_junctions":
            return self.tr("Demand"), [
                (self.tr("All"), None), (self.tr("Outflows (> 0)"), "positive"), (self.tr("Inflows (< 0)"), "negative")
            ]
        if identifier == "qgisred_sources":
            return self.tr("Source type"), [(self.tr("All types"), None)] + [(getSourceTypeName(t), t) for t in self.SOURCE_TYPES]
        if identifier == "qgisred_serviceconnections":
            return self.tr("Component"), [
                (self.tr("All"), None), (self.tr("Line"), "line"), (self.tr("Demand circle"), "circle")
            ]
        if identifier in self.LINK_LAYER_IDENTIFIERS:
            return self.tr("Component"), [
                (self.tr("All"), None), (self.tr("Line"), "line"), (self.tr("Marker"), "marker")
            ]
        if identifier == self.TREE_NODES_IDENTIFIER:
            return self.tr("Node"), [
                (self.tr("All"), None), (self.tr("Junctions"), "junction"), (self.tr("Root node"), "root")
            ]
        if identifier in self.ELEMENT_TYPES:
            names = self.elementTypeNames()
            elementItems = [(names[t], t) for t in self.ELEMENT_TYPES[identifier]]
            return self.tr("Element"), [(self.tr("All"), None)] + elementItems
        return None

    def meterTypeNames(self):
        return {
            "Countermeter": self.tr("Countermeter"),
            "DifferentialManometer": self.tr("Differential Manometer"),
            "EnergySensor": self.tr("Energy Sensor"),
            "Flowmeter": self.tr("Flowmeter"),
            "LevelSensor": self.tr("Level Sensor"),
            "Manometer": self.tr("Manometer"),
            "QualitySensor": self.tr("Quality Sensor"),
            "StatusSensor": self.tr("Status Sensor"),
            "Tachometer": self.tr("Tachometer"),
            "ValveOpening": self.tr("Valve Opening"),
        }

    def elementTypeNames(self):
        return {
            "JUNCTION": self.tr("Junctions"),
            "CONNECTION": self.tr("Service Connections"),
        }

    def getSelectedVariant(self):
        """Data of the selected variant (meter type, demand sign, ...), or None."""
        if not hasattr(self, "cbVariant"):
            return None
        return self.cbVariant.currentData()

    def isLinkMarkerComponentSelected(self):
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        return identifier in self.LINK_LAYER_IDENTIFIERS and self.getSelectedVariant() == "marker"

    def isMarkerComponentSelected(self):
        """The marker drawn along the line is being edited: a link icon or the service connection demand circle."""
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        return self.isLinkMarkerComponentSelected() or (
            identifier == "qgisred_serviceconnections" and self.getSelectedVariant() == "circle"
        )

    def updateVariantControls(self, identifier=None):
        if not hasattr(self, "cbVariant"):
            return
        variant = self.inputVariantItems(identifier) if identifier else None
        self.cbVariant.blockSignals(True)
        self.cbVariant.clear()
        if variant:
            label, items = variant
            self.labelVariant.setText(label)
            for text, data in items:
                self.cbVariant.addItem(text, data)
        self.cbVariant.blockSignals(False)
        self.lastVariantIndex = self.cbVariant.currentIndex()
        self.labelVariant.setVisible(variant is not None)
        self.cbVariant.setVisible(variant is not None)

    def onVariantChanged(self):
        if not self.confirmDiscardEdits():
            self.cbVariant.blockSignals(True)
            self.cbVariant.setCurrentIndex(self.lastVariantIndex)
            self.cbVariant.blockSignals(False)
            return
        self.lastVariantIndex = self.cbVariant.currentIndex()
        if self.currentLayer and (self.isInputLayer() or self.isTreeNodesLayer() or self.isElementLayer()):
            self.showLayerLegendInTable()

    def showLayerLegendInTable(self):
        self.populateLegendTable()
        self.updateInputElementColumnRestrictions()
        self.clearLegendEdited()

    def isTreeNodesLayer(self):
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        return identifier == self.TREE_NODES_IDENTIFIER

    def isElementLayer(self):
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        return identifier in self.ELEMENT_TYPES

    def isFixedLegendLayer(self):
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        return identifier in self.FIXED_LEGEND_CLASSES

    def isFactorCell(self):
        """The size cell shows a percent of the current sizes: every class of a fixed legend, and a
        single-symbol legend whose selector is on All."""
        if self.isFixedLegendLayer():
            return True
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        return (
            identifier in self.VARIANT_SELECTOR_IDENTIFIERS
            and self.currentFieldType == self.FIELD_TYPE_SINGLE
            and self.getSelectedVariant() is None
        )

    def setupAdvancedUi(self):
        self.setupSizeControls()
        self.setupColorControls()
        self.setupColorRampButton()
        self.setupFillControls()
        self.onSizeModeChanged()
        self.onColorModeChanged()

    BORDER_MODE_NONE = "none"
    BORDER_MODE_BLACK = "black"
    BORDER_MODE_FILL = "fill"
    BORDER_MODE_DARKER = "darker"

    def setupFillControls(self):
        """Polygon legends: one opacity and one border for every class, pushed to the rows."""
        borderModes = [
            (self.tr("No border"), self.BORDER_MODE_NONE),
            (self.tr("Black"), self.BORDER_MODE_BLACK),
            (self.tr("Fill color"), self.BORDER_MODE_FILL),
            (self.tr("Darker than the fill"), self.BORDER_MODE_DARKER),
        ]
        for text, mode in borderModes:
            self.cbBorder.addItem(text, mode)
        self.spinFillOpacity.setSuffix(" %")
        self.spinFillOpacity.setToolTip(self.tr("Opacity of every fill: 100 % is solid, 0 % invisible."))
        self.spinBorderWidth.setSuffix(" " + self.tr("mm"))
        self.spinBorderWidth.setToolTip(self.tr("Width of the border of every class."))
        self.cbBorder.currentIndexChanged.connect(self.onBorderModeChanged)
        self.spinFillOpacity.valueChanged.connect(self.applyFillOpacityToTable)
        self.spinBorderWidth.valueChanged.connect(self.applyBorderWidthToTable)
        self.updateFillControlsVisibility()

    def currentBorderMode(self):
        return self.cbBorder.currentData() if hasattr(self, "cbBorder") else self.BORDER_MODE_BLACK

    def updateFillControlsVisibility(self):
        isFill = self.getGeometryHint() == "fill"
        for widget in (self.line_8, self.labelFillOpacity, self.spinFillOpacity, self.labelBorder, self.cbBorder):
            widget.setVisible(isFill)
        # Every drawn border has a width; only "No border" has nothing to size
        self.spinBorderWidth.setVisible(isFill and self.currentBorderMode() != self.BORDER_MODE_NONE)
        # The border takes the place of the sizes, which a fill does not have
        self.updateSizeControlsVisibility()

    def onBorderModeChanged(self):
        self.updateFillControlsVisibility()
        self.markLegendEdited()

    def applyFillOpacityToTable(self, percent):
        for row in range(self.tableView.rowCount()):
            colorContainer = self.tableView.cellWidget(row, 1)
            opacityWidget = colorContainer.findChild(QGISRedOpacityPercentSpinBox) if colorContainer else None
            if opacityWidget:
                opacityWidget.setValue(percent)
        self.markLegendEdited()

    def applyBorderWidthToTable(self, width):
        self.applySizesToTable([width] * self.tableView.rowCount())
        self.markLegendEdited()

    def showFillControlsFromRenderer(self):
        """The global fill controls start from the first class the table shows."""
        if self.getGeometryHint() != "fill":
            return
        symbol = self._firstShownSymbol()
        if symbol is None:
            return
        for control in (self.cbBorder, self.spinFillOpacity, self.spinBorderWidth):
            control.blockSignals(True)
        self.cbBorder.setCurrentIndex(self.cbBorder.findData(self.detectBorderMode(symbol)))
        self.spinFillOpacity.setValue(round(symbol.color().alpha() * 100 / 255))
        self.spinBorderWidth.setValue(self._getFillStrokeWidth(symbol))
        for control in (self.cbBorder, self.spinFillOpacity, self.spinBorderWidth):
            control.blockSignals(False)
        self.updateFillControlsVisibility()

    def _firstShownSymbol(self):
        # A clone: the class it is read from is a temporary that dies with this call
        renderer = self._workingRenderer or (self.currentLayer.renderer() if self.currentLayer else None)
        if renderer is None:
            return None
        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            classes = renderer.categories()
        elif isinstance(renderer, QgsGraduatedSymbolRenderer):
            classes = renderer.ranges()
        else:
            symbol = renderer.symbol() if hasattr(renderer, "symbol") else None
            return symbol.clone() if symbol is not None else None
        symbol = classes[0].symbol() if classes else renderer.sourceSymbol()
        return symbol.clone() if symbol is not None else None

    def setupSizeControls(self):
        # The item data is the mode the code and the saved strategies go by
        sizeModes = [
            (self.tr("Manual"), "Manual"),
            (self.tr("Equal"), "Equal"),
            (self.tr("Linear"), "Linear"),
            (self.tr("Quadratic"), "Quadratic"),
            (self.tr("Exponential"), "Exponential"),
            (self.tr("Proportional to Value"), "Proportional to Value"),
        ]
        for text, mode in sizeModes:
            self.cbSizes.addItem(text, mode)
        self.cbSizes.currentIndexChanged.connect(self.onSizeModeChanged)
        for sizeSpinBox in (self.spinSizeEqual, self.spinSizeMin, self.spinSizeMax):
            sizeSpinBox.setSuffix(" " + self.tr("mm"))
        self.spinSizeEqual.valueChanged.connect(self.applySizeLogic)
        self.spinSizeMin.valueChanged.connect(self.applySizeLogic)
        self.spinSizeMin.valueChanged.connect(self.updateSizeSpinBoxConstraints)
        self.spinSizeMax.valueChanged.connect(self.applySizeLogic)
        self.spinSizeMax.valueChanged.connect(self.updateSizeSpinBoxConstraints)
        self.ckSizeInvert.toggled.connect(self.applySizeLogic)
        for sizeControl in (self.spinSizeEqual, self.spinSizeMin, self.spinSizeMax):
            sizeControl.valueChanged.connect(self.markLegendEdited)
        self.ckSizeInvert.toggled.connect(self.markLegendEdited)
        self.updateSizeSpinBoxConstraints()

    def currentSizeMode(self):
        return self.cbSizes.currentData() if hasattr(self, "cbSizes") else "Manual"

    def setupColorControls(self):
        self.populateColorModes()
        self.cbColors.currentIndexChanged.connect(self.onColorModeChanged)
        self.btColorEqual.setColor(QColor("red"))
        self.btColorEqual.colorChanged.connect(self.applyColorLogic)
        self.ckColorInvert.toggled.connect(self.applyColorLogic)
        self.btRefreshColors.setIcon(QIcon(":/images/themes/default/mActionRefresh.svg"))
        self.btRefreshColors.clicked.connect(lambda: self.applyColorLogic(forceRefresh=True))
        self.btColorEqual.colorChanged.connect(self.markLegendEdited)
        self.ckColorInvert.toggled.connect(self.markLegendEdited)
        self.btRefreshColors.clicked.connect(self.markLegendEdited)

    def populateColorModes(self):
        # The item data is the mode the code goes by; ramps and palettes go by their kind.
        colorModes = [
            (self.tr("Manual"), "Manual"),
            (self.tr("Equal"), "Equal"),
            (self.tr("Random"), "Random"),
            (self.tr("2 colors Ramps"), RAMP_KIND_TWO_COLORS),
            (self.tr("3 colors Ramps"), RAMP_KIND_THREE_COLORS),
            (self.tr("> 3 colors Ramps"), RAMP_KIND_MORE_COLORS),
            (self.tr("Span Palettes"), PALETTE_KIND_SPAN),
            (self.tr("Sequential Palettes"), PALETTE_KIND_SEQUENTIAL),
            (self.tr("Labeled Palettes"), PALETTE_KIND_LABELED),
        ]
        self.colorModeTexts = dict((mode, text) for text, mode in colorModes)
        for text, mode in colorModes:
            self.cbColors.addItem(text, mode)

    def currentColorMode(self):
        return self.cbColors.currentData() if hasattr(self, "cbColors") else "Manual"

    def setColorMode(self, mode):
        self.cbColors.setCurrentIndex(self.cbColors.findData(mode))

    @staticmethod
    def isRampOrPaletteMode(mode):
        return mode in RAMP_KINDS or mode in PALETTE_KINDS

    def refreshColorModeItems(self):
        """Disable the kinds the library has nothing for, and Labeled where classes are numbers."""
        isNumeric = self.currentFieldType == self.FIELD_TYPE_NUMERIC
        for row in range(self.cbColors.count()):
            mode = self.cbColors.itemData(row)
            if not self.isRampOrPaletteMode(mode):
                continue
            reason = None
            if not self.loadColorRampsOfKind(mode):
                reason = self.tr("The style library has no ramps of this kind")
            elif isNumeric and mode == PALETTE_KIND_LABELED:
                reason = self.tr("Labeled palettes need classes with text values")
            self.cbColors.model().item(row).setEnabled(reason is None)
            self.cbColors.setItemData(row, reason, Qt.ItemDataRole.ToolTipRole)

    def recommendedColorMode(self):
        """Palette kind that suits the legend: Span for numbers, Labeled when a labeled
        palette knows the values of the classes, Sequential for any other categories."""
        if self.currentFieldType == self.FIELD_TYPE_NUMERIC:
            return PALETTE_KIND_SPAN
        if self.currentFieldType != self.FIELD_TYPE_CATEGORICAL:
            return None
        return PALETTE_KIND_LABELED if self.findMatchingLabeledPalette() else PALETTE_KIND_SEQUENTIAL

    def updateRecommendedColorMode(self):
        recommended = self.recommendedColorMode()
        for row in range(self.cbColors.count()):
            mode = self.cbColors.itemData(row)
            isRecommended = mode == recommended
            font = self.cbColors.font()
            font.setBold(isRecommended)
            self.cbColors.setItemData(row, font, Qt.ItemDataRole.FontRole)
            text = self.colorModeTexts[mode]
            if isRecommended:
                text = self.tr("%1 (recommended)").replace("%1", text)
                self.cbColors.setItemData(row, self.tr("Recommended for this legend"), Qt.ItemDataRole.ToolTipRole)
            elif self.cbColors.model().item(row).isEnabled():
                self.cbColors.setItemData(row, None, Qt.ItemDataRole.ToolTipRole)
            self.cbColors.setItemText(row, text)

    def findMatchingLabeledPalette(self):
        """Name of the labeled palette that knows at least half of the legend's values, or None."""
        values = [value for value in self.legendClassValues() if value != self.tr("Other Values")]
        bestName, bestShare = None, 0.0
        for name, palette in self.loadColorRampsOfKind(PALETTE_KIND_LABELED).items():
            labels = [label for _color, label in palette.fetchColors()]
            known = [value for value in values if QGISRedStylingUtils.labeledPaletteIndex(labels, value) is not None]
            share = len(known) / len(values) if values else 0.0
            if share > bestShare:
                bestName, bestShare = name, share
        return bestName if bestShare >= 0.5 else None

    def legendClassValues(self):
        rowValues = [self.getRowClassValue(row) for row in range(self.tableView.rowCount())]
        return [value for value in rowValues if value] + list(getattr(self, "availableUniqueValues", []))

    def getRowClassValue(self, row):
        valueWidget = self.tableView.cellWidget(row, 3)
        return valueWidget.text() if isinstance(valueWidget, QLineEdit) else ""

    def setupColorRampButton(self):
        self.btnColorRamp = QGISRedColorRampSelector(self)
        self.btnColorRamp.setVisible(False)
        self.palletesHorizontalLayout.addWidget(self.btnColorRamp)
        self.btnColorRamp.rampChanged.connect(self.onCustomColorChanged)
        self.btnColorRamp.aboutToShowPopup.connect(self.refreshColorRamps)

    def applyConsistentStyling(self):
        comboStyle = "QComboBox { background-color: white; }"
        spinStyle = (
            "QSpinBox, QDoubleSpinBox { background-color: white; font-size: %s; }" % self.CONTROL_FONT_SIZE
        )

        self.cbGroups.setStyleSheet(comboStyle)
        self.cbLegendLayer.setStyleSheet(comboStyle)
        self.cbMode.setStyleSheet(comboStyle)
        self.cbLegendsType.setStyleSheet(comboStyle)
        self.cbSizes.setStyleSheet(comboStyle)
        self.cbColors.setStyleSheet(comboStyle)

        self.spinIntervalRange.setStyleSheet(spinStyle)
        self.spinSizeEqual.setStyleSheet(spinStyle)
        self.spinSizeMin.setStyleSheet(spinStyle)
        self.spinSizeMax.setStyleSheet(spinStyle)
        self.leClassCount.setStyleSheet(spinStyle)

        self.applySubOptionStyling()

    def applySubOptionStyling(self):
        # Sub-option captions (Min, Max, Value, Interval Range, Invert) read as
        # secondary to the section labels: italic.
        subOptionWidgets = [
            self.labelIntervalRange,
            self.labelSizeValue,
            self.labelSpinMin,
            self.labelSpinMax,
            self.ckSizeInvert,
            self.ckColorInvert,
        ]
        for widget in subOptionWidgets:
            font = widget.font()
            font.setItalic(True)
            widget.setFont(font)

    def setupStyleMenus(self):
        loadMenu = QMenu(self)
        loadMenu.addAction(self.tr("Project style"), self.loadProjectStyle)
        loadMenu.addAction(self.tr("Global style"), self.loadGlobalStyle)
        loadMenu.addAction(self.tr("Default style"), self.loadDefaultStyle)
        loadMenu.addSeparator()
        self.actionRevertOriginal = loadMenu.addAction(self.tr("Revert to Original Legend"), self.revertToOriginalStyle)
        self.actionRevertOriginal.setToolTip(self.tr("Restore the legend the layer had when this dialog was opened"))
        self.btLoadMenu.setMenu(loadMenu)

        saveMenu = QMenu(self)
        saveMenu.setToolTipsVisible(True)
        applyNote = self.tr("Saves the legend as shown in the dialog; the layer itself only changes with Apply")
        actionSaveProject = saveMenu.addAction(self.tr("To project…"), self.saveProjectStyle)
        actionSaveProject.setToolTip(applyNote)
        actionSaveGlobal = saveMenu.addAction(self.tr("To global…"), self.saveGlobalStyle)
        actionSaveGlobal.setToolTip(applyNote)
        self.btSaveMenu.setMenu(saveMenu)

    def setupStyleLibrarySelector(self):
        self.cbStyleLibrary.addItem(self.tr("Use default"), STYLE_LIBRARY_DEFAULT)
        self.cbStyleLibrary.addItem(self.tr("Use own"), STYLE_LIBRARY_OWNER)
        self.cbStyleLibrary.blockSignals(True)
        self.cbStyleLibrary.setCurrentIndex(self.cbStyleLibrary.findData(QGISRedStylingUtils.selectedStyleLibrary()))
        self.cbStyleLibrary.blockSignals(False)
        self.cbStyleLibrary.currentIndexChanged.connect(self.onStyleLibraryChanged)
        self.btEditStyleLibrary.clicked.connect(self.openStyleManager)
        # The button keeps its place while hidden, so the row does not shift when it shows
        buttonPolicy = self.btEditStyleLibrary.sizePolicy()
        buttonPolicy.setRetainSizeWhenHidden(True)
        self.btEditStyleLibrary.setSizePolicy(buttonPolicy)
        self.updateStyleLibraryButton()

    def updateStyleLibraryButton(self):
        self.btEditStyleLibrary.setVisible(self.cbStyleLibrary.currentData() == STYLE_LIBRARY_OWNER)
        self.btEditStyleLibrary.setEnabled(bool(self.colorRampKinds))

    def onStyleLibraryChanged(self):
        QGISRedStylingUtils.setSelectedStyleLibrary(self.cbStyleLibrary.currentData())
        self.onStyleLibraryEdited()
        self.updateStyleLibraryButton()

    def openStyleManager(self):
        """The Style Manager on the owner library: ramps, palettes and symbols edited there are offered at once."""
        QGISRedStylingUtils.ensureOwnerStyleDatabase()
        # Each save in the manager is announced by this very object, so it has to outlive the reloads it triggers.
        editedStyle = self.style
        QgsStyleManagerDialog(editedStyle, self).exec_()
        self.disconnectStyleLibrarySignals(editedStyle)
        self.onStyleLibraryEdited()

    def onStyleLibraryEdited(self):
        """Reread the library and recolour the classes so an edited palette shows at once."""
        self.refreshColorRamps()
        if self.btnColorRamp.activeRampName not in self.btnColorRamp.colorRampCache:
            return
        self.applyColorLogic(forceRefresh=True)
        self.markLegendEdited()

    def connectStyleLibrarySignals(self, style):
        for signal in (style.rampAdded, style.rampChanged, style.rampRemoved, style.rampRenamed):
            signal.connect(self.onStyleLibraryEdited)

    def disconnectStyleLibrarySignals(self, style):
        for signal in (style.rampAdded, style.rampChanged, style.rampRemoved, style.rampRenamed):
            with suppress(Exception):
                signal.disconnect(self.onStyleLibraryEdited)

    def setupTooltips(self):
        self.btClassMinus.setToolTip(self.tr("Remove selected class(es)"))
        self.btUp.setToolTip(self.tr("Move selected class up"))
        self.btDown.setToolTip(self.tr("Move selected class down"))

        if hasattr(self, "btRefreshColors"):
            self.btRefreshColors.setToolTip(self.tr("Refresh color ramp"))

        self.btLoadMenu.setToolTip(self.tr("Load a saved style or revert to the original legend"))
        self.btSaveMenu.setToolTip(self.tr("Save the current legend as a style"))
        self.cbStyleLibrary.setToolTip(self.tr("Library the ramps and palettes are taken from"))
        self.btEditStyleLibrary.setToolTip(self.tr("Edit own") + "\n"
                                           + self.tr("Add, edit or remove ramps, palettes and symbols of your library"))
        self.btAcceptLegend.setToolTip(self.tr("Apply changes to layer and close"))
        self.btApplyLegend.setToolTip(self.tr("Apply changes to layer"))
        self.btCancelLegend.setToolTip(self.tr("Close; asks whether to keep or revert the changes applied here"))

    def hideIntervalControls(self):
        self.labelIntervalRange.setVisible(False)
        self.spinIntervalRange.setVisible(False)

    def loadStyleDatabase(self):
        self.style = QgsStyle()
        self.colorRampKinds = {}
        dbPath = QGISRedStylingUtils.styleDatabasePath()

        if os.path.exists(dbPath):
            try:
                success = self.style.load(dbPath)
                if success:
                    self.connectStyleLibrarySignals(self.style)
                    self.colorRampKinds = {name: QGISRedStylingUtils.colorRampKind(self.style, name)
                                           for name in self.style.colorRampNames()}
                if not success:
                    QgsMessageLog.logMessage(
                        f"Failed to load style database: {dbPath}",
                        "QGISRed",
                        QGIS_WARNING,
                    )
            except Exception as e:
                QgsMessageLog.logMessage(
                    f"Error loading style database: {str(e)}",
                    "QGISRed",
                    QGIS_WARNING,
                )
        else:
            QgsMessageLog.logMessage(
                f"Style database not found: {dbPath}",
                "QGISRed",
                QGIS_INFO,
            )

    # ============================================================
    # SIGNAL CONNECTIONS
    # ============================================================

    def connectSignals(self):
        self.cbGroups.currentIndexChanged.connect(self.onGroupChanged)
        self.cbLegendLayer.currentIndexChanged.connect(self.onLayerComboChanged)
        self.btAcceptLegend.clicked.connect(self.acceptAndClose)
        self.btApplyLegend.clicked.connect(self.applyLegend)
        self.btCancelLegend.clicked.connect(self.cancelAndClose)
        self.cbMode.currentIndexChanged.connect(self.onModeChanged)
        self.cbLegendsType.currentIndexChanged.connect(self.onLegendTypeChanged)
        self.spinIntervalRange.valueChanged.connect(self.onIntervalRangeChanged)
        self.btClassPlus.clicked.connect(self.onAddClassClicked)
        self.btClassMinus.clicked.connect(self.removeClass)
        self.btUp.clicked.connect(self.moveClassUp)
        self.btDown.clicked.connect(self.moveClassDown)
        self.tableView.itemSelectionChanged.connect(self.updateButtonStates)
        self.connectLayerTreeSignal()
        self.connectProjectLayerSignals()

    def connectLayerTreeSignal(self):
        if iface and iface.layerTreeView():
            self.layerTreeViewConnection = iface.layerTreeView().currentLayerChanged.connect(self.onQgisLayerSelectionChanged)

    def connectProjectLayerSignals(self):
        # The layer combo is filled by hand, so it has to follow layers coming and going
        project = QgsProject.instance()
        project.layersWillBeRemoved.connect(self.onLayersWillBeRemoved)
        project.layersAdded.connect(self.scheduleLayerListRefresh)
        project.layersRemoved.connect(self.scheduleLayerListRefresh)
        project.cleared.connect(self.onProjectCleared)
        # Renaming or moving a layer in the panel changes the tree, not the project's layers
        root = project.layerTreeRoot()
        root.nameChanged.connect(self.scheduleLayerListRefresh)
        root.addedChildren.connect(self.scheduleLayerListRefresh)
        root.removedChildren.connect(self.scheduleLayerListRefresh)

    def disconnectProjectLayerSignals(self):
        project = QgsProject.instance()
        with suppress(Exception):
            project.layersWillBeRemoved.disconnect(self.onLayersWillBeRemoved)
        with suppress(Exception):
            project.layersAdded.disconnect(self.scheduleLayerListRefresh)
        with suppress(Exception):
            project.layersRemoved.disconnect(self.scheduleLayerListRefresh)
        with suppress(Exception):
            project.cleared.disconnect(self.onProjectCleared)
        root = project.layerTreeRoot()
        with suppress(Exception):
            root.nameChanged.disconnect(self.scheduleLayerListRefresh)
        with suppress(Exception):
            root.addedChildren.disconnect(self.scheduleLayerListRefresh)
        with suppress(Exception):
            root.removedChildren.disconnect(self.scheduleLayerListRefresh)

    def onLayersWillBeRemoved(self, layers):
        """Drops every reference to the layers while they still exist: the refresh that
        layersRemoved schedules picks the next layer, and nothing in between can touch
        a deleted one. PyQt may deliver either the ids or the layers themselves."""
        if self.isClosing:
            return
        removedIds = {item if isinstance(item, str) else item.id() for item in layers}
        for layerId in removedIds:
            self.initialRenderers.pop(layerId, None)
        self._syncedSiblingIds -= removedIds
        if self.currentLayer is not None and self.currentLayer.id() in removedIds:
            self.cbLegendLayer.blockSignals(True)
            self.cbLegendLayer.setCurrentIndex(-1)
            self.cbLegendLayer.blockSignals(False)
            self.resetToEmptyState()

    def scheduleLayerListRefresh(self, *_):
        # One refresh once the batch of additions/removals has gone through the event loop
        if self.isClosing or self.layerListRefreshPending:
            return
        self.layerListRefreshPending = True
        QTimer.singleShot(0, self.refreshLayerLists)

    def refreshLayerLists(self):
        """Rebuild the group and layer combos after the project's layers changed, keeping the selection."""
        self.layerListRefreshPending = False
        if self.isClosing:
            return
        groupPath = self.cbGroups.currentData()
        self.populateGroups()
        if self.cbGroups.count() == 0:
            return
        # A renamed or removed group loses its path: the group holding the last layer
        # selected here is the next best entry
        if groupPath is None or not self.setGroupByPath(groupPath):
            self.setGroupByPath(self.findGroupPathForLayerId(self.lastValidLayerId))
        self.selectGroupLayers(keepCurrentLayer=True)

    def loadInitialState(self):
        self.labelFrameLegends.setText(self.tr("Legend"))
        # Projects saved by older builds carry doubled Tree layer identifiers
        # (qgisred_qgisred_...), which none of the identifier gates recognize.
        QGISRedIdentifierUtils.repairDoubledIdentifiers()
        # preselectGroupAndLayer -> onGroupChanged already runs the full layer
        # selection (populate, legend types, label) exactly once.
        self.preselectGroupAndLayer()
        self.frameLegends.setEnabled(bool(self.currentLegendLayer()))
        self.updateClassCount()

    # ============================================================
    # EVENT HANDLERS - LAYER AND GROUP
    # ============================================================

    def isPluginLayerOperationInProgress(self):
        """The plugin is reopening or reordering its layers: the panel's active layer is not a user pick then."""
        return bool(getattr(self.parentPlugin, "layerOperationInProgress", False))

    def onQgisLayerSelectionChanged(self, layer):
        if not layer or not isinstance(layer, QgsVectorLayer):
            return
        if self.isPluginLayerOperationInProgress():
            return
        # The panel emits this from inside its own model updates (a removal, a drag), so
        # the editor follows one turn later, once the tree has settled
        layerId = layer.id()
        QTimer.singleShot(0, lambda: self.syncToTreeLayer(layerId))

    def syncToTreeLayer(self, layerId):
        layer = QgsProject.instance().mapLayer(layerId)
        if self.isClosing or not isinstance(layer, QgsVectorLayer):
            return

        layerNode = QgsProject.instance().layerTreeRoot().findLayer(layer)
        if not layerNode:
            return

        groupPath = self.findGroupPathForLayer(layerNode)
        if not groupPath:
            return

        rendererType = layer.renderer().type() if layer.renderer() else ""
        if rendererType not in ("graduatedSymbol", "categorizedSymbol", "RuleRenderer"):
            if rendererType != "singleSymbol":
                return
            identifier = layer.customProperty("qgisred_identifier") or ""
            isResultLayer = identifier.startswith("qgisred_link") or identifier.startswith("qgisred_node")
            isInputLayer = identifier in self.INPUT_LAYER_IDENTIFIERS
            isEditableQuery = identifier in self.EDITABLE_QUERY_IDENTIFIERS
            if not isResultLayer and not isInputLayer and not isEditableQuery:
                return

        currentGroupPath = self.cbGroups.currentData()
        if currentGroupPath != groupPath:
            self.setGroupByPath(groupPath)
            self.onGroupChanged()

        if self.currentLegendLayer() != layer:
            self.setLegendLayer(layer)

    def onGroupChanged(self):
        if not self.confirmDiscardEdits():
            self.cbGroups.blockSignals(True)
            self.cbGroups.setCurrentIndex(self.lastGroupIndex)
            self.cbGroups.blockSignals(False)
            return
        self.lastGroupIndex = self.cbGroups.currentIndex()
        self.selectGroupLayers()

    def selectGroupLayers(self, keepCurrentLayer=False):
        allowedLayers = self.getRenderableLayersInSelectedGroup()
        targetLayer = self.determineTargetLayer(allowedLayers, keepCurrentLayer)
        rememberedId, rememberedIdentifier = self.lastValidLayerId, self.lastValidLayerIdentifier

        self.cbLegendLayer.blockSignals(True)
        self.populateLayerCombo(allowedLayers)
        self.setLegendLayer(targetLayer)
        self.cbLegendLayer.blockSignals(False)
        # A refresh that lands on the layer already shown keeps its unapplied edits, unless
        # the Results panel meanwhile restyled that same layer for another variable
        isSameLayer = targetLayer is not None and self.currentLayer is not None and targetLayer.id() == self.currentLayer.id()
        if keepCurrentLayer and isSameLayer:
            if self.currentLayerShowsAnotherVariable():
                self.reloadCurrentLayer()
            return
        self.onLayerChanged(targetLayer)

        # A refresh that fell back to another layer (the remembered one is closed for the
        # moment) keeps remembering it, so it is picked up again once it is reopened.
        isFallback = targetLayer is None or targetLayer.customProperty("qgisred_identifier") != rememberedIdentifier
        if keepCurrentLayer and isFallback:
            self.lastValidLayerId, self.lastValidLayerIdentifier = rememberedId, rememberedIdentifier

    def determineTargetLayer(self, allowedLayers, keepCurrentLayer=False):
        """The layer to select in the group: the panel's active layer unless the
        selection must survive a refresh, then the last one selected here, found
        again by id or, once reopened under a new id, by identifier."""
        currentLayer = self.currentLegendLayer()
        targetLayer = None

        activeNode = self.getActiveLayerFromTree() if not keepCurrentLayer else None
        if activeNode:
            activeLayer = activeNode.layer()
            if activeLayer in allowedLayers:
                targetLayer = activeLayer

        if targetLayer is None and self.lastValidLayerId:
            for layer in allowedLayers:
                if layer.id() == self.lastValidLayerId:
                    targetLayer = layer
                    break

        if targetLayer is None and keepCurrentLayer and self.lastValidLayerIdentifier:
            for layer in allowedLayers:
                if layer.customProperty("qgisred_identifier") == self.lastValidLayerIdentifier:
                    targetLayer = layer
                    break

        if targetLayer is None and currentLayer and currentLayer in allowedLayers:
            targetLayer = currentLayer

        if targetLayer is None and allowedLayers:
            targetLayer = allowedLayers[0]

        return targetLayer

    def currentLayerShowsAnotherVariable(self):
        """The Results panel restyles its layer in place when the variable changes: same id, other field."""
        if not self.isResultsLayer():
            return False
        return self.detectFieldType(self.currentLayer) != self.detectFieldType(self.currentLayer, self.originalRenderer)

    def reloadCurrentLayer(self):
        # The pristine snapshot belongs to the variable shown before, so Cancel must not restore it
        self.initialRenderers.pop(self.currentLayer.id(), None)
        self.onLayerChanged(self.currentLayer)

    def populateLayerCombo(self, layers):
        self.cbLegendLayer.clear()
        for layer in layers:
            self.cbLegendLayer.addItem(self.layerComboIcon(layer), layer.name(), layer.id())

    def layerComboIcon(self, layer):
        with suppress(Exception):
            return QgsIconUtils.iconForLayer(layer)
        return QIcon()

    def currentLegendLayer(self):
        layerId = self.cbLegendLayer.currentData()
        return QgsProject.instance().mapLayer(layerId) if layerId else None

    def setLegendLayer(self, layer):
        index = self.cbLegendLayer.findData(layer.id()) if layer else -1
        self.cbLegendLayer.setCurrentIndex(index)

    def onLayerComboChanged(self, _index=None):
        if not self.confirmDiscardEdits():
            self.cbLegendLayer.blockSignals(True)
            self.setLegendLayer(self.currentLayer)
            self.cbLegendLayer.blockSignals(False)
            return
        self.onLayerChanged(self.currentLegendLayer())

    def onLayerChanged(self, layer):
        if layer and isinstance(layer, QgsVectorLayer):
            self.handleValidLayerSelection(layer)
        else:
            self.resetToEmptyState()

    def handleValidLayerSelection(self, layer):
        # Opening the dialog selects its layer twice: the notice stays while the layer does
        self.restoredLegacyStyle = self.restoredLegacyStyle and layer.id() == self.lastValidLayerId
        self.lastValidLayerId = layer.id()
        self.lastValidLayerIdentifier = layer.customProperty("qgisred_identifier")
        self.currentLayer = layer
        self._workingRenderer = None
        if (self.isInputLayer() and not self.hasEditableInputStyle(layer)) or self.hasLegacyFixedLegend(layer):
            self.restoreEditableInputStyle()
        QGISRedStylingUtils().convertRendererSizesToMillimeters(layer)
        self.originalRenderer = layer.renderer().clone() if layer.renderer() else None
        # Pristine snapshot for "Revert to Original Legend": taken once per layer,
        # never touched by Apply/Save (unlike originalRenderer).
        if layer.id() not in self.initialRenderers:
            self.initialRenderers[layer.id()] = self.originalRenderer.clone() if self.originalRenderer else None
        self.currentFieldType, self.currentFieldName = self.detectFieldType(layer)
        self.frameLegends.setEnabled(True)

        self.updateVariantControls(layer.customProperty("qgisred_identifier"))
        self.updateFrameLegendLabel(layer)
        self.populateLegendTypes(layer)
        self.syncLegendTypeComboBox(layer)
        self.resetAllModesToManual()
        self.discardProportionalSizes = False
        self.updateUiBasedOnFieldType()
        self.populateLegendTable()
        self.applyDefaultClassificationMode()
        self.showLayerStrategyModes()
        self.updateButtonStates()
        self.updateInputLayerRestrictions()
        self.updateAppearanceWarning()
        self.updateLegacyStyleNotice()
        # The classes shown now are the layer's starting point, not an edit
        self.clearLegendEdited()

    def updateFrameLegendLabel(self, layer):
        layerName = layer.name()
        prefix = self.tr("Legend for")
        boldLayer = f"<b><span style='font-size:larger'>{layerName}</span></b>"
        # A single symbol has no values to put units on, and categories are not measured
        units = "" if self.currentFieldType in (self.FIELD_TYPE_SINGLE, self.FIELD_TYPE_CATEGORICAL) \
            else self.getLegendUnitsText()

        caption = f"{prefix} {boldLayer} | {units}" if units else f"{prefix} {boldLayer}"
        if self.hasUnappliedEdits:
            notApplied = self.tr("Not applied")
            caption += f" | <span style='color:#b35c00'>{notApplied}</span>"
        self.labelFrameLegends.setText(caption)

    def markLegendEdited(self):
        """The table now differs from the layer: say so until Apply."""
        if not self.currentLayer:
            return
        self.hasUserEdits = True
        if self.hasUnappliedEdits:
            return
        self.hasUnappliedEdits = True
        self.updateFrameLegendLabel(self.currentLayer)

    def clearLegendEdited(self):
        self.hasUnappliedEdits = False
        self.hasUserEdits = False
        if self.currentLayer:
            self.updateFrameLegendLabel(self.currentLayer)

    def confirmDiscardEdits(self):
        """True when nothing would be lost, or the user agrees to lose the edits not applied yet."""
        if not self.hasUnappliedEdits or not self.currentLayer:
            return True
        reply = QMessageBox.question(
            self,
            self.tr("Changes not applied"),
            self.tr("The legend of %1 has changes that were not applied to the map.\nDiscard them?")
            .replace("%1", self.currentLayer.name()),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def getLegendUnitsText(self):
        """"SI units (m)" for a thematic map, "SI units" for any other layer.

        Empty for thematic maps whose values read the same in both unit systems:
        materials and the H-W or C-M roughness coefficients. Installation years and
        ages are measured in years whatever the unit system.
        """
        units = self.getLayerUnits()
        if not units:
            return ""
        unitsText = self.tr("%1 units").replace("%1", units)
        identifier = self.currentLayer.customProperty("qgisred_identifier") or ""
        if not identifier.startswith("qgisred_query_"):
            return unitsText
        if identifier in ("qgisred_query_pipes_age", "qgisred_query_pipes_installyear"):
            return self.tr("(years)")
        if identifier == "qgisred_query_pipes_roughness" and QGISRedProjectUtils.getHeadlossFormula() != "D-W":
            return ""
        abbreviation = self.getCurrentLayerUnitAbbr()
        return f"{unitsText} ({abbreviation})" if abbreviation else ""

    def syncLegendTypeComboBox(self, layer, renderer=None):
        renderer = renderer if renderer is not None else layer.renderer()
        rendererType = renderer.type()
        if rendererType == "RuleRenderer":
            rendererType = "categorizedSymbol" if self.ruleBasedAsCategories(renderer) else "graduatedSymbol"
        index = self.cbLegendsType.findData(rendererType)

        if index != -1:
            self.cbLegendsType.blockSignals(True)
            self.cbLegendsType.setCurrentIndex(index)
            self.cbLegendsType.blockSignals(False)

    def populateLegendTable(self):
        if self.currentFieldType == self.FIELD_TYPE_NUMERIC:
            self.populateNumericLegend()
        elif self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.populateCategoricalLegend()
        elif self.currentFieldType == self.FIELD_TYPE_SINGLE:
            self.populateSingleSymbolLegend()
        else:
            self.clearTable()
        self.updateRecommendedColorMode()
        self.updateSizeHeader()
        self.showFillControlsFromRenderer()

    def updateSizeHeader(self):
        header = self.tableView.horizontalHeaderItem(2)
        if not header:
            return
        if self.isFactorCell():
            header.setText(self.tr("Size (%)"))
            header.setToolTip(self.percentSizeTooltip())
        else:
            header.setText(self.tr("Size (mm)"))
            header.setToolTip("")

    def percentSizeTooltip(self):
        return self.tr("Percent of the current sizes: 100 % keeps every component as it is drawn now.")

    # ============================================================
    # EVENT HANDLERS - MODE AND TYPE CHANGES
    # ============================================================

    def onModeChanged(self):
        if self.currentFieldType != self.FIELD_TYPE_NUMERIC or not self.currentLayer:
            return

        self.updateUiBasedOnFieldType()
        methodId = self.cbMode.currentData()
        self.markLegendEdited()

        if self.previousClassificationMode is None and methodId is not None:
            currentColors = self.collectCurrentTableColors()
            if len(currentColors) >= 2:
                self.paletteEmulator.setPaletteFromQColors(currentColors)

        # Capture anchor sizes when transitioning TO automatic interval mode while size mode is manual
        sizeMode = self.currentSizeMode()
        wasManualIntervalMode = self.previousClassificationMode is None or self.previousClassificationMode == "Manual"
        isNowAutomaticIntervalMode = methodId is not None and methodId != "Manual"

        if wasManualIntervalMode and isNowAutomaticIntervalMode and sizeMode == "Manual":
            currentSizes = self.collectCurrentTableSizes()
            if len(currentSizes) >= 2:
                self.sizePaletteEmulator.setPaletteFromSizes(currentSizes)

        self.previousClassificationMode = methodId

        if not methodId:
            return

        if methodId == "FixedInterval":
            self.calculateOptimalInterval()

        self.applyClassificationMethod(methodId)

    def onIntervalRangeChanged(self):
        if self.cbMode.currentData() == "FixedInterval":
            self.applyClassificationMethod("FixedInterval")
            self.markLegendEdited()

    def onLegendTypeChanged(self):
        if not self.currentLayer:
            return

        newType = self.cbLegendsType.currentData()
        currentType = self.getCurrentRendererType()

        if newType == currentType:
            return

        # The legend the other type shows is generated, so only the user's own edits are at stake
        if self.hasUserEdits and not self.confirmDiscardEdits():
            self.revertLegendTypeComboBox(currentType)
            return

        field = self.currentFieldName
        # Single-symbol query layers (e.g. Connectivity) have no field yet: pick one.
        if not field and newType == "categorizedSymbol" and self.isSingleEditableQueryLayer():
            field = self._detectQueryClassField()
        if not field and newType in ("categorizedSymbol", "graduatedSymbol"):
            self.revertLegendTypeComboBox(currentType)
            return

        restoredOriginal = False
        if newType == "categorizedSymbol":
            if not self.validateCategorizedConversion(field, currentType):
                return
            restoredOriginal = self.restoreOriginalCategorizedRenderer(field)
            if not restoredOriginal:
                self.convertToCategorized(field)
            self.currentFieldType = self.FIELD_TYPE_CATEGORICAL
            self.currentFieldName = field

        elif newType == "graduatedSymbol":
            restoredOriginal = self.restoreOriginalGraduatedRenderer(field)
            if not restoredOriginal:
                self.convertToGraduated(field)
            self.currentFieldType, self.currentFieldName = self.detectFieldType(
                self.currentLayer
            )
        elif newType == "singleSymbol" and self.isSingleEditableQueryLayer():
            self.restoreOriginalSingleSymbolRenderer()
            self.currentFieldType, self.currentFieldName = self.FIELD_TYPE_SINGLE, None
        else:
            self.currentFieldType, self.currentFieldName = self.detectFieldType(
                self.currentLayer
            )

        self.resetAllModesToManual()
        self.updateUiBasedOnFieldType()
        self.populateLegendTable()

        if newType == "categorizedSymbol" and self.availableUniqueValues and not restoredOriginal:
            self.classifyAllUniqueValues()

        self.updateButtonStates()
        self.updateInputLayerRestrictions()
        # Back on the legend the layer has, nothing is pending; any other type is, until Apply
        if restoredOriginal:
            self.clearLegendEdited()
        else:
            self.markLegendEdited()
        self.hasUserEdits = False

    def _detectQueryClassField(self):
        """Pick a classification field for query layers styled as a single symbol.

        Prefers 'Class', then 'SubNet', then 'Category', then the first field that is not an id.
        """
        if not self.currentLayer:
            return None
        fields = self.currentLayer.fields()
        for preferred in ("Class", "SubNet", "Category"):
            if fields.indexOf(preferred) >= 0:
                return preferred
        for field in fields:
            if field.name().lower() not in ("id", "fid"):
                return field.name()
        return None

    def restoreOriginalSingleSymbolRenderer(self):
        """Preview the pristine single-symbol renderer again after a categorized detour."""
        snapshot = self.initialRenderers.get(self.currentLayer.id()) if self.currentLayer else None
        candidate = None
        if snapshot is not None and snapshot.type() == "singleSymbol":
            candidate = snapshot
        elif self.originalRenderer is not None and self.originalRenderer.type() == "singleSymbol":
            candidate = self.originalRenderer
        if candidate is not None:
            self._workingRenderer = candidate.clone()

    def validateCategorizedConversion(self, field, currentType):
        """Validates if conversion to categorized renderer is allowed based on unique value count."""
        fieldIdx = self.currentLayer.fields().indexOf(field)
        if fieldIdx < 0:
            return True

        uniqueValues = self.currentLayer.uniqueValues(fieldIdx)
        uniqueCount = len([v for v in uniqueValues if v is not None and str(v) != "NULL"])

        if uniqueCount > self.MAX_CLASSES:
            QMessageBox.critical(
                self,
                self.tr("Too many classes"),
                self.tr("The field '%1' has %2 unique values.\nThe maximum allowed is %3.\n"
                        "Please filter the data or choose a different field.")
                .replace("%1", str(field)).replace("%2", str(uniqueCount)).replace("%3", str(self.MAX_CLASSES)),
            )
            self.revertLegendTypeComboBox(currentType)
            return False

        if uniqueCount > self.WARN_CLASSES:
            reply = QMessageBox.question(
                self,
                self.tr("High class count warning"),
                self.tr("The field '%1' has %2 unique values.\nCreating a categorized legend with more than "
                        "%3 classes may affect performance and readability.\n\nDo you want to proceed?")
                .replace("%1", str(field)).replace("%2", str(uniqueCount)).replace("%3", str(self.WARN_CLASSES)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )

            if reply == QMessageBox.StandardButton.No:
                self.revertLegendTypeComboBox(currentType)
                return False

        return True

    def revertLegendTypeComboBox(self, previousType):
        self.cbLegendsType.blockSignals(True)
        idx = self.cbLegendsType.findData(previousType)
        if idx >= 0:
            self.cbLegendsType.setCurrentIndex(idx)
        self.cbLegendsType.blockSignals(False)

    def onClassCountChanged(self, newValue):
        if not self.currentLayer or not self.modeHasVariableClassCount():
            return

        currentCount = self.tableView.rowCount()
        if newValue == currentCount:
            return

        self.leClassCount.blockSignals(True)

        if self.currentFieldType == self.FIELD_TYPE_NUMERIC:
            self.adjustNumericClassCount(newValue, currentCount)
        elif self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.adjustCategoricalClassCount(newValue, currentCount)

        self.leClassCount.blockSignals(False)
        self.markLegendEdited()

    def adjustNumericClassCount(self, newValue, currentCount):
        isRemoval = newValue < currentCount

        if newValue > currentCount:
            while self.tableView.rowCount() < newValue:
                self.addNumericClass()
        elif newValue < currentCount:
            while self.tableView.rowCount() > newValue and self.tableView.rowCount() > 0:
                self.tableView.removeRow(self.tableView.rowCount() - 1)

        self.leClassCount.setValue(self.tableView.rowCount())

        modeId = self.cbMode.currentData()
        if modeId and modeId not in [None, "Manual"] and newValue > currentCount:
            self.applyClassificationMethod(modeId)
        else:
            self.handleColorLogicOnClassChange()
            self.handleSizeLogicOnClassChange(isRemoval=isRemoval)

    def adjustCategoricalClassCount(self, newValue, currentCount):
        isRemoval = newValue < currentCount

        if newValue > currentCount:
            while (
                self.tableView.rowCount() < newValue and self.availableUniqueValues
            ):
                self.addCategoricalClass()
        elif newValue < currentCount:
            while self.tableView.rowCount() > newValue and self.tableView.rowCount() > 0:
                self.removeCategoricalRow(self.tableView.rowCount() - 1)

        self.leClassCount.setValue(self.tableView.rowCount())
        self.updateClassCountLimits()
        self.handleColorLogicOnClassChange()
        self.handleSizeLogicOnClassChange(isRemoval=isRemoval)

    # ============================================================
    # EVENT HANDLERS - SIZE AND COLOR
    # ============================================================

    def updateSizeControlsVisibility(self):
        """The Sizes section follows the size mode; a polygon legend has no sizes, only a border."""
        mode = self.currentSizeMode()
        hasSizes = self.getGeometryHint() != "fill"
        showEqual = hasSizes and mode == "Equal"
        showMinMax = hasSizes and mode in [
            "Linear",
            "Quadratic",
            "Exponential",
            "Proportional to Value",
        ]

        for widget in (self.labelSizes, self.cbSizes, self.line_5):
            widget.setVisible(hasSizes)
        self.spinSizeEqual.setVisible(showEqual)
        self.labelSizeValue.setVisible(showEqual)
        self.spinSizeMin.setVisible(showMinMax)
        self.spinSizeMax.setVisible(showMinMax)
        self.labelSpinMin.setVisible(showMinMax)
        self.labelSpinMax.setVisible(showMinMax)
        self.ckSizeInvert.setVisible(hasSizes and mode != "Manual" and mode != "Equal")

    def onSizeModeChanged(self):
        mode = self.currentSizeMode()
        self.updateSizeControlsVisibility()

        # Capture anchor sizes when transitioning TO manual while interval mode is automatic
        modeId = self.cbMode.currentData()
        isAutomaticIntervalMode = modeId is not None and modeId != "Manual"
        wasAutomaticSizeMode = self.previousSizeMode is not None and self.previousSizeMode != "Manual"

        if mode == "Manual" and wasAutomaticSizeMode and isAutomaticIntervalMode:
            currentSizes = self.collectCurrentTableSizes()
            if len(currentSizes) >= 2:
                self.sizePaletteEmulator.setPaletteFromSizes(currentSizes)

        # Leaving Proportional to Value: the next Apply drops the size expression it wrote
        if self.previousSizeMode == "Proportional to Value" and mode != self.previousSizeMode:
            self.discardProportionalSizes = True

        self.previousSizeMode = mode

        self.applySizeLogic()
        if mode != "Manual":
            self.markLegendEdited()

    def updateColorControlsVisibility(self):
        mode = self.currentColorMode()
        self.btColorEqual.setVisible(mode == "Equal")

        isRampOrPalette = self.isRampOrPaletteMode(mode)
        self.btnColorRamp.setVisible(isRampOrPalette)
        # A labeled palette colors by value: there is no order to invert.
        self.ckColorInvert.setVisible(isRampOrPalette and mode != PALETTE_KIND_LABELED)
        self.btRefreshColors.setVisible(mode == "Random")

    def onColorModeChanged(self):
        mode = self.currentColorMode()
        self.updateColorControlsVisibility()

        if self.isRampOrPaletteMode(mode):
            self.syncColorRampButton()

        self.applyColorLogic()
        if mode != "Manual":
            self.markLegendEdited()

    def onCustomColorChanged(self, ramp):
        self.applyColorLogic()
        self.markLegendEdited()

    def onRowColorChanged(self, _color):
        """Handles when a user manually changes a row's color via the color picker.

        When in automatic interval mode with manual colors, updates the palette
        emulator with current colors so subsequent class additions/removals
        will interpolate from the updated palette.
        """
        colorMode = self.currentColorMode()
        modeId = self.cbMode.currentData()
        isAutomaticIntervalMode = modeId is not None and modeId != "Manual"

        if isAutomaticIntervalMode and colorMode == "Manual":
            currentColors = self.collectCurrentTableColors()
            if len(currentColors) >= 2:
                self.paletteEmulator.setPaletteFromQColors(currentColors)
        self.markLegendEdited()

    def updateSizeSpinBoxConstraints(self):
        minVal = self.spinSizeMin.value()
        maxVal = self.spinSizeMax.value()

        self.spinSizeMin.blockSignals(True)
        self.spinSizeMax.blockSignals(True)

        self.spinSizeMin.setMaximum(maxVal)
        self.spinSizeMax.setMinimum(minVal)

        self.spinSizeMin.blockSignals(False)
        self.spinSizeMax.blockSignals(False)

    # ============================================================
    # SIZE LOGIC
    # ============================================================

    def applySizeLogic(self):
        if not hasattr(self, "cbSizes"):
            return

        mode = self.currentSizeMode()
        if mode == "Manual" or self.tableView.rowCount() == 0:
            return

        rows = self.tableView.rowCount()
        sizes = self.calculateSizesForMode(mode, rows)
        self.applySizesToTable(sizes)

    def calculateSizesForMode(self, mode, rows):
        if mode == "Equal":
            return [self.spinSizeEqual.value()] * rows

        if mode == "Proportional to Value":
            return self.calculateProportionalSizes(rows)

        return self.calculateInterpolatedSizes(mode, rows)

    def calculateProportionalSizes(self, rows):
        """Size each class the way the map will draw its values (see applyProportionalSizeExpression)."""
        firstSize, secondSize = self.getProportionalSizeBounds()
        globalValueMin, globalValueMax = self.getLayerMinMax()

        sizes = []
        for row in range(rows):
            rowValue = self.getRowProportionalValue(row)
            if rowValue is None:
                sizes.append(firstSize)
            else:
                sizes.append(
                    self.computeProportionalSize(firstSize, secondSize, globalValueMin, globalValueMax, rowValue)
                )

        return sizes

    def getProportionalSizeBounds(self):
        minSize = self.spinSizeMin.value()
        maxSize = self.spinSizeMax.value()
        if self.ckSizeInvert.isChecked():
            return maxSize, minSize
        return minSize, maxSize

    def getRowProportionalValue(self, row):
        """The value a class stands for: the range midpoint when graduated, the category itself when categorized."""
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            valueWidget = self.tableView.cellWidget(row, 3)
            if not isinstance(valueWidget, QLineEdit):
                return None
            try:
                return float(valueWidget.text())
            except (ValueError, TypeError):
                return None

        rangeValues = self.getRangeValues(row)
        if not rangeValues:
            return None
        lowerBound, upperBound = rangeValues
        return (lowerBound + upperBound) / 2.0

    def computeProportionalSize(self, firstSize, secondSize, globalValueMin, globalValueMax, value):
        valueRange = globalValueMax - globalValueMin
        if valueRange <= 0:
            return firstSize

        position = max(0.0, min(1.0, (value - globalValueMin) / valueRange))
        return firstSize + (secondSize - firstSize) * (position ** PROPORTIONAL_SIZE_EXPONENT)

    def calculateInterpolatedSizes(self, mode, rows):
        minSize = self.spinSizeMin.value()
        maxSize = self.spinSizeMax.value()

        tValues = [i / max(1, rows - 1) for i in range(rows)]

        if self.ckSizeInvert.isChecked():
            tValues.reverse()

        sizes = []
        for t in tValues:
            if mode == "Linear":
                sizes.append(minSize + t * (maxSize - minSize))
            elif mode == "Quadratic":
                sizes.append(minSize + (t * t) * (maxSize - minSize))
            elif mode == "Exponential":
                if rows > 1:
                    factor = (math.exp(t) - 1) / (math.exp(1) - 1)
                    sizes.append(minSize + factor * (maxSize - minSize))
                else:
                    sizes.append(minSize)

        return sizes

    def applySizesToTable(self, sizes):
        for row in range(self.tableView.rowCount()):
            sizeWidget = self.tableView.cellWidget(row, 2)

            if sizeWidget:
                sizeWidget.blockSignals(True)
                sizeWidget.setText(self.formatSizeText(sizes[row]))
                sizeWidget.blockSignals(False)
                self.syncColorPreviewSize(row, sizeWidget.text())

    # ============================================================
    # COLOR LOGIC
    # ============================================================

    def applyColorLogic(self, forceRefresh=False, previousColors=None):
        if not hasattr(self, "cbColors"):
            return

        mode = self.currentColorMode()
        rows = self.tableView.rowCount()

        if rows == 0:
            return

        if mode == "Manual":
            if previousColors and len(previousColors) >= 2:
                colors = self.calculateEmulatedPaletteColors(rows, previousColors)
                self.applyColorsToTable(colors)
            return

        colors = self.calculateColorsForMode(mode, rows, forceRefresh)
        self.applyColorsToTable(colors)

    def calculateColorsForMode(self, mode, rows, forceRefresh):
        if mode == "Equal":
            return [self.btColorEqual.color()] * rows

        if mode == "Random":
            return self.calculateRandomColors(rows, forceRefresh)

        if self.isRampOrPaletteMode(mode):
            return self.calculateRampColors(rows, mode)

        return self.generateShuffledRandomColors(rows)

    def calculateRandomColors(self, rows, forceRefresh):
        if forceRefresh:
            return self.generateShuffledRandomColors(rows)

        colors = []
        for row in range(rows):
            existingColor = self.getRowColor(row)
            if existingColor and existingColor.isValid():
                colors.append(existingColor)
            else:
                colors.append(self.generateRandomColor())
        return colors

    def generateShuffledRandomColors(self, count):
        """N visually distinct colors, QGIS "Shuffle Random Colors" style:
        evenly spaced hues from a random offset, pleasant sat/val, shuffled."""
        ramp = QgsRandomColorRamp()
        ramp.setTotalColorCount(count)
        return [ramp.color(0.0 if count <= 1 else i / (count - 1)) for i in range(count)]

    def calculateRampColors(self, rows, kind):
        """One color per row out of the chosen ramp or palette, the way its kind hands them out.

        Same rule the replay of a saved strategy follows, so both always agree.
        """
        ramp = self.btnColorRamp.getActiveRampClone()
        if ramp is None:
            return [self.generateRandomColor() for _ in range(rows)]
        styling = QGISRedStylingUtils()
        invert = self.ckColorInvert.isChecked()
        values = [self.getRowClassValue(row) for row in range(rows)]
        if self.isDemandBuilderLayer():
            return styling.demandBuilderRampColors(values, ramp, invert, kind)
        return [styling.resolveCategoryColor(value, row, rows, ramp, invert, kind) for row, value in enumerate(values)]

    def isDemandBuilderLayer(self):
        layer = getattr(self, "currentLayer", None)
        identifier = layer.customProperty("qgisred_identifier") if hasattr(layer, "customProperty") else None
        return isinstance(identifier, str) and identifier in self.DEMANDS_BUILDER_EDITABLE_IDENTIFIERS

    def calculateEmulatedPaletteColors(self, rows, previousColors):
        """Generates interpolated colors using the palette emulator from existing colors."""
        if self.paletteEmulator.getPaletteCount() >= 2:
            pass
        elif previousColors and len(previousColors) >= 2:
            self.paletteEmulator.setPaletteFromQColors(previousColors)
        else:
            self.paletteEmulator.reset()
            return [self.generateRandomColor() for _ in range(rows)]

        self.paletteEmulator.generate(rows)

        return self.paletteEmulator.getQColorList()

    def applyColorsToTable(self, colors):
        for row in range(self.tableView.rowCount()):
            colorContainer = self.tableView.cellWidget(row, 1)
            colorWidget = colorContainer.findChild(QGISRedSymbolColorSelector) if colorContainer else None
            if colorWidget:
                # A fill keeps the opacity of its row: ramp and palette colours are opaque
                opacityWidget = colorContainer.findChild(QGISRedOpacityPercentSpinBox)
                color = opacityWidget.colorWithOpacity(colors[row]) if opacityWidget else colors[row]
                colorWidget.setSelectorColor(color)

    def collectCurrentTableColors(self):
        """Collects all current colors from the table rows."""
        colors = []
        for row in range(self.tableView.rowCount()):
            color = self.getRowColor(row)
            if color and color.isValid():
                colors.append(color)
        return colors

    def collectCurrentTableSizes(self):
        """Collects all current sizes from the table rows."""
        sizes = []
        for row in range(self.tableView.rowCount()):
            sizeWidget = self.tableView.cellWidget(row, 2)
            if sizeWidget and isinstance(sizeWidget, QLineEdit):
                try:
                    size = float(sizeWidget.text())
                    sizes.append(size)
                except (ValueError, TypeError):
                    sizes.append(0.0)
        return sizes

    def handleColorLogicOnClassChange(self):
        """Handles color logic when adding or removing classes.

        When in automatic interval mode with manual colors, regenerates
        the palette emulation based on current colors and applies it.
        Otherwise, falls back to standard color logic.
        """
        colorMode = self.currentColorMode()
        modeId = self.cbMode.currentData()
        isAutomaticIntervalMode = modeId is not None and modeId != "Manual"

        if isAutomaticIntervalMode and colorMode == "Manual":
            currentColors = self.collectCurrentTableColors()
            if len(currentColors) >= 2:
                self.paletteEmulator.setPaletteFromQColors(currentColors)
                rows = self.tableView.rowCount()
                if rows > 0:
                    colors = self.calculateEmulatedPaletteColors(rows, currentColors)
                    self.applyColorsToTable(colors)
            return

        self.applyColorLogic()

    def handleSizeLogicOnClassChange(self, isRemoval=False):
        """Handles size logic when adding or removing classes.

        When in automatic interval mode with manual sizes:
        - For removal: Updates the palette anchors with current sizes (don't regenerate)
        - For addition: Generates interpolated sizes from existing palette
        Otherwise, falls back to standard size logic.
        """
        sizeMode = self.currentSizeMode()
        modeId = self.cbMode.currentData()
        isAutomaticIntervalMode = modeId is not None and modeId != "Manual"

        if isAutomaticIntervalMode and sizeMode == "Manual":
            if isRemoval:
                currentSizes = self.collectCurrentTableSizes()
                if len(currentSizes) >= 2:
                    self.sizePaletteEmulator.setPaletteFromSizes(currentSizes)
            else:
                if self.sizePaletteEmulator.isValidPalette():
                    rows = self.tableView.rowCount()
                    if rows > 0:
                        sizes = self.sizePaletteEmulator.generate(rows)
                        if sizes:
                            self.applySizesToTable(sizes)
            return

        self.applySizeLogic()

    def syncColorRampButton(self):
        self.btnColorRamp.clearRamps()
        mode = self.currentColorMode()
        ramps = self.loadColorRampsOfKind(mode)
        if not ramps:
            return
        self.btnColorRamp.setNumberedBlocks(mode in (PALETTE_KIND_SPAN, PALETTE_KIND_SEQUENTIAL))
        self.btnColorRamp.addColorRamps(ramps)
        matching = self.findMatchingLabeledPalette() if mode == PALETTE_KIND_LABELED else None
        self.btnColorRamp.setActiveRampByName(matching or list(ramps.keys())[0])

    def refreshColorRamps(self):
        """Reread the style database so a palette edited while the dialog is open is offered as it is now."""
        previousRamp = self.btnColorRamp.activeRampName
        self.loadStyleDatabase()
        self.btnColorRamp.blockSignals(True)
        self.syncColorRampButton()
        if previousRamp in self.btnColorRamp.colorRampCache:
            self.btnColorRamp.setActiveRampByName(previousRamp)
        self.btnColorRamp.blockSignals(False)

    def loadColorRampsOfKind(self, kind):
        if not self.colorRampKinds:
            return self.fallbackColorRamps().get(kind, {})
        return {name: self.style.colorRamp(name) for name, rampKind in self.colorRampKinds.items() if rampKind == kind}

    @staticmethod
    def fallbackColorRamps():
        """Something to offer when the style database could not be read."""
        primaryColors = [QColor(255, 0, 0), QColor(0, 255, 0), QColor(0, 0, 255),
                         QColor(255, 255, 0), QColor(255, 0, 255), QColor(0, 255, 255)]
        warmColors = [QColor(255, 87, 51), QColor(255, 140, 0), QColor(255, 195, 0),
                      QColor(220, 60, 60), QColor(255, 165, 79), QColor(238, 130, 98)]
        return {
            RAMP_KIND_TWO_COLORS: {
                "Default (Blue to Red)": QgsGradientColorRamp(QColor(0, 0, 255), QColor(255, 0, 0)),
                "Default (Green to Yellow)": QgsGradientColorRamp(QColor(0, 128, 0), QColor(255, 255, 0)),
            },
            PALETTE_KIND_SEQUENTIAL: {
                "Primary Colors": QgsPresetSchemeColorRamp(primaryColors),
                "Warm Colors": QgsPresetSchemeColorRamp(warmColors),
            },
        }

    # ============================================================
    # LAYER AND GROUP MANAGEMENT
    # ============================================================

    def populateGroups(self):
        self.cbGroups.blockSignals(True)
        self.cbGroups.clear()

        groups = []
        self.collectGroupsRecursive(QgsProject.instance().layerTreeRoot(), [], groups)

        for name, path, _ in groups:
            self.cbGroups.addItem(name, path)

        self.cbGroups.blockSignals(False)

        if self.cbGroups.count() == 0:
            self.handleEmptyGroupState()

    def handleEmptyGroupState(self):
        self.cbGroups.setCurrentIndex(-1)

        self.cbLegendLayer.blockSignals(True)
        self.populateLayerCombo([])
        self.cbLegendLayer.blockSignals(False)

        self.frameLegends.setEnabled(False)
        self.labelFrameLegends.setText(self.tr("Legend"))
        self.onLayerChanged(None)

    def collectGroupsRecursive(self, parent, pathParts, results):
        for child in parent.children():
            if isinstance(child, QgsLayerTreeGroup):
                currentPath = pathParts + [child.name()]
                identifier = child.customProperty("qgisred_identifier") or ""

                # The Trees parent group is never listed itself: each tree's own
                # subgroup becomes an entry, labeled with the tree name.
                if identifier == "qgisred_trees":
                    for sub in child.children():
                        if isinstance(sub, QgsLayerTreeGroup) and self.groupHasRenderableLayers(sub):
                            subPath = currentPath + [sub.name()]
                            results.append((sub.name(), " / ".join(subPath), sub))
                    continue

                isAllowed = identifier in self.ALLOWED_GROUP_IDENTIFIERS or self.isQueriesGroup(identifier)
                if isAllowed and self.groupHasRenderableLayers(child):
                    results.append((currentPath[-1], " / ".join(currentPath), child))

                self.collectGroupsRecursive(child, currentPath, results)

    def isQueriesGroup(self, identifier):
        return any(identifier.startswith(prefix) for prefix in self.QUERIES_GROUP_PREFIXES)

    def isTreeChildGroup(self, group):
        """Check whether the group is one tree's own subgroup under the Trees parent group."""
        parent = group.parent() if group else None
        if not isinstance(parent, QgsLayerTreeGroup):
            return False
        return (parent.customProperty("qgisred_identifier") or "") == "qgisred_trees"

    def groupHasRenderableLayers(self, group):
        return len(self.getRenderableLayersInGroup(group)) > 0

    def getRenderableLayersInGroup(self, group):
        identifier = group.customProperty("qgisred_identifier") or ""
        isQueriesGroup = self.isQueriesGroup(identifier) or self.isTreeChildGroup(group)
        recurseIntoSubgroups = identifier == "qgisred_results" or isQueriesGroup
        layers = []
        self.collectRenderableLayersRecursive(group, layers, recurseIntoSubgroups, isQueriesGroup)
        return layers

    def getRenderableLayersInSelectedGroup(self):
        path = self.cbGroups.currentData()
        if not path:
            return []

        group = self.findGroupByPath(path)
        if not group:
            return []

        identifier = group.customProperty("qgisred_identifier") or ""
        layers = self.getRenderableLayersInGroup(group)

        # Inputs are offered in drawing order (pipes first, the bottom of the group);
        # the other groups alphabetically
        if identifier == "qgisred_inputs":
            layers.reverse()
        elif identifier == "qgisred_thematicmaps":
            layers.sort(key=self.thematicMapSortKey)
        elif identifier == "qgisred_results":
            layers.sort(key=self.resultsLayerSortKey)
        else:
            layers.sort(key=lambda layer: layer.name().lower())
        return layers

    def thematicMapSortKey(self, layer):
        identifier = layer.customProperty("qgisred_identifier")
        if identifier in self.THEMATIC_MAPS_LAYER_ORDER:
            return (0, self.THEMATIC_MAPS_LAYER_ORDER.index(identifier), "")
        return (1, 0, layer.name().lower())

    def resultsLayerSortKey(self, layer):
        # The name follows the variable shown ("Node Pressure"), the identifier keeps the element
        identifier = layer.customProperty("qgisred_identifier") or ""
        return (0 if identifier.startswith("qgisred_node") else 1, layer.name().lower())

    def collectRenderableLayersRecursive(self, group, layers, recurseIntoSubgroups, isQueriesGroup=False):
        """Collects renderable layers from a group, optionally recursing into subgroups."""
        groupIdentifier = group.customProperty("qgisred_identifier") or ""
        isInputGroup = groupIdentifier == "qgisred_inputs"

        isDemandBuilderGroup = groupIdentifier == "qgisred_demandbuilder"

        for child in group.children():
            if isinstance(child, QgsLayerTreeLayer):
                layer = child.layer()
                if layer and isinstance(layer, QgsVectorLayer):
                    if isDemandBuilderGroup and (
                        layer.customProperty("qgisred_identifier")
                        not in self.DEMANDS_BUILDER_EDITABLE_IDENTIFIERS | self.EDITABLE_QUERY_IDENTIFIERS
                    ):
                        continue
                    rendererType = layer.renderer().type() if layer.renderer() else ""
                    isInputLayer = (
                        isInputGroup
                        or layer.customProperty("qgisred_identifier") in self.INPUT_LAYER_IDENTIFIERS
                    )
                    isEditableQuery = layer.customProperty("qgisred_identifier") in self.EDITABLE_QUERY_IDENTIFIERS
                    if rendererType in ("graduatedSymbol", "categorizedSymbol", "RuleRenderer") or (
                        rendererType == "singleSymbol"
                        and (isInputLayer or recurseIntoSubgroups or isQueriesGroup or isEditableQuery)
                    ):
                        layers.append(layer)
            elif isinstance(child, QgsLayerTreeGroup) and recurseIntoSubgroups:
                self.collectRenderableLayersRecursive(child, layers, recurseIntoSubgroups, isQueriesGroup)

    def findGroupByPath(self, pathStr):
        current = QgsProject.instance().layerTreeRoot()
        for part in pathStr.split(" / "):
            found = next((child for child in current.children() if isinstance(child, QgsLayerTreeGroup) and child.name().strip() == part.strip()), None)
            if not found:
                return None
            current = found
        return current

    def preselectGroupAndLayer(self):
        if not self.cbGroups.count():
            return

        activeLayer = self.getActiveLayerFromTree()
        targetGroup = None
        targetLayer = None

        if activeLayer:
            targetGroup = self.findGroupPathForLayer(activeLayer)
            if targetGroup:
                targetLayer = activeLayer.layer()

        if not targetGroup:
            targetGroup = self.cbGroups.itemData(0)

        self.setGroupByPath(targetGroup)
        # Runs the whole selection once: determineTargetLayer already prefers the
        # panel's active layer and falls back to the group's first layer.
        self.onGroupChanged()

        if targetLayer and self.currentLegendLayer() != targetLayer:
            self.setLegendLayer(targetLayer)

    def getActiveLayerFromTree(self):
        if iface and iface.layerTreeView():
            selectedLayers = iface.layerTreeView().selectedLayers()
            if selectedLayers:
                return QgsProject.instance().layerTreeRoot().findLayer(selectedLayers[0])
        return None

    def findGroupPathForLayer(self, layerNode):
        # Result layers sit in a scenario subgroup that is not listed itself, so the
        # nearest listed ancestor offering the layer is the entry to select
        listedPaths = [self.cbGroups.itemData(i) for i in range(self.cbGroups.count())]
        parent = layerNode.parent()
        while isinstance(parent, QgsLayerTreeGroup):
            path = self.buildGroupPath(parent)
            if path in listedPaths and layerNode.layer() in self.getRenderableLayersInGroup(parent):
                return path
            parent = parent.parent()
        return None

    def findGroupPathForLayerId(self, layerId):
        layerNode = QgsProject.instance().layerTreeRoot().findLayer(layerId) if layerId else None
        return self.findGroupPathForLayer(layerNode) if layerNode else None

    def buildGroupPath(self, group):
        parts = []
        current = group
        while current and current.parent():
            parts.insert(0, current.name())
            current = current.parent()
        return " / ".join(parts)

    def setGroupByPath(self, path):
        # Signals are blocked: every caller invokes onGroupChanged() explicitly,
        # otherwise the currentIndexChanged connection would run it a second time.
        for i in range(self.cbGroups.count()):
            if self.cbGroups.itemData(i) == path:
                self.cbGroups.blockSignals(True)
                self.cbGroups.setCurrentIndex(i)
                self.cbGroups.blockSignals(False)
                return True
        return False

    # ============================================================
    # TABLE POPULATION
    # ============================================================

    def populateClassificationModes(self):
        self.cbMode.blockSignals(True)
        self.cbMode.clear()
        self.cbMode.addItem(self.tr("Manual"), None)

        modes = [
            ("EqualInterval", self.tr("Equal interval")),
            ("FixedInterval", self.tr("Fixed interval")),
            ("Quantile", self.tr("Quantile (equal count)")),
            ("Jenks", self.tr("Natural breaks (Jenks)")),
            ("StdDev", self.tr("Standard deviation")),
            ("Pretty", self.tr("Pretty breaks")),
        ]

        for modeId, modeName in modes:
            self.cbMode.addItem(modeName, modeId)

        self.cbMode.blockSignals(False)

    def populateLegendTypes(self, layer=None):
        self.cbLegendsType.blockSignals(True)
        self.cbLegendsType.clear()

        if not layer:
            self.addDefaultLegendTypes()
        else:
            self.addLayerSpecificLegendTypes(layer)

        self.cbLegendsType.blockSignals(False)

    def addDefaultLegendTypes(self):
        self.cbLegendsType.addItem(self.tr("Single symbol"), "singleSymbol")
        self.cbLegendsType.addItem(self.tr("Categorized"), "categorizedSymbol")
        self.cbLegendsType.addItem(self.tr("Graduated"), "graduatedSymbol")

    def addLayerSpecificLegendTypes(self, layer):
        layerIdentifier = layer.customProperty("qgisred_identifier")
        currentRendererType = layer.renderer().type() if layer.renderer() else "singleSymbol"

        supportsCategorized = False
        if self.utils:
            supportsCategorized = QGISRedLayerUtils.getLayerSupportsCategorized(layerIdentifier)

        if layerIdentifier in self.DEMANDS_BUILDER_EDITABLE_IDENTIFIERS:
            self.cbLegendsType.addItem(self.tr("Categorized"), "categorizedSymbol")
        elif layerIdentifier in self.SINGLE_EDITABLE_QUERY_IDENTIFIERS:
            self.cbLegendsType.addItem(self.tr("Single symbol"), "singleSymbol")
            self.cbLegendsType.addItem(
                self.tr("Categorized"), "categorizedSymbol"
            )
        elif supportsCategorized:
            self.cbLegendsType.addItem(self.tr("Graduated"), "graduatedSymbol")
            self.cbLegendsType.addItem(
                self.tr("Categorized"), "categorizedSymbol"
            )
        elif currentRendererType == "categorizedSymbol":
            self.cbLegendsType.addItem(
                self.tr("Categorized"), "categorizedSymbol"
            )
        elif currentRendererType == "RuleRenderer" and self.ruleBasedAsCategories(layer.renderer()):
            self.cbLegendsType.addItem(
                self.tr("Categorized"), "categorizedSymbol"
            )
        elif currentRendererType in ("graduatedSymbol", "RuleRenderer"):
            self.cbLegendsType.addItem(self.tr("Graduated"), "graduatedSymbol")
        else:
            self.cbLegendsType.addItem(self.tr("Single symbol"), "singleSymbol")

    OPEN_RANGE_BOUND = _OPEN_RANGE_BOUND

    def parseRangeFilter(self, expression):
        """(column, lower, upper) of a range rule, or None when the rule is not a range."""
        return _parseRangeFilter(expression, self.OPEN_RANGE_BOUND)

    unwrapClassAttribute = staticmethod(_unwrapClassAttribute)

    def ruleBasedAsGraduated(self, renderer):
        """Convert a QgsRuleBasedRenderer (created by applyNullStyle) back to QgsGraduatedSymbolRenderer."""
        if not isinstance(renderer, QgsRuleBasedRenderer):
            return None
        rules = [r for r in renderer.rootRule().children() if _NULL_RULE_LABEL not in r.label()]
        if not rules:
            return None

        classAttr = None
        ranges = []
        for rule in rules:
            parsed = self.parseRangeFilter(rule.filterExpression())
            if parsed is None:
                continue
            attribute, lower, upper = parsed
            if classAttr is None:
                classAttr = attribute
            ranges.append(QgsRendererRange(lower, upper, rule.symbol().clone(), rule.label()))
        if classAttr is None or not ranges:
            return None
        return QgsGraduatedSymbolRenderer(classAttr, ranges)

    @staticmethod
    def ruleBasedAsSingle(renderer):
        """The single symbol behind the one unfiltered rule applyNoVariableStyle leaves on a result layer."""
        if not isinstance(renderer, QgsRuleBasedRenderer):
            return None
        rules = renderer.rootRule().children()
        if len(rules) != 1 or rules[0].filterExpression() or rules[0].symbol() is None:
            return None
        return QgsSingleSymbolRenderer(rules[0].symbol().clone())

    def singleSymbolRendererOf(self, renderer):
        """renderer itself when it is a single symbol; for a result layer, the one its rule stands for."""
        if renderer is None:
            return None
        if renderer.type() == "singleSymbol":
            return renderer
        return self.ruleBasedAsSingle(renderer) if self.isResultsLayer() else None

    def ruleBasedAsCategories(self, renderer):
        """Parse a QgsRuleBasedRenderer with categorical filters into (field, entries).

        Returns None unless every non-NULL rule is a "Field" = 'value' filter
        (or the Hydraulic Sectors ClosedLinks composite) on the same field.
        """
        if not isinstance(renderer, QgsRuleBasedRenderer):
            return None
        rules = [r for r in renderer.rootRule().children() if _NULL_RULE_LABEL not in (r.label() or "")]
        if not rules:
            return None
        field = None
        entries = []
        for rule in rules:
            parsed = parseCategoricalRuleFilter(rule.filterExpression())
            if not parsed:
                return None
            ruleField, value = parsed
            if field is None:
                field = ruleField
            elif ruleField != field:
                return None
            entries.append({
                "value": value,
                "label": rule.label(),
                "symbol": rule.symbol(),
                "renderState": rule.active(),
            })
        return field, entries

    def detectFieldType(self, layer, renderer=None):
        renderer = renderer if renderer is not None else layer.renderer()

        if isinstance(renderer, QgsGraduatedSymbolRenderer):
            return self.FIELD_TYPE_NUMERIC, renderer.classAttribute()

        if isinstance(renderer, QgsRuleBasedRenderer):
            graduated = self.ruleBasedAsGraduated(renderer)
            if graduated:
                return self.FIELD_TYPE_NUMERIC, graduated.classAttribute()
            categorical = self.ruleBasedAsCategories(renderer)
            if categorical:
                return self.FIELD_TYPE_CATEGORICAL, categorical[0]
            identifier = layer.customProperty("qgisred_identifier") or ""
            if identifier.startswith(("qgisred_node_", "qgisred_link_")) and self.ruleBasedAsSingle(renderer):
                return self.FIELD_TYPE_SINGLE, None

        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            fieldName = renderer.classAttribute()
            fieldIdx = layer.fields().indexOf(fieldName)

            # Query layers stay categorical even when the class field is numeric
            # (e.g. Connectivity component ids or integer sector ids).
            if fieldIdx >= 0 and not self.isQueryLayer(layer) and layer.fields().field(fieldIdx).type() in [
                QVariantInt,
                QVariantDouble,
                QVariantLongLong,
            ]:
                return self.FIELD_TYPE_NUMERIC, fieldName

            return self.FIELD_TYPE_CATEGORICAL, fieldName

        # singleSymbol renderer for input and single/size-only query layers gets its own field type
        if renderer and renderer.type() == "singleSymbol" and (
            self.isInputLayer() or self.isSizeOnlyQueryLayer() or self.isSingleEditableQueryLayer()
            or self.isResultsLayer()
        ):
            return self.FIELD_TYPE_SINGLE, None

        return self.FIELD_TYPE_UNKNOWN, None

    def getCurrentRendererType(self):
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            return "categorizedSymbol"
        if self.currentFieldType == self.FIELD_TYPE_NUMERIC:
            return "graduatedSymbol"
        if self.currentFieldType == self.FIELD_TYPE_SINGLE:
            return "singleSymbol"
        return None

    def resetToEmptyState(self):
        self.frameLegends.setEnabled(False)
        self.labelFrameLegends.setVisible(False)
        self.updateVariantControls(None)
        self.currentLayer = None
        self.currentFieldType = self.FIELD_TYPE_UNKNOWN
        self.clearTable()
        self.updateUiBasedOnFieldType()

    def clearTable(self):
        self.tableView.setRowCount(0)
        self.updateClassCount()

    def populateNumericLegend(self):
        if not self.currentLayer:
            return

        renderer = self._workingRenderer or self.currentLayer.renderer()
        self._workingRenderer = None
        if isinstance(renderer, QgsRuleBasedRenderer):
            renderer = self.ruleBasedAsGraduated(renderer)
        if not isinstance(renderer, QgsGraduatedSymbolRenderer):
            return

        self.clearTable()
        geometryHint = self.getGeometryHint()

        for i, rangeItem in enumerate(renderer.ranges()):
            self.tableView.insertRow(i)
            valueText = self.formatRangeText(rangeItem.lowerValue(), rangeItem.upperValue())

            self.setRowWidgets(
                i,
                rangeItem.symbol(),
                rangeItem.renderState(),
                valueText,
                rangeItem.label(),
                geometryHint,
            )

        self.updateClassCount()

    def populateCategoricalLegend(self):
        if not self.currentLayer:
            return

        renderer = self._workingRenderer or self.currentLayer.renderer()
        self._workingRenderer = None
        self.clearTable()

        self.usedUniqueValues = []
        self.availableUniqueValues = self.getUniqueValuesFromLayer()

        # Categorical rule-based renderers (e.g. Hydraulic Sectors links) keep their
        # rule structure: remember the source so Apply rebuilds rules, not categories.
        self._sourceRuleRenderer = None
        if isinstance(renderer, QgsRuleBasedRenderer):
            categorical = self.ruleBasedAsCategories(renderer)
            if categorical:
                self._sourceRuleRenderer = renderer.clone()
                geometryHint = self.getGeometryHint()
                for entry in categorical[1]:
                    if entry["symbol"] is None:
                        continue
                    if entry["value"] in self.availableUniqueValues:
                        self.usedUniqueValues.append(entry["value"])
                    row = self.tableView.rowCount()
                    self.tableView.insertRow(row)
                    self.setRowWidgets(
                        row,
                        entry["symbol"],
                        entry["renderState"],
                        entry["value"],
                        entry["label"],
                        geometryHint,
                        isReadOnlyValue=True,
                    )

        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            categories = renderer.categories()
            otherCategory = None
            geometryHint = self.getGeometryHint()

            for category in categories:
                if category.value() == "" or category.label() in [
                    self.tr("Other Values"),
                    "Other Values",
                ]:
                    otherCategory = category
                    continue

                valueStr = str(category.value()) if category.value() is not None else "NULL"

                if valueStr in self.availableUniqueValues:
                    self.usedUniqueValues.append(valueStr)

                row = self.tableView.rowCount()
                self.tableView.insertRow(row)
                self.setRowWidgets(
                    row,
                    category.symbol(),
                    category.renderState(),
                    valueStr,
                    category.label(),
                    geometryHint,
                    isReadOnlyValue=True,
                )

            if otherCategory:
                row = self.tableView.rowCount()
                self.tableView.insertRow(row)
                self.setRowWidgets(
                    row,
                    otherCategory.symbol(),
                    otherCategory.renderState(),
                    self.tr("Other Values"),
                    otherCategory.label(),
                    geometryHint,
                    isReadOnlyValue=True,
                )

        self.availableUniqueValues = [v for v in self.availableUniqueValues if v not in self.usedUniqueValues]
        self.updateClassCount()
        self.syncClassesScopeToValues()
        self.updateButtonStates()
        self.updateClassCountLimits()

    def populateSingleSymbolLegend(self):
        """Populate the table with a single row representing the singleSymbol renderer."""
        if not self.currentLayer:
            return

        renderer = self._workingRenderer or self.currentLayer.renderer()
        self._workingRenderer = None
        self.clearTable()

        renderer = self.singleSymbolRendererOf(renderer)
        if renderer is None:
            return

        symbol = renderer.symbol()
        if not symbol:
            return

        geometryHint = self.getGeometryHint()
        row = self.tableView.rowCount()
        self.tableView.insertRow(row)
        self.setRowWidgets(row, symbol, True, "", "", geometryHint, isReadOnlyValue=True)
        self.updateClassCount()

    def setRowWidgets(
        self,
        row,
        symbol,
        visible,
        valueText,
        legendText,
        geometryHint,
        isReadOnlyValue=False,
    ):
        self.setCheckboxWidget(row, visible)
        geometryHint = self.effectiveGeometryHint(symbol, geometryHint)
        self.setColorWidget(row, symbol, geometryHint, valueText)
        self.setSizeWidget(row, symbol, geometryHint)
        self.setValueWidget(row, valueText, isReadOnlyValue)
        self.setLegendWidget(row, legendText)

    @staticmethod
    def effectiveGeometryHint(symbol, geometryHint):
        """Trust the symbol class over the layer geometry.

        An invalid or reloading layer reports Unknown geometry while its renderer
        still holds line or marker symbols; reading a marker size from a line
        symbol then raises AttributeError.
        """
        if isinstance(symbol, QgsLineSymbol):
            return "line"
        if isinstance(symbol, QgsMarkerSymbol):
            return "marker"
        if isinstance(symbol, QgsFillSymbol):
            return "fill"
        return geometryHint

    def setCheckboxWidget(self, row, visible):
        checkbox = QCheckBox(self.tableView)
        checkbox.setChecked(visible)
        checkbox.toggled.connect(self.markLegendEdited)
        checkbox.installEventFilter(self.rowSelectionFilter)

        container = QWidget(self.tableView)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(checkbox, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter)
        container.setAutoFillBackground(False)

        self.tableView.setCellWidget(row, 0, container)

    def setColorWidget(self, row, symbol, geometryHint, valueText=""):
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else ""
        # For input layers, the visible color is set via a data-defined expression — read it from there.
        color = None
        previewSymbol = symbol
        strokeColorOnly = False
        colorLayerFilter = None
        if self.isInputLayer():
            color = self._readInputLayerColor(symbol, identifier)
            # Sources color their stroke, so the swatch previews the pick there
            strokeColorOnly = identifier == "qgisred_sources"
        if identifier in self.WATER_MARKER_IDENTIFIERS:
            # Reservoirs and tanks: the pick fills the water half, the frame stays black
            color = self._readWaterMarkerColor(symbol)
            colorLayerFilter = QGISRedStylingUtils.isWaterSvgLayer
        if identifier in self.LINK_LAYER_IDENTIFIERS or identifier == "qgisred_serviceconnections":
            # Preview only the component being edited: the line alone, or the marker drawn on it
            if self.getSelectedVariant() == "line":
                previewSymbol = self._lineOnlySymbol(symbol)
            elif self.isMarkerComponentSelected() and self._markerLineSubSymbol(symbol):
                previewSymbol = self._markerLineSubSymbol(symbol)
                geometryHint = "marker"
        if identifier in self.ELEMENT_TYPES:
            # Preview the selected element alone; its color can be picked only where it is a fixed one
            elementType = self.getSelectedVariant()
            if elementType:
                previewSymbol = self._elementOnlySymbol(symbol, elementType)
                geometryHint = self.effectiveGeometryHint(previewSymbol, geometryHint)
            if (identifier, elementType) in self.ELEMENT_FIXED_COLORS and previewSymbol.symbolLayerCount() > 0:
                strokeColorOnly = self.ELEMENT_FIXED_COLORS[(identifier, elementType)]
                colorLayer = previewSymbol.symbolLayer(0)
                color = colorLayer.strokeColor() if strokeColorOnly else colorLayer.color()
        if identifier == self.TREE_NODES_IDENTIFIER:
            # Junctions edit the outer circle's stroke, Root node the star's fill: preview
            # that marker alone so the swatch does not stack the others on top of it.
            markerName = self.TREE_NODE_MARKERS.get(self.getSelectedVariant())
            markers = self._circleMarkerLayers(symbol, markerName) if markerName else []
            if markers:
                strokeColorOnly = markerName == "circle"
                color = markers[0].strokeColor() if strokeColorOnly else markers[0].color()
                previewSymbol = self._circleOnlySymbol(symbol, markerName)
            elif not markerName:
                previewSymbol = self._treeNodesAtDrawnSizes(symbol)
        isFixedClass = self.isFixedLegendLayer()
        if isFixedClass:
            color = self.fixedClassColor(symbol, valueText)
        if color is None:
            if symbol.symbolLayerCount() > 0:
                color = symbol.symbolLayer(0).color()
            else:
                color = symbol.color()

        colorSelector = QGISRedSymbolColorSelector(
            self.tableView,
            geometryHint,
            color,
            True,
            self.tr("Pick color"),
            actualSymbol=previewSymbol,
            # Multiple Demands and the Service Connections demand circle: preview the
            # picked color on the expression-driven circle only, the rest stays as is.
            colorExpressionLayersOnly=(
                identifier == "qgisred_demands"
                or (identifier == "qgisred_serviceconnections" and self.getSelectedVariant() == "circle")
                or self.isLinkMarkerComponentSelected()
            ),
            strokeColorOnly=strokeColorOnly,
            colorLayerFilter=colorLayerFilter,
            # Fixed legends: the preview paints the parts of the symbol that Apply paints
            colorApplier=(
                (lambda previewed, picked: self.applyFixedClassColor(previewed, valueText, picked))
                if isFixedClass else None
            ),
            # Service Connections as a whole: the circle is filled with a softer shade of the line color
            markerFillShade=(
                softenColor if identifier == "qgisred_serviceconnections" and not self.getSelectedVariant() else None
            ),
        )
        colorSelector.colorChanged.connect(self.onRowColorChanged)
        colorSelector.setAutoFillBackground(False)
        if self.currentFieldType == self.FIELD_TYPE_SINGLE:
            colorSelector.setFixedSize(*self.COLOR_SWATCH_SIZE_SINGLE)
            self.tableView.setRowHeight(row, self.COLOR_SWATCH_SIZE_SINGLE[1] + 4)
        else:
            colorSelector.setFixedSize(*self.COLOR_SWATCH_SIZE)

        container = QWidget(self.tableView)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        colorSelector.installEventFilter(self.rowSelectionFilter)
        layout.addStretch()
        layout.addWidget(colorSelector, 0, Qt.AlignmentFlag.AlignVCenter)
        # Polygons only: a fill is the one symbol seen through, so its opacity sits beside the swatch
        hasOpacity = self.effectiveGeometryHint(previewSymbol, geometryHint) == "fill"
        if hasOpacity:
            layout.addSpacing(4)
            layout.addWidget(self.createOpacitySpinBox(colorSelector), 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch()
        container.setAutoFillBackground(False)
        container.installEventFilter(self.rowSelectionFilter)

        colorColumnWidth = self.COLOR_COLUMN_WIDTH_WITH_OPACITY if hasOpacity else self.COLOR_COLUMN_WIDTH
        self.tableView.setColumnWidth(1, colorColumnWidth)
        self.tableView.setCellWidget(row, 1, container)

    def setSizeWidget(self, row, symbol, geometryHint):
        size = self.currentSymbolSize(symbol, geometryHint)
        if self.isFactorCell():
            # Millimetres the swatch draws at 100 %, so the preview can follow the typed percent
            self.factorPreviewAnchors[row] = (
                self._treeNodesAtDrawnSizes(symbol).size() if self.isTreeNodesLayer() else size
            )
            self.tableView.setCellWidget(row, 2, self.createSizePercentSpinBox(row))
            return
        self.tableView.setCellWidget(row, 2, self.createSizeLineEdit(self.formatSizeText(size), row))

    def currentSymbolSize(self, symbol, geometryHint):
        """Millimetres the selected variant is drawn with: what the size cell shows, or what its 100 % stands for."""
        anchor = self._readAnchorSize(symbol)
        if anchor is not None:
            return anchor
        if geometryHint == "fill":
            return self._getFillStrokeWidth(symbol)
        size = self._getLineWidth(symbol) if geometryHint == "line" else self._getNodeSize(symbol)
        if self.isMarkerComponentSelected():
            return self._readMarkerLineMarkerSize(symbol) or size
        return size

    def _readAnchorSize(self, symbol):
        """The size the cell stands for: a style variable, or the literal a query layer draws the element with."""
        if self.isFixedLegendLayer():
            return self._getLineWidth(symbol) if isinstance(symbol, QgsLineSymbol) else symbol.size()
        if self.isTreeNodesLayer():
            markerName = self.TREE_NODE_MARKERS.get(self.getSelectedVariant(), "circle")
            markers = self._circleMarkerLayers(symbol, markerName)
            return self._readTreeNodeSize(markers[0]) if markers else None
        if self.isElementLayer():
            return self._readElementSize(symbol, self.getSelectedVariant())
        return self._readInputLayerSize(symbol)

    @staticmethod
    def formatSizeText(size):
        # Two decimals: millimetre widths such as 0.26 must survive an Apply untouched.
        text = f"{size:.2f}"
        return text[:-1] if text.endswith("0") else text

    def createSizeLineEdit(self, text, row):
        sizeWidget = QGISRedSizeLineEdit(text)
        sizeWidget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sizeWidget.setStyleSheet(self.getBaseLineEditStyle())
        sizeWidget.installEventFilter(self.rowSelectionFilter)
        sizeWidget.textChanged.connect(lambda _text, r=row, w=sizeWidget: self.onSizeChanged(r, w.text()))
        sizeWidget.textEdited.connect(self.markLegendEdited)
        self.syncColorPreviewSize(row, text)
        return sizeWidget

    def createOpacitySpinBox(self, colorSelector):
        opacityWidget = QGISRedOpacityPercentSpinBox()
        opacityWidget.setStyleSheet(self.getBaseSpinBoxStyle())
        opacityWidget.setToolTip(self.tr("Opacity of the fill: 100 % is solid, 0 % invisible."))
        opacityWidget.installEventFilter(self.rowSelectionFilter)
        opacityWidget.showOpacityOf(colorSelector.activeColor)
        opacityWidget.valueChanged.connect(
            lambda _value: colorSelector.setSelectorColor(opacityWidget.colorWithOpacity(colorSelector.activeColor))
        )
        opacityWidget.valueChanged.connect(lambda _value: self.markLegendEdited())
        colorSelector.colorChanged.connect(lambda color: opacityWidget.showOpacityOf(color))
        return opacityWidget

    def createSizePercentSpinBox(self, row):
        sizeWidget = QGISRedSizePercentSpinBox()
        sizeWidget.setStyleSheet(self.getBaseSpinBoxStyle())
        sizeWidget.setToolTip(self.percentSizeTooltip())
        sizeWidget.installEventFilter(self.rowSelectionFilter)
        sizeWidget.valueChanged.connect(lambda _value, r=row, w=sizeWidget: self.onSizeChanged(r, str(w.factor())))
        sizeWidget.valueChanged.connect(lambda _value: self.markLegendEdited())
        self.syncColorPreviewSize(row, str(sizeWidget.factor()))
        return sizeWidget

    def setValueWidget(self, row, valueText, isReadOnlyValue):
        valueWidget = QLineEdit(valueText)
        valueWidget.setReadOnly(True)
        valueWidget.setAlignment(Qt.AlignmentFlag.AlignCenter)

        if self.isInputLayer():
            valueWidget.setEnabled(False)
            valueWidget.setStyleSheet(self.getReadOnlyLineEditStyle())
        elif isReadOnlyValue:
            valueWidget.setStyleSheet(self.getReadOnlyLineEditStyle())
        else:
            valueWidget.setStyleSheet(self.getBaseLineEditStyle())
            valueWidget.mouseDoubleClickEvent = lambda event, r=row: self.openRangeEditor(r)

        valueWidget.installEventFilter(self.rowSelectionFilter)
        self.tableView.setCellWidget(row, 3, valueWidget)

    def setLegendWidget(self, row, legendText):
        legendWidget = QLineEdit(legendText)
        isEnabled = not self.isInputLayer()
        legendWidget.setEnabled(isEnabled)
        legendWidget.setStyleSheet(
            self.getReadOnlyLineEditStyle() if not isEnabled else self.getBaseLineEditStyle()
        )
        legendWidget.installEventFilter(self.rowSelectionFilter)
        legendWidget.textEdited.connect(self.markLegendEdited)

        self.tableView.setCellWidget(row, 4, legendWidget)

    def getBaseLineEditStyle(self):
        return """
            QLineEdit {
                background-color: transparent;
                border: none;
                padding: 2px;
                color: #2b2b2b;
                font-size: %s;
            }
            QLineEdit:focus {
                border: 1px solid #3399ff;
            }
        """ % self.CONTROL_FONT_SIZE

    def getBaseSpinBoxStyle(self):
        return """
            QSpinBox {
                background-color: transparent;
                border: none;
                padding: 2px;
                color: #2b2b2b;
                font-size: %s;
            }
            QSpinBox:focus {
                border: 1px solid #3399ff;
            }
        """ % self.CONTROL_FONT_SIZE

    def getReadOnlyLineEditStyle(self):
        return """
            QLineEdit {
                background-color: transparent;
                border: none;
                padding: 2px;
                color: #808080;
                font-size: %s;
            }
        """ % self.CONTROL_FONT_SIZE

    def getUniqueValuesFromLayer(self):
        if not self.currentLayer or not self.currentFieldName:
            return []

        # For results layers, get values from the All shapefile
        if self.isResultsLayer():
            resultsValues = self.getResultsUniqueValues()
            if resultsValues:
                return resultsValues

        # Original implementation for non-results layers
        fieldIdx = self.currentLayer.fields().indexOf(self.currentFieldName)
        if fieldIdx < 0:
            # The class attribute can be an expression (e.g. the Demand Builder
            # CASE over "Category"): evaluate it per feature instead.
            values = self.getUniqueValuesFromExpression()
        else:
            values = set()
            for feature in self.currentLayer.getFeatures():
                value = feature[self.currentFieldName]
                values.add(str(value) if value is not None else "NULL")

        specialValues = ["NULL", "#NA"]
        regularValues = [v for v in values if v not in specialValues]
        foundSpecials = [v for v in specialValues if v in values]

        return sorted(regularValues) + foundSpecials

    def getUniqueValuesFromExpression(self):
        """Evaluate currentFieldName as an expression over every feature and collect the results."""
        values = set()
        try:
            from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils

            expression = QgsExpression(self.currentFieldName)
            if expression.hasParserError():
                return values
            context = QgsExpressionContext()
            context.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(self.currentLayer))
            for feature in self.currentLayer.getFeatures():
                context.setFeature(feature)
                value = expression.evaluate(context)
                if value == NULL:
                    value = None
                values.add(str(value) if value is not None else "NULL")
        except Exception:
            return values
        return values

    # ============================================================
    # CLASS MANIPULATION - ADD
    # ============================================================

    def onAddClassClicked(self):
        if not self.currentLayer or not self.btClassPlus.isEnabled():
            return
        self.addClassBeforeSelection = False
        self.executeAddClass()

    def addClassAboveSelection(self):
        if not self.currentLayer or not self.btClassPlus.isEnabled():
            return
        self.addClassBeforeSelection = True
        self.executeAddClass()
        self.addClassBeforeSelection = False

    def executeAddClass(self):
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.addCategoricalClass()
            self.sortTableRowsByClassOrder()
            # Adding the last missing value by hand completes the classes too
            self.syncClassesScopeToValues()
        else:
            self.addNumericClass()
            modeId = self.cbMode.currentData()
            if modeId and modeId != "Manual" and modeId != "FixedInterval":
                self.applyClassificationMethod(modeId)

        self.updateButtonStates()
        self.handleColorLogicOnClassChange()
        self.handleSizeLogicOnClassChange()
        self.markLegendEdited()

    def addNumericClass(self):
        if self.tableView.rowCount() >= self.MAX_CLASSES:
            self.showMaxClassesError()
            return

        selectedRows = self.getSelectedRows()
        if len(selectedRows) > 1:
            self.tableView.clearSelection()
            selectedRows = []

        insertionRow = self.calculateNumericInsertionRow(selectedRows)
        lower, upper = self.calculateInitialRangeForNewRow(insertionRow)

        modeId = self.cbMode.currentData()
        colorMode = self.currentColorMode()
        sizeMode = self.currentSizeMode()
        isManualMode = modeId is None or modeId == "Manual"

        if isManualMode and colorMode == "Manual":
            newColor = self.getSmartColorForNewRow(insertionRow)
        else:
            newColor = self.generateRandomColor()

        if isManualMode and sizeMode == "Manual":
            smartSize = self.getSmartSizeForNewRow(insertionRow)
        else:
            smartSize = None

        self.tableView.insertRow(insertionRow)

        symbol = self.createClassSymbol(newColor)

        if smartSize is not None:
            if self.currentLayer.geometryType() == WKB_LINE_GEOMETRY:
                symbol.setWidth(smartSize)
            else:
                symbol.setSize(smartSize)
        else:
            self.setDefaultSymbolSize(symbol)

        valueText = f"{lower:.2f} - {upper:.2f}"
        self.setRowWidgets(
            insertionRow,
            symbol,
            True,
            valueText,
            valueText,
            self.getGeometryHint(),
        )

        self.updateAdjacentRowsAfterInsertion(insertionRow, lower, upper)

        if isManualMode and sizeMode == "Manual":
            self.smoothEdgeSizeAfterInsertion(insertionRow)

        self.tableView.clearSelection()
        self.tableView.selectRow(insertionRow)
        self.updateClassCount()
        self.refreshAllLegendLabels()

    def calculateNumericInsertionRow(self, selectedRows):
        if selectedRows and len(selectedRows) == 1:
            row = selectedRows[0]
            if not self.addClassBeforeSelection:
                row += 1
            return row
        return self.tableView.rowCount()

    def addCategoricalClass(self):
        if self.tableView.rowCount() >= self.MAX_CLASSES:
            self.showMaxClassesError()
            return

        if not self.availableUniqueValues:
            self.showNotice(self.tr("All values are already classified."), level=3)
            return

        value = self.availableUniqueValues.pop(0)
        self.usedUniqueValues.append(value)

        insertionRow = self.calculateCategoricalInsertionRow()

        self.tableView.insertRow(insertionRow)

        symbol = self.createClassSymbol(self.generateRandomColor())
        self.setDefaultSymbolSize(symbol)

        displayValue = str(value)
        unitAbbr = self.getCurrentLayerUnitAbbr()
        legendText = f"{value} {unitAbbr}" if unitAbbr else displayValue

        self.setRowWidgets(
            insertionRow,
            symbol,
            True,
            displayValue,
            legendText,
            self.getGeometryHint(),
            isReadOnlyValue=True,
        )

        self.tableView.clearSelection()
        self.tableView.selectRow(insertionRow)
        self.updateClassCount()
        self.updateButtonStates()
        self.updateClassCountLimits()

    def calculateCategoricalInsertionRow(self):
        selectedRows = self.getSelectedRows()
        insertionRow = self.tableView.rowCount()

        if self.hasOtherValuesCategory():
            insertionRow -= 1

        if selectedRows and len(selectedRows) == 1:
            selectedWidget = self.tableView.cellWidget(selectedRows[0], 3)
            if isinstance(selectedWidget, QLineEdit) and selectedWidget.text() in [
                self.tr("Other Values"),
                "Other Values",
            ]:
                insertionRow = selectedRows[0]
            elif self.addClassBeforeSelection:
                insertionRow = selectedRows[0]
            else:
                insertionRow = selectedRows[0] + 1

        return insertionRow

    def setDefaultSymbolSize(self, symbol):
        # The symbol class decides, not the layer geometry: an invalid layer can
        # report a geometry that does not match the symbols its renderer holds.
        if isinstance(symbol, QgsLineSymbol):
            symbol.setWidth(0.4)
        elif isinstance(symbol, QgsMarkerSymbol):
            symbol.setSize(3)
        elif hasattr(symbol, "setSize"):
            symbol.setSize(1.5)

    def classifyAllUniqueValues(self):
        if len(self.availableUniqueValues) == 0:
            self.showNotice(self.tr("All values are already classified."), level=3)
            return
        self.classifyMissingUniqueValues()

    def classifyMissingUniqueValues(self):
        uniqueCountToAdd = len(self.availableUniqueValues)

        if uniqueCountToAdd == 0:
            return

        currentCount = self.tableView.rowCount()
        totalPotential = currentCount + uniqueCountToAdd

        if totalPotential > self.MAX_CLASSES:
            QMessageBox.critical(
                self,
                self.tr("Limit exceeded"),
                self.tr("Adding %1 classes would result in %2 total classes,\nwhich exceeds the maximum limit of %3.")
                .replace("%1", str(uniqueCountToAdd))
                .replace("%2", str(totalPotential))
                .replace("%3", str(self.MAX_CLASSES)),
            )
            return

        self.tableView.setUpdatesEnabled(False)
        self.tableView.blockSignals(True)

        progress = None
        useProgress = uniqueCountToAdd > self.WARN_CLASSES

        if useProgress:
            progress = QProgressDialog(
                self.tr("Adding classes..."),
                self.tr("Cancel"),
                0,
                uniqueCountToAdd,
                self,
            )
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setMinimumDuration(0)
            progress.setValue(0)

        try:
            count = 0
            while self.availableUniqueValues:
                self.addCategoricalClass()
                count += 1

                if useProgress:
                    progress.setValue(count)
                    QApplication.processEvents()
                    if progress.wasCanceled():
                        break

            self.removeOtherValuesRows()

        finally:
            if progress:
                progress.close()

            self.tableView.blockSignals(False)
            self.tableView.setUpdatesEnabled(True)

            self.sortTableRowsByClassOrder()
            self.updateClassCount()
            self.syncClassesScopeToValues()
            self.updateButtonStates()
            self.handleColorLogicOnClassChange()
            self.handleSizeLogicOnClassChange()
            self.markLegendEdited()

    def showMaxClassesError(self):
        QMessageBox.critical(
            self,
            self.tr("Limit exceeded"),
            self.tr("Maximum of %1 classes reached.").replace("%1", str(self.MAX_CLASSES)),
        )

    # ============================================================
    # CLASS MANIPULATION - REMOVE AND MOVE
    # ============================================================

    def removeClass(self):
        rows = sorted(self.getSelectedRows(), reverse=True)
        if not rows:
            return

        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.removeCategoricalRows(rows)
            # A value without its class can be added again: the classes are no longer all there
            self.syncClassesScopeToValues()
        else:
            self.removeNumericRows(rows)

        self.updateClassCount()
        self.refreshAllLegendLabels()
        self.updateButtonStates()
        self.markLegendEdited()
        self.handleColorLogicOnClassChange()
        self.handleSizeLogicOnClassChange(isRemoval=True)

        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.updateClassCountLimits()

    def removeCategoricalRows(self, rows):
        for row in rows:
            widget = self.tableView.cellWidget(row, 3)
            if isinstance(widget, QLineEdit):
                value = widget.text()
                if (
                    value != self.tr("Other Values")
                    and value in self.usedUniqueValues
                ):
                    self.usedUniqueValues.remove(value)
                    self.availableUniqueValues.append(value)
            self.tableView.removeRow(row)

        self.sortAvailableUniqueValues()

    def removeNumericRows(self, rows):
        lowestRow = rows[-1]
        for row in rows:
            self.tableView.removeRow(row)
        self.mergeAdjacentRowsAfterDeletion(lowestRow)

    def removeCategoricalRow(self, row):
        widget = self.tableView.cellWidget(row, 3)
        if isinstance(widget, QLineEdit):
            value = widget.text()
            if value != self.tr("Other Values") and value in self.usedUniqueValues:
                self.usedUniqueValues.remove(value)
                self.availableUniqueValues.append(value)

        self.tableView.removeRow(row)
        self.sortAvailableUniqueValues()
        self.updateButtonStates()

    def sortAvailableUniqueValues(self):
        specialValues = ["NULL", "#NA"]
        regularValues = [value for value in self.availableUniqueValues if value not in specialValues]
        foundSpecials = [value for value in specialValues if value in self.availableUniqueValues]
        self.availableUniqueValues = sorted(regularValues) + foundSpecials

    def currentClassOrder(self):
        classOrderCombo = getattr(self, "cbClassOrder", None)
        return classOrderCombo.currentData() if classOrderCombo is not None else "none"

    def sortTableRowsByClassOrder(self):
        """Reorder the class rows by value; NULL, #NA and Other Values stay last in their order.

        A Demand Builder theme keeps Uncategorized first, as its style is built on load.
        """
        classOrder = self.currentClassOrder()
        if classOrder == "none" or self.currentFieldType != self.FIELD_TYPE_CATEGORICAL:
            return
        specialValues = ["NULL", "#NA", self.tr("Other Values"), "Other Values"]
        leadingValues = [DEMAND_BUILDER_UNCATEGORIZED] if self.isDemandBuilderLayer() else []
        rows = [(self.getRowClassValue(row), self.getRowData(row)) for row in range(self.tableView.rowCount())]
        leadingRows = [item for item in rows if item[0] in leadingValues]
        regularRows = sorted((item for item in rows if item[0] not in specialValues + leadingValues),
                             key=lambda item: QGISRedStylingUtils.classValueSortKey(item[0]),
                             reverse=classOrder == "descending")
        specialRows = [item for item in rows if item[0] in specialValues]
        orderedRows = leadingRows + regularRows + specialRows
        if [item[0] for item in orderedRows] == [item[0] for item in rows]:
            return
        for row, (_value, data) in enumerate(orderedRows):
            self.setRowData(row, data)
        self.markLegendEdited()

    def getRowData(self, row):
        """What a class row shows, to rebuild it in another place of the table."""
        checkboxContainer = self.tableView.cellWidget(row, 0)
        checkbox = checkboxContainer.findChild(QCheckBox) if checkboxContainer else None
        colorContainer = self.tableView.cellWidget(row, 1)
        colorSelector = colorContainer.findChild(QGISRedSymbolColorSelector) if colorContainer else None
        sizeWidget = self.tableView.cellWidget(row, 2)
        valueWidget = self.tableView.cellWidget(row, 3)
        legendWidget = self.tableView.cellWidget(row, 4)
        return {
            "visible": checkbox.isChecked() if checkbox else True,
            "symbol": colorSelector.previewSymbol() if colorSelector else None,
            "color": QColor(colorSelector.activeColor) if colorSelector else None,
            "sizeText": sizeWidget.text() if isinstance(sizeWidget, QLineEdit) else None,
            "value": valueWidget.text() if isinstance(valueWidget, QLineEdit) else "",
            "legend": legendWidget.text() if isinstance(legendWidget, QLineEdit) else "",
        }

    def setRowData(self, row, data):
        """Rebuilds a class row with the builders of a new class, so it keeps its signals."""
        symbol = data["symbol"]
        if symbol is None:
            symbol = QgsSymbol.defaultSymbol(self.currentLayer.geometryType())
        if data["color"] is not None:
            self.applyRowColorToSymbol(symbol, data["color"])
        geometryHint = self.effectiveGeometryHint(symbol, self.getGeometryHint())
        self.setCheckboxWidget(row, data["visible"])
        self.setColorWidget(row, symbol, geometryHint, data["value"])
        # The size typed in the row, which the symbol may not carry yet
        if data["sizeText"] is not None and not self.isFactorCell():
            self.tableView.setCellWidget(row, 2, self.createSizeLineEdit(data["sizeText"], row))
        else:
            self.setSizeWidget(row, symbol, geometryHint)
        self.setValueWidget(row, data["value"], True)
        self.setLegendWidget(row, data["legend"])

    def moveClassUp(self):
        self.moveRow(-1)

    def moveClassDown(self):
        self.moveRow(1)

    def moveRow(self, offset):
        rows = self.getSelectedRows()
        if len(rows) != 1:
            return
        row = rows[0]
        target = row + offset
        if not self.canMoveRowTo(row, target):
            return
        self.swapTableRows(row, target)
        self.tableView.selectRow(target)
        # A hand-made order is no longer ascending or descending
        self.setClassOrderSilently("none")
        self.markLegendEdited()

    def canMoveRowTo(self, row, target):
        """Other Values is always the last class: it does not move, nor does a class go below it."""
        if not (0 <= target < self.tableView.rowCount()):
            return False
        otherValues = (self.tr("Other Values"), "Other Values")
        return self.getRowClassValue(row) not in otherValues and self.getRowClassValue(target) not in otherValues

    def swapTableRows(self, row1, row2):
        data1 = self.getRowData(row1)
        data2 = self.getRowData(row2)
        self.setRowData(row1, data2)
        self.setRowData(row2, data1)

    # ============================================================
    # NUMERIC CLASSIFICATION LOGIC
    # ============================================================

    def calculateInitialRangeForNewRow(self, row):
        """Determines range for new row using half-splitting logic for contiguous ranges."""
        total = self.tableView.rowCount()

        if total == 0:
            return self.getLayerMinMax()

        if total == 1:
            return self.calculateSplitRangeForSingleRow(row)

        return self.calculateSplitRangeForMultipleRows(row, total)

    def calculateSplitRangeForSingleRow(self, row):
        existing = self.getRangeValues(0)
        if existing:
            lower, upper = existing
            mid = (lower + upper) / 2.0
            if row == 0:
                return (lower, mid)
            else:
                return (mid, upper)
        return self.getLayerMinMax()

    def calculateSplitRangeForMultipleRows(self, row, total):
        if row == 0:
            splitRow = 0
        elif row >= total:
            splitRow = total - 1
        else:
            if self.addClassBeforeSelection:
                splitRow = row
            else:
                splitRow = row - 1

        targetRange = self.getRangeValues(splitRow)
        if targetRange:
            lower, upper = targetRange
            mid = (lower + upper) / 2.0

            if row <= splitRow:
                return (lower, mid)
            else:
                return (mid, upper)

        return self.getLayerMinMax()

    def getLayerMinMax(self):
        values = self.getNumericValues()
        if values and len(values) > 0:
            return (min(values), max(values))
        return (0.0, 1.0)

    def getRangeValues(self, row):
        widget = self.tableView.cellWidget(row, 3)
        if not isinstance(widget, QLineEdit):
            return None
        try:
            parts = widget.text().split(" - ")
            return float(parts[0]), float(parts[1])
        except Exception:
            return None

    def updateAdjacentRowsAfterInsertion(self, row, newLower, newUpper):
        total = self.tableView.rowCount()

        if total == 2:
            self.handleTwoRowInsertion(row, newLower, newUpper)
            return

        if row > 0:
            prevRange = self.getRangeValues(row - 1)
            if prevRange:
                prevLower, prevUpper = prevRange
                if abs(prevUpper - newLower) < 0.0001 or prevUpper > newLower:
                    self.updateRangeValue(row - 1, None, newLower)

        if row < total - 1:
            nextRange = self.getRangeValues(row + 1)
            if nextRange:
                nextLower, nextUpper = nextRange
                if abs(nextLower - newUpper) < 0.0001 or nextLower < newUpper:
                    self.updateRangeValue(row + 1, newUpper, None)

    def handleTwoRowInsertion(self, row, newLower, newUpper):
        range0 = self.getRangeValues(0)
        range1 = self.getRangeValues(1)

        if range0 and range1:
            if row == 0:
                self.updateRangeValue(1, newUpper, None)
            else:
                self.updateRangeValue(0, None, newLower)

    def mergeAdjacentRowsAfterDeletion(self, rowPos):
        if rowPos > 0 and rowPos < self.tableView.rowCount():
            currentRange = self.getRangeValues(rowPos)
            if currentRange:
                self.updateRangeValue(rowPos - 1, None, currentRange[0])

    def updateRangeValue(self, row, newLower=None, newUpper=None):
        currentRange = self.getRangeValues(row)
        if not currentRange:
            return

        lower, upper = currentRange

        if newLower is not None:
            lower = newLower
        if newUpper is not None:
            upper = newUpper

        text = self.formatRangeText(lower, upper)
        valueWidget = self.tableView.cellWidget(row, 3)

        if isinstance(valueWidget, QLineEdit):
            valueWidget.setText(text)

        self.updateLegendsValues(row, lower, upper)

    @staticmethod
    def formatRangeText(lower, upper):
        """The bounds as the Value column shows them: enough decimals to keep a bound such as 14.995."""
        return f"{QGISRedStylingUtils.formatBreak(lower, 4)} - {QGISRedStylingUtils.formatBreak(upper, 4)}"

    def updateLegendsValues(self, row, lower, upper):
        legendWidget = self.tableView.cellWidget(row, 4)
        if not isinstance(legendWidget, QLineEdit):
            return

        unitAbbr = self.getCurrentLayerUnitAbbr()
        totalRows = self.tableView.rowCount()
        decimalPlaces = self.calculateDecimalPlaces(totalRows)
        formatString = f"{{:.{decimalPlaces}f}}"

        if row == 0:
            newLegendText = self.formatFirstRowLegend(upper, formatString, unitAbbr)
        elif row == totalRows - 1:
            newLegendText = self.formatLastRowLegend(lower, formatString, unitAbbr)
        else:
            newLegendText = self.formatMiddleRowLegend(lower, upper, formatString, unitAbbr)

        legendWidget.setText(newLegendText)

    def calculateDecimalPlaces(self, totalRows):
        values = self.getNumericValues()
        if values and len(values) > 0:
            minValue, maxValue = min(values), max(values)
            try:
                precision = self.calculateLegendRoundingPrecision(minValue, maxValue, totalRows)
                return max(0, -precision)
            except ValueError:
                return 2
        return 2

    def formatFirstRowLegend(self, upper, formatString, unitAbbr):
        if unitAbbr:
            return f"< {formatString.format(upper)}{UNIT_SEPARATOR}{unitAbbr}"
        return f"< {formatString.format(upper)}"

    def formatLastRowLegend(self, lower, formatString, unitAbbr):
        if unitAbbr:
            return f"> {formatString.format(lower)}{UNIT_SEPARATOR}{unitAbbr}"
        return f"> {formatString.format(lower)}"

    def formatMiddleRowLegend(self, lower, upper, formatString, unitAbbr):
        if unitAbbr:
            return f"{formatString.format(lower)} < {formatString.format(upper)}{UNIT_SEPARATOR}{unitAbbr}"
        return f"{formatString.format(lower)} < {formatString.format(upper)}"

    def refreshAllLegendLabels(self):
        for row in range(self.tableView.rowCount()):
            values = self.getRangeValues(row)
            if values:
                self.updateLegendsValues(row, values[0], values[1])

    def calculateLegendRoundingPrecision(self, minValue, maxValue, intervals=10):
        """Calculates optimal rounding precision for legend values based on data range and interval count."""
        if intervals <= 0:
            raise ValueError("intervals must be > 0")
        if maxValue < minValue:
            raise ValueError("maxValue must be >= minValue")

        increment = (maxValue - minValue) / intervals
        meanAbs = (abs(minValue) + abs(maxValue)) / 2.0

        m1 = math.floor(math.log10(meanAbs) - 2 + 0.5) if meanAbs > 0 else 0
        m2 = math.floor(math.log10(increment)) if increment > 0 else 0

        return min(m1, m2)

    def calculateOptimalInterval(self):
        values = self.getNumericValues()
        if not values:
            return

        valueRange = max(values) - min(values)
        if valueRange == 0:
            self.spinIntervalRange.setValue(1.0)
            return

        target = valueRange / 5.0
        magnitude = math.floor(math.log10(target))
        mantissa = target / (10**magnitude)

        if mantissa <= 1.5:
            niceValue = 1
        elif mantissa <= 3:
            niceValue = 2
        elif mantissa <= 7:
            niceValue = 5
        else:
            niceValue = 10

        self.spinIntervalRange.blockSignals(True)
        self.spinIntervalRange.setValue(niceValue * (10**magnitude))
        self.spinIntervalRange.blockSignals(False)

    def applyClassificationMethod(self, methodId):
        """Applies the selected classification algorithm to generate class breaks."""
        values = self.getNumericValues()
        if not values:
            return

        numClasses = self.tableView.rowCount() or 5
        minValue, maxValue = min(values), max(values)

        previousColors = self.collectCurrentTableColors()

        breaks = self.calculateBreaksForMethod(methodId, values, numClasses, minValue, maxValue)

        if len(breaks) < 2:
            return

        numClasses = len(breaks) - 1
        self.adjustTableRowCount(numClasses)
        self.applyBreaksToTable(breaks, numClasses, minValue, maxValue)

        self.updateClassCount()
        self.applyColorLogic(previousColors=previousColors)
        self.handleSizeLogicOnClassChange()

    def calculateBreaksForMethod(self, methodId, values, numClasses, minValue, maxValue):
        if methodId == "EqualInterval":
            return self.calculateEqualIntervalBreaks(numClasses, minValue, maxValue)

        if methodId == "FixedInterval":
            return self.calculateFixedIntervalBreaks(minValue, maxValue)

        if methodId == "Quantile":
            return self.calculateQuantileBreaks(values, numClasses, minValue, maxValue)

        if methodId == "Jenks":
            return self.calculateJenksBreaks(numClasses, minValue)

        if methodId == "StdDev":
            return self.calculateStdDevBreaks(values, numClasses, minValue, maxValue)

        if methodId == "Pretty":
            return self.calculatePrettyBreaks(numClasses, minValue)

        return []

    def calculateEqualIntervalBreaks(self, numClasses, minValue, maxValue):
        step = (maxValue - minValue) / numClasses
        return [minValue + i * step for i in range(numClasses + 1)]

    def calculateFixedIntervalBreaks(self, minValue, maxValue):
        step = self.spinIntervalRange.value()
        breaks = [minValue]
        current = minValue
        while current < maxValue:
            current += step
            breaks.append(current)
        return breaks

    def calculateQuantileBreaks(self, values, numClasses, minValue, maxValue):
        breaks = [minValue]
        for i in range(1, numClasses):
            index = min(int(i / numClasses * len(values)), len(values) - 1)
            breaks.append(values[index])
        breaks.append(maxValue)
        return breaks

    def calculateJenksBreaks(self, numClasses, minValue):
        # For results layers, use values from All shapefile
        if self.isResultsLayer():
            allLayer = self.loadResultsAllLayer()
            fieldName = self.getResultFieldMapping()
            if allLayer and fieldName:
                classifier = QgsClassificationJenks()
                classifier.setLabelFormat("%1 - %2")
                classes = classifier.classes(allLayer, fieldName, numClasses)
                del allLayer
                return [minValue] + [cls.upperBound() for cls in classes]

        # Original implementation for non-results layers
        classifier = QgsClassificationJenks()
        classifier.setLabelFormat("%1 - %2")
        classes = classifier.classes(self.currentLayer, self.currentFieldName, numClasses)
        return [minValue] + [cls.upperBound() for cls in classes]

    def calculateStdDevBreaks(self, values, numClasses, minValue, maxValue):
        mean = statistics.mean(values)
        stdDev = statistics.stdev(values) if len(values) > 1 else 0

        breaks = [minValue, maxValue]
        for i in range(-numClasses // 2, numClasses // 2 + 1):
            breakValue = mean + i * stdDev
            if minValue < breakValue < maxValue:
                breaks.append(breakValue)

        return sorted(list(set(breaks)))

    def calculatePrettyBreaks(self, numClasses, minValue):
        # For results layers, use values from All shapefile
        if self.isResultsLayer():
            allLayer = self.loadResultsAllLayer()
            fieldName = self.getResultFieldMapping()
            if allLayer and fieldName:
                classifier = QgsClassificationPrettyBreaks()
                classes = classifier.classes(allLayer, fieldName, numClasses)
                del allLayer
                return [minValue] + [cls.upperBound() for cls in classes]

        # Original implementation for non-results layers
        classifier = QgsClassificationPrettyBreaks()
        classes = classifier.classes(self.currentLayer, self.currentFieldName, numClasses)
        return [minValue] + [cls.upperBound() for cls in classes]

    def adjustTableRowCount(self, targetCount):
        while self.tableView.rowCount() < targetCount:
            self.addNumericClass()
        while self.tableView.rowCount() > targetCount:
            self.tableView.removeRow(self.tableView.rowCount() - 1)

    def applyBreaksToTable(self, breaks, numClasses, minValue, maxValue):
        try:
            precision = self.calculateLegendRoundingPrecision(minValue, maxValue, numClasses)
            decimalPlaces = max(0, -precision)
        except ValueError:
            decimalPlaces = 2

        formatString = f"{{:.{decimalPlaces}f}}"
        unitAbbr = self.getCurrentLayerUnitAbbr()

        for i in range(numClasses):
            lower, upper = breaks[i], breaks[i + 1]
            valueText = f"{formatString.format(lower)} - {formatString.format(upper)}"

            valueWidget = self.tableView.cellWidget(i, 3)
            if isinstance(valueWidget, QLineEdit):
                valueWidget.setText(valueText)

            legendText = self.formatLegendForBreaks(i, numClasses, lower, upper, formatString, unitAbbr)
            legendWidget = self.tableView.cellWidget(i, 4)
            if isinstance(legendWidget, QLineEdit):
                legendWidget.setText(legendText)

    def formatLegendForBreaks(self, index, numClasses, lower, upper, formatString, unitAbbr):
        if index == 0:
            return self.formatFirstRowLegend(upper, formatString, unitAbbr)
        if index == numClasses - 1:
            return self.formatLastRowLegend(lower, formatString, unitAbbr)
        return self.formatMiddleRowLegend(lower, upper, formatString, unitAbbr)

    def getNumericValues(self):
        if not self.currentLayer or not self.currentFieldName:
            return []

        # For results layers, get values from the All shapefile
        if self.isResultsLayer():
            resultsValues = self.getResultsNumericValues()
            if resultsValues:
                return resultsValues

        # Original implementation for non-results layers
        values = []
        for feature in self.currentLayer.getFeatures():
            with suppress(Exception):
                values.append(float(feature[self.currentFieldName]))

        return sorted(values)

    # ============================================================
    # RANGE EDITING
    # ============================================================

    def openRangeEditor(self, row):
        modeId = self.cbMode.currentData()
        if modeId and modeId != "Manual":
            self.showNotice(
                self.tr("The ranges are calculated by the %1 mode. Switch the mode to Manual to edit them.")
                .replace("%1", self.cbMode.currentText())
            )
            return

        currentRange = self.getRangeValues(row)
        if not currentRange:
            return

        unitAbbr = self.getCurrentLayerUnitAbbr()
        dialog = QGISRedRangeEditDialog(currentRange[0], currentRange[1], self, unitAbbreviation=unitAbbr)

        if dialog.exec():
            newLower, newUpper = dialog.getRangeValues()

            if not self.validateRangeEdit(row, newLower, newUpper):
                return

            self.updateRangeValue(row, newLower, newUpper)

            if row > 0:
                self.updateRangeValue(row - 1, None, newLower)
            if row < self.tableView.rowCount() - 1:
                self.updateRangeValue(row + 1, newUpper, None)

            if self.currentSizeMode() == "Proportional to Value":
                self.applySizeLogic()
            self.markLegendEdited()

    def validateRangeEdit(self, row, newLower, newUpper):
        if newLower >= newUpper:
            QMessageBox.warning(
                self, self.tr("Invalid range"), self.tr("Min value must be less than Max value.")
            )
            return False

        if row > 0:
            prevRange = self.getRangeValues(row - 1)
            if prevRange and newLower < prevRange[0]:
                QMessageBox.warning(
                    self,
                    self.tr("Range overflow"),
                    self.tr("New minimum (%1) is smaller than the previous row's minimum (%2).\nCannot apply changes.")
                    .replace("%1", str(newLower)).replace("%2", str(prevRange[0])),
                )
                return False

        if row < self.tableView.rowCount() - 1:
            nextRange = self.getRangeValues(row + 1)
            if nextRange and newUpper > nextRange[1]:
                QMessageBox.warning(
                    self,
                    self.tr("Range overflow"),
                    self.tr("New maximum (%1) is larger than the next row's maximum (%2).\nCannot apply changes.")
                    .replace("%1", str(newUpper)).replace("%2", str(nextRange[1])),
                )
                return False

        return True

    def onSizeChanged(self, row, text):
        with suppress(Exception):
            float(text)
            self.syncColorPreviewSize(row, text)

            # Update size palette when in automatic interval mode with manual sizes
            sizeMode = self.currentSizeMode()
            modeId = self.cbMode.currentData()
            isAutomaticIntervalMode = modeId is not None and modeId != "Manual"

            if isAutomaticIntervalMode and sizeMode == "Manual":
                currentSizes = self.collectCurrentTableSizes()
                if len(currentSizes) >= 2:
                    self.sizePaletteEmulator.setPaletteFromSizes(currentSizes)

    def syncColorPreviewSize(self, row, text):
        colorContainer = self.tableView.cellWidget(row, 1)
        colorWidget = colorContainer.findChild(QGISRedSymbolColorSelector) if colorContainer else None
        if colorWidget:
            with suppress(ValueError, TypeError):
                value = float(text)
                if self.isFactorCell():
                    value *= self.factorPreviewAnchors.get(row, 1.0)
                colorWidget.setPreviewSizeValue(value)

    # ============================================================
    # RENDERER CONVERSION
    # ============================================================

    def convertToCategorized(self, field):
        layer = self.currentLayer
        fieldIdx = layer.fields().indexOf(field)
        if fieldIdx < 0:
            return

        rawValues = layer.uniqueValues(fieldIdx)
        nonNullValues = [v for v in rawValues if v is not None and str(v) != "NULL"]
        hasNull = any(v is None or str(v) == "NULL" for v in rawValues)
        uniqueValues = sorted(nonNullValues)
        categories = []

        unitAbbr = self.getUnitAbbrForLayer()

        for value in uniqueValues:
            symbol = self.createClassSymbol(self.generateRandomHsvColor(), layer)
            self.setSymbolSizeForGeometry(symbol)

            label = str(value)
            if unitAbbr:
                label = f"{value} {unitAbbr}"

            category = QgsRendererCategory(value, symbol, label)
            categories.append(category)

        if hasNull:
            symbol = QgsSymbol.defaultSymbol(layer.geometryType())
            symbol.setColor(self.generateRandomHsvColor())
            self.setSymbolSizeForGeometry(symbol)
            categories.append(QgsRendererCategory(None, symbol, "NULL"))

        renderer = QgsCategorizedSymbolRenderer(field, categories)
        self._workingRenderer = renderer

    def restoreOriginalCategorizedRenderer(self, field):
        """Graduated -> Categorized round-trips show the layer's own categories again."""
        original = self.originalRenderer
        if isinstance(original, QgsCategorizedSymbolRenderer) and original.classAttribute() == field:
            self._workingRenderer = original.clone()
            return True
        return False

    def restoreOriginalGraduatedRenderer(self, field):
        """Reuse the renderer the layer had when the dialog opened instead of synthesizing
        a generic classification, so Categorized -> Graduated round-trips keep the legend."""
        original = self.originalRenderer
        if isinstance(original, QgsRuleBasedRenderer):
            original = self.ruleBasedAsGraduated(original)
        if isinstance(original, QgsGraduatedSymbolRenderer) and original.classAttribute() == field:
            self._workingRenderer = original.clone()
            return True
        return False

    def convertToGraduated(self, field):
        layer = self.currentLayer
        fieldIdx = layer.fields().indexOf(field)
        if fieldIdx < 0:
            return

        minVal = layer.minimumValue(fieldIdx)
        maxVal = layer.maximumValue(fieldIdx)

        if minVal is None or maxVal is None:
            return

        numClasses = 5
        interval = (maxVal - minVal) / numClasses
        ranges = []

        startColor = QColor(0, 255, 0)
        endColor = QColor(255, 0, 0)

        for i in range(numClasses):
            lower = minVal + (i * interval)
            upper = minVal + ((i + 1) * interval)

            color = self.interpolateColor(startColor, endColor, i, numClasses)

            symbol = self.createClassSymbol(color, layer)
            self.setSymbolSizeForGeometry(symbol)

            label = f"{lower:.1f} - {upper:.1f}"
            rangeObj = QgsRendererRange(lower, upper, symbol, label)
            ranges.append(rangeObj)

        renderer = QgsGraduatedSymbolRenderer(field, ranges)
        self._workingRenderer = renderer

    def interpolateColor(self, startColor, endColor, index, total):
        t = index / max(1, total - 1)
        return QColor(
            int(startColor.red() + t * (endColor.red() - startColor.red())),
            int(startColor.green() + t * (endColor.green() - startColor.green())),
            int(startColor.blue() + t * (endColor.blue() - startColor.blue())),
        )

    def setSymbolSizeForGeometry(self, symbol):
        # The symbol class decides, not the layer geometry: an invalid layer can
        # report a geometry that does not match the symbols its renderer holds.
        if isinstance(symbol, QgsLineSymbol):
            symbol.setWidth(0.6)
        elif hasattr(symbol, "setSize"):
            symbol.setSize(2.5)

    def applyColorToSymbol(self, symbol, color):
        """Applies fill color to all layers of a symbol, preserving its structure."""
        for i in range(symbol.symbolLayerCount()):
            symbolLayer = symbol.symbolLayer(i)
            # Strokes belong to the style: a fill keeps its outline like markers and lines do
            symbolLayer.setColor(color)
            # Handle sub-symbols (e.g., marker line's marker symbol)
            if hasattr(symbolLayer, 'subSymbol') and symbolLayer.subSymbol():
                self.applyColorToSymbol(symbolLayer.subSymbol(), color)

    def fixedClassColor(self, symbol, classValue):
        """Color a class of a fixed legend stands for: the one of its lines, of the fill of the
        incidence star or of the stroke of its circles, which are white or hollow inside."""
        colorLayer = symbol.symbolLayer(0)
        if isinstance(symbol, QgsLineSymbol) or classValue == self.INCIDENCE_CLASS:
            return QColor(colorLayer.color())
        return QColor(colorLayer.strokeColor())

    def applyFixedClassColor(self, symbol, classValue, color):
        self._replaceSymbolColor(symbol, self.fixedClassColor(symbol, classValue), color)

    def _replaceSymbolColor(self, symbol, currentColor, newColor):
        """Give newColor to every fill and stroke drawn in currentColor, markers on a line included;
        the frame of a tank or reservoir icon follows with the darker shade of each color."""
        replacements = {
            currentColor.rgb(): newColor,
            currentColor.darker(FRAME_DARKEN_FACTOR).rgb(): newColor.darker(FRAME_DARKEN_FACTOR),
        }
        for i in range(symbol.symbolLayerCount()):
            symbolLayer = symbol.symbolLayer(i)
            if hasattr(symbolLayer, "subSymbol") and symbolLayer.subSymbol():
                self._replaceSymbolColor(symbolLayer.subSymbol(), currentColor, newColor)
                continue
            fillReplacement = replacements.get(symbolLayer.color().rgb())
            strokeReplacement = replacements.get(symbolLayer.strokeColor().rgb())
            if fillReplacement is not None:
                symbolLayer.setColor(fillReplacement)
            if strokeReplacement is not None and symbolLayer.strokeColor().isValid():
                symbolLayer.setStrokeColor(strokeReplacement)

    def templateSymbol(self, existingSymbols):
        """Symbol for a class the layer did not have before: a copy of one it already has.

        A default symbol is a bare marker or line, and on result layers everything that
        makes the style work lives in the existing ones — the data-defined size expressions
        that tell tanks and reservoirs apart from junctions, the pump and valve icons, the
        flow arrows. Building a new class from scratch dropped all of it. Colour and size
        are overwritten from the table straight after, so only the structure is inherited.
        """
        for symbol in reversed(existingSymbols):
            if symbol is not None:
                return symbol.clone()
        return QgsSymbol.defaultSymbol(self.currentLayer.geometryType())

    def createClassSymbol(self, color, layer=None):
        """A fresh symbol for a new class in this colour; a fill takes the opacity of the Opacity control."""
        symbol = QgsSymbol.defaultSymbol((layer or self.currentLayer).geometryType())
        if isinstance(symbol, QgsFillSymbol):
            opacitySpin = getattr(self, "spinFillOpacity", None)
            percent = opacitySpin.value() if opacitySpin is not None else self.DEFAULT_FILL_OPACITY_PERCENT
            color = QColor(color)
            color.setAlpha(round(percent * 255 / 100))
        symbol.setColor(color)
        return symbol

    def applySizeToSymbol(self, symbol, size):
        """Applies size to a symbol, preserving its structure."""
        hint = self.effectiveGeometryHint(symbol, self.getGeometryHint())
        if hint == "line":
            symbol.setWidth(size)
        elif hint == "fill":
            self._setFillStrokeWidth(symbol, size)
        elif hasattr(symbol, "setSize"):
            symbol.setSize(size)
            self.applyNodeSizeExpressions(symbol, size)

    def applyNodeSizeExpressions(self, symbol, size):
        """Write the size into the data-defined expressions that actually draw the markers.

        On result layers the marker size comes from a per-symbol-layer expression, and a
        data-defined property always beats setSize(). Writing only the latter is why the
        size used to change in the legend — drawn with no feature, so the expression cannot
        evaluate and QGIS falls back to the static size — and not on the map.

        Tanks and reservoirs keep their own size: apply_junction_size leaves their
        expressions alone, and Appearance scales them with a factor of their own.
        """
        for index in range(symbol.symbolLayerCount()):
            with suppress(Exception):
                symbolLayer = symbol.symbolLayer(index)
                properties = symbolLayer.dataDefinedProperties()
                sizeProperty = properties.property(SL_PROP_SIZE)
                if not sizeProperty.isActive():
                    continue
                expression = sizeProperty.expressionString()
                updated = apply_junction_size(expression, size)
                if updated != expression:
                    properties.setProperty(SL_PROP_SIZE, QgsProperty.fromExpression(updated))
                    symbolLayer.setDataDefinedProperties(properties)

    def _getNodeSize(self, symbol):
        """Return the junction size actually drawn; falls back to symbol.size().

        Mirror of applyNodeSizeExpressions: the drawn size lives in a data-defined
        expression that beats setSize(), so reading the static size showed the value last
        typed here while the map drew another one — the Appearance factor writes only the
        expression. Line symbols never had this problem, because _getLineWidth reads the
        very property the factor writes.
        """
        for index in range(symbol.symbolLayerCount()):
            with suppress(Exception):
                properties = symbol.symbolLayer(index).dataDefinedProperties()
                sizeProperty = properties.property(SL_PROP_SIZE)
                if not sizeProperty.isActive():
                    continue
                junction, _ = read_node_base_sizes(sizeProperty.expressionString())
                if junction is not None:
                    return junction
        if hasattr(symbol, "size"):
            return symbol.size()
        # Line and fill symbols have no size(); fall back to a width read.
        return self._getLineWidth(symbol)

    def _getLineWidth(self, symbol):
        """Return the width of the first SimpleLine layer; falls back to symbol.width()."""
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if sl.layerType() == "SimpleLine":
                return sl.width()
        return symbol.width() if hasattr(symbol, 'width') else 0.0

    def _setLineWidth(self, symbol, newWidth):
        """Set width on every SimpleLine layer directly (does not scale other layers like setWidth would)."""
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if sl.layerType() == "SimpleLine":
                sl.setWidth(newWidth)

    @staticmethod
    def _fillStrokeLayers(symbol):
        return [
            symbol.symbolLayer(i) for i in range(symbol.symbolLayerCount())
            if hasattr(symbol.symbolLayer(i), "strokeWidth")
        ]

    def _getFillStrokeWidth(self, symbol):
        """The size of a polygon is the width of its outline."""
        strokeLayers = self._fillStrokeLayers(symbol)
        return strokeLayers[0].strokeWidth() if strokeLayers else 0.0

    def _setFillStrokeWidth(self, symbol, newWidth):
        for strokeLayer in self._fillStrokeLayers(symbol):
            strokeLayer.setStrokeWidth(newWidth)

    def applyRowColorToSymbol(self, symbol, color):
        """The colour of a row; a fill also takes the border the Border selector asks for."""
        self.applyColorToSymbol(symbol, color)
        if self.effectiveGeometryHint(symbol, self.getGeometryHint()) == "fill":
            self.applyBorderToSymbol(symbol, color)

    def borderColorFor(self, mode, fillColor):
        if mode == self.BORDER_MODE_FILL:
            borderColor = QColor(fillColor)
        elif mode == self.BORDER_MODE_DARKER:
            borderColor = QColor(fillColor).darker(FRAME_DARKEN_FACTOR)
        else:
            borderColor = QColor("black")
        borderColor.setAlpha(255)
        return borderColor

    def applyBorderToSymbol(self, symbol, fillColor):
        mode = self.currentBorderMode()
        for strokeLayer in self._fillStrokeLayers(symbol):
            if mode == self.BORDER_MODE_NONE:
                strokeLayer.setStrokeStyle(Qt.PenStyle.NoPen)
                continue
            strokeLayer.setStrokeStyle(Qt.PenStyle.SolidLine)
            strokeLayer.setStrokeColor(self.borderColorFor(mode, fillColor))

    def detectBorderMode(self, symbol):
        """The Border option a fill is drawn with; a border of any other colour reads as black."""
        strokeLayers = self._fillStrokeLayers(symbol)
        if not strokeLayers or strokeLayers[0].strokeStyle() == Qt.PenStyle.NoPen:
            return self.BORDER_MODE_NONE
        stroke = strokeLayers[0].strokeColor().rgb()
        fill = QColor(strokeLayers[0].color())
        if stroke == fill.rgb():
            return self.BORDER_MODE_FILL
        if stroke == fill.darker(FRAME_DARKEN_FACTOR).rgb():
            return self.BORDER_MODE_DARKER
        return self.BORDER_MODE_BLACK

    STYLE_VARIABLE_PROPERTY_KEYS = (SL_PROP_STROKE_COLOR, SL_PROP_FILL_COLOR, SL_PROP_SIZE, SL_PROP_WIDTH)

    def inputColorVariables(self, identifier):
        """Color variables the swatch edits for the selected variant; the first one is shown."""
        if identifier == "qgisred_meters":
            selected = self.getSelectedVariant()
            types = [selected] if selected else list(self.METER_TYPES)
            return tuple(meterStyleVariable(meterType, "Color") for meterType in types)
        variables = self.INPUT_COLOR_VARIABLES.get(identifier, {})
        return variables.get(self.getSelectedVariant(), ())

    def inputSizeVariables(self, identifier):
        """Size variables the size cell sets or scales for the selected variant; the first one is shown."""
        if identifier == "qgisred_meters":
            selected = self.getSelectedVariant()
            types = [selected] if selected else list(self.METER_TYPES)
            return tuple(meterStyleVariable(meterType, "Size") for meterType in types)
        variants = self.INPUT_SIZE_VARIABLES.get(identifier, {})
        return variants.get(self.getSelectedVariant(), ())

    def _readStyleVariable(self, symbol, name, isText=True):
        """Literal declared for a style variable in any color/size expression of the symbol, or None."""
        pattern = styleVariablePattern(name, isText)
        for propertyKey in self.STYLE_VARIABLE_PROPERTY_KEYS:
            match = self._findExpressionMatch(symbol, propertyKey, pattern)
            if match:
                return match.group(1)
        return None

    def _substituteStyleVariable(self, symbol, name, newLiteral, isText=True):
        """Rewrite the declared value of a style variable in every expression of the symbol."""
        pattern = styleVariablePattern(name, isText)
        changed = False
        for propertyKey in self.STYLE_VARIABLE_PROPERTY_KEYS:
            if self._substituteExpressionOnLayers(symbol, propertyKey, pattern, newLiteral):
                changed = True
        return changed

    def _substituteStyleVariableOnLayer(self, symbolLayer, name, newLiteral, isText=True):
        """Rewrite the declared value of a style variable in the expressions of this one layer only."""
        pattern = styleVariablePattern(name, isText)
        for propertyKey in self.STYLE_VARIABLE_PROPERTY_KEYS:
            self._substituteExpressionOnLayer(symbolLayer, propertyKey, pattern, newLiteral)

    def _scaleStyleVariables(self, symbol, names, factor):
        for name in names:
            current = self._readStyleVariable(symbol, name, isText=False)
            if current is not None:
                scaled = formatExpressionNumber(float(current) * factor)
                self._substituteStyleVariable(symbol, name, scaled, isText=False)

    def _readInputLayerColor(self, symbol, identifier):
        variables = self.inputColorVariables(identifier)
        literal = self._readStyleVariable(symbol, variables[0]) if variables else None
        return QColor(literal) if literal else None

    def _readInputLayerSize(self, symbol):
        """Declared value of the size variable the cell shows, or None when the layer has none."""
        if not self.currentLayer:
            return None
        variables = self.inputSizeVariables(self.currentLayer.customProperty("qgisred_identifier"))
        literal = self._readStyleVariable(symbol, variables[0], isText=False) if variables else None
        return float(literal) if literal is not None else None

    @staticmethod
    def _waterMarkerLayers(symbol):
        """The water SvgMarker layers of a reservoir/tank symbol (see QGISRedStylingUtils.isWaterSvgLayer)."""
        return [
            symbol.symbolLayer(i)
            for i in range(symbol.symbolLayerCount())
            if QGISRedStylingUtils.isWaterSvgLayer(symbol.symbolLayer(i))
        ]

    def _readWaterMarkerColor(self, symbol):
        waterLayers = self._waterMarkerLayers(symbol)
        return waterLayers[0].color() if waterLayers else None

    def expectedStyleVariables(self, identifier):
        """(color names, size names) the shipped style of an input layer declares for the editor."""
        if identifier == "qgisred_meters":
            colorNames = {meterStyleVariable(meterType, "Color") for meterType in self.METER_TYPES}
            sizeNames = {meterStyleVariable(meterType, "Size") for meterType in self.METER_TYPES}
            return colorNames, sizeNames
        colorNames = {name for names in self.INPUT_COLOR_VARIABLES.get(identifier, {}).values() for name in names}
        sizeNames = {name for names in self.INPUT_SIZE_VARIABLES.get(identifier, {}).values() for name in names}
        return colorNames, sizeNames

    def hasEditableInputStyle(self, layer):
        """Whether the layer's style declares what the editor edits; styles from older builds do not."""
        renderer = layer.renderer()
        if not renderer or renderer.type() != "singleSymbol" or not renderer.symbol():
            return True
        symbol = renderer.symbol()
        identifier = layer.customProperty("qgisred_identifier")
        if identifier in self.WATER_MARKER_IDENTIFIERS:
            return bool(self._waterMarkerLayers(symbol))
        colorNames, sizeNames = self.expectedStyleVariables(identifier)
        return all(self._readStyleVariable(symbol, name) is not None for name in colorNames) and all(
            self._readStyleVariable(symbol, name, isText=False) is not None for name in sizeNames
        )

    def hasLegacyFixedLegend(self, layer):
        """Whether a fixed-legend layer still carries a legend older builds shipped, which lacks
        the fixed classes."""
        listedClasses = self.FIXED_LEGEND_CLASSES.get(layer.customProperty("qgisred_identifier"))
        renderer = layer.renderer() if listedClasses is not None else None
        if not renderer:
            return False
        if renderer.type() != "categorizedSymbol":
            return True
        classValues = {str(category.value()) for category in renderer.categories()}
        return not classValues.issuperset(listedClasses)

    def restoreEditableInputStyle(self):
        """Put the shipped default back on a layer whose style predates the editable variables."""
        path = self.findStylePath("default")[0]
        if not path:
            return
        self.loadStyleKeepingLabelVisibility(path)
        QGISRedStylingUtils().translateRendererLabels(self.currentLayer)
        self.currentLayer.triggerRepaint()
        self.restoredLegacyStyle = True

    def updateLegacyStyleNotice(self):
        if not self.restoredLegacyStyle:
            return
        # duration=0: stays until another layer is selected
        self.appearanceWarningBanner.pushMessage(
            self.tr("Style restored"),
            self.tr(
                "This layer carried a style from an older version that the Legend Editor cannot edit, "
                "so its default style has been loaded again."
            ),
            level=0,
            duration=0,
        )

    def _findExpressionMatch(self, symbol, propertyKey, pattern):
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            prop = sl.dataDefinedProperties().property(propertyKey)
            if prop and prop.propertyType() == QgsProperty.ExpressionBasedProperty:
                m = pattern.search(prop.expressionString())
                if m:
                    return m
            if hasattr(sl, "subSymbol") and sl.subSymbol():
                m = self._findExpressionMatch(sl.subSymbol(), propertyKey, pattern)
                if m:
                    return m
        return None

    def getUnitAbbrForLayer(self):
        return self.getCurrentLayerUnitAbbr()

    def generateRandomHsvColor(self):
        return QColor.fromHsv(random.randint(0, 359), random.randint(150, 255), random.randint(150, 255))  # nosec B311 — cosmetic legend color, not security-sensitive

    # ============================================================
    # APPLY AND SAVE LEGEND
    # ============================================================

    def applyLegend(self):
        if not self.currentLayer:
            return

        # setRenderer already rebuilds the layer's legend in the Layers Panel;
        # an extra refreshLayerSymbology here would rebuild the nodes twice in
        # one event-loop turn and can crash the panel's deferred repaint.
        self.sortTableRowsByClassOrder()
        renderer = self.buildRendererFromDialog()
        if renderer is not None:
            with self.holdingLayerSignals(self.currentLayer):
                self.currentLayer.setRenderer(renderer)
                self._syncHydraulicSectorSibling(renderer)
                self._syncDemandBuilderLabelColors(renderer)
                # Last, so the rule-based wrap is what the layer ends up carrying: the
                # sibling sync above reads the graduated/categorized renderer as applied.
                self.restoreResultNullClass()

        self.currentLayer.triggerRepaint()
        self.ensureLayerVisible(self.currentLayer)
        self.originalRenderer = self.currentLayer.renderer().clone() if self.currentLayer.renderer() else None
        self.rememberAppliedLayer()
        if self.isFactorCell():
            # The sizes just applied are the current ones now: the cell goes back to 100 %
            self.showLayerLegendInTable()
        self.clearLegendEdited()

    @contextmanager
    def holdingLayerSignals(self, layer):
        """Hide the intermediate renderer writes from the Layers Panel.

        The panel counts the features of each class on the first renderer it hears of and
        ignores a second request while that count runs, so when a load or an Apply wrote
        the renderer more than once every class read "N/D". With the signals held the
        panel hears of the final renderer only, and counts that one.
        """
        wasBlocked = layer.signalsBlocked()
        layer.blockSignals(True)
        try:
            yield
        finally:
            layer.blockSignals(wasBlocked)
        if not wasBlocked:
            layer.rendererChanged.emit()
            layer.legendChanged.emit()
            layer.triggerRepaint()

    def rememberAppliedLayer(self):
        self.hasAppliedChanges = True
        self.appliedLayerIds.add(self.currentLayer.id())
        self.appliedLayerIds |= self._syncedSiblingIds

    def restoreResultNullClass(self):
        """Put a result layer back into the rule-based form the results dock expects.

        This dialog commits a graduated renderer, but a result layer is meant to carry the
        NULL class applyNullStyle adds, and two things break at once without it: features
        with no value stop being drawn at all — a graduated renderer skips NULLs outright,
        which is the whole reason that function exists — and every Appearance factor turns
        into a silent no-op, because applySymbolScaleFactors returns early on anything that
        is not rule-based.

        Same pair of steps the results dock runs itself after building a renderer.
        """
        if not self.isResultsLayer():
            return
        with suppress(Exception):
            QGISRedStylingUtils(
                self.projectDirectory, self.networkName, self.qgisInterface
            ).applyNullStyle(self.currentLayer)

    def _syncDemandBuilderLabelColors(self, appliedRenderer, layer=None):
        """Rebuild the label color expression so labels keep matching their category symbol."""
        layer = layer or self.currentLayer
        identifier = layer.customProperty("qgisred_identifier") if layer else None
        if identifier not in self.DEMANDS_BUILDER_EDITABLE_IDENTIFIERS:
            return
        labeling = layer.labeling()
        if labeling is None:
            return
        if isinstance(appliedRenderer, QgsCategorizedSymbolRenderer):
            colorExpression = QGISRedStylingUtils.demandBuilderLabelColorExpression(appliedRenderer)
        elif appliedRenderer.type() == "singleSymbol" and appliedRenderer.symbol():
            colorExpression = f"'{appliedRenderer.symbol().color().name()}'"
        else:
            return
        settings = labeling.settings()
        settings.dataDefinedProperties().setProperty(PAL_PROPERTY_COLOR, QgsProperty.fromExpression(colorExpression))
        labeling.setSettings(settings)

    HYDRAULIC_SECTOR_SIBLINGS = {
        "qgisred_hydraulicsectors_links": "qgisred_hydraulicsectors_nodes",
        "qgisred_hydraulicsectors_nodes": "qgisred_hydraulicsectors_links",
    }

    def _syncHydraulicSectorSibling(self, appliedRenderer):
        """Recolor matching classes in the sibling Hydraulic Sectors layer after Apply.

        Lines and nodes with the same class value always end up with the same
        color. The sibling's pristine renderer is snapshotted so Cancel can
        restore it too.
        """
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        siblingIdentifier = self.HYDRAULIC_SECTOR_SIBLINGS.get(identifier or "")
        if not siblingIdentifier:
            return
        sibling = self._findSiblingLayerInGroup(siblingIdentifier)
        if sibling is None or sibling.renderer() is None:
            return
        colorByValue = self._rendererValueColors(appliedRenderer)
        if not colorByValue:
            return
        newRenderer = self._recolorRendererByValue(sibling.renderer(), colorByValue)
        if newRenderer is None:
            return
        if sibling.id() not in self.initialRenderers:
            self.initialRenderers[sibling.id()] = sibling.renderer().clone()
        self._syncedSiblingIds.add(sibling.id())
        sibling.setRenderer(newRenderer)
        sibling.triggerRepaint()

    def _findSiblingLayerInGroup(self, siblingIdentifier):
        """Find a layer with the given identifier inside the current layer's tree group."""
        node = QgsProject.instance().layerTreeRoot().findLayer(self.currentLayer.id())
        parent = node.parent() if node else None
        if parent is None:
            return None
        for child in parent.children():
            if isinstance(child, QgsLayerTreeLayer):
                layer = child.layer()
                if layer and layer.customProperty("qgisred_identifier") == siblingIdentifier:
                    return layer
        return None

    def _rendererValueColors(self, renderer):
        """Map class value -> color for categorized or categorical rule-based renderers."""
        colors = {}
        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            for category in renderer.categories():
                if category.symbol() is not None and category.value() not in (None, ""):
                    colors[str(category.value())] = QColor(category.symbol().color())
        elif isinstance(renderer, QgsRuleBasedRenderer):
            for rule in renderer.rootRule().children():
                if _NULL_RULE_LABEL in (rule.label() or ""):
                    continue
                parsed = parseCategoricalRuleFilter(rule.filterExpression())
                if parsed and rule.symbol() is not None:
                    colors[parsed[1]] = QColor(rule.symbol().color())
        return colors

    def _recolorRendererByValue(self, renderer, colorByValue):
        """Return a recolored clone of renderer, or None when nothing matches."""
        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            newRenderer = renderer.clone()
            changed = False
            for index, category in enumerate(newRenderer.categories()):
                value = str(category.value()) if category.value() is not None else "NULL"
                color = colorByValue.get(value)
                if color is None or category.symbol() is None:
                    continue
                symbol = category.symbol().clone()
                self.applyColorToSymbol(symbol, QColor(color))
                newRenderer.updateCategorySymbol(index, symbol)
                changed = True
            return newRenderer if changed else None
        if isinstance(renderer, QgsRuleBasedRenderer):
            newRenderer = renderer.clone()
            changed = False
            for rule in newRenderer.rootRule().children():
                if _NULL_RULE_LABEL in (rule.label() or ""):
                    continue
                parsed = parseCategoricalRuleFilter(rule.filterExpression())
                if not parsed or rule.symbol() is None:
                    continue
                color = colorByValue.get(parsed[1])
                if color is None:
                    continue
                symbol = rule.symbol().clone()
                self.applyColorToSymbol(symbol, QColor(color))
                rule.setSymbol(symbol)
                changed = True
            return newRenderer if changed else None
        return None

    def buildRendererFromDialog(self):
        """Build a renderer from the current dialog state without touching the live layer."""
        if self.currentFieldType == self.FIELD_TYPE_NUMERIC:
            return self.buildNumericRenderer()
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            return self.buildCategoricalRenderer()
        if self.currentFieldType == self.FIELD_TYPE_SINGLE:
            return self.buildSingleSymbolRenderer()
        return None

    def ensureLayerVisible(self, layer):
        """Make the layer (and any hidden ancestor group) visible so applied changes can be seen."""
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        while node is not None and node.parent() is not None:
            if not node.itemVisibilityChecked():
                node.setItemVisibilityChecked(True)
            node = node.parent()

    def buildSingleSymbolRenderer(self):
        # Mutate a clone, never the live renderer's symbol: the canvas render
        # jobs and the Layers Panel legend nodes share state with the live
        # symbol, and editing it in place is a use-after-free crash risk.
        liveRenderer = self.singleSymbolRendererOf(self.currentLayer.renderer())
        if liveRenderer is None:
            return None

        renderer = liveRenderer.clone()
        symbol = renderer.symbol()
        if not symbol:
            return None

        identifier = self.currentLayer.customProperty("qgisred_identifier")
        colorContainer = self.tableView.cellWidget(0, 1)
        sizeWidget = self.tableView.cellWidget(0, 2)

        newColor = None
        colorWidget = colorContainer.findChild(QGISRedSymbolColorSelector) if colorContainer else None
        if colorWidget and colorWidget.isEnabled():
            newColor = colorWidget.activeColor
            # The swatch shows one type's color: it becomes the uniform color of every type
            # ("All types" of Sources and Meters) only when the user actually picked one
            if len(self.inputColorVariables(identifier)) > 1 and not colorWidget.hasPickedColor():
                newColor = None

        newSize = None
        with suppress(Exception):
            if self.isFactorCell():
                geometryHint = self.effectiveGeometryHint(symbol, self.getGeometryHint())
                newSize = sizeWidget.factor() * self.currentSymbolSize(symbol, geometryHint)
            else:
                newSize = float(sizeWidget.text())

        inputAppliers = {
            "qgisred_junctions": self._applyJunctionsLegend,
            "qgisred_pipes": self._applyPipesLegend,
            "qgisred_valves": self._applyValvesLegend,
            "qgisred_pumps": self._applyPumpsLegend,
            "qgisred_meters": self._applyMetersLegend,
            "qgisred_serviceconnections": self._applyServiceConnectionsLegend,
            "qgisred_isolationvalves": self._applyIsolationValvesLegend,
            "qgisred_sources": self._applySourcesLegend,
            "qgisred_demands": self._applyDemandsLegend,
            "qgisred_reservoirs": self._applyWaterMarkerLegend,
            "qgisred_tanks": self._applyWaterMarkerLegend,
        }
        for sizeOnlyIdentifier in self.SIZE_ONLY_QUERY_IDENTIFIERS:
            inputAppliers[sizeOnlyIdentifier] = self._applySizeOnlyQueryLegend
        inputAppliers[self.TREE_NODES_IDENTIFIER] = self._applyTreeNodesLegend
        for elementsIdentifier in self.ELEMENT_TYPES:
            inputAppliers[elementsIdentifier] = self._applyElementsLegend

        applier = inputAppliers.get(identifier)
        if applier:
            applier(symbol, newColor, newSize)
            return renderer

        if newColor is not None:
            self.applyRowColorToSymbol(symbol, newColor)
        if newSize is not None:
            self.applySizeToSymbol(symbol, newSize)
        return renderer

    def _setExpressionOnLayers(self, symbol, propertyKey, expression):
        """Set the data-defined expression on every symbol layer (recursive) that already has one for propertyKey."""
        newProp = QgsProperty.fromExpression(expression)
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            existing = sl.dataDefinedProperties().property(propertyKey)
            if existing and existing.propertyType() == QgsProperty.ExpressionBasedProperty:
                sl.setDataDefinedProperty(propertyKey, newProp)
            if hasattr(sl, 'subSymbol') and sl.subSymbol():
                self._setExpressionOnLayers(sl.subSymbol(), propertyKey, expression)

    def _substituteExpressionOnLayers(self, symbol, propertyKey, pattern, newText):
        """Substitute group 1 of pattern inside each layer's existing expression for propertyKey.

        Unlike _setExpressionOnLayers this keeps the rest of the expression
        (coalesce/with_variable retro-compat wrappers) untouched.
        Returns True when at least one expression changed.
        """
        anyChanged = False
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if self._substituteExpressionOnLayer(sl, propertyKey, pattern, newText):
                anyChanged = True
            if hasattr(sl, 'subSymbol') and sl.subSymbol():
                if self._substituteExpressionOnLayers(sl.subSymbol(), propertyKey, pattern, newText):
                    anyChanged = True
        return anyChanged

    def _substituteExpressionOnLayer(self, symbolLayer, propertyKey, pattern, newText):
        """Substitute group 1 of pattern inside this one layer's expression for propertyKey; True when it changed."""
        existing = symbolLayer.dataDefinedProperties().property(propertyKey)
        if not existing or existing.propertyType() != QgsProperty.ExpressionBasedProperty:
            return False
        newExpr, changed = substituteCapturedGroup(existing.expressionString(), pattern, newText)
        if changed:
            self._writeExpression(symbolLayer, propertyKey, newExpr)
        return changed

    @staticmethod
    def _writeExpression(symbolLayer, propertyKey, expression):
        """Replace one expression and nothing else: setDataDefinedProperty() on a marker line
        also rewrites the size and the offset of the marker drawn on it."""
        properties = symbolLayer.dataDefinedProperties()
        properties.setProperty(propertyKey, QgsProperty.fromExpression(expression))
        symbolLayer.setDataDefinedProperties(properties)

    def _forceExpressionOnLayers(self, symbol, propertyKey, expression):
        """Set the data-defined expression on every symbol layer (recursive), creating it when missing.

        Repair path for symbols that lost their expression (older builds
        applied flat colors over it): _setExpressionOnLayers and
        _substituteExpressionOnLayers only touch existing expressions.
        """
        newProp = QgsProperty.fromExpression(expression)
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            sl.setDataDefinedProperty(propertyKey, newProp)
            if hasattr(sl, 'subSymbol') and sl.subSymbol():
                self._forceExpressionOnLayers(sl.subSymbol(), propertyKey, expression)

    def _scaleLineAndMarkerTogether(self, symbol, newWidth):
        """Set the line width and keep the marker drawn on it in the proportion it had to the line."""
        currentWidth = self._getLineWidth(symbol)
        markerSize = self._readMarkerLineMarkerSize(symbol)
        self._setLineWidth(symbol, newWidth)
        if currentWidth > 0 and markerSize:
            self._setMarkerLineMarkerSize(symbol, round(markerSize * newWidth / currentWidth, 3))

    def _setMarkerLineMarkerSize(self, symbol, newSize):
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if sl.layerType() == "MarkerLine":
                markerSymbol = sl.subSymbol()
                if markerSymbol:
                    for j in range(markerSymbol.symbolLayerCount()):
                        ml = markerSymbol.symbolLayer(j)
                        if hasattr(ml, "setSize"):
                            ml.setSize(newSize)

    def _readMarkerLineMarkerSize(self, symbol):
        """Size of the first marker layer inside a MarkerLine, or None."""
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if sl.layerType() == "MarkerLine" and sl.subSymbol():
                markerSymbol = sl.subSymbol()
                for j in range(markerSymbol.symbolLayerCount()):
                    ml = markerSymbol.symbolLayer(j)
                    if hasattr(ml, "size"):
                        return ml.size()
        return None

    def _applyInputColor(self, symbol, identifier, color):
        """Write the picked color into every color variable of the selected variant."""
        for variable in self.inputColorVariables(identifier):
            self._substituteStyleVariable(symbol, variable, color.name().lower())

    def _applyLinkComponentColor(self, symbol, identifier, color):
        """Color the line, the marker on it, or both, following the Component selector."""
        component = self.getSelectedVariant()
        if component is None:
            self._applyInputColor(symbol, identifier, color)
            return
        hexName = color.name().lower()
        for i in range(symbol.symbolLayerCount()):
            symbolLayer = symbol.symbolLayer(i)
            for variable in self.inputColorVariables(identifier):
                if component == "line" and symbolLayer.layerType() == "SimpleLine":
                    self._substituteStyleVariableOnLayer(symbolLayer, variable, hexName)
                elif component == "marker" and symbolLayer.layerType() == "MarkerLine" and symbolLayer.subSymbol():
                    self._substituteStyleVariable(symbolLayer.subSymbol(), variable, hexName)

    def _applyLinkComponentMarkerSize(self, symbol, size):
        """Pumps and valves: resize the line, the icon on it, or both scaled together."""
        if size is None:
            return
        component = self.getSelectedVariant()
        if component == "marker":
            self._setMarkerLineMarkerSize(symbol, size)
        elif component == "line":
            self._setLineWidth(symbol, size)
        else:
            self._scaleLineAndMarkerTogether(symbol, size)

    def _applyInputSize(self, symbol, identifier, size, proportional, scaleBaseSizes=True):
        """Set the size variables of the selected variant, or scale them all from the shown one.

        scaleBaseSizes: whether the static sizes (what the Layers Panel icon draws) follow the factor.
        """
        if size is None or size <= 0:
            return
        variables = self.inputSizeVariables(identifier)
        if not proportional:
            for variable in variables:
                self._substituteStyleVariable(symbol, variable, formatExpressionNumber(size), isText=False)
            return
        current = self._readStyleVariable(symbol, variables[0], isText=False) if variables else None
        if current and float(current) > 0 and abs(size - float(current)) > 1e-9:
            factor = size / float(current)
            self._scaleStyleVariables(symbol, variables, factor)
            if scaleBaseSizes:
                self._scaleBaseSizes(symbol, factor)

    def _applyJunctionsLegend(self, symbol, color, size):
        if color is not None:
            self._applyInputColor(symbol, "qgisred_junctions", color)
        # The panel icon draws the positive size, so it stays put when only negatives change
        self._applyInputSize(
            symbol, "qgisred_junctions", size, proportional=True,
            scaleBaseSizes=self.getSelectedVariant() != "negative",
        )

    def _applyPipesLegend(self, symbol, color, size):
        if color is not None:
            self._applyLinkComponentColor(symbol, "qgisred_pipes", color)
        if size is None:
            return
        component = self.getSelectedVariant()
        if component == "marker":
            self._substituteStyleVariable(symbol, "cvPipeSize", formatExpressionNumber(size), isText=False)
            return
        currentWidth = self._getLineWidth(symbol)
        self._setLineWidth(symbol, size)
        if component is None and currentWidth > 0:
            self._scaleStyleVariables(symbol, ("cvPipeSize",), size / currentWidth)

    def _applyValvesLegend(self, symbol, color, size):
        if color is not None:
            self._applyLinkComponentColor(symbol, "qgisred_valves", color)
        self._applyLinkComponentMarkerSize(symbol, size)

    def _applyPumpsLegend(self, symbol, color, size):
        if color is not None:
            self._applyLinkComponentColor(symbol, "qgisred_pumps", color)
        self._applyLinkComponentMarkerSize(symbol, size)

    def _applyMetersLegend(self, symbol, color, size):
        if color is not None:
            self._applyInputColor(symbol, "qgisred_meters", color)
        # All types scales every type from the size it has; one type takes the typed size
        self._applyInputSize(symbol, "qgisred_meters", size, proportional=self.getSelectedVariant() is None)

    def _applyServiceConnectionsLegend(self, symbol, color, size):
        """All: line and circle stroke take the color, the circle fill a softer shade, sizes scale
        together; Line: width and stroke color; Demand circle: its size and fill color."""
        component = self.getSelectedVariant()
        if color is not None:
            self._applyInputColor(symbol, "qgisred_serviceconnections", color)
            if component is None:
                self._substituteStyleVariable(
                    symbol, "activeDemandServiceConnectionColor", softenColor(color).name().lower()
                )
            self._recolorServiceConnectionBaseLayers(symbol, color, component)
        if size is None or size <= 0:
            return
        if component == "circle":
            self._setMarkerLineMarkerSize(symbol, size)
        elif component == "line":
            self._setLineWidth(symbol, size)
        else:
            self._scaleLineAndMarkerTogether(symbol, size)

    def _recolorServiceConnectionBaseLayers(self, symbol, color, component):
        """Recolor the base (non-expression) colors so the legend swatch matches the user pick."""
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if sl.layerType() == "SimpleLine" and component != "circle":
                sl.setColor(color)
            elif sl.layerType() == "MarkerLine" and sl.subSymbol():
                markerSymbol = sl.subSymbol()
                for j in range(markerSymbol.symbolLayerCount()):
                    ml = markerSymbol.symbolLayer(j)
                    if component == "circle":
                        ml.setColor(color)
                    elif component is None:
                        ml.setColor(softenColor(color))
                        ml.setStrokeColor(color)
                    elif hasattr(ml, "setStrokeColor"):
                        ml.setStrokeColor(color)

    def _applyIsolationValvesLegend(self, symbol, color, size):
        if color is not None:
            if not self._substituteStyleVariable(symbol, "openIsolationValveColor", color.name().lower()):
                # The status expression is gone (older builds applied flat colors over it,
                # freezing every valve on one color): restore the shipped one, then color it.
                self._forceExpressionOnLayers(symbol, SL_PROP_FILL_COLOR, ISOLATION_VALVE_FILL_TEMPLATE)
                self._substituteStyleVariable(symbol, "openIsolationValveColor", color.name().lower())
            # Keep the base color in sync: the Layers Panel icon shows it, and
            # QGIS falls back to it if the expression ever fails to evaluate.
            symbol.setColor(color)
        if size is not None:
            self.applySizeToSymbol(symbol, size)

    def _applySourcesLegend(self, symbol, color, size):
        if color is not None:
            self._applyInputColor(symbol, "qgisred_sources", color)
        # All types scales every type (and the panel icon) from the size it has; one type changes alone
        self._applyInputSize(symbol, "qgisred_sources", size, proportional=self.getSelectedVariant() is None)

    def _applyWaterMarkerLegend(self, symbol, color, size):
        """Reservoirs and tanks: the color fills the water half of the icon, the frame keeps its own."""
        if color is not None:
            for waterLayer in self._waterMarkerLayers(symbol):
                waterLayer.setColor(color)
        if size is not None:
            self.applySizeToSymbol(symbol, size)

    @staticmethod
    def _circleMarkerLayers(symbol, markerName="circle"):
        """The SimpleMarker layers of one shape in a stacked marker symbol (e.g. the
        Tree nodes outer circle, drawn under the star and the element icons)."""
        return [
            symbol.symbolLayer(i)
            for i in range(symbol.symbolLayerCount())
            if symbol.symbolLayer(i).layerType() == "SimpleMarker"
            and symbol.symbolLayer(i).properties().get("name") == markerName
        ]

    def _circleOnlySymbol(self, symbol, markerName="circle"):
        """A clone of symbol keeping only its SimpleMarker layers of one shape."""
        preview = symbol.clone()
        for i in range(preview.symbolLayerCount() - 1, -1, -1):
            symbolLayer = preview.symbolLayer(i)
            if not (symbolLayer.layerType() == "SimpleMarker" and symbolLayer.properties().get("name") == markerName):
                preview.deleteSymbolLayer(i)
        return preview

    def _readTreeNodeSize(self, symbolLayer):
        """Size a Tree nodes marker layer draws for its node type, or None."""
        sizeProperty = symbolLayer.dataDefinedProperties().property(SL_PROP_SIZE)
        if not sizeProperty or sizeProperty.propertyType() != QgsProperty.ExpressionBasedProperty:
            return None
        match = self.TREE_NODE_SIZE_PATTERN.search(sizeProperty.expressionString())
        return float(match.group(1)) if match else None

    def _treeNodesAtDrawnSizes(self, symbol):
        """A clone of the Tree nodes symbol with each marker at the size the map draws its node type."""
        preview = symbol.clone()
        for i in range(preview.symbolLayerCount()):
            drawnSize = self._readTreeNodeSize(preview.symbolLayer(i))
            if drawnSize is not None:
                preview.symbolLayer(i).setSize(drawnSize)
        return preview

    def _lineOnlySymbol(self, symbol):
        """A clone of symbol keeping only its SimpleLine layers."""
        preview = symbol.clone()
        for i in range(preview.symbolLayerCount() - 1, -1, -1):
            if preview.symbolLayer(i).layerType() != "SimpleLine":
                preview.deleteSymbolLayer(i)
        return preview

    def _markerLineSubSymbol(self, symbol):
        """The marker symbol drawn along the first MarkerLine layer, or None."""
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if sl.layerType() == "MarkerLine" and sl.subSymbol():
                return sl.subSymbol()
        return None

    def _applyTreeNodesLegend(self, symbol, color, size):
        """Tree nodes: Junctions color the outer circle's stroke and size the circle, Root
        node the star's fill and size; All scales every node from the circle, colors kept."""
        markerName = self.TREE_NODE_MARKERS.get(self.getSelectedVariant())
        markers = self._circleMarkerLayers(symbol, markerName or "circle")
        if not markers:
            return
        target = markers[0]
        if color is not None and markerName == "circle":
            target.setStrokeColor(color)
        elif color is not None and markerName:
            target.setColor(color)
        current = self._readTreeNodeSize(target)
        if size is None or size <= 0 or not current or abs(size - current) < 1e-9:
            return
        factor = size / current
        if markerName:
            newLiteral = formatExpressionNumber(size)
            self._substituteExpressionOnLayer(target, SL_PROP_SIZE, self.TREE_NODE_SIZE_PATTERN, newLiteral)
            target.setSize(target.size() * factor)
            return
        for propertyKey in (SL_PROP_SIZE, SL_PROP_WIDTH, SL_PROP_STROKE_WIDTH):
            self._scaleSizeExpressionsOnLayers(symbol, propertyKey, factor)
        self._scaleBaseSizes(symbol, factor)

    def _applySizeOnlyQueryLegend(self, symbol, color, size):
        """Proportionally rescale a size-only query layer (tree nodes, isolated segments...).

        These styles gate sub-layer visibility with data-defined size/width
        expressions, so everything is scaled by one factor: zeros stay zero and
        the per-layer proportions survive. The factor is anchored on the value
        the size cell displays, so an untouched cell is a strict no-op. Color is
        ignored: the color column is locked for these layers.
        """
        if size is None or size <= 0:
            return
        isLine = self.currentLayer and self.currentLayer.geometryType() == WKB_LINE_GEOMETRY
        currentSize = None
        with suppress(Exception):
            currentSize = float(self._getLineWidth(symbol) if isLine else symbol.size())
        if not currentSize or currentSize <= 0 or abs(size - currentSize) < 1e-9:
            return
        factor = size / currentSize
        for propertyKey in (
            SL_PROP_SIZE,
            SL_PROP_WIDTH,
            SL_PROP_STROKE_WIDTH,
        ):
            self._scaleSizeExpressionsOnLayers(symbol, propertyKey, factor)
        if isLine:
            self._scaleBaseSizes(symbol, factor)
        else:
            with suppress(Exception):
                symbol.setSize(size)

    ELEMENT_SIZE_PROPERTY_KEYS = (SL_PROP_SIZE, SL_PROP_WIDTH, SL_PROP_STROKE_WIDTH)

    @staticmethod
    def _sizeExpression(symbolLayer, propertyKey):
        existing = symbolLayer.dataDefinedProperties().property(propertyKey)
        if existing and existing.propertyType() == QgsProperty.ExpressionBasedProperty:
            return existing.expressionString()
        return None

    def _elementSizeLayers(self, symbol, elementType):
        """[(symbol layer, property key)] whose size expression draws the element type, sub-symbols included."""
        pattern = elementSizePattern(elementType)
        found = []
        for i in range(symbol.symbolLayerCount()):
            symbolLayer = symbol.symbolLayer(i)
            for propertyKey in self.ELEMENT_SIZE_PROPERTY_KEYS:
                expression = self._sizeExpression(symbolLayer, propertyKey)
                if expression and pattern.search(expression):
                    found.append((symbolLayer, propertyKey))
            if hasattr(symbolLayer, "subSymbol") and symbolLayer.subSymbol():
                found.extend(self._elementSizeLayers(symbolLayer.subSymbol(), elementType))
        return found

    def _drawsElement(self, symbolLayer, elementType):
        """Whether a symbol layer, or the marker it draws along the line, belongs to the element type."""
        pattern = elementSizePattern(elementType)
        expressions = [self._sizeExpression(symbolLayer, key) for key in self.ELEMENT_SIZE_PROPERTY_KEYS]
        if any(expression and pattern.search(expression) for expression in expressions):
            return True
        subSymbol = symbolLayer.subSymbol() if hasattr(symbolLayer, "subSymbol") else None
        return bool(subSymbol) and bool(self._elementSizeLayers(subSymbol, elementType))

    def _readElementSize(self, symbol, elementType):
        """Size the symbol draws one element type with; None for All, or when the style does not name the type."""
        if elementType is None:
            return None
        pattern = elementSizePattern(elementType)
        for symbolLayer, propertyKey in self._elementSizeLayers(symbol, elementType):
            match = pattern.search(self._sizeExpression(symbolLayer, propertyKey))
            return float(match.group(match.lastindex))
        return None

    def _ownsBaseSize(self, expression, elementType):
        """Whether the base size under a size expression follows this element type: a layer
        shared by several types (the isolated demands) keeps following the first of them."""
        elementTypes = self.ELEMENT_TYPES[self.currentLayer.customProperty("qgisred_identifier")]
        namedTypes = [named for named in elementTypes if elementSizePattern(named).search(expression)]
        return namedTypes[0] == elementType

    @staticmethod
    def _scaleLayerBaseSize(symbolLayer, factor):
        if symbolLayer.layerType() == "SimpleLine":
            symbolLayer.setWidth(symbolLayer.width() * factor)
        elif symbolLayer.layerType() != "MarkerLine":
            # A marker line has no size of its own: the marker drawn on it carries it
            symbolLayer.setSize(symbolLayer.size() * factor)

    def _scaleElementSizes(self, symbol, elementType, factor):
        """Scale what draws one element type: the size its expressions declare and the base size under them."""
        pattern = elementSizePattern(elementType)
        for symbolLayer, propertyKey in self._elementSizeLayers(symbol, elementType):
            expression = self._sizeExpression(symbolLayer, propertyKey)
            scaled = scaleCapturedNumbers(expression, pattern, factor)
            self._writeExpression(symbolLayer, propertyKey, scaled)
            if self._ownsBaseSize(expression, elementType):
                self._scaleLayerBaseSize(symbolLayer, factor)

    def _elementOnlySymbol(self, symbol, elementType):
        """What one element type is drawn with, at the sizes the map draws it: a clone keeping
        only its layers, or the marker alone when the element is an icon on the line."""
        preview = symbol.clone()
        for i in range(preview.symbolLayerCount() - 1, -1, -1):
            if not self._drawsElement(preview.symbolLayer(i), elementType):
                preview.deleteSymbolLayer(i)
        if preview.symbolLayerCount() == 0:
            return symbol
        pattern = elementSizePattern(elementType)
        for symbolLayer, propertyKey in self._elementSizeLayers(preview, elementType):
            match = pattern.search(self._sizeExpression(symbolLayer, propertyKey))
            drawnSize = float(match.group(match.lastindex))
            if symbolLayer.layerType() == "SimpleLine":
                symbolLayer.setWidth(drawnSize)
            else:
                symbolLayer.setSize(drawnSize)
        markerSymbol = self._markerLineSubSymbol(preview)
        hasLine = bool(self._lineOnlySymbol(preview).symbolLayerCount())
        return markerSymbol.clone() if markerSymbol and not hasLine else preview

    def _elementColorLayers(self, symbol, elementType):
        if elementType is None:
            return [symbol.symbolLayer(i) for i in range(symbol.symbolLayerCount())]
        return [symbolLayer for symbolLayer, _propertyKey in self._elementSizeLayers(symbol, elementType)]

    def _applyElementsLegend(self, symbol, color, size):
        """Query layers with an Element selector: one element resizes its own symbol layers, All
        rescales the whole symbol; a color is taken only where the element is drawn in a fixed one."""
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        elementType = self.getSelectedVariant()
        strokeColorOnly = self.ELEMENT_FIXED_COLORS.get((identifier, elementType))
        if color is not None and strokeColorOnly is not None:
            for symbolLayer in self._elementColorLayers(symbol, elementType):
                if strokeColorOnly:
                    symbolLayer.setStrokeColor(color)
                else:
                    symbolLayer.setColor(color)
        if elementType is None:
            self._applySizeOnlyQueryLegend(symbol, color, size)
            return
        current = self._readElementSize(symbol, elementType)
        if size is None or size <= 0 or not current or abs(size - current) < 1e-9:
            return
        self._scaleElementSizes(symbol, elementType, size / current)

    def _scaleBaseSizes(self, symbol, factor):
        """Scale every layer's base width/size by factor, preserving per-layer ratios."""
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            if sl.layerType() == "SimpleLine":
                sl.setWidth(sl.width() * factor)
            elif hasattr(sl, "size") and hasattr(sl, "setSize"):
                with suppress(Exception):
                    sl.setSize(sl.size() * factor)
            if hasattr(sl, 'subSymbol') and sl.subSymbol():
                self._scaleBaseSizes(sl.subSymbol(), factor)

    def _scaleSymbolSizes(self, symbol, factor):
        """Scale all a symbol is drawn with: the sizes its expressions declare and the base sizes under them."""
        if abs(factor - 1.0) < 1e-9:
            return
        for propertyKey in self.ELEMENT_SIZE_PROPERTY_KEYS:
            self._scaleSizeExpressionsOnLayers(symbol, propertyKey, factor)
        self._scaleBaseSizes(symbol, factor)

    def _applyDemandsLegend(self, symbol, color, size):
        if color is not None:
            self._applyInputColor(symbol, "qgisred_demands", color)
        self._applyInputSize(symbol, "qgisred_demands", size, proportional=True)

    def _scaleSizeExpressionsOnLayers(self, symbol, propertyKey, factor):
        """Scale every numeric literal of each layer's size expression by factor (recursive)."""
        for i in range(symbol.symbolLayerCount()):
            sl = symbol.symbolLayer(i)
            existing = sl.dataDefinedProperties().property(propertyKey)
            if existing and existing.propertyType() == QgsProperty.ExpressionBasedProperty:
                newExpr = scaleNumericLiterals(existing.expressionString(), factor)
                self._writeExpression(sl, propertyKey, newExpr)
            if hasattr(sl, 'subSymbol') and sl.subSymbol():
                self._scaleSizeExpressionsOnLayers(sl.subSymbol(), propertyKey, factor)

    def buildNumericRenderer(self):
        ranges = []
        isProportionalMode = self.currentSizeMode() == "Proportional to Value"

        # Get existing renderer to clone symbols from (preserving complex symbol structures)
        existingRenderer = self.currentLayer.renderer()
        if isinstance(existingRenderer, QgsRuleBasedRenderer):
            existingRenderer = self.ruleBasedAsGraduated(existingRenderer)
        existingRanges = existingRenderer.ranges() if isinstance(existingRenderer, QgsGraduatedSymbolRenderer) else []

        for row in range(self.tableView.rowCount()):
            values = self.getRangeValues(row)
            if not values:
                continue

            checkboxContainer = self.tableView.cellWidget(row, 0)
            colorContainer = self.tableView.cellWidget(row, 1)
            legendWidget = self.tableView.cellWidget(row, 4)
            sizeWidget = self.tableView.cellWidget(row, 2)

            checkbox = checkboxContainer.findChild(QCheckBox) if checkboxContainer else None
            colorWidget = colorContainer.findChild(QGISRedSymbolColorSelector) if colorContainer else None

            # Clone existing symbol to preserve complex structure
            if row < len(existingRanges) and existingRanges[row].symbol():
                symbol = existingRanges[row].symbol().clone()
            else:
                symbol = self.templateSymbol([r.symbol() for r in existingRanges])

            if colorWidget:
                self.applyRowColorToSymbol(symbol, colorWidget.activeColor)

            if self.discardProportionalSizes and not isProportionalMode:
                self.clearProportionalSizeExpression(symbol)

            with suppress(Exception):
                size = float(sizeWidget.text())
                self.applySizeToSymbol(symbol, size)

            if isProportionalMode:
                self.applyProportionalSizeExpression(symbol)

            rangeObj = QgsRendererRange(
                values[0], values[1], symbol, legendWidget.text()
            )
            rangeObj.setRenderState(checkbox.isChecked() if checkbox else True)
            ranges.append(rangeObj)

        if ranges:
            return QgsGraduatedSymbolRenderer(self.currentFieldName, ranges)
        return None

    def applyProportionalSizeExpression(self, symbol):
        firstSize, secondSize = self.getProportionalSizeBounds()
        fieldName = self.currentFieldName
        isLine = self.currentLayer.geometryType() == WKB_LINE_GEOMETRY

        expression = (
            f'coalesce(scale_polynomial("{fieldName}", minimum("{fieldName}"), maximum("{fieldName}"), '
            f"{firstSize}, {secondSize}, {PROPORTIONAL_SIZE_EXPONENT}), {firstSize})"
        )

        sizeProperty = QgsProperty.fromExpression(expression)

        for i in range(symbol.symbolLayerCount()):
            symbolLayer = symbol.symbolLayer(i)
            if isLine:
                symbolLayer.setDataDefinedProperty(SL_PROP_STROKE_WIDTH, sizeProperty)
            else:
                symbolLayer.setDataDefinedProperty(SL_PROP_SIZE, sizeProperty)

    def clearProportionalSizeExpression(self, symbol):
        """Drop the scale_polynomial expression a proportional Apply wrote, so the class sizes draw again."""
        for i in range(symbol.symbolLayerCount()):
            symbolLayer = symbol.symbolLayer(i)
            for propertyKey in (SL_PROP_SIZE, SL_PROP_STROKE_WIDTH):
                prop = symbolLayer.dataDefinedProperties().property(propertyKey)
                if (
                    prop and prop.propertyType() == QgsProperty.ExpressionBasedProperty
                    and "scale_polynomial(" in prop.expressionString()
                ):
                    symbolLayer.setDataDefinedProperty(propertyKey, QgsProperty())

    def buildCategoricalRenderer(self):
        if self._sourceRuleRenderer is not None:
            return self.buildRuleBasedCategoricalRenderer()
        if self.isFixedLegendLayer():
            return self.buildFixedLegendRenderer()

        categories = []
        isProportionalMode = self.currentSizeMode() == "Proportional to Value"

        # Get existing renderer to clone symbols from (preserving complex symbol structures)
        existingRenderer = self.currentLayer.renderer()
        existingCategories = existingRenderer.categories() if isinstance(existingRenderer, QgsCategorizedSymbolRenderer) else []

        # Build a map of value -> symbol for quick lookup
        existingSymbolMap = {}
        for cat in existingCategories:
            catValue = str(cat.value()) if cat.value() is not None else "NULL"
            existingSymbolMap[catValue] = cat.symbol()

        for row in range(self.tableView.rowCount()):
            checkboxContainer = self.tableView.cellWidget(row, 0)
            colorContainer = self.tableView.cellWidget(row, 1)
            legendWidget = self.tableView.cellWidget(row, 4)
            valueWidget = self.tableView.cellWidget(row, 3)
            sizeWidget = self.tableView.cellWidget(row, 2)

            checkbox = checkboxContainer.findChild(QCheckBox) if checkboxContainer else None
            colorWidget = colorContainer.findChild(QGISRedSymbolColorSelector) if colorContainer else None

            value = valueWidget.text() if isinstance(valueWidget, QLineEdit) else ""
            label = legendWidget.text()

            realValue = self.determineRealCategoricalValue(value, label)

            # Clone existing symbol to preserve complex structure
            lookupKey = value if value not in [self.tr("Other Values"), "Other Values"] else ""
            if lookupKey in existingSymbolMap and existingSymbolMap[lookupKey]:
                symbol = existingSymbolMap[lookupKey].clone()
            else:
                symbol = self.templateSymbol(list(existingSymbolMap.values()))

            if colorWidget:
                self.applyRowColorToSymbol(symbol, colorWidget.activeColor)

            if self.discardProportionalSizes and not isProportionalMode:
                self.clearProportionalSizeExpression(symbol)

            with suppress(Exception):
                size = float(sizeWidget.text())
                self.applySizeToSymbol(symbol, size)

            if isProportionalMode:
                self.applyProportionalSizeExpression(symbol)

            category = QgsRendererCategory(realValue, symbol, label)
            category.setRenderState(checkbox.isChecked() if checkbox else True)
            categories.append(category)

        if categories:
            return QgsCategorizedSymbolRenderer(self.currentFieldName, categories)
        return None

    def buildFixedLegendRenderer(self):
        """Fixed legend: each class takes its color, the percent of its sizes, its label and its
        visibility from its row."""
        liveRenderer = self.currentLayer.renderer()
        if not isinstance(liveRenderer, QgsCategorizedSymbolRenderer):
            return None
        rowOfClass = {self.getRowClassValue(row): row for row in range(self.tableView.rowCount())}
        categories = []
        for liveCategory in liveRenderer.categories():
            classValue = str(liveCategory.value())
            symbol = liveCategory.symbol().clone()
            label, isShown = liveCategory.label(), liveCategory.renderState()
            row = rowOfClass.get(classValue)
            if row is not None:
                self.applyFixedClassColor(symbol, classValue, self.getRowColor(row))
                self._scaleSymbolSizes(symbol, self.tableView.cellWidget(row, 2).factor())
                label = self.tableView.cellWidget(row, 4).text()
                isShown = self.tableView.cellWidget(row, 0).findChild(QCheckBox).isChecked()
            category = QgsRendererCategory(liveCategory.value(), symbol, label)
            category.setRenderState(isShown)
            categories.append(category)
        renderer = QgsCategorizedSymbolRenderer(liveRenderer.classAttribute(), categories)
        # The issue layers draw the worst severity on top: that order lives in the symbol levels
        renderer.setUsingSymbolLevels(liveRenderer.usingSymbolLevels())
        return renderer

    def buildRuleBasedCategoricalRenderer(self):
        """Rebuild the source rule-based renderer with the table's colors, sizes, labels and visibility.

        Rule filters are kept as they are (including composite ones like the
        Hydraulic Sectors ClosedLinks split and the hidden NULL rules), so the
        renderer is never flattened into a categorized one.
        """
        renderer = self._sourceRuleRenderer.clone()
        rootRule = renderer.rootRule()
        isProportionalMode = self.currentSizeMode() == "Proportional to Value"

        ruleByValue = {}
        for rule in rootRule.children():
            if _NULL_RULE_LABEL in (rule.label() or ""):
                continue
            parsed = parseCategoricalRuleFilter(rule.filterExpression())
            if parsed:
                ruleByValue[parsed[1]] = rule

        matchedValues = set()
        for row in range(self.tableView.rowCount()):
            checkboxContainer = self.tableView.cellWidget(row, 0)
            colorContainer = self.tableView.cellWidget(row, 1)
            sizeWidget = self.tableView.cellWidget(row, 2)
            valueWidget = self.tableView.cellWidget(row, 3)
            legendWidget = self.tableView.cellWidget(row, 4)

            checkbox = checkboxContainer.findChild(QCheckBox) if checkboxContainer else None
            colorWidget = colorContainer.findChild(QGISRedSymbolColorSelector) if colorContainer else None

            value = valueWidget.text() if isinstance(valueWidget, QLineEdit) else ""
            label = legendWidget.text()
            checked = checkbox.isChecked() if checkbox else True
            matchedValues.add(value)

            rule = ruleByValue.get(value)
            if rule is not None:
                symbol = rule.symbol().clone() if rule.symbol() else QgsSymbol.defaultSymbol(
                    self.currentLayer.geometryType()
                )
            else:
                symbol = QgsSymbol.defaultSymbol(self.currentLayer.geometryType())

            if colorWidget:
                self.applyColorToSymbol(symbol, colorWidget.activeColor)
            if self.discardProportionalSizes and not isProportionalMode:
                self.clearProportionalSizeExpression(symbol)
            with suppress(Exception):
                size = float(sizeWidget.text())
                self.applySizeToSymbol(symbol, size)
            if isProportionalMode:
                self.applyProportionalSizeExpression(symbol)

            if rule is not None:
                rule.setSymbol(symbol)
                rule.setLabel(label)
                rule.setActive(checked)
            else:
                if value == "" or label in [self.tr("Other Values"), "Other Values"]:
                    filterExpr = "ELSE"
                else:
                    filterExpr = f"\"{self.currentFieldName}\" = '{value}'"
                newRule = QgsRuleBasedRenderer.Rule(symbol, 0, 0, filterExpr, label)
                newRule.setActive(checked)
                rootRule.appendChild(newRule)

        for value, rule in ruleByValue.items():
            if value not in matchedValues:
                rootRule.removeChild(rule)

        return renderer

    def determineRealCategoricalValue(self, value, label):
        if value == "NULL":
            return None
        if value in [self.tr("Other Values"), "Other Values"] or (
                value == "" and label in [self.tr("Other Values"), "Other Values"]):
            return ""
        # The table holds text, but QGIS does not draw a "150.0" category for a numeric 150
        fieldIndex = self.currentLayer.fields().indexOf(self.currentFieldName)
        if fieldIndex >= 0 and self.currentLayer.fields().field(fieldIndex).isNumeric():
            with suppress(ValueError):
                return int(value) if value.lstrip("-").isdigit() else float(value)
        return value

    # ============================================================
    # STYLE MANAGEMENT
    # ============================================================

    def saveProjectStyle(self):
        self.saveStyle(globalStyle=False)

    def saveGlobalStyle(self):
        self.saveStyle(globalStyle=True)

    def saveStyle(self, globalStyle):
        if not self.currentLayer:
            return

        identifier = self.currentLayer.customProperty("qgisred_identifier")
        if not identifier:
            QMessageBox.warning(
                self,
                self.tr("Cannot save"),
                self.tr("This layer is not managed by QGISRed and its style cannot be saved here."),
            )
            return

        name = self.getElementNameForIdentifier(identifier)
        if not name:
            QMessageBox.warning(
                self,
                self.tr("Cannot save"),
                self.tr("Saving styles from this dialog is not supported for this layer type."),
            )
            return

        filename = self.getStyleBasename(name) + ".qml" if globalStyle else self.getProjectStyleFilename(name)
        folder = self.getStyleFolder(globalStyle)

        if not folder:
            return

        if not os.path.exists(folder):
            os.makedirs(folder)

        path = os.path.join(folder, filename)

        selectedParts = self.promptForStrategyParts(globalStyle, path)
        if selectedParts is None:
            return

        if os.path.exists(path):
            reply = QMessageBox.question(
                self,
                self.tr("Overwrite"),
                self.tr("Overwrite style?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self.saveDialogLegendToFile(path, selectedParts)
        if globalStyle:
            self.showNotice(self.tr("The current legend has been saved as the Global Style."))
        else:
            self.showNotice(self.tr("The current legend has been saved as the Project Style."))

    def saveDialogLegendToFile(self, path, selectedParts):
        """Write the legend shown in the dialog to a QML via a detached copy of the layer.

        The live layer must stay untouched (only Apply changes it): temporarily
        applying and restoring its renderer swaps the Layers Panel legend twice
        per save and can crash its deferred repaint.
        """
        tempLayer = QgsVectorLayer(self.currentLayer.source(), self.currentLayer.name(), self.currentLayer.providerType())
        if not tempLayer.isValid():
            return

        # Carry over the full live style (labeling, custom properties, ...) so the
        # saved QML only differs in what the dialog edits.
        style = QgsMapLayerStyle()
        style.readFromLayer(self.currentLayer)
        style.writeToLayer(tempLayer)

        renderer = self.buildRendererFromDialog()
        if renderer is not None:
            tempLayer.setRenderer(renderer)

        strategy = self.buildStrategyFromCurrentUi(selectedParts, renderer) if selectedParts else None
        if strategy is not None:
            tempLayer.setCustomProperty("qgisred_legend_strategy", json.dumps(strategy))
        else:
            tempLayer.removeCustomProperty("qgisred_legend_strategy")
        QGISRedStylingUtils().stampStyleVersion(tempLayer)
        tempLayer.saveNamedStyle(path)

    def promptForStrategyParts(self, globalStyle, path):
        """Parts to save as a strategy: [] for a fixed legend, None when the user cancels.

        Every classified legend is asked, whatever its modes are set to: a part that cannot
        be recalculated is shown greyed with the reason, instead of the question vanishing.
        """
        if self.currentFieldType not in (self.FIELD_TYPE_NUMERIC, self.FIELD_TYPE_CATEGORICAL):
            return []

        previousStrategy = self.readStrategyFromStyleFile(path) if os.path.exists(path) else None
        dialog = QGISRedSaveStrategyDialog(
            self.currentLayer.name(),
            globalStyle,
            self.currentFieldType == self.FIELD_TYPE_CATEGORICAL,
            self.describeStrategyParts(),
            initialParts=self.strategyParts(previousStrategy) if previousStrategy else (),
            classOrder=self.currentClassOrder(),
            savedClassOrder=previousStrategy.get("classOrder", "none") if isinstance(previousStrategy, dict) else "none",
            parent=self,
        )
        if dialog.exec_() != QDialog.DialogCode.Accepted:
            return None

        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.restoreClassOrderUi(dialog.selectedClassOrder())
        return dialog.selectedParts()

    def strategyParts(self, strategy):
        if not isinstance(strategy, dict):
            return []
        parts = strategy.get("parts")
        if not isinstance(parts, list):
            parts = self.inferLegacyParts(strategy)
        return parts

    def applyStrategyToDialog(self, strategy):
        if not isinstance(strategy, dict):
            return

        parts = self.strategyParts(strategy)

        mode = strategy.get("mode")
        desiredType = {"graduated": "graduatedSymbol", "categorized": "categorizedSymbol"}.get(mode)
        if desiredType and desiredType != self.getCurrentRendererType():
            index = self.cbLegendsType.findData(desiredType)
            if index >= 0:
                self.cbLegendsType.setCurrentIndex(index)

        if mode == "categorized" and self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.restoreClassOrderUi(strategy.get("classOrder"))
            # With pinned classes (allClasses) the class list must not be re-derived from data.
            addsValues = "allValues" in parts or any(part in parts for part in ("intervals", "sizes", "colors"))
            if "allClasses" not in parts and addsValues:
                self.classifyMissingUniqueValues()
            self.sortTableRowsByClassOrder()
            self.restoreClassesScopeUi(parts)

        if "intervals" in parts:
            self.restoreIntervalsUi(self.readPartBlock(strategy, "intervals"))
        if "sizes" in parts:
            self.restoreSizesUi(self.readPartBlock(strategy, "sizes"))
        if "colors" in parts:
            self.restoreColorsUi(self.readPartBlock(strategy, "colors"))

    def readPartBlock(self, strategy, partName):
        block = strategy.get(partName)
        if isinstance(block, dict):
            return block
        # v1 fallback: intervals + colors lived under "graduated"/"categorized"
        legacy = strategy.get("graduated") or strategy.get("categorized") or {}
        return legacy

    def inferLegacyParts(self, strategy):
        mode = strategy.get("mode")
        if mode == "graduated":
            return ["intervals", "colors"]
        if mode == "categorized":
            return ["colors"]
        return []

    def restoreClassOrderUi(self, classOrder):
        self.setClassOrderSilently(classOrder)

    def restoreClassesScopeUi(self, parts):
        """All for a style that adds every value of the layer, Current for one that pins its classes."""
        addsValues = "allValues" in parts or any(part in parts for part in ("intervals", "sizes", "colors"))
        if "allClasses" not in parts and addsValues:
            self.syncClassesScopeToValues()
        else:
            self.setClassesScope("current")

    def readStrategyFromLayer(self):
        rawStrategy = self.currentLayer.customProperty("qgisred_legend_strategy") if self.currentLayer else None
        if not rawStrategy:
            return None
        with suppress(Exception):
            strategy = json.loads(rawStrategy)
            return strategy if isinstance(strategy, dict) else None
        return None

    def showLayerStrategyModes(self):
        """Select the order, intervals, sizes and colors of the strategy the layer carries.

        Only the selectors move: the classes stay as the layer draws them, so what the
        dialog shows is still what is on the map. Result layers set their intervals in
        applyDefaultClassificationMode.
        """
        strategy = self.readStrategyFromLayer()
        if strategy is None:
            return
        parts = self.strategyParts(strategy)
        if strategy.get("mode") == "categorized" and self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.restoreClassOrderUi(strategy.get("classOrder"))
            self.restoreClassesScopeUi(parts)
        if "intervals" in parts and self.currentFieldType == self.FIELD_TYPE_NUMERIC and not self.isResultsLayer():
            self.showIntervalsMode(self.readPartBlock(strategy, "intervals"))
        if "sizes" in parts:
            self.showSizesMode(strategy.get("sizes") or {})
        if "colors" in parts:
            self.showColorsMode(self.readPartBlock(strategy, "colors"))

    def showIntervalsMode(self, intervalsBlock):
        index = self.cbMode.findData(intervalsBlock.get("classificationMode"))
        if index < 0:
            return
        self.cbMode.blockSignals(True)
        self.cbMode.setCurrentIndex(index)
        self.cbMode.blockSignals(False)
        self.previousClassificationMode = self.cbMode.currentData()
        self.updateUiBasedOnFieldType()

    def showSizesMode(self, sizesBlock):
        index = self.cbSizes.findData(sizesBlock.get("mode"))
        if index < 0:
            return
        for spinBox, key in ((self.spinSizeEqual, "value"), (self.spinSizeMin, "min"), (self.spinSizeMax, "max")):
            if key in sizesBlock:
                spinBox.blockSignals(True)
                spinBox.setValue(float(sizesBlock.get(key) or 0.0))
                spinBox.blockSignals(False)
        if "invert" in sizesBlock:
            self.ckSizeInvert.blockSignals(True)
            self.ckSizeInvert.setChecked(bool(sizesBlock.get("invert")))
            self.ckSizeInvert.blockSignals(False)
        self.cbSizes.blockSignals(True)
        self.cbSizes.setCurrentIndex(index)
        self.cbSizes.blockSignals(False)
        self.previousSizeMode = self.currentSizeMode()
        self.updateSizeControlsVisibility()

    def showColorsMode(self, colorsBlock):
        source = colorsBlock.get("source") or colorsBlock.get("colorSource")
        rampName = colorsBlock.get("rampName")
        if source == "random":
            mode = "Random"
        elif source == "ramp" and rampName:
            mode = self.colorRampKinds.get(rampName) or QGISRedStylingUtils.colorRampKind(self.style, rampName)
        else:
            return
        index = self.cbColors.findData(mode)
        if index < 0:
            return
        self.cbColors.blockSignals(True)
        self.cbColors.setCurrentIndex(index)
        self.cbColors.blockSignals(False)
        self.updateColorControlsVisibility()
        if source == "ramp":
            self.btnColorRamp.blockSignals(True)
            self.syncColorRampButton()
            self.btnColorRamp.setActiveRampByName(rampName)
            self.btnColorRamp.blockSignals(False)
            self.ckColorInvert.blockSignals(True)
            self.ckColorInvert.setChecked(bool(colorsBlock.get("invertRamp", False)))
            self.ckColorInvert.blockSignals(False)

    def restoreIntervalsUi(self, intervalsBlock):
        classificationMode = intervalsBlock.get("classificationMode")
        if classificationMode:
            index = self.cbMode.findData(classificationMode)
            if index >= 0:
                self.cbMode.setCurrentIndex(index)
        classes = intervalsBlock.get("classes")
        if isinstance(classes, int) and classes > 0:
            self.leClassCount.setValue(classes)

    def restoreSizesUi(self, sizesBlock):
        sizeMode = sizesBlock.get("mode")
        if sizeMode:
            index = self.cbSizes.findData(sizeMode)
            if index >= 0:
                self.cbSizes.setCurrentIndex(index)
        if "value" in sizesBlock:
            self.spinSizeEqual.setValue(float(sizesBlock.get("value") or 0.0))
        if "min" in sizesBlock:
            self.spinSizeMin.setValue(float(sizesBlock.get("min") or 0.0))
        if "max" in sizesBlock:
            self.spinSizeMax.setValue(float(sizesBlock.get("max") or 0.0))
        if "invert" in sizesBlock:
            self.ckSizeInvert.setChecked(bool(sizesBlock.get("invert")))
        self.onSizeModeChanged()

    def restoreColorsUi(self, colorsBlock):
        source = colorsBlock.get("source") or colorsBlock.get("colorSource")
        rampName = colorsBlock.get("rampName")
        invertRamp = colorsBlock.get("invertRamp", False)
        if source == "ramp":
            # The strategy only names the ramp: its kind says which entry of the list it is.
            kind = self.colorRampKinds.get(rampName)
            if kind is None and rampName:
                kind = QGISRedStylingUtils.colorRampKind(self.style, rampName)
            if kind is None:
                QgsMessageLog.logMessage(
                    self.tr("Color ramp '%1' not found; keeping the previous color mode")
                        .replace("%1", rampName or ""),
                    "QGISRed",
                    QGIS_WARNING,
                )
                return
            self.setColorMode(kind)
            self.btnColorRamp.setActiveRampByName(rampName)
            self.ckColorInvert.setChecked(bool(invertRamp))
            self.applyColorLogic()
        elif source == "random":
            self.setColorMode("Random")
            self.applyColorLogic(forceRefresh=True)

    def readStrategyFromStyleFile(self, path):
        # Reads the saved strategy from a .qml without mutating the live layer.
        tempLayer = QgsVectorLayer(self.currentLayer.source(), self.currentLayer.name(), self.currentLayer.providerType())
        if not tempLayer.isValid():
            return None
        tempLayer.loadNamedStyle(path)
        rawStrategy = tempLayer.customProperty("qgisred_legend_strategy")
        if not rawStrategy:
            return None
        try:
            return json.loads(rawStrategy)
        except Exception:
            return None

    def isLiteralStyle(self, strategy):
        if not isinstance(strategy, dict):
            return True
        return self.strategyParts(strategy) == ["allClasses"]

    def populateDialogFromRenderer(self, renderer):
        """Show the given renderer in the dialog without touching the live layer."""
        self.currentFieldType, self.currentFieldName = self.detectFieldType(self.currentLayer, renderer)
        self.syncLegendTypeComboBox(self.currentLayer, renderer)
        self.resetAllModesToManual()
        self.updateUiBasedOnFieldType()
        self._workingRenderer = renderer
        self.populateLegendTable()
        self.updateButtonStates()
        self.updateInputLayerRestrictions()

    STYLE_SCOPE_DEFAULT = "default"
    STYLE_SCOPE_GLOBAL = "global"
    STYLE_SCOPE_PROJECT = "project"

    def loadDefaultStyle(self):
        self.loadStyle(self.STYLE_SCOPE_DEFAULT)

    def loadGlobalStyle(self):
        self.loadStyle(self.STYLE_SCOPE_GLOBAL)

    def loadProjectStyle(self):
        self.loadStyle(self.STYLE_SCOPE_PROJECT)

    def loadStyle(self, scope):
        """Put the project, global or default style straight onto the layer and show it in the dialog."""
        if not self.currentLayer or not self.confirmDiscardEdits():
            return

        identifier = self.currentLayer.customProperty("qgisred_identifier")
        if not identifier:
            QMessageBox.warning(
                self,
                self.tr("Cannot load"),
                self.tr("This layer is not managed by QGISRed and its style cannot be loaded here."),
            )
            return

        name = self.getElementNameForIdentifier(identifier)
        if not name:
            QMessageBox.warning(
                self,
                self.tr("Cannot load"),
                self.tr("Loading styles from this dialog is not supported for this layer type."),
            )
            return

        if scope == self.STYLE_SCOPE_PROJECT and not self.getProjectDirectoryFromUtils():
            QMessageBox.warning(self, self.tr("No project"), self.tr("Project directory not set."))
            return

        path = self.findStylePath(scope, name)[0]
        if not path:
            self.showMissingStyleMessage(scope)
            return

        # The file goes onto the live layer: it must rebuild the shipped expressions,
        # symbol layers and labels, which the dialog table cannot recreate on its own.
        strategy = None if scope == self.STYLE_SCOPE_DEFAULT else self.readStrategyFromStyleFile(path)
        with self.holdingLayerSignals(self.currentLayer):
            self.applyStyleFileToLayer(path)
            if self.hasLegacyFixedLegend(self.currentLayer):
                self.restoreEditableInputStyle()
                self.showAppliedLayerStyle()
                self.updateLegacyStyleNotice()
                return
            if scope == self.STYLE_SCOPE_DEFAULT:
                # The shipped file built the legend itself: only show the order and palette it names
                self.showLayerStrategyModes()
            elif not self.isLiteralStyle(strategy):
                # The saved classes are on the layer now; regenerate colors/sizes/intervals on top.
                self.applyStrategyToDialog(strategy)
                self.applyLegend()
        self.showNotice(self.loadedStyleMessage(scope))

    def loadedStyleMessage(self, scope):
        if scope == self.STYLE_SCOPE_PROJECT:
            return self.tr("The Project Style has been loaded.")
        if scope == self.STYLE_SCOPE_GLOBAL:
            return self.tr("The Global Style has been loaded.")
        return self.tr("The Default Style has been loaded.")

    def findStylePath(self, scope, name=None):
        """(path or None, file name) of the current layer's style in the given scope.

        Same lookup setStyle uses, so this finds whatever it would load.
        """
        if name is None:
            name = self.getElementNameForIdentifier(self.currentLayer.customProperty("qgisred_identifier"))
        if not name:
            return None, ""
        if scope == self.STYLE_SCOPE_DEFAULT:
            # A thematic map records in styleURI the project or global copy it was styled
            # from, whose name is no use for the shipped file: go by the theme instead.
            identifier = self.currentLayer.customProperty("qgisred_identifier") or ""
            filename = (self.getThematicQueryStyleName(identifier) or self.getStyleBasename(name)) + ".qml.bak"
            folder = os.path.join(self.pluginFolder, "defaults", "layerStyles")
        elif scope == self.STYLE_SCOPE_GLOBAL:
            filename = self.getStyleBasename(name) + ".qml"
            folder = self.getStyleFolder(globalStyle=True)
        else:
            filename = self.getProjectStyleFilename(name)
            folder = os.path.join(self.getProjectDirectoryFromUtils(), "layerStyles")
        return QGISRedStylingUtils.findStyleFile(folder, [filename]), filename

    def showMissingStyleMessage(self, scope):
        if scope == self.STYLE_SCOPE_PROJECT:
            message = self.tr("No Project Style has been saved for this layer.")
        elif scope == self.STYLE_SCOPE_GLOBAL:
            message = self.tr("No Global Style has been saved for this layer.")
        else:
            message = self.tr("This layer has no Default Style.")
        QMessageBox.warning(self, self.tr("Not found"), message)

    def loadStyleKeepingLabelVisibility(self, path):
        """A style file also carries whether labels are shown and the custom properties of the
        layer it was saved from: the labels and the identifier stay as this layer has them.
        A file that brings no labels leaves the ones of the layer in place."""
        labelsShown = self.currentLayer.labelsEnabled()
        labeling = self.currentLayer.labeling()
        ownLabeling = labeling.clone() if labeling is not None else None
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        self.currentLayer.loadNamedStyle(path)
        if ownLabeling is not None and self.currentLayer.labeling() is None:
            self.currentLayer.setLabeling(ownLabeling)
        self.currentLayer.setLabelsEnabled(labelsShown)
        self.currentLayer.setCustomProperty("qgisred_identifier", identifier)

    def applyStyleFileToLayer(self, path):
        self.loadStyleKeepingLabelVisibility(path)
        identifier = self.currentLayer.customProperty("qgisred_identifier")
        if identifier in self.DEMANDS_BUILDER_EDITABLE_IDENTIFIERS:
            QGISRedStylingUtils().completeDemandBuilderStyle(
                self.currentLayer, identifier == "qgisred_demandbuilder_consumptionpoints")
        if self.isResultsLayer():
            # Shipped result styles may carry a legend strategy (Pretty Breaks over the
            # data); without replaying it the layer would show the file's placeholder classes.
            QGISRedStylingUtils().applyStrategyFromLayer(self.currentLayer, self.currentFieldName)
        QGISRedStylingUtils().convertRendererSizesToMillimeters(self.currentLayer)
        QGISRedStylingUtils().translateRendererLabels(self.currentLayer)
        QGISRedStylingUtils().translateMapTip(self.currentLayer)
        QGISRedStylingUtils().translateValveTypeLabel(self.currentLayer)
        self.restoreResultNullClass()
        self.showAppliedLayerStyle()

    def showAppliedLayerStyle(self):
        """After a style was put on the layer outside Apply: repaint it and show that style in the dialog."""
        self.currentLayer.triggerRepaint()
        self.ensureLayerVisible(self.currentLayer)
        self.originalRenderer = self.currentLayer.renderer().clone() if self.currentLayer.renderer() else None
        self.rememberAppliedLayer()
        if self.originalRenderer is not None:
            self.populateDialogFromRenderer(self.originalRenderer.clone())
        self.clearLegendEdited()

    # Appearance settings that rewrite a result layer's symbols, with the value that means
    # "untouched". Decimals and labels also live in that file but change nothing here, so
    # they must not raise the warning — see hasAppearanceOverrides.
    _APPEARANCE_SYMBOL_SETTINGS = (
        ("Symbols", "pipeFactor", "1.0"),
        ("Symbols", "symbolFactor", "1.0"),
        ("Symbols", "arrowFactor", "1.0"),
        ("Symbols", "proportional", "false"),
        ("Symbols", "nodeBorder", "false"),
    )

    def appearanceConfigPath(self):
        """The results dock's appearance file for this network, or None without a project."""
        if not self.projectDirectory or not self.networkName:
            return None
        return os.path.join(self.projectDirectory, DIR_RESULTS,
                            self.networkName + "_Results_Config.cfg")

    def hasAppearanceOverrides(self):
        """True when the Appearance tab is currently rewriting the result symbols.

        Read from the file rather than from the dock so the dialog stays independent of it.
        The mere presence of the file means nothing: it is also written when only decimals
        or labels change, and warning about those would train the user to ignore this.
        """
        path = self.appearanceConfigPath()
        if not path or not os.path.isfile(path):
            return False
        try:
            root = ET.parse(path).getroot()  # nosec B314 — local file written by this plugin
        except Exception:
            return False
        for section, attribute, default in self._APPEARANCE_SYMBOL_SETTINGS:
            element = root.find(section)
            if element is None:
                continue
            value = element.get(attribute, default).strip().lower()
            if value == default:
                continue
            if default in ("true", "false"):
                return True
            try:
                # 1, 1.0 and 1.000000 all mean the factor was left alone.
                if float(value) != float(default):
                    return True
            except ValueError:
                return True
        return False

    def updateAppearanceWarning(self):
        """Show the banner only on result layers whose symbols Appearance is rewriting."""
        isResult = bool(self.currentLayer) and self.isResultsLayer()
        if isResult and self.hasAppearanceOverrides():
            # duration=0: it reflects a state, so it must stay up until the state changes
            self.appearanceWarningBanner.pushMessage(
                self.tr("Warning"),
                self.tr(
                    "The Appearance tab of the Results panel is changing this layer's symbols. Sizes "
                    "shown here ignore those settings, so editing them may leave the style "
                    "inconsistent: reset Appearance first."
                ),
                level=1,
                duration=0,
            )
        else:
            self.appearanceWarningBanner.hide()

    def getStyleBasename(self, name):
        # Only thematic maps record the file they were styled from in styleURI; on any
        # other layer it is a leftover copied along with an old QML and must not win.
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        isThematicMap = bool(identifier) and identifier.startswith("qgisred_query_")
        styleURI = self.currentLayer.customProperty("styleURI") if isThematicMap else None
        if styleURI:
            basename = os.path.basename(styleURI)
            if basename.endswith(".bak"):
                basename = basename[:-4]
            if basename.endswith(".qml"):
                basename = basename[:-4]
            if basename:
                return basename
        return name.replace(" ", "")

    def getResultStyleName(self, identifier):
        """QML name the results dock loads for this layer, e.g. "NodePressure".

        None when the layer is not a result layer. Never derived from layer.name(), which
        is translated and would yield a different file name in every language.
        """
        if identifier.startswith("qgisred_node_"):
            element = "Node"
        elif identifier.startswith("qgisred_link_"):
            element = "Link"
        else:
            return None
        return resultStyleName(element, self.getResultStyleVariable(element)) or None

    def getResultStyleVariable(self, element):
        """Result variable the layer displays, in English, or None.

        The column the renderer classifies is read straight from the layer being edited,
        so it cannot go stale. Status is the exception: it classifies through rule filters
        and exposes no class attribute, and there the project entry answers — the dock
        rewrites it on every restyle, and so does the metadata reader when reopening.
        """
        field = (self.currentFieldName or "").strip()
        # Flow is classified through abs("Flow"); every other variable is a bare column.
        match = re.fullmatch(r'abs\(\s*"?(\w+)"?\s*\)', field)
        if match:
            field = match.group(1)
        if re.fullmatch(r'\w+', field):
            return field

        # The dock only ever works on the Base scenario (see its Scenario assignments).
        return QgsProject.instance().readEntry("QGISRed", "results_Base_" + element)[0] or None

    def getStyleNameForIdentifier(self, identifier):
        """Style name the plugin loads for this layer, or None when it has no file style.

        setStyle() is called with the identifier minus its "qgisred_" prefix for input
        layers, and with names that reduce to the same thing for sectors, trees and
        isolated segments ("HydraulicSectors_Links" → HydraulicSectorsLinks.qml). Deriving
        it the same way here is what makes a style saved from this dialog findable later.
        Underscores have to go, because setStyle strips them before looking the file up;
        case does not matter, findStyleFile compares in lowercase.

        Thematic maps are left out on purpose: their styles follow a different scheme
        (pipe_roughness.qml) resolved by the thematic maps dialog, not by setStyle.
        """
        thematicName = self.getThematicQueryStyleName(identifier)
        if thematicName:
            return thematicName
        if identifier == "qgisred_connectivity_links":
            return CONNECTIVITY_STYLE_NAME
        if identifier in DEMAND_BUILDER_STYLE_NAMES:
            return DEMAND_BUILDER_STYLE_NAMES[identifier]
        prefix = "qgisred_"
        if not identifier.startswith(prefix) or identifier.startswith(prefix + "query_"):
            return None
        return identifier[len(prefix):].replace("_", "") or None

    def getThematicQueryStyleName(self, identifier):
        """Basename of the qml the thematic maps dialog resolves for this theme, or None."""
        if identifier == "qgisred_query_pipes_installyear":
            return "PipeInstallationYears"
        if identifier == "qgisred_query_pipes_age":
            return "PipeAges"
        if identifier == "qgisred_query_pipes_material":
            return "PipeMaterials"
        if identifier == "qgisred_query_pipes_diameter":
            return "PipeDiameters" + QGISRedProjectUtils.getUnits()
        if identifier == "qgisred_query_pipes_length":
            return "PipeLengths" + QGISRedProjectUtils.getUnits()
        if identifier == "qgisred_query_junctions_elevation":
            return "JunctionElevations"
        if identifier == "qgisred_query_junctions_totalbasedemand":
            return "JunctionTotalBaseDemands"
        if identifier == "qgisred_query_pipes_roughness":
            formula = QGISRedProjectUtils.getHeadlossFormula()
            if formula == "H-W":
                return "PipeRoughnessesHW"
            if formula == "C-M":
                return "PipeRoughnessesCM"
            return "PipeRoughnessesDW" + QGISRedProjectUtils.getUnits()
        return None

    def getElementNameForIdentifier(self, identifier):
        resultName = self.getResultStyleName(identifier or "")
        if resultName:
            return resultName
        styleName = self.getStyleNameForIdentifier(identifier or "")
        if styleName:
            return styleName
        if self.currentLayer:
            return self.currentLayer.name()
        return None

    def getStyleVariant(self):
        """Tree or Demand Builder theme name, so each keeps its own project style; "" otherwise."""
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else None
        if not identifier:
            return ""
        layerPath = self.currentLayer.source().split("|")[0].strip()
        if identifier.startswith("qgisred_tree_"):
            return QGISRedLayerUtils.treeNameFromLayerPath(layerPath, self.networkName or "") or ""
        if identifier in self.DEMANDS_BUILDER_EDITABLE_IDENTIFIERS:
            return parseLayerPath(layerPath, self.networkName or "")[1]
        return ""

    def getProjectStyleFilename(self, name):
        base = self.getStyleBasename(name)
        fileName = f"{self.networkName}_{base}.qml" if self.networkName else base + ".qml"
        return QGISRedStylingUtils.variantStyleFileName(fileName, self.getStyleVariant())

    def getStyleFolder(self, globalStyle):
        if globalStyle:
            return os.path.join(self.getQGISRedDirectoryFromUtils(), "layerStyles")

        projectDir = self.getProjectDirectoryFromUtils()
        if not projectDir:
            QMessageBox.warning(self, self.tr("No project"), self.tr("Project directory not set."))
            return None

        return os.path.join(projectDir, "layerStyles")

    def getProjectDirectoryFromUtils(self):
        return self.projectDirectory

    def getQGISRedDirectoryFromUtils(self):
        return self.fsUtils.getQGISRedFolder()

    # ============================================================
    # UI STATE MANAGEMENT
    # ============================================================

    def resetAllModesToManual(self):
        self.cbMode.blockSignals(True)
        self.cbMode.setCurrentIndex(0)
        self.cbMode.blockSignals(False)

        self.cbSizes.blockSignals(True)
        self.cbSizes.setCurrentIndex(0)
        self.cbSizes.blockSignals(False)

        self.cbColors.blockSignals(True)
        self.cbColors.setCurrentIndex(0)
        self.cbColors.blockSignals(False)

        self.onSizeModeChanged()
        self.onColorModeChanged()

    def applyDefaultClassificationMode(self):
        # Results whose style computes its classes from the data start from Pretty Breaks; the
        # styles with fixed thresholds keep the classes, bounds and limits the file states.
        # The table keeps the classes the layer draws: the mode is selected without rebuilding
        # them, which would classify every value (tanks, reservoirs, the class below zero) anew.
        if not self.isResultsLayer() or self.currentFieldType != self.FIELD_TYPE_NUMERIC:
            return
        if not self.hasAutomaticIntervals(self.currentLayer):
            return
        index = self.cbMode.findData("Pretty")
        if index >= 0:
            self.cbMode.blockSignals(True)
            self.cbMode.setCurrentIndex(index)
            self.cbMode.blockSignals(False)
            self.previousClassificationMode = "Pretty"
            self.updateUiBasedOnFieldType()

    @staticmethod
    def hasAutomaticIntervals(layer):
        """True when the legend strategy the layer carries rebuilds its intervals on every load."""
        rawStrategy = layer.customProperty("qgisred_legend_strategy") if layer else None
        if not rawStrategy:
            return False
        with suppress(Exception):
            strategy = json.loads(rawStrategy)
            return "intervals" in QGISRedStylingUtils().resolveStrategyParts(strategy)
        return False

    def updateUiBasedOnFieldType(self):
        isNumeric = self.currentFieldType == self.FIELD_TYPE_NUMERIC
        isCategorical = self.currentFieldType == self.FIELD_TYPE_CATEGORICAL
        isSingle = self.currentFieldType == self.FIELD_TYPE_SINGLE
        isFixedInterval = isNumeric and self.cbMode.currentData() == "FixedInterval"
        isManualNumeric = isNumeric and (
            self.cbMode.currentData() is None
            or self.cbMode.currentData() == "Manual"
        )

        self.updateModeVisibility(isNumeric, isFixedInterval)
        self.updateFillControlsVisibility()
        self.refreshColorModeItems()
        self.updateClassButtonsVisibility(isCategorical, isNumeric, isFixedInterval)
        self.updateNavigationButtonsVisibility(isCategorical)
        self.updateClassCountEditability(isCategorical, isNumeric, isManualNumeric)
        self.updateAddClassTooltip(isCategorical, isNumeric)

        if isCategorical:
            self.updateAddClassButtonState()

        if isSingle:
            self.labelFrameLegends.setVisible(True)

        if self.currentFieldType not in (self.FIELD_TYPE_UNKNOWN, self.FIELD_TYPE_SINGLE):
            self.applySizeLogic()
            self.applyColorLogic()

    def canBuildIntervalsPart(self):
        if self.currentFieldType != self.FIELD_TYPE_NUMERIC:
            return False
        return self.cbMode.currentData() in ("EqualInterval", "Quantile", "Jenks", "StdDev", "Pretty")

    def isRuleBasedCategoricalLegend(self):
        # Replaying colors or sizes would rebuild these as plain categories and lose their rules.
        return self.currentFieldType == self.FIELD_TYPE_CATEGORICAL and self._sourceRuleRenderer is not None

    def isAlwaysSavedAsShown(self):
        # Replaying colors or sizes would flatten the symbols a fixed legend draws each element with.
        return self.isRuleBasedCategoricalLegend() or self.isFixedLegendLayer()

    def canBuildSizesPart(self):
        if self.currentFieldType not in (self.FIELD_TYPE_NUMERIC, self.FIELD_TYPE_CATEGORICAL):
            return False
        if self.isAlwaysSavedAsShown():
            return False
        return self.currentSizeMode() in ("Equal", "Linear", "Quadratic", "Exponential", "Proportional to Value")

    def canRebuildClassesFromValues(self):
        """Classes are rebuilt from the values of a column; a formula has none to read."""
        if self.currentFieldType != self.FIELD_TYPE_CATEGORICAL or not self.currentFieldName:
            return False
        return self.currentLayer.fields().indexFromName(self.currentFieldName) != -1

    def describeStrategyParts(self):
        """For each part of an automatic legend: what it would store, and why it cannot if so."""
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            structuralName = self.tr("Classes")
            structuralSummary = (self.tr("Classes: add all values of the layer (%1 now)")
                                 .replace("%1", str(self.tableView.rowCount())))
            structuralReason = self.classesPartReason()
        else:
            structuralName = self.tr("Intervals")
            structuralSummary = (self.tr("Intervals: %1, %2 classes").replace("%1", self.cbMode.currentText())
                                 .replace("%2", str(int(self.leClassCount.value()))))
            structuralReason = self.intervalsPartReason()
        return {
            "structural": self.strategyPartOption(structuralName, structuralSummary, structuralReason),
            "sizes": self.strategyPartOption(self.tr("Sizes"), self.describeSizesPart(), self.sizesPartReason()),
            "colors": self.strategyPartOption(self.tr("Colors"), self.describeColorsPart(), self.colorsPartReason()),
        }

    def strategyPartOption(self, partName, summary, reason):
        if reason:
            return self.tr("%1: kept as shown").replace("%1", partName), reason
        return summary, ""

    def describeSizesPart(self):
        if self.currentSizeMode() == "Equal":
            return self.tr("Sizes: %1 mm for every class").replace("%1", self.formatSizeText(self.spinSizeEqual.value()))
        return (self.tr("Sizes: %1, from %2 to %3 mm").replace("%1", self.cbSizes.currentText())
                .replace("%2", self.formatSizeText(self.spinSizeMin.value()))
                .replace("%3", self.formatSizeText(self.spinSizeMax.value())))

    def describeColorsPart(self):
        if self.currentColorMode() == "Random":
            return self.tr("Colors: random")
        summary = (self.tr("Colors: %1, %2").replace("%1", self.colorModeTexts[self.currentColorMode()])
                   .replace("%2", str(self.btnColorRamp.activeRampName)))
        return summary + self.tr(" (inverted)") if self.ckColorInvert.isChecked() else summary

    def ruleBasedLegendReason(self):
        return self.tr("This legend follows rules set by the plugin, so it is always saved as shown.")

    def intervalsPartReason(self):
        if self.canBuildIntervalsPart():
            return ""
        return self.tr("The intervals are set by hand. Choose a mode that calculates them to have them recalculated.")

    def classesPartReason(self):
        if self.isAlwaysSavedAsShown():
            return self.ruleBasedLegendReason()
        if not self.canRebuildClassesFromValues():
            return self.tr("These classes come from a formula, not from a column, so they cannot be rebuilt.")
        if self.currentClassesScope() != "all":
            return self.tr("Choose All in Classes to have a class for every value of the layer "
                           "when the style is loaded.")
        return ""

    def sizesPartReason(self):
        if self.isAlwaysSavedAsShown():
            return self.ruleBasedLegendReason()
        if self.canBuildSizesPart():
            return ""
        return self.tr("The sizes are set by hand. Choose Equal, Linear or another mode in Sizes to have them recalculated.")

    def colorsPartReason(self):
        if self.isAlwaysSavedAsShown():
            return self.ruleBasedLegendReason()
        if self.canBuildColorsPart():
            return ""
        return self.tr("The colors are set by hand. Choose Random, a ramp or a palette in Colors to have them recalculated.")

    def canBuildColorsPart(self):
        if self.currentFieldType not in (self.FIELD_TYPE_NUMERIC, self.FIELD_TYPE_CATEGORICAL):
            return False
        if self.isAlwaysSavedAsShown():
            return False
        mode = self.currentColorMode()
        return mode == "Random" or self.isRampOrPaletteMode(mode)

    def buildStrategyFromCurrentUi(self, parts, renderer=None):
        if not parts or not self.currentFieldName:
            return None
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            return self.buildCategoricalStrategy(parts, renderer)
        if self.currentFieldType == self.FIELD_TYPE_NUMERIC:
            return self.buildGraduatedStrategy(parts)
        return None

    def buildCategoricalStrategy(self, parts, renderer=None):
        # Categorical layers never persist intervals. The parts are independent:
        # allClasses pins the classes, colors/sizes regenerate on top of them.
        retainedParts = [part for part in parts if part != "intervals"]
        if not retainedParts:
            return None
        strategy = {
            "schema": "qgisred.legendStrategy.v2",
            "mode": "categorized",
            "field": self.currentFieldName,
            "parts": retainedParts,
            "classOrder": self.currentClassOrder(),
        }
        if "allClasses" in retainedParts:
            allClassesPart = self.buildAllClassesPart(renderer)
            if allClassesPart is None:
                return None
            strategy["allClasses"] = allClassesPart
        if "sizes" in retainedParts:
            strategy["sizes"] = self.buildSizesPart()
        if "colors" in retainedParts:
            colorsPart = self.buildColorsPart()
            if colorsPart is None:
                return None
            strategy["colors"] = colorsPart
        return strategy

    def buildGraduatedStrategy(self, parts):
        strategy = {
            "schema": "qgisred.legendStrategy.v2",
            "mode": "graduated",
            "field": self.currentFieldName,
            "parts": list(parts),
        }
        if "intervals" in parts:
            intervalsPart = self.buildIntervalsPart()
            if intervalsPart is None:
                return None
            strategy["intervals"] = intervalsPart
        if "sizes" in parts:
            strategy["sizes"] = self.buildSizesPart()
        if "colors" in parts:
            colorsPart = self.buildColorsPart()
            if colorsPart is None:
                return None
            strategy["colors"] = colorsPart
        return strategy

    def buildIntervalsPart(self):
        classificationMode = self.cbMode.currentData()
        if classificationMode not in ("EqualInterval", "Quantile", "Jenks", "StdDev", "Pretty"):
            return None
        return {
            "classificationMode": classificationMode,
            "classes": int(self.leClassCount.value()),
        }

    def buildSizesPart(self):
        return {
            "mode": self.currentSizeMode(),
            "value": float(self.spinSizeEqual.value()),
            "min": float(self.spinSizeMin.value()),
            "max": float(self.spinSizeMax.value()),
            "invert": bool(self.ckSizeInvert.isChecked()),
            "unit": "MM",
        }

    def buildColorsPart(self):
        mode = self.currentColorMode()
        if mode == "Random":
            return {
                "source": "random",
                "rampName": None,
                "invertRamp": False,
                "deterministic": True,
            }
        if self.isRampOrPaletteMode(mode):
            return {
                "source": "ramp",
                "rampName": self.btnColorRamp.activeRampName,
                "invertRamp": bool(self.ckColorInvert.isChecked()),
            }
        return None

    def buildAllClassesPart(self, renderer=None):
        # Snapshot the renderer built from the dialog, so the strategy matches
        # the QML saved next to it even when the user did not press Apply.
        if renderer is None:
            renderer = self.currentLayer.renderer()
        if not isinstance(renderer, QgsCategorizedSymbolRenderer):
            return None
        geometryType = self.currentLayer.geometryType()
        classes = []
        for category in renderer.categories():
            symbol = category.symbol()
            value = category.value()
            if geometryType == WKB_LINE_GEOMETRY:
                size = float(symbol.width())
            elif geometryType == WKB_POINT_GEOMETRY:
                size = float(symbol.size())
            else:
                size = None
            isNull = value is None or value == NULL or str(value) == "NULL"
            classes.append({
                "value": None if isNull else str(value),
                "label": category.label(),
                "color": symbol.color().name(),
                "size": size,
                "render": bool(category.renderState()),
            })
        if not classes:
            return None
        return {"classes": classes}

    def updateModeVisibility(self, isNumeric, isFixedInterval):
        self.cbMode.setVisible(isNumeric)
        self.labelMode.setVisible(isNumeric)
        self.labelIntervalRange.setVisible(isFixedInterval)
        self.spinIntervalRange.setVisible(isFixedInterval)

    def updateClassButtonsVisibility(self, isCategorical, isNumeric, isFixedInterval):
        hasClassTools = (isCategorical or isNumeric) and not self.hasToolDefinedClasses()
        self.btClassPlus.setVisible(hasClassTools)
        self.btClassMinus.setVisible(hasClassTools)
        self.btClassPlus.setEnabled(not isFixedInterval)
        self.btClassMinus.setEnabled(not isFixedInterval)
        self.labelClass.setVisible(isCategorical or isNumeric)
        self.classCountRowVisible = isCategorical or isNumeric
        self.updateClassCountWidgetsVisibility()
        self.labelFrameLegends.setVisible(isNumeric or isCategorical)
        self.labelClassOrder.setVisible(isCategorical)
        self.cbClassOrder.setVisible(isCategorical)
        # The separator closes the classes group: nothing to close without it
        self.line_4.setVisible(isCategorical or isNumeric)

    def updateNavigationButtonsVisibility(self, isCategorical):
        self.btUp.setVisible(isCategorical)
        self.btDown.setVisible(isCategorical)

    def updateClassCountEditability(self, isCategorical, isNumeric, isManualNumeric):
        if isCategorical:
            self.setClassCountEditable(False)
            self.updateClassCountLimits()
        elif isNumeric:
            # Drop the tight limit a categorical layer may have left behind.
            self.leClassCount.blockSignals(True)
            self.leClassCount.setMaximum(self.MAX_CLASSES)
            self.leClassCount.blockSignals(False)
            self.setClassCountEditable(not isManualNumeric and self.modeHasVariableClassCount())
        else:
            self.setClassCountEditable(False)

    def updateAddClassTooltip(self, isCategorical, isNumeric):
        self.actionAddOtherValues.setVisible(isCategorical)
        if isCategorical or isNumeric:
            self.btClassPlus.setToolTip(
                self.tr("Add a class below the selection. The arrow offers the other options.")
            )

    def setClassCountEditable(self, editable):
        self.classCountEditable = editable
        self.leClassCount.setReadOnly(not editable)
        # A count the user cannot set shows grey and without arrows
        if editable:
            self.leClassCount.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            self.leClassCount.setToolTip("")
            self.leClassCount.setStyleSheet(
                "QSpinBox { background-color: white; color: #2b2b2b; font-size: %s; }" % self.CONTROL_FONT_SIZE
            )
        else:
            self.leClassCount.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            self.leClassCount.setToolTip(self.tr("The number of classes is set by the data or the chosen method"))
            self.leClassCount.setStyleSheet(
                "QSpinBox { background-color: #F0F0F0; color: #808080; font-size: %s; }" % self.CONTROL_FONT_SIZE
            )
        self.updateClassCountWidgetsVisibility()

    def updateClassCountWidgetsVisibility(self):
        """Graduated legends set their number of classes; categorized ones choose Current or All."""
        isCategorical = self.currentFieldType == self.FIELD_TYPE_CATEGORICAL
        self.leClassCount.setVisible(self.classCountRowVisible and not isCategorical)
        # Fixed legends and tool outputs bring their own classes: there are none to complete
        canCompleteClasses = not self.hasToolDefinedClasses() and not self.isFixedLegendLayer()
        self.cbClasses.setVisible(self.classCountRowVisible and isCategorical and canCompleteClasses)
        self.labelClassCount.setVisible(self.classCountRowVisible and isCategorical)

    def modeHasVariableClassCount(self):
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            return True

        modeId = self.cbMode.currentData()
        fixedModes = ["FixedInterval", "StdDev"]
        return modeId not in fixedModes

    def updateClassCountLimits(self):
        if self.currentFieldType != self.FIELD_TYPE_CATEGORICAL:
            return

        currentCount = self.tableView.rowCount()
        maxPossible = currentCount + len(self.availableUniqueValues)

        if not self.hasOtherValuesCategory():
            maxPossible += 1

        self.leClassCount.blockSignals(True)
        self.leClassCount.setMinimum(0)
        self.leClassCount.setMaximum(maxPossible)
        self.leClassCount.blockSignals(False)

    def updateButtonStates(self):
        if not self.currentLayer:
            return

        selectedRows = self.getSelectedRows()
        selectionCount = len(selectedRows)
        isCategorical = self.currentFieldType == self.FIELD_TYPE_CATEGORICAL
        # A fixed legend keeps the order its style ships
        self.updateMoveButtonsState(isCategorical and not self.isFixedLegendLayer(), selectedRows)

        if self.isFixedLegendLayer() or self.hasToolDefinedClasses():
            # The classes of a fixed legend or a tool output are the ones its style or data brings
            self.btClassPlus.setEnabled(False)
            self.btClassMinus.setEnabled(False)
            return

        modeId = self.cbMode.currentData()
        isManualNumeric = self.currentFieldType == self.FIELD_TYPE_NUMERIC and (
            modeId is None or modeId == "Manual"
        )
        isAutoNumeric = self.currentFieldType == self.FIELD_TYPE_NUMERIC and not isManualNumeric

        self.updateAddButtonState(isCategorical, isAutoNumeric, isManualNumeric, selectionCount, modeId)
        self.updateRemoveButtonState(modeId, selectionCount)

    def updateAddButtonState(self, isCategorical, isAutoNumeric, isManualNumeric, selectionCount, modeId):
        if modeId == "FixedInterval":
            self.btClassPlus.setEnabled(False)
            return

        if isCategorical:
            # With every value classified there is no class left to add
            self.btClassPlus.setEnabled(selectionCount <= 1 and len(self.availableUniqueValues) > 0)
        elif isAutoNumeric:
            self.btClassPlus.setEnabled(True)
        else:
            self.btClassPlus.setEnabled(selectionCount <= 1)

    def updateRemoveButtonState(self, modeId, selectionCount):
        if modeId == "FixedInterval":
            self.btClassMinus.setEnabled(False)
        else:
            self.btClassMinus.setEnabled(selectionCount >= 1)

    def updateMoveButtonsState(self, canMoveClasses, selectedRows):
        row = selectedRows[0] if canMoveClasses and len(selectedRows) == 1 else None
        self.btUp.setEnabled(row is not None and self.canMoveRowTo(row, row - 1))
        self.btDown.setEnabled(row is not None and self.canMoveRowTo(row, row + 1))

    def updateAddClassButtonState(self):
        if self.currentFieldType == self.FIELD_TYPE_CATEGORICAL:
            self.btClassPlus.setEnabled(len(self.availableUniqueValues) > 0)

    def updateClassCount(self):
        # The maximum may still belong to the previously selected layer; setValue
        # would clamp to it and the valueChanged handler would delete table rows.
        rowCount = self.tableView.rowCount()
        self.leClassCount.blockSignals(True)
        if self.leClassCount.maximum() < rowCount:
            self.leClassCount.setMaximum(rowCount)
        self.leClassCount.setValue(rowCount)
        self.leClassCount.blockSignals(False)
        classCountLabel = getattr(self, "labelClassCount", None)
        if classCountLabel is not None:
            text = self.tr("(1 class)") if rowCount == 1 else self.tr("(%1 classes)").replace("%1", str(rowCount))
            classCountLabel.setText(text)

    # ============================================================
    # INPUT LAYER RESTRICTIONS
    # ============================================================

    def updateInputLayerRestrictions(self):
        """Disable right-panel batch controls for input layers; apply per-element column rules."""
        isFixedLegend = self.isFixedLegendLayer()
        isInput = self.isInputLayer() or self.isSizeOnlyQueryLayer() or isFixedLegend or (
            self.isSingleEditableQueryLayer() and self.currentFieldType == self.FIELD_TYPE_SINGLE
        )

        # Classification panel
        self.labelInputRestriction.setVisible(isInput and not isFixedLegend)
        self.cbMode.setEnabled(not isInput)
        self.spinIntervalRange.setEnabled(not isInput)
        if isInput:
            self.setClassCountEditable(False)

        # Class action buttons
        self.cbClasses.setEnabled(not isInput)
        if isInput:
            for classButton in (self.btClassPlus, self.btClassMinus, self.btUp, self.btDown):
                classButton.setEnabled(False)
        else:
            self.updateButtonStates()

        # Color panel
        self.cbColors.setEnabled(not isInput)
        self.btColorEqual.setEnabled(not isInput)
        self.btnColorRamp.setEnabled(not isInput)
        self.btRefreshColors.setEnabled(not isInput)
        self.ckColorInvert.setEnabled(not isInput)

        # Size panel
        self.cbSizes.setEnabled(not isInput)
        self.spinSizeEqual.setEnabled(not isInput)
        self.spinSizeMin.setEnabled(not isInput)
        self.spinSizeMax.setEnabled(not isInput)
        self.ckSizeInvert.setEnabled(not isInput)

        # Per-element column restrictions (applied on top, after table is populated)
        if isInput:
            self.updateInputElementColumnRestrictions()

    def updateInputElementColumnRestrictions(self):
        """Apply per-element-type color/size column restrictions for input layers."""
        if self.isColorLocked():
            self._disableColorColumnInTable()

    def isColorLocked(self):
        """Fixed colors, or a selector variant (Junctions "All") that edits sizes only."""
        identifier = self.currentLayer.customProperty("qgisred_identifier") if self.currentLayer else ""
        if identifier == self.TREE_NODES_IDENTIFIER:
            return self.getSelectedVariant() is None
        if identifier in self.ELEMENT_TYPES:
            return (identifier, self.getSelectedVariant()) not in self.ELEMENT_FIXED_COLORS
        if identifier in self.SIZE_ONLY_QUERY_IDENTIFIERS:
            return True
        return identifier in self.INPUT_COLOR_VARIABLES and not self.inputColorVariables(identifier)

    def _disableColorColumnInTable(self):
        """Disable color button (col 1) for every row in the table."""
        for row in range(self.tableView.rowCount()):
            container = self.tableView.cellWidget(row, 1)
            if container:
                colorWidget = container.findChild(QGISRedSymbolColorSelector)
                if colorWidget:
                    colorWidget.setEnabled(False)

    # ============================================================
    # UTILITY METHODS
    # ============================================================

    def getLayerUnits(self):
        if not self.utils:
            return ""

        try:
            return QGISRedProjectUtils.getUnits()
        except Exception:
            return ""

    def getGeometryHint(self):
        if not self.currentLayer:
            return "fill"

        geometryType = self.currentLayer.geometryType()
        if geometryType == WKB_POINT_GEOMETRY:
            return "marker"
        if geometryType == WKB_LINE_GEOMETRY:
            return "line"
        return "fill"

    def generateRandomColor(self):
        color = QColor()
        color.setHsl(random.randint(0, 359), random.randint(178, 255), random.randint(102, 178))  # nosec B311 — cosmetic legend color, not security-sensitive
        return color

    def getRowColor(self, row):
        if row < 0 or row >= self.tableView.rowCount():
            return None

        colorContainer = self.tableView.cellWidget(row, 1)
        if colorContainer:
            colorWidget = colorContainer.findChild(QGISRedSymbolColorSelector)
            if colorWidget:
                return colorWidget.activeColor
        return None

    def getRowSize(self, row):
        """Gets the size value from a table row."""
        if row < 0 or row >= self.tableView.rowCount():
            return None

        sizeWidget = self.tableView.cellWidget(row, 2)
        if sizeWidget and isinstance(sizeWidget, QLineEdit):
            try:
                return float(sizeWidget.text())
            except (ValueError, TypeError):
                return None
        return None

    def setRowSize(self, row, size):
        """Sets the size value for a table row."""
        if row < 0 or row >= self.tableView.rowCount():
            return

        sizeWidget = self.tableView.cellWidget(row, 2)
        if sizeWidget and isinstance(sizeWidget, QLineEdit):
            sizeWidget.blockSignals(True)
            sizeWidget.setText(f"{size:.2f}")
            sizeWidget.blockSignals(False)
            self.syncColorPreviewSize(row, sizeWidget.text())

    def getDefaultSize(self):
        """Returns the default size based on geometry type."""
        if not self.currentLayer:
            return 0.4

        geometryType = self.currentLayer.geometryType()
        if geometryType == WKB_POINT_GEOMETRY:
            return 3.0
        elif geometryType == WKB_LINE_GEOMETRY:
            return 0.4
        else:
            return 1.5

    def calculateIntermediateColor(self, color1, color2):
        return QColor(
            (color1.red() + color2.red()) // 2,
            (color1.green() + color2.green()) // 2,
            (color1.blue() + color2.blue()) // 2,
        )

    def calculateComplementaryColor(self, color):
        h, s, l, a = color.getHsl()
        complementaryHue = (h + 180) % 360
        complementaryColor = QColor()
        complementaryColor.setHsl(complementaryHue, s, l, a)
        return complementaryColor

    def getSmartColorForNewRow(self, insertionRow):
        """Determines intelligent color for new row based on position and existing colors."""
        rowCount = self.tableView.rowCount()

        if rowCount == 0:
            return self.generateRandomColor()

        if rowCount == 1:
            firstColor = self.getRowColor(0)
            if firstColor:
                return self.calculateComplementaryColor(firstColor)
            return self.generateRandomColor()

        if insertionRow == 0:
            firstColor = self.getRowColor(0)
            return firstColor if firstColor else self.generateRandomColor()

        if insertionRow >= rowCount:
            lastColor = self.getRowColor(rowCount - 1)
            return lastColor if lastColor else self.generateRandomColor()

        prevColor = self.getRowColor(insertionRow - 1)
        nextColor = self.getRowColor(insertionRow)

        if prevColor and nextColor:
            return self.calculateIntermediateColor(prevColor, nextColor)
        if prevColor:
            return prevColor
        if nextColor:
            return nextColor

        return self.generateRandomColor()

    def getSmartSizeForNewRow(self, insertionRow):
        """Determines intelligent size for new row based on position and existing sizes."""
        rowCount = self.tableView.rowCount()

        if rowCount == 0:
            return self.getDefaultSize()

        if rowCount == 1:
            existingSize = self.getRowSize(0)
            return existingSize if existingSize is not None else self.getDefaultSize()

        if insertionRow == 0:
            firstSize = self.getRowSize(0)
            return firstSize if firstSize is not None else self.getDefaultSize()

        if insertionRow >= rowCount:
            lastSize = self.getRowSize(rowCount - 1)
            return lastSize if lastSize is not None else self.getDefaultSize()

        prevSize = self.getRowSize(insertionRow - 1)
        nextSize = self.getRowSize(insertionRow)

        if prevSize is not None and nextSize is not None:
            return (prevSize + nextSize) / 2.0
        if prevSize is not None:
            return prevSize
        if nextSize is not None:
            return nextSize

        return self.getDefaultSize()

    def smoothEdgeSizeAfterInsertion(self, insertedRow):
        """Applies edge size smoothing after insertion when there are 3+ classes."""
        rowCount = self.tableView.rowCount()

        if rowCount < 3:
            return

        if insertedRow == 0:
            self.smoothFirstRowSizeInsertion(rowCount)
        elif insertedRow == rowCount - 1:
            self.smoothLastRowSizeInsertion(rowCount)

    def smoothFirstRowSizeInsertion(self, rowCount):
        """Interpolate old first (now second) between new first and last."""
        newFirstSize = self.getRowSize(0)
        lastSize = self.getRowSize(rowCount - 1)

        if newFirstSize is not None and lastSize is not None:
            interpolatedSize = (newFirstSize + lastSize) / 2.0
            self.setRowSize(1, interpolatedSize)

    def smoothLastRowSizeInsertion(self, rowCount):
        """Interpolate old last (now second-to-last) between first and new last."""
        firstSize = self.getRowSize(0)
        newLastSize = self.getRowSize(rowCount - 1)

        if firstSize is not None and newLastSize is not None:
            interpolatedSize = (firstSize + newLastSize) / 2.0
            self.setRowSize(rowCount - 2, interpolatedSize)

    def getSelectedRows(self):
        return [idx.row() for idx in self.tableView.selectionModel().selectedRows()]

    def hasOtherValuesCategory(self):
        for row in range(self.tableView.rowCount()):
            widget = self.tableView.cellWidget(row, 4)
            if isinstance(widget, QLineEdit) and widget.text() in [
                self.tr("Other Values"),
                "Other Values",
            ]:
                return True
        return False

    def ensureOtherValuesCategory(self):
        if self.hasOtherValuesCategory():
            return

        row = self.tableView.rowCount()
        self.tableView.insertRow(row)

        symbol = self.createClassSymbol(self.generateRandomColor())

        self.setRowWidgets(
            row,
            symbol,
            True,
            self.tr("Other Values"),
            self.tr("Other Values"),
            self.getGeometryHint(),
            isReadOnlyValue=True,
        )

        self.updateClassCount()
        self.markLegendEdited()

    def removeOtherValuesRows(self):
        for row in reversed(range(self.tableView.rowCount())):
            widget = self.tableView.cellWidget(row, 4)
            if isinstance(widget, QLineEdit) and widget.text() in [
                self.tr("Other Values"),
                "Other Values",
            ]:
                self.tableView.removeRow(row)

    def getCurrentLayerUnitAbbr(self):
        if not self.currentLayer or not self.utils:
            return ""

        layerIdent = self.currentLayer.customProperty("qgisred_identifier")
        for prefix, element in (("qgisred_node_", "Node"), ("qgisred_link_", "Link")):
            if (layerIdent or "").startswith(prefix):
                variable = self.getResultStyleVariable(element)
                return resultVariableUnit(element, variable) if variable else ""
        field = resolve_layer_id(layerIdent) if layerIdent else None
        if field:
            return self.fieldUtils.getUnitAbbreviation(*field)
        return ""

    # ============================================================
    # DIALOG LIFECYCLE
    # ============================================================

    def acceptAndClose(self):
        if self.isClosing:
            return
        self.applyLegend()
        self.isClosing = True
        self.closeResult = QDialog.DialogCode.Accepted
        self.close()

    def cancelAndClose(self):
        if self.isClosing or not self.confirmExit():
            return
        self.isClosing = True
        self.close()

    def reject(self):
        # Esc and the window close button ask the same as Cancel. close() (guarded
        # by isClosing) makes sure closeEvent cleanup runs instead of just hiding.
        if not self.isClosing:
            if not self.confirmExit():
                return
            self.isClosing = True
            self.close()
        self.done(self.closeResult)

    def onProjectCleared(self):
        self.isClosing = True
        self.close()

    def confirmExit(self):
        """Asks what to do with the changes applied so far; True when the dialog may close."""
        if not self.hasAppliedChanges:
            return self.confirmDiscardEdits()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.tr("Close legend editor"))
        box.setText(self.appliedChangesQuestion())
        keepButton = box.addButton(self.tr("Keep"), QMessageBox.ButtonRole.AcceptRole)
        revertButton = box.addButton(self.tr("Revert all"), QMessageBox.ButtonRole.DestructiveRole)
        backButton = box.addButton(self.tr("Back"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keepButton)
        box.setEscapeButton(backButton)
        box.exec()
        if box.clickedButton() == revertButton:
            self.revertAllSnapshots()
        return box.clickedButton() != backButton

    def appliedChangesQuestion(self):
        names = [
            layer.name() for layer in map(QgsProject.instance().mapLayer, sorted(self.appliedLayerIds)) if layer
        ]
        if len(names) == 1:
            question = self.tr("Keep the changes applied to %1?").replace("%1", names[0])
        else:
            question = self.tr("Keep the changes applied to %1 layers?").replace("%1", str(len(names)))
        if self.hasUnappliedEdits:
            question += "\n" + self.tr("The changes not applied yet will be lost either way.")
        return question

    def revertAllSnapshots(self):
        """Every layer shown here goes back to the legend it had when first selected."""
        for layerId, snapshot in self.initialRenderers.items():
            layer = QgsProject.instance().mapLayer(layerId)
            if snapshot is not None and layer is not None:
                layer.setRenderer(snapshot.clone())
                # The labels follow the colours put back, not the ones they were last applied with
                self._syncDemandBuilderLabelColors(layer.renderer(), layer)
                layer.triggerRepaint()

    def revertToOriginalStyle(self):
        if not self.currentLayer or not self.confirmDiscardEdits():
            return
        snapshot = self.initialRenderers.get(self.currentLayer.id())
        if snapshot is None:
            return
        self.currentLayer.setRenderer(snapshot.clone())
        self._syncDemandBuilderLabelColors(self.currentLayer.renderer())
        self.showAppliedLayerStyle()

    def eventFilter(self, obj, event):
        if obj == self and event.type() == QEvent.Type.MouseButtonPress:
            clickPos = event.pos()
            tableGeometry = self.tableView.geometry()
            if not tableGeometry.contains(clickPos):
                self.tableView.clearSelection()

        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        if not self.isClosing:
            # The window X goes through the same question as Cancel and Esc
            self.reject()
            if not self.isClosing:
                event.ignore()
                return
        self.disconnectLayerTreeSignal()
        self.disconnectProjectLayerSignals()
        self.cleanupParentReference()
        super().closeEvent(event)

    def disconnectLayerTreeSignal(self):
        if self.layerTreeViewConnection and iface and iface.layerTreeView():
            with suppress(Exception):
                iface.layerTreeView().currentLayerChanged.disconnect(self.onQgisLayerSelectionChanged)

    def cleanupParentReference(self):
        if self.parentPlugin and hasattr(self.parentPlugin, "legendsDialog"):
            self.parentPlugin.legendsDialog = None
