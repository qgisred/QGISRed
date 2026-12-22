# -*- coding: utf-8 -*-
from contextlib import suppress
from itertools import zip_longest
from xml.etree import ElementTree  # nosec B405 — parses the plugin's own local .qml styles only, no external input
import base64
import filecmp
import math
import os
import json
import random
import re
import shutil
import sqlite3
import zlib

from qgis.PyQt.QtCore import QCoreApplication, QTimer
from ...compat import PAINTER_ANTIALIASING, PAL_PROPERTY_COLOR, WKB_POLYGON_GEOMETRY
from ...compat import RENDER_UNIT_MILLIMETERS, RENDER_UNIT_PIXELS, RENDER_UNIT_POINTS
from ...compat import SL_PROP_SIZE, SL_PROP_STROKE_WIDTH, SL_PROP_WIDTH, STYLE_ENTITY_COLORRAMP
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsVectorLayer, QgsSymbol, Qgis,
    QgsLineSymbol, QgsSimpleLineSymbolLayer, QgsSimpleMarkerSymbolLayer,
    QgsRendererCategory, QgsCategorizedSymbolRenderer, QgsVectorLayerCache, NULL,
    QgsGraduatedSymbolRenderer, QgsRuleBasedRenderer, QgsRenderContext, QgsSingleSymbolRenderer,
    QgsMapLayerLegend, QgsMessageLog, QgsStyle, QgsExpression, QgsProject,
    QgsProperty, QgsSettings,
    QgsVectorLayerSimpleLabeling,
    QgsClassificationPrettyBreaks, QgsClassificationEqualInterval, QgsClassificationQuantile,
    QgsClassificationJenks, QgsClassificationStandardDeviation,
)
from qgis.gui import QgsAttributeTableFilterModel, QgsAttributeTableModel, QgsAttributeTableView
from qgis.utils import iface as _iface

from .qgisred_auxiliary_layers import parseLayerPath, ISOLATED_CONNECTIONS_STYLE_NAME
from .qgisred_auxiliary_ids import applyAutomaticIds
from .qgisred_base_demand_fields import resolveBaseDemandField
from .qgisred_color_utils import deltaE, complementaryColor
from .qgisred_field_utils import QGISRedFieldUtils
from .qgisred_project_utils import QGISRedProjectUtils
from .qgisred_legend_rule_utils import scaleNumericLiterals, parseCategoricalRuleFilter, OPEN_RANGE_BOUND
from .qgisred_valve_types import getValveTypeName, getValveTypeAbbreviation, VALVE_TYPE_LONG_NAMES
from .qgisred_meter_types import getMeterTypeName, METER_TYPE_LABELS
from .qgisred_source_types import getSourceTypeName, SOURCE_TYPE_LABELS


_OTHER_VALUES_SOURCE = "Other Values"
_UNKNOWN_SOURCE = "Unknown"
_LINK_STATUS_CLASSES = ("Open", "Active", "Closed")
# The results dock already owns these three words, for its Status histogram
_LINK_STATUS_CONTEXT = "QGISRedResultsDock"
_shippedTranslators = None


def allLanguageTexts(context, source):
    """`source` as every language the plugin ships spells it, the source text included.

    A saved project keeps the text of the language it was last used in, and can only be
    recognised by comparing against every translation, not just the active one."""
    global _shippedTranslators
    if _shippedTranslators is None:
        from qgis.PyQt.QtCore import QTranslator

        _shippedTranslators = []
        i18nDir = os.path.join(_plugin_root(), "i18n")
        for fileName in os.listdir(i18nDir) if os.path.isdir(i18nDir) else ():
            translator = QTranslator()
            if fileName.endswith(".qm") and translator.load(os.path.join(i18nDir, fileName)):
                _shippedTranslators.append(translator)
    texts = {source}
    for translator in _shippedTranslators:
        translated = translator.translate(context, source)
        if isinstance(translated, str) and translated:
            texts.add(translated)
    return texts


def otherValuesTexts():
    return allLanguageTexts("QGISRedLegendsDialog", _OTHER_VALUES_SOURCE)


def _plugin_root():
    """Returns the plugin root directory (two levels up from tools/utils/).

    realpath matters here: dev checkouts import this module through a `QGISRed ->
    git_repo` symlink (see tests/conftest.py) so `import QGISRed...` matches a real
    install, and __file__ preserves that symlinked path rather than resolving it.
    """
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


STYLE_DATABASE_NAME = "qgisred_symbology_style.db"
STYLE_LIBRARY_DEFAULT = "default"
STYLE_LIBRARY_OWNER = "owner"
STYLE_LIBRARY_SETTING = "QGISRed/Legends/styleLibrary"
CONNECTIVITY_STYLE_NAME = "ConnectLinks"

STYLE_VERSION_PROPERTY = "qgisred_style_version"
STYLE_VERSION_MISSING = "0.0.0"

# Per-family minimum version below which a saved project/global .qml is discarded as if
# it didn't exist (setStyle/setSavedStyle/resolveStylePath fall through to the next step
# instead). Keyed the same way those methods normalize a family name: lowercase, no
# underscores. Add an entry only when a release actually breaks that family's saved
# files -- see INTERNALS.md §13.
# 0.19.4: the marker line of these families sits on the central point of the line and averaged
# the angle over 4 mm, which makes QGIS draw a whole network of short pipes in 15-25 s when
# zoomed out; the shipped files now say 0.
_FORCED_STYLE_RESET = {
    family: "0.19.4" for family in (
        "pipes", "pumps", "valves", "isolatedsegmentslinks",
        "linkage", "linkchemical", "linkchlorine", "linkflow", "linkfricfactor",
        "linkheadlosssi", "linkheadlossus", "linknone", "linkreactrate", "linkstatus",
        "linktrace", "linkunithdloss", "linkvelocitysi", "linkvelocityus",
    )
}

# First release that restyles an opened .qgz only for the families of _FORCED_STYLE_RESET
# newer than the version the project was saved with. A project saved before it still gets
# every Inputs layer restyled whenever the version changes (see familiesToRestyle).
SELECTIVE_RESTYLE_FROM_VERSION = "0.19.0"

# The layers the network checks write, one per element type ({Net}_{Element}_Issues). Each
# ships a legend by the severity of its issues: the same three classes whatever the element.
ISSUE_LAYER_IDENTIFIERS = tuple(
    "qgisred_%s_issues" % element for element in (
        "junctions", "tanks", "reservoirs", "pipes", "valves", "pumps",
        "isolationvalves", "serviceconnections", "meters",
    )
)
ISSUE_CLASS_FIELD = "ErrorType"
ISSUE_CLASS_VALUES = ("Error", "Warning", "Info")

# Kinds of color ramps and palettes, spelled like the tags scripts/build_style_db.py gives
# them in the style database. A ramp is told apart by its number of colors; a palette by
# how its colors reach the classes: Span spreads them over the classes keeping the
# first and the last, Sequential hands them out in the order they are declared, Labeled
# gives each class the color labeled with its value.
RAMP_KIND_TWO_COLORS = "2 colors Ramps"
RAMP_KIND_THREE_COLORS = "3 colors Ramps"
RAMP_KIND_MORE_COLORS = "> 3 colors Ramps"
PALETTE_KIND_SPAN = "Span Palettes"
PALETTE_KIND_SEQUENTIAL = "Sequential Palettes"
PALETTE_KIND_LABELED = "Labeled Palettes"
RAMP_KINDS = (RAMP_KIND_TWO_COLORS, RAMP_KIND_THREE_COLORS, RAMP_KIND_MORE_COLORS)
PALETTE_KINDS = (PALETTE_KIND_SPAN, PALETTE_KIND_SEQUENTIAL, PALETTE_KIND_LABELED)

# Demand Builder themes: classes come from the data, coloured in order from the default
# Sequential palette; sectors are classified by their id, the other themes by Category.
DEMAND_BUILDER_CLASS_FIELD = "Category"
DEMAND_BUILDER_SECTOR_CLASS_FIELDS = ("SectorID", "Category")
DEMAND_BUILDER_UNCATEGORIZED = "Uncategorized"
DEMAND_SECTOR_FRONTIER_STATUS_FIELD = 'upper(trim("Status"))'
DEMAND_BUILDER_PALETTE_NAME = "QGISRed Qualitative 10"
# Demand sectors without demand (Z) are drawn in this colour; no other sector takes one close to it
Z_SECTOR_COLOR = "#e8451e"
Z_SECTOR_MIN_DELTA_E = 25
Z_SECTOR_CLASS = re.compile(r"^Z\d+$")
# Themes classified by Category give one category the same colour in all of them
DEMAND_BUILDER_SHARED_COLOR_IDENTIFIERS = (
    "qgisred_demandbuilder_consumptionpoints", "qgisred_demandbuilder_demandlinks",
)
DEMAND_BUILDER_FALLBACK_COLORS = (
    "#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#ff7f00", "#a65628", "#f781bf", "#999999", "#66c2a5", "#ffd92f",
)
# Layers whose classes follow their data while they are edited, by layer id
_DEMAND_BUILDER_WATCHED_LAYERS = set()
_DEMAND_BUILDER_PENDING_REFRESH = set()
_DEMAND_BUILDER_PENDING_PRUNE = set()

# Root ids stamped on the two halves of a split tank/reservoir icon
# (see defaults/layerStyles/icons/*_frame.svg and *_water.svg) -- see _isFrameSvgLayer.
FRAME_SVG_MARKER = 'id="qgisred_frame"'
WATER_SVG_MARKER = 'id="qgisred_water"'
FRAME_DARKEN_FACTOR = 160
FRAME_BLEND_DELTA_E = 2
_backgroundWatched = False

_MAPTIP_ELEMENT_WORDS = (
    "Isolation Valve", "Service Connection", "Multiple Demand", "Junction", "Reservoir", "Tank", "Pipe", "Pump",
    "Source", "Valve",
)
_LEGACY_DEMAND_MAPTIP_WORD = "Mult_Demand"
# Demands used to tip their base demand; now they tip their id like every other input layer.
_LEGACY_DEMAND_MAPTIP_VALUE = (
    "[% coalesce(attribute($currentfeature,'BaseDem'), attribute($currentfeature,'BaseValue')) %] ..."
)
_DEMAND_MAPTIP_ID = "[% coalesce(attribute($currentfeature,'DemandID'), attribute($currentfeature,'Id')) %]"

_METER_TYPE_EXPR = "coalesce(attribute($currentfeature,'MeterType'),attribute($currentfeature,'Type'))"
_VALVE_TYPE_EXPR = "coalesce(attribute($currentfeature,'ValveType'), attribute($currentfeature,'Type'))"
_SOURCE_TYPE_EXPR = "coalesce(attribute($currentfeature,'SourceType'), attribute($currentfeature,'Type'))"
_VALVE_LABEL_TYPE_EXPR = "coalesce(attribute($currentfeature,'ValveType'),attribute($currentfeature,'Type'))"
# The valve label as Valves.qml.bak ships it, and as styles saved before the type codes were translated carry it.
_VALVE_LABEL_EXPR = ("concat(" + _VALVE_LABEL_TYPE_EXPR
                     + ",' ',coalesce(attribute($currentfeature,'ValveID'),attribute($currentfeature,'Id')))")
_LEGACY_VALVE_LABEL_EXPR = "concat(\"Type\",' ',\"Id\")"


def create_combined_cursor(icon, iface=None, icon_size=24):
    """Create a cursor with a slender arrow and a custom icon at the bottom-right.

    icon: str resource path, QPixmap, or QCursor (returned as-is).
    iface: optional QGIS iface, used for devicePixelRatioF (falls back to 1.0).
    icon_size: size in logical pixels for the overlaid icon (default 24).
    """
    from qgis.PyQt.QtGui import QCursor, QPixmap, QPainter, QPainterPath, QPen, QColor
    from qgis.PyQt.QtCore import Qt

    if isinstance(icon, QCursor):
        return icon

    ratio = 1.0
    if iface is not None:
        with suppress(Exception):
            ratio = iface.mainWindow().devicePixelRatioF()

    canvas_size = max(32, 12 + icon_size)
    pixmap = QPixmap(int(canvas_size * ratio), int(canvas_size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(PAINTER_ANTIALIASING, True)

    path = QPainterPath()
    path.moveTo(0, 0)
    path.lineTo(0, 15)
    path.lineTo(4, 11)
    path.lineTo(6, 16)
    path.lineTo(8, 15)
    path.lineTo(6, 10.5)
    path.lineTo(11, 11)
    path.closeSubpath()

    painter.setPen(QPen(QColor(Qt.GlobalColor.black), 0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
    painter.setBrush(Qt.GlobalColor.white)
    painter.drawPath(path)

    icon_pixmap = icon if isinstance(icon, QPixmap) else QPixmap(icon)
    if not icon_pixmap.isNull():
        scaled = icon_pixmap.scaled(
            int(icon_size * ratio), int(icon_size * ratio),
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        scaled.setDevicePixelRatio(ratio)
        offset = 11 if icon_size > 20 else 13
        painter.drawPixmap(offset, offset, scaled)

    painter.end()
    return QCursor(pixmap, 0, 0)


# Sentinel label used to identify the hidden NULL/else rule across calls.
_NULL_RULE_LABEL = "__qgisred_null__"
_NUMBER_PATTERN = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
UNIT_SEPARATOR = "  "
_NUMBER_TOKEN = re.compile(r"^-?\d+(?:[.,]\d+)?$")
# The Age value of a map tip and the unit written after it, if any
_AGE_MAPTIP_VALUE = re.compile(r'(\[%\s*"Age"\s*%\])[ \t]*[^\s<\[]*')
_FORMAT_NUMBER_TRIMS_ZEROS = []


def _formatNumberTrimsZeros():
    """format_number takes trim_trailing_zeroes in recent QGIS versions only."""
    if not _FORMAT_NUMBER_TRIMS_ZEROS:
        trims = False
        with suppress(Exception):
            expression = QgsExpression("format_number(1, 2, trim_trailing_zeroes:=true)")
            result = expression.evaluate()
            trims = expression.hasParserError() is False and expression.hasEvalError() is False and result == "1"
        _FORMAT_NUMBER_TRIMS_ZEROS.append(trims)
    return _FORMAT_NUMBER_TRIMS_ZEROS[0]


class _NullHiddenLegend(QgsMapLayerLegend):
    """Vector legend wrapper that hides the NULL/else rule from the legend panel."""

    def __init__(self, layer):
        super().__init__()
        self._layer = layer
        # Delegate to a default legend; keep the reference so it is not GC'd.
        self._default = QgsMapLayerLegend.defaultVectorLegend(layer)
        # The legend panel listens to this object, not to the one being wrapped, and only
        # the wrapped one hears about renderer changes. Without the relay the panel keeps
        # showing the classes of the previous style until something installs a new legend
        # — which is why the map updated on Apply but the legend did not.
        with suppress(Exception):
            self._default.itemsChanged.connect(self.itemsChanged)

    def createLayerTreeModelLegendNodes(self, nodeLayer):
        from qgis.PyQt import sip
        nodes = self._default.createLayerTreeModelLegendNodes(nodeLayer)
        result = [n for n in nodes if _NULL_RULE_LABEL not in str(n.data(0))]  # 0 == Qt.DisplayRole
        for n in result:
            sip.transferto(n, None)
        return result


def _makeSymbolGray(symbol):
    if not symbol:
        return
    for i in range(symbol.symbolLayerCount()):
        sl = symbol.symbolLayer(i)
        with suppress(Exception):
            sl.setColor(QColor(192, 192, 192))
            if hasattr(sl, "setStrokeColor"):
                sl.setStrokeColor(QColor(160, 160, 160))
        if hasattr(sl, "subSymbol") and sl.subSymbol():
            _makeSymbolGray(sl.subSymbol())


class QGISRedStylingUtils:
    defaultSvgPathText = "defaultSvgPath"

    def __init__(self, directory="", networkName="", iface=None):
        self.iface = iface
        self.ProjectDirectory = directory
        self.NetworkName = networkName

    def tr(self, message):
        return QCoreApplication.translate("QGISRedStylingUtils", message)

    def _getQGISRedFolder(self):
        from .qgisred_filesystem_utils import QGISRedFileSystemUtils
        return QGISRedFileSystemUtils(self.ProjectDirectory, self.NetworkName, self.iface).getQGISRedFolder()

    def projectStyleFileNames(self, qmlFile, variant=""):
        """File names to probe in the project's layerStyles folder, best match first.

        A project style belongs to one network, so it is stored prefixed with the network
        name (``Net_Pipes.qml``) — that is what the legend editor writes. The bare name is
        still accepted afterwards, both for styles saved before the prefix existed and for
        folders shared by hand between networks.
        """
        qmlFile = self.variantStyleFileName(qmlFile, variant)
        if self.NetworkName:
            return [self.NetworkName + "_" + qmlFile, qmlFile]
        return [qmlFile]

    @staticmethod
    def variantStyleFileName(fileName, variant):
        # Trees and Demand Builder themes share one identifier per kind, so a project
        # style carries the layer's own name.
        if not variant:
            return fileName
        stem, extension = os.path.splitext(fileName)
        return stem + "_" + variant + extension

    @staticmethod
    def findStyleFile(folder, fileNames):
        """Path of the first of `fileNames` present in `folder`, matched in lowercase.

        The same style is spelled differently depending on who asks: openLayer passes
        "pipes", the legend editor writes "Pipes.qml" and the shipped defaults are
        capitalised. Comparing in lowercase resolves all of them the same way instead of
        relying on the file system being case-insensitive.
        Returns None when none of them exists.
        """
        try:
            entries = {entry.lower(): entry for entry in os.listdir(folder)}
        except OSError:
            return None
        for fileName in fileNames:
            entry = entries.get(fileName.lower())
            if entry is not None:
                return os.path.join(folder, entry)
        return None

    @staticmethod
    def _readStyleVersion(qmlPath):
        """The qgisred_style_version stamped on a .qml, or STYLE_VERSION_MISSING.

        Reads the raw XML instead of loading the file onto a layer: loadNamedStyle is
        mocked out in tests (see tests/conftest.py) and doing a full layer load for every
        candidate on every setStyle call would be wasteful outside tests too.
        """
        try:
            root = ElementTree.parse(qmlPath).getroot()  # nosec B314 — local style file, not external input
        except (ElementTree.ParseError, OSError):
            return STYLE_VERSION_MISSING
        customProperties = root.find("customproperties")
        if customProperties is None:
            return STYLE_VERSION_MISSING
        for option in customProperties.iter("Option"):
            if option.get("name") == STYLE_VERSION_PROPERTY:
                return option.get("value") or STYLE_VERSION_MISSING
        return STYLE_VERSION_MISSING

    @staticmethod
    def _parseVersionTuple(versionString):
        parts = []
        for segment in (versionString or "").split("."):
            digits = "".join(character for character in segment if character.isdigit())
            parts.append(int(digits) if digits else 0)
        return tuple(parts)

    @staticmethod
    def _compareVersions(a, b):
        """-1, 0 or 1, comparing numerically so "0.9" < "0.10" and "0.21" == "0.21.0"."""
        tupleA = QGISRedStylingUtils._parseVersionTuple(a)
        tupleB = QGISRedStylingUtils._parseVersionTuple(b)
        for partA, partB in zip_longest(tupleA, tupleB, fillvalue=0):
            if partA != partB:
                return -1 if partA < partB else 1
        return 0

    @classmethod
    def familiesToRestyle(cls, savedVersion):
        """Families whose layers an opened .qgz must restyle, or None for all of them.

        None for a project saved before SELECTIVE_RESTYLE_FROM_VERSION (or with no version
        at all): it has always been restyled whole when the plugin version changed. From
        then on only the families a later release forced a reset of are restyled, so the
        look a user gave the rest inside the .qgz survives an update.
        """
        if cls._compareVersions(savedVersion, SELECTIVE_RESTYLE_FROM_VERSION) < 0:
            return None
        return {family for family, floor in _FORCED_STYLE_RESET.items()
                if cls._compareVersions(savedVersion, floor) < 0}

    @classmethod
    def _isForcedObsolete(cls, qmlPath, floor):
        """True when `floor` is set and the style at qmlPath is stamped older than it."""
        if floor is None:
            return False
        return cls._compareVersions(cls._readStyleVersion(qmlPath), floor) < 0

    def stampStyleVersion(self, layer):
        """Record the current plugin version on `layer`, for the forced-reset check above."""
        from .qgisred_filesystem_utils import QGISRedFileSystemUtils
        version = QGISRedFileSystemUtils().getPluginVersion()
        if version:
            layer.setCustomProperty(STYLE_VERSION_PROPERTY, version)

    def _loadStyleFile(self, layer, qmlPath, field, keepLabelVisibility=False):
        layer.loadNamedStyle(qmlPath)
        # The strategy replay hides the labels too, so the file's choice is put back after it
        labelsShown = keepLabelVisibility and layer.labelsEnabled()
        self.applyStrategyFromLayer(layer, field)
        self.refreshFrameColors(layer)
        layer.setLabelsEnabled(labelsShown)
        self.convertRendererSizesToMillimeters(layer)
        self.translateRendererLabels(layer)
        self.translateMapTip(layer)
        self.translateValveTypeLabel(layer)

    def setStyle(self, layer, name, field=None, variant="", keepLabelVisibility=False):
        """Load the QML style called `name` on `layer`.

        field: column (or expression) the legend must classify, when the caller knows it.
        It overrides the field recorded inside the style's legend strategy — see
        applyLegendStrategy.
        variant: narrows the project style to one layer among several sharing `name`
        (a tree's or a Demand Builder theme's name); global and default styles stay
        common to all of them.
        keepLabelVisibility: show the labels as the file says instead of hiding them.
        """
        if name == "":
            return
        name = name.replace("_", "") if name else ""
        forcedFloor = _FORCED_STYLE_RESET.get(name.lower())

        # 1- project style (network-prefixed first, see projectStyleFileNames)
        projectStylePath = os.path.join(self.ProjectDirectory, "layerStyles")
        qmlPath = self.findStyleFile(projectStylePath, self.projectStyleFileNames(name + ".qml", variant))
        if qmlPath and not self._isForcedObsolete(qmlPath, forcedFloor):
            self._loadStyleFile(layer, qmlPath, field, keepLabelVisibility)
            return

        # 2- global style (shared by every network, so never prefixed)
        stylePath = os.path.join(self._getQGISRedFolder(), "layerStyles")
        qmlPath = self.findStyleFile(stylePath, [name + ".qml"])
        if qmlPath and not self._isForcedObsolete(qmlPath, forcedFloor):
            self._loadStyleFile(layer, qmlPath, field, keepLabelVisibility)
            return

        # 3- default style
        defaultStylePath = os.path.join(_plugin_root(), "defaults", "layerStyles")
        defaultName = name + ".qml.bak"
        qmlPath = self.findStyleFile(defaultStylePath, [defaultName])
        qmlPath = qmlPath or os.path.join(defaultStylePath, defaultName)
        self._loadStyleFile(layer, qmlPath, field, keepLabelVisibility)

    def setSavedStyle(self, layer, name, field=None):
        """Load the project or global style for `name` if there is one. True when applied.

        Unlike setStyle it does not fall through to the styles shipped with the plugin: it
        answers whether the user saved one of their own. That is what lets the families
        whose look is computed rather than shipped — demand sectors and their random
        colours — keep generating it while still honouring a saved style.
        """
        if not name:
            return False
        name = name.replace("_", "")
        forcedFloor = _FORCED_STYLE_RESET.get(name.lower())
        candidates = (
            (os.path.join(self.ProjectDirectory, "layerStyles"), self.projectStyleFileNames(name + ".qml")),
            (os.path.join(self._getQGISRedFolder(), "layerStyles"), [name + ".qml"]),
        )
        for folder, fileNames in candidates:
            qmlPath = self.findStyleFile(folder, fileNames)
            if qmlPath and not self._isForcedObsolete(qmlPath, forcedFloor):
                self._loadStyleFile(layer, qmlPath, field)
                return True
        return False

    def resolveStylePath(self, qmlFile):
        forcedFloor = _FORCED_STYLE_RESET.get(os.path.splitext(qmlFile)[0].lower())
        projectFolder = os.path.join(self.ProjectDirectory, "layerStyles")
        projectPath = self.findStyleFile(projectFolder, self.projectStyleFileNames(qmlFile))
        if projectPath and not self._isForcedObsolete(projectPath, forcedFloor):
            return projectPath
        globalPath = self.findStyleFile(os.path.join(self._getQGISRedFolder(), "layerStyles"), [qmlFile])
        if globalPath and not self._isForcedObsolete(globalPath, forcedFloor):
            return globalPath
        return os.path.join(_plugin_root(), "defaults", "layerStyles", qmlFile + ".bak")

    def applyStrategyFromLayer(self, layer, field=None):
        rawStrategy = layer.customProperty("qgisred_legend_strategy")
        if not rawStrategy:
            return
        try:
            strategy = json.loads(rawStrategy)
            self.applyLegendStrategy(layer, strategy, field)
        except Exception as ex:
            QgsMessageLog.logMessage(
                self.tr("Failed to apply legend strategy for layer %1: %2")
                    .replace("%1", layer.name()).replace("%2", str(ex)),
                "QGISRed",
                Qgis.MessageLevel.Warning,
            )

    @staticmethod
    def isFieldReference(text):
        """True when `text` names a column, False when it is an expression like abs(Flow).

        Graduated renderers classify expressions just as well as columns, so an
        expression must not be rejected as a missing field.
        """
        with suppress(Exception):
            return QgsExpression(text).isField()
        return "(" not in text

    def applyLegendStrategy(self, layer, strategy, field=None):
        """Apply a stored legend strategy to `layer`.

        field: what the caller wants classified. It takes precedence over the field
        recorded in the strategy, because the caller knows the current state and the
        strategy only knows the state at the time the style was saved. The results dock
        relies on this: in Average mode links display Flow_Unsig / Flow_Sig while the
        style was saved classifying Flow, a column that stays NULL in that mode -
        classifying it produces a renderer with no classes and an empty legend.
        """
        if not isinstance(strategy, dict):
            return
        schema = strategy.get("schema")
        if schema not in ("qgisred.legendStrategy.v1", "qgisred.legendStrategy.v2"):
            QgsMessageLog.logMessage(
                self.tr("Unsupported legend strategy schema: %1")
                    .replace("%1", str(schema)),
                "QGISRed",
                Qgis.MessageLevel.Warning,
            )
            return

        field = field or strategy.get("field")
        if not field:
            return
        fieldIndex = layer.fields().indexFromName(field)
        if fieldIndex == -1 and self.isFieldReference(field):
            QgsMessageLog.logMessage(
                self.tr("Legend strategy field '%1' not found on layer '%2'")
                    .replace("%1", field).replace("%2", layer.name()),
                "QGISRed",
                Qgis.MessageLevel.Warning,
            )
            return

        parts = self.resolveStrategyParts(strategy)
        if not parts:
            return

        mode = strategy.get("mode")

        if "allClasses" in parts and mode == "categorized":
            self.applyAllClassesSnapshot(layer, field, strategy.get("allClasses") or {})

        if "allValues" in parts and mode == "categorized" and fieldIndex != -1:
            self.addMissingCategories(layer, field, fieldIndex)

        if "intervals" in parts and mode == "graduated":
            self.applyGraduatedClassification(layer, field, self.resolveIntervalsBlock(strategy))

        if "colors" in parts:
            colorsBlock = self.resolveColorsBlock(strategy)
            if mode == "categorized":
                if "allClasses" in parts:
                    # Classes are pinned by the snapshot: recolor them in place
                    # instead of rebuilding the renderer from the data.
                    self.applyCategorizedColorsInPlace(layer, colorsBlock)
                elif fieldIndex != -1:
                    # The rebuild reads unique values through the field index, so it
                    # only applies to real columns (fieldIndex == -1 means an expression here).
                    self.applyCategorizedColors(layer, field, fieldIndex, colorsBlock,
                                                descending=strategy.get("classOrder") == "descending")
            elif mode == "graduated":
                intervals = self.resolveIntervalsBlock(strategy)
                leadingClasses = bool(intervals.get("negativeClass")) + bool(intervals.get("zeroClass"))
                self.applyGraduatedColors(layer, colorsBlock, leadingClasses)

        if "sizes" in parts:
            self.applySizesStrategy(layer, strategy.get("sizes") or {})

        layer.triggerRepaint()
        layer.setLabelsEnabled(False)

    def resolveStrategyParts(self, strategy):
        parts = strategy.get("parts")
        if isinstance(parts, list):
            return parts
        mode = strategy.get("mode")
        if mode == "graduated":
            return ["intervals", "colors"]
        if mode == "categorized":
            return ["colors"]
        return []

    def resolveIntervalsBlock(self, strategy):
        block = strategy.get("intervals")
        if isinstance(block, dict):
            return block
        legacy = strategy.get("graduated") or {}
        return {
            "classificationMode": legacy.get("classificationMode"),
            "classes": legacy.get("classes"),
        }

    def resolveColorsBlock(self, strategy):
        block = strategy.get("colors")
        if isinstance(block, dict):
            return block
        legacy = strategy.get("graduated") or strategy.get("categorized") or {}
        source = legacy.get("colorSource")
        if not source and legacy.get("rampName"):
            source = "ramp"
        return {
            "source": source,
            "rampName": legacy.get("rampName"),
            "invertRamp": legacy.get("invertRamp", False),
        }

    def applyGraduatedClassification(self, layer, field, intervalsBlock):
        classificationMode = intervalsBlock.get("classificationMode")
        classes = int(intervalsBlock.get("classes") or 5)

        classificationMethod = self.graduatedClassificationMethod(classificationMode)
        if classificationMethod is None:
            QgsMessageLog.logMessage(
                self.tr("Unsupported classification mode: %1")
                    .replace("%1", str(classificationMode)),
                "QGISRed",
                Qgis.MessageLevel.Warning,
            )
            return

        leading = self.cloneLeadingClasses(
            layer, intervalsBlock.get("negativeClass"), intervalsBlock.get("zeroClass"))
        templateSymbol = self.cloneRendererTemplateSymbol(layer, len(leading))
        renderer = QgsGraduatedSymbolRenderer(intervalsBlock.get("sampleField") or field)
        renderer.setSourceSymbol(templateSymbol.clone())
        renderer.setSourceColorRamp(self.cloneRendererRamp(layer))
        renderer.setClassificationMethod(classificationMethod)
        renderer.updateClasses(layer, classes)
        renderer.setClassAttribute(field)
        if len(renderer.ranges()) < 2:
            # Every value is the same: one class covering it, as the thematic maps do.
            # Some QGIS versions return no class here and others a made-up one.
            renderer.deleteAllClasses()
            renderer.addClassLowerUpper(-OPEN_RANGE_BOUND, OPEN_RANGE_BOUND)
            renderer.updateRangeSymbol(0, templateSymbol.clone())
            renderer.updateRangeLabel(0, self.singleValueLabel(layer, field))
        self.openOuterRanges(renderer, firstLower=0 if leading else None)
        self.prependLeadingClasses(renderer, leading)
        layer.setRenderer(renderer)

    @staticmethod
    def isNegativeClass(classRange):
        return classRange.upperValue() < 0

    @staticmethod
    def isZeroClass(classRange):
        return classRange.lowerValue() == 0 and classRange.upperValue() == 0

    def cloneLeadingClasses(self, layer, negative, zero):
        """(symbol, lower, upper, label) of the fixed classes the loaded style states in front.

        The class below zero and the class of the exact zeros are not computed from the data:
        the replay keeps them as the style file draws them.
        """
        renderer = layer.renderer()
        if not isinstance(renderer, QgsGraduatedSymbolRenderer) or len(renderer.ranges()) < 2:
            return []
        wanted = []
        if negative:
            wanted.append(self.isNegativeClass)
        if zero:
            wanted.append(self.isZeroClass)
        leading = []
        for classRange, matches in zip(renderer.ranges(), wanted):
            if not matches(classRange):
                return []
            leading.append((classRange.symbol().clone(), classRange.lowerValue(),
                            classRange.upperValue(), classRange.label()))
        return leading

    @staticmethod
    def prependLeadingClasses(renderer, leading):
        """Put the fixed classes (below zero, exact zeros) in front of the computed ones."""
        if not leading:
            return
        if leading[0][2] < 0:
            renderer.updateRangeLowerValue(0, leading[0][2])
        for symbol, lower, upper, label in reversed(leading):
            renderer.addClassLowerUpper(lower, upper)
            lastIndex = len(renderer.ranges()) - 1
            renderer.updateRangeSymbol(lastIndex, symbol)
            renderer.updateRangeLabel(lastIndex, label)
            renderer.moveClass(lastIndex, 0)

    def singleValueLabel(self, layer, field):
        fieldIndex = layer.fields().indexFromName(field)
        value = layer.minimumValue(fieldIndex) if fieldIndex >= 0 else None
        return self.formatBreak(value, 3) if isinstance(value, (int, float)) else str(field)

    @staticmethod
    def openOuterRanges(renderer, firstLower=None):
        """Open the first and last classes and label them all as the legend editor does.

        The breaks come from the data on screen, so a later value beyond them must still
        fall in the first or last class rather than vanish into the grey "no value" rule.
        firstLower: bound the first class starts at when another class sits below it.
        """
        ranges = renderer.ranges()
        if len(ranges) < 2:
            return
        lastIndex = len(ranges) - 1
        breaks = [classRange.upperValue() for classRange in ranges[:-1]]
        labels = QGISRedStylingUtils.rangeLabels(breaks, firstLower)
        renderer.updateRangeLowerValue(0, -OPEN_RANGE_BOUND)
        renderer.updateRangeUpperValue(lastIndex, OPEN_RANGE_BOUND)
        for index, label in enumerate(labels):
            renderer.updateRangeLabel(index, label)

    @staticmethod
    def rangeLabels(breaks, firstLower=None):
        """Legend texts for the classes between `breaks`: "< b1", "b1 < b2", ..., "> bn".

        With `firstLower` the first class is closed too: "b0 < b1".
        """
        precision = QGISRedStylingUtils.breakPrecision(breaks)
        texts = [QGISRedStylingUtils.formatBreak(value, precision) for value in breaks]
        if not texts:
            return []
        if firstLower is None:
            labels = ["< " + texts[0]]
        else:
            labels = [QGISRedStylingUtils.formatBreak(firstLower, precision) + " < " + texts[0]]
        labels += [lower + " < " + upper for lower, upper in zip(texts, texts[1:])]
        labels.append("> " + texts[-1])
        return labels

    @staticmethod
    def withUnit(label, unit):
        """`label` ending in `unit`, replacing any unit it already ends in; unchanged if it has no number."""
        head, separator, tail = label.rpartition(" ")
        head = head.rstrip()
        if separator and head[-1:].isdigit() and not _NUMBER_TOKEN.match(tail):
            label = head
        if not unit or not label[-1:].isdigit():
            return label
        return label + UNIT_SEPARATOR + unit

    @staticmethod
    def labelClassesWithUnit(layer, unit):
        """Write `unit` after the numbers of every class label of a graduated or rule-based legend."""
        renderer = layer.renderer()
        if isinstance(renderer, QgsGraduatedSymbolRenderer):
            for index, classRange in enumerate(renderer.ranges()):
                renderer.updateRangeLabel(index, QGISRedStylingUtils.withUnit(classRange.label(), unit))
        elif isinstance(renderer, QgsRuleBasedRenderer):
            for rule in renderer.rootRule().children():
                if _NULL_RULE_LABEL not in rule.label():
                    rule.setLabel(QGISRedStylingUtils.withUnit(rule.label(), unit))

    @staticmethod
    def labelAgesWithUnit(layer):
        """Pipe ages read in years in the user's language (yrs, años, ans, anos): classes and map tip."""
        unit = QGISRedFieldUtils.ageUnit()
        renderer = layer.renderer()
        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            # The thematic map switched to one class per age
            for index, category in enumerate(renderer.categories()):
                renderer.updateCategoryLabel(index, QGISRedStylingUtils.withUnit(category.label(), unit))
        else:
            QGISRedStylingUtils.labelClassesWithUnit(layer, unit)
        mapTip = layer.mapTipTemplate()
        if mapTip:
            layer.setMapTipTemplate(_AGE_MAPTIP_VALUE.sub(lambda match: match.group(1) + " " + unit, mapTip))

    @staticmethod
    def breakPrecision(breaks):
        """Three decimals, or as many more as it takes to tell every break apart."""
        for decimals in range(3, 10):
            texts = [QGISRedStylingUtils.formatBreak(value, decimals) for value in breaks]
            if len(set(texts)) == len(texts):
                return decimals
        return 9

    @staticmethod
    def formatBreak(value, precision):
        text = ("%." + str(precision) + "f") % float(value)
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text

    def cloneRendererTemplateSymbol(self, layer, index=0):
        renderer = layer.renderer()
        if renderer is not None:
            with suppress(Exception):
                context = QgsRenderContext()
                symbols = renderer.symbols(context)
                if symbols:
                    return symbols[min(index, len(symbols) - 1)].clone()
                # A legend shipped without classes still says how they are drawn
                sourceSymbol = renderer.sourceSymbol()
                if sourceSymbol is not None:
                    return sourceSymbol.clone()
        return QgsSymbol.defaultSymbol(layer.geometryType())

    def cloneRendererRamp(self, layer):
        renderer = layer.renderer()
        if isinstance(renderer, QgsGraduatedSymbolRenderer):
            ramp = renderer.sourceColorRamp()
            if ramp:
                return ramp.clone()
        return QgsStyle.defaultStyle().colorRamp("Spectral")

    def applyAllClassesSnapshot(self, layer, field, allClassesBlock):
        # loadNamedStyle already restores the exact classes with full symbology; only rebuild as a fallback.
        renderer = layer.renderer()
        if isinstance(renderer, QgsCategorizedSymbolRenderer) and renderer.classAttribute() == field:
            return
        classes = allClassesBlock.get("classes")
        if not isinstance(classes, list):
            return
        templateSymbol = self.cloneRendererTemplateSymbol(layer)
        geometryType = layer.geometryType()
        categories = []
        for classInfo in classes:
            symbol = templateSymbol.clone()
            color = QColor(classInfo.get("color"))
            if color.isValid():
                self._setSymbolColor(symbol, color)
            size = classInfo.get("size")
            if size is not None:
                if geometryType == 1:
                    symbol.setWidth(float(size))
                elif geometryType == 0:
                    symbol.setSize(float(size))
            rawValue = classInfo.get("value")
            value = NULL if rawValue is None else rawValue
            label = classInfo.get("label") or str(rawValue)
            category = QgsRendererCategory(value, symbol, label)
            renderState = classInfo.get("render")
            if renderState is not None:
                category.setRenderState(bool(renderState))
            categories.append(category)
        if categories:
            layer.setRenderer(QgsCategorizedSymbolRenderer(field, categories))

    def applyCategorizedColors(self, layer, field, fieldIndex, colorsBlock, descending=False):
        source = colorsBlock.get("source") or "random"
        rampName = colorsBlock.get("rampName")
        invertRamp = colorsBlock.get("invertRamp", False)

        uniqueValues = sorted(
            layer.dataProvider().uniqueValues(fieldIndex),
            key=lambda value: ("" if value == NULL else str(value)),
            reverse=descending,
        )
        nonNullValues = [value for value in uniqueValues if value != NULL]
        nullValues = [value for value in uniqueValues if value == NULL]

        ramp = None
        if source == "ramp" and rampName:
            ramp = self.findColorRamp(rampName)
            if ramp is None:
                QgsMessageLog.logMessage(
                    self.tr("Color ramp '%1' not found; falling back to random colors")
                        .replace("%1", rampName),
                    "QGISRed",
                    Qgis.MessageLevel.Warning,
                )

        templateSymbol = self.cloneRendererTemplateSymbol(layer)
        categories = []
        valueCount = max(len(nonNullValues), 1)
        kind = self.findColorRampKind(rampName) if ramp is not None else None
        for index, value in enumerate(nonNullValues):
            symbol = templateSymbol.clone()
            color = self.resolveCategoryColor(value, index, valueCount, ramp, invertRamp, kind)
            self._setSymbolColor(symbol, color)
            categories.append(QgsRendererCategory(value, symbol, self._translateCategoryLabel(value, field)))

        if nullValues:
            symbol = templateSymbol.clone()
            self._setSymbolColor(symbol, QColor.fromRgb(192, 192, 192))
            categories.append(QgsRendererCategory(nullValues[0], symbol, "#NA"))

        layer.setRenderer(QgsCategorizedSymbolRenderer(field, categories))

    def addMissingCategories(self, layer, field, fieldIndex):
        """A class for every value of `field` the legend does not list yet, coloured the way
        the legend editor colours a class it adds; the saved classes keep their look."""
        renderer = layer.renderer()
        if not isinstance(renderer, QgsCategorizedSymbolRenderer):
            return
        knownValues = {category.value() for category in renderer.categories()}
        uniqueValues = sorted(
            layer.dataProvider().uniqueValues(fieldIndex),
            key=lambda value: ("" if value == NULL else str(value)),
        )
        newValues = [value for value in uniqueValues if value not in knownValues]
        if not newValues:
            return

        templateSymbol = self.cloneRendererTemplateSymbol(layer)
        categories = list(renderer.categories())
        for value in newValues:
            symbol = templateSymbol.clone()
            if value == NULL:
                self._setSymbolColor(symbol, QColor.fromRgb(192, 192, 192))
                categories.append(QgsRendererCategory(value, symbol, "#NA"))
                continue
            self._setSymbolColor(symbol, self.resolveCategoryColor(value, 0, 1, None, False))
            categories.append(QgsRendererCategory(value, symbol, self._translateCategoryLabel(value, field)))
        layer.setRenderer(self._rebuildCategorizedRenderer(renderer, categories))

    def applyCategorizedColorsInPlace(self, layer, colorsBlock):
        """Recolor the existing categories without rebuilding the renderer.

        Used when the classes are pinned by an allClasses snapshot: values,
        labels, order and render states must survive, only colors change. NULL
        categories keep the grey #NA convention and the '' catch-all keeps its
        saved color; ramp positions are computed over the real categories only.
        """
        renderer = layer.renderer()
        if not isinstance(renderer, QgsCategorizedSymbolRenderer):
            return

        source = colorsBlock.get("source") or "random"
        rampName = colorsBlock.get("rampName")
        invertRamp = colorsBlock.get("invertRamp", False)

        ramp = None
        if source == "ramp" and rampName:
            ramp = self.findColorRamp(rampName)
            if ramp is None:
                QgsMessageLog.logMessage(
                    self.tr("Color ramp '%1' not found; falling back to random colors")
                        .replace("%1", rampName),
                    "QGISRed",
                    Qgis.MessageLevel.Warning,
                )

        categories = renderer.categories()
        realIndexes = [
            index for index, category in enumerate(categories)
            if category.value() != NULL and category.value() != ""
        ]
        realCount = max(len(realIndexes), 1)
        kind = self.findColorRampKind(rampName) if ramp is not None else None
        for position, index in enumerate(realIndexes):
            category = categories[index]
            symbol = category.symbol().clone()
            color = self.resolveCategoryColor(category.value(), position, realCount, ramp, invertRamp, kind)
            self._setSymbolColor(symbol, color)
            renderer.updateCategorySymbol(index, symbol)
        for index, category in enumerate(categories):
            if category.value() == NULL:
                symbol = category.symbol().clone()
                self._setSymbolColor(symbol, QColor.fromRgb(192, 192, 192))
                renderer.updateCategorySymbol(index, symbol)

    def applyGraduatedColors(self, layer, colorsBlock, leadingClasses=0):
        """Colour the classes from the ramp; the leading fixed classes (below zero, exact zeros) keep their own."""
        renderer = layer.renderer()
        if not isinstance(renderer, QgsGraduatedSymbolRenderer):
            return
        rampName = colorsBlock.get("rampName")
        invertRamp = colorsBlock.get("invertRamp", False)
        if not rampName:
            return
        ramp = self.findColorRamp(rampName)
        if ramp is None:
            QgsMessageLog.logMessage(
                self.tr("Color ramp '%1' not found; colors strategy skipped")
                    .replace("%1", str(rampName)),
                "QGISRed",
                Qgis.MessageLevel.Warning,
            )
            return

        kind = self.findColorRampKind(rampName)
        if kind == PALETTE_KIND_LABELED:
            # Labeled palettes match a value to a discrete category; a graduated legend has
            # numeric ranges instead, which never match, so interpolate the palette by position.
            kind = PALETTE_KIND_SPAN
        ranges = renderer.ranges()
        firstIndex = 0
        for classRange in ranges[:leadingClasses]:
            if not (self.isNegativeClass(classRange) or self.isZeroClass(classRange)):
                break
            firstIndex += 1
        if firstIndex >= len(ranges):
            firstIndex = 0
        rangeCount = max(len(ranges) - firstIndex, 1)
        for index in range(firstIndex, len(ranges)):
            color = self.rampClassColor(
                ramp, kind, ranges[index].label(), index - firstIndex, rangeCount, invertRamp)
            if color is None:
                continue
            symbol = ranges[index].symbol().clone()
            self._setSymbolColor(symbol, color)
            renderer.updateRangeSymbol(index, symbol)

    def applySizesStrategy(self, layer, sizesBlock):
        renderer = layer.renderer()
        sizeMode = sizesBlock.get("mode") or "Manual"
        if sizeMode == "Manual":
            return

        if isinstance(renderer, QgsGraduatedSymbolRenderer):
            ranges = renderer.ranges()
            sizes = self.computeSizesForCount(len(ranges), sizesBlock)
            for index in range(len(ranges)):
                symbol = ranges[index].symbol().clone()
                self.applySizeToSymbol(layer, symbol, sizes[index])
                renderer.updateRangeSymbol(index, symbol)
        elif isinstance(renderer, QgsCategorizedSymbolRenderer):
            categories = renderer.categories()
            sizes = self.computeSizesForCount(len(categories), sizesBlock)
            for index in range(len(categories)):
                symbol = categories[index].symbol().clone()
                self.applySizeToSymbol(layer, symbol, sizes[index])
                renderer.updateCategorySymbol(index, symbol)

    def computeSizesForCount(self, count, sizesBlock):
        if count <= 0:
            return []
        mode = sizesBlock.get("mode") or "Manual"
        if mode == "Equal":
            return [float(sizesBlock.get("value") or 0.0)] * count

        minSize = float(sizesBlock.get("min") or 0.0)
        maxSize = float(sizesBlock.get("max") or 0.0)
        invert = bool(sizesBlock.get("invert"))

        tValues = [i / max(1, count - 1) for i in range(count)]
        if invert:
            tValues.reverse()

        sizes = []
        for t in tValues:
            if mode == "Linear":
                sizes.append(minSize + t * (maxSize - minSize))
            elif mode == "Quadratic":
                sizes.append(minSize + (t * t) * (maxSize - minSize))
            elif mode == "Exponential":
                if count > 1:
                    factor = (math.exp(t) - 1) / (math.exp(1) - 1)
                    sizes.append(minSize + factor * (maxSize - minSize))
                else:
                    sizes.append(minSize)
            else:
                # "Proportional to Value" needs per-feature averages — fall back to Linear.
                sizes.append(minSize + t * (maxSize - minSize))
        return sizes

    def applySizeToSymbol(self, layer, symbol, size):
        if layer.geometryType() == 1:
            symbol.setWidth(size)
        else:
            symbol.setSize(size)

    # Screen pixels at the 96 dpi the old styles were drawn for, and typographic points.
    UNIT_TO_MILLIMETERS = {RENDER_UNIT_PIXELS: 25.4 / 96, RENDER_UNIT_POINTS: 25.4 / 72}

    # value getter, value setter, unit getter, unit setter, data-defined sizes in that unit
    SIZE_UNIT_ACCESSORS = (
        ("width", "setWidth", "widthUnit", "setWidthUnit", (SL_PROP_STROKE_WIDTH, SL_PROP_WIDTH)),
        ("size", "setSize", "sizeUnit", "setSizeUnit", (SL_PROP_SIZE,)),
        ("strokeWidth", "setStrokeWidth", "strokeWidthUnit", "setStrokeWidthUnit", (SL_PROP_STROKE_WIDTH,)),
        ("offset", "setOffset", "offsetUnit", "setOffsetUnit", ()),
    )

    @classmethod
    def convertSymbolSizesToMillimeters(cls, symbol):
        """Rewrite the pixel and point sizes of `symbol` in millimetres, keeping its look.

        Returns the factor of the first size converted, or None when nothing had to change.
        """
        appliedFactor = None
        for symbolLayer in symbol.symbolLayers():
            subSymbol = symbolLayer.subSymbol()
            for accessor in cls.SIZE_UNIT_ACCESSORS:
                # A marker line reports its marker's size as its width: the sub symbol owns it.
                if subSymbol is not None and accessor[0] == "width":
                    continue
                factor = cls._convertSizeToMillimeters(symbolLayer, accessor)
                appliedFactor = appliedFactor or factor
            if subSymbol is not None:
                factor = cls.convertSymbolSizesToMillimeters(subSymbol)
                appliedFactor = appliedFactor or factor
        return appliedFactor

    @classmethod
    def _convertSizeToMillimeters(cls, symbolLayer, accessor):
        getter, setter, unitGetter, unitSetter, propertyKeys = accessor
        if not hasattr(symbolLayer, unitGetter):
            return None
        factor = cls.UNIT_TO_MILLIMETERS.get(getattr(symbolLayer, unitGetter)())
        if factor is None:
            return None
        value = getattr(symbolLayer, getter)()
        # Marker offsets are points (x, y), every other size is a plain number.
        converted = round(value * factor, 3) if isinstance(value, (int, float)) else value * factor
        getattr(symbolLayer, setter)(converted)
        getattr(symbolLayer, unitSetter)(RENDER_UNIT_MILLIMETERS)
        for propertyKey in propertyKeys:
            cls._scaleDataDefinedSize(symbolLayer, propertyKey, factor)
        return factor

    @staticmethod
    def _scaleDataDefinedSize(symbolLayer, propertyKey, factor):
        sizeProperty = symbolLayer.dataDefinedProperties().property(propertyKey)
        if sizeProperty and sizeProperty.isActive() and sizeProperty.expressionString():
            scaledExpression = scaleNumericLiterals(sizeProperty.expressionString(), factor)
            symbolLayer.setDataDefinedProperty(propertyKey, QgsProperty.fromExpression(scaledExpression))

    def convertRendererSizesToMillimeters(self, layer):
        """Bring a style saved in pixels or points to millimetres. True when the layer changed."""
        renderer = layer.renderer()
        if renderer is None:
            return False
        # The live symbols are owned by the layer: convert a copy and hand it back whole.
        converted = renderer.clone()
        symbols = list(converted.symbols(QgsRenderContext()))
        sourceSymbol = converted.sourceSymbol() if hasattr(converted, "sourceSymbol") else None
        if sourceSymbol is not None:
            symbols.append(sourceSymbol)
        appliedFactor = None
        for symbol in symbols:
            factor = self.convertSymbolSizesToMillimeters(symbol)
            appliedFactor = appliedFactor or factor
        if appliedFactor is None:
            return False
        layer.setRenderer(converted)
        self._convertStrategySizesToMillimeters(layer, appliedFactor)
        return True

    def _convertStrategySizesToMillimeters(self, layer, factor):
        # A strategy saved before sizes were in millimetres carries no unit: scale it once.
        rawStrategy = layer.customProperty("qgisred_legend_strategy")
        if not rawStrategy:
            return
        strategy = json.loads(rawStrategy)
        sizesBlock = strategy.get("sizes")
        if not isinstance(sizesBlock, dict) or sizesBlock.get("unit"):
            return
        for key in ("value", "min", "max"):
            sizesBlock[key] = round(float(sizesBlock.get(key) or 0.0) * factor, 3)
        sizesBlock["unit"] = "MM"
        layer.setCustomProperty("qgisred_legend_strategy", json.dumps(strategy))

    @staticmethod
    def _svgLayerContent(symbolLayer):
        """SVG text of an SvgMarker layer, embedded ("base64:...") or read from its file; "" otherwise.

        Duck-typed on path() (only SvgMarker/RasterMarker layers have it) rather than
        isinstance(), since the class is a MagicMock stand-in under the mocked test environment.
        """
        getPath = getattr(symbolLayer, "path", None)
        if not callable(getPath):
            return ""
        try:
            path = getPath() or ""
            if path.startswith("base64:"):
                return base64.b64decode(path[len("base64:"):]).decode("utf-8", "ignore")
            with open(path, "r", encoding="utf-8") as svgFile:
                return svgFile.read()
        except Exception:
            return ""

    @classmethod
    def _isFrameSvgLayer(cls, symbolLayer):
        """True for the "frame" half of a split tank/reservoir results icon.

        Tank/reservoir results icons are two stacked SvgMarker layers (water + frame,
        see defaults/layerStyles/icons/*Results_*.svg) so the frame can render a darker
        shade of the same colour instead of flattening the whole icon to one flat blob.
        The frame SVG is identified by a stamped root id, read back either from an
        embedded base64 style ("base64:...") or from a plain file path.
        """
        return FRAME_SVG_MARKER in cls._svgLayerContent(symbolLayer)

    @classmethod
    def isWaterSvgLayer(cls, symbolLayer):
        """True for the "water" half of a split tank/reservoir icon, the one the Legend Editor colours."""
        return WATER_SVG_MARKER in cls._svgLayerContent(symbolLayer)

    @staticmethod
    def _canvasBackground():
        with suppress(Exception):
            return _iface.mapCanvas().canvasColor()
        return None

    @classmethod
    def frameColorFor(cls, fill):
        """Frame colour of a tank/reservoir icon filled with `fill`: a darker shade of it,
        or the complement of the map background when that shade would blend into it."""
        shade = fill.darker(FRAME_DARKEN_FACTOR)
        background = cls._canvasBackground()
        if background is not None and deltaE(shade, background) < FRAME_BLEND_DELTA_E:
            return complementaryColor(background)
        return shade

    @classmethod
    def _setSymbolColor(cls, symbol, color):
        """Colour every layer of `symbol` with `color`, except tank/reservoir frame
        layers, which get their own shade so the icon keeps its silhouette instead of
        turning into a single flat-coloured blob (see _isFrameSvgLayer, frameColorFor)."""
        for index in range(symbol.symbolLayerCount()):
            symbolLayer = symbol.symbolLayer(index)
            target = cls.frameColorFor(color) if cls._isFrameSvgLayer(symbolLayer) else color
            with suppress(Exception):
                symbolLayer.setColor(target)

    @classmethod
    def _refreshSymbolFrames(cls, symbol):
        """Re-derive the frame colour from the water colour; True when the symbol has a frame."""
        water = next((symbol.symbolLayer(index) for index in range(symbol.symbolLayerCount())
                      if cls.isWaterSvgLayer(symbol.symbolLayer(index))), None)
        if water is None:
            return False
        frameColor = cls.frameColorFor(water.color())
        for index in range(symbol.symbolLayerCount()):
            if cls._isFrameSvgLayer(symbol.symbolLayer(index)):
                symbol.symbolLayer(index).setColor(frameColor)
        return True

    @classmethod
    def watchCanvasBackground(cls):
        """Keep every frame in step with the map background, however it gets changed
        (Appearance panel, project properties): a frame is only right for the background it was derived from."""
        global _backgroundWatched
        if _backgroundWatched:
            return
        with suppress(Exception):
            _iface.mapCanvas().canvasColorChanged.connect(cls._refreshAllFrames)
            _backgroundWatched = True

    @classmethod
    def _refreshAllFrames(cls, *_):
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsVectorLayer):
                cls.refreshFrameColors(layer)

    @classmethod
    def refreshFrameColors(cls, layer):
        """Recompute the frames of a results layer's tank/reservoir icons, class by class.

        Needed on top of _setSymbolColor because the classes a style ships (the white
        negative one among them) and the map background are not known when they are coloured.
        """
        cls.watchCanvasBackground()
        renderer = layer.renderer()
        with suppress(Exception):
            if isinstance(renderer, QgsGraduatedSymbolRenderer):
                for index, classRange in enumerate(renderer.ranges()):
                    symbol = classRange.symbol().clone()
                    if cls._refreshSymbolFrames(symbol):
                        renderer.updateRangeSymbol(index, symbol)
            elif isinstance(renderer, QgsRuleBasedRenderer):
                # Result layers end up here: applyNullStyle wraps the graduated renderer in rules.
                for rule in renderer.rootRule().children():
                    if rule.symbol() is not None:
                        cls._refreshSymbolFrames(rule.symbol())
            elif isinstance(renderer, QgsCategorizedSymbolRenderer):
                for index, category in enumerate(renderer.categories()):
                    symbol = category.symbol().clone()
                    if cls._refreshSymbolFrames(symbol):
                        renderer.updateCategorySymbol(index, symbol)
            layer.triggerRepaint()

    def resolveCategoryColor(self, value, index, valueCount, ramp, invertRamp, kind=None):
        if ramp is not None:
            color = self.rampClassColor(ramp, kind, value, index, valueCount, invertRamp)
            if color is not None:
                return color
        # crc32, not hash(): str hashes are salted per process, and the color
        # must stay the same for a given value across QGIS restarts.
        seed = zlib.crc32(str(value).encode("utf-8"))
        seededRandom = random.Random(seed)  # nosec B311 — cosmetic category color, not security-sensitive
        return QColor.fromRgb(
            seededRandom.randint(0, 255),
            seededRandom.randint(0, 255),
            seededRandom.randint(0, 255),
        )

    def rampClassColor(self, ramp, kind, value, index, classCount, invertRamp):
        """Color of one class out of a ramp or a palette, following its kind.

        None when a Labeled palette has no color for `value`. Inverting hands the same
        colors out in the opposite order, which a Labeled palette has no use for.
        """
        if kind == PALETTE_KIND_LABELED:
            namedColors = ramp.fetchColors()
            match = self.labeledPaletteIndex([label for _, label in namedColors], value)
            return None if match is None else QColor(namedColors[match][0])
        if invertRamp:
            index = classCount - 1 - index
        if kind == PALETTE_KIND_SEQUENTIAL:
            colors = ramp.colors()
            return None if not colors else QColor(colors[index % len(colors)])
        if kind == PALETTE_KIND_SPAN:
            colors = ramp.colors()
            if not colors:
                return None
            return self.paletteColorAt(colors, self.spanPalettePosition(len(colors), classCount, index))
        return ramp.color(0.0 if classCount <= 1 else index / float(classCount - 1))

    @staticmethod
    def spanPalettePosition(colorCount, classCount, index):
        """Where a class falls along a Span palette; first and last colors are always taken.

        With no more classes than colors it lands on a real color of the palette; with more
        classes than colors it falls between two of them, to be blended.
        """
        if classCount <= 1 or colorCount <= 1:
            return 0.0
        position = index * (colorCount - 1) / float(classCount - 1)
        if classCount <= colorCount:
            return float(math.floor(position + 0.5))
        return min(position, float(colorCount - 1))

    @staticmethod
    def paletteColorAt(colors, position):
        lower = int(math.floor(position))
        share = position - lower
        if share < 1e-9 or lower + 1 >= len(colors):
            return QColor(colors[lower])
        first, second = colors[lower], colors[lower + 1]
        return QColor(
            int(round(first.red() + (second.red() - first.red()) * share)),
            int(round(first.green() + (second.green() - first.green()) * share)),
            int(round(first.blue() + (second.blue() - first.blue()) * share)),
        )

    @staticmethod
    def labeledPaletteIndex(labels, value):
        """Index of the palette color labeled with `value`, or None.

        A label lists every spelling of its value separated by commas ("CI, FG, FF"); case
        does not matter, and a missing value goes by the label NULL.
        """
        wanted = "null" if value is None or value == NULL or str(value).strip() in ("", "#NA") else str(value)
        wanted = wanted.strip().lower()
        for index, label in enumerate(labels):
            if wanted in [alias.strip().lower() for alias in label.split(",")]:
                return index
        return None

    @staticmethod
    def colorRampKind(style, rampName):
        """Kind of a ramp or palette of `style`: counted for a ramp, read from its tags for a palette."""
        ramp = style.colorRamp(rampName)
        if ramp is None:
            return None
        if hasattr(ramp, "stops"):
            colorCount = len(ramp.stops()) + 2
            if colorCount == 2:
                return RAMP_KIND_TWO_COLORS
            return RAMP_KIND_THREE_COLORS if colorCount == 3 else RAMP_KIND_MORE_COLORS
        tags = style.tagsOfSymbol(STYLE_ENTITY_COLORRAMP, rampName)
        return next((kind for kind in PALETTE_KINDS if kind in tags), PALETTE_KIND_SPAN)

    def isolatedStatusClassNames(self):
        """Legend text of each class of the Isolated Segments links and nodes, by its value."""
        return {
            "NOW CLOSED": self.tr("Now closed"),
            "TO CLOSE": self.tr("To close"),
            "TO OPEN": self.tr("To open"),
            "ISOLATED": self.tr("Isolated"),
            "TO RECOVER": self.tr("To recover"),
            "INCIDENCE": self.tr("Incidence point"),
        }

    def isolatedDemandClassNames(self):
        """Legend text of each class of the Isolated Segments isolated demands, by its element type."""
        return {
            "JUNCTION": self.tr("Junctions"),
            "CONNECTION": self.tr("Service Connections"),
        }

    def issueClassNames(self):
        """Legend text of each class of the issue layers, by the severity the check wrote."""
        return {
            "Error": self.tr("Errors"),
            "Warning": self.tr("Warnings"),
            "Info": self.tr("Information"),
        }

    @staticmethod
    def isIsolatedStatusAttribute(classAttribute):
        """Whether a legend classifies by the expression of the Isolated Segments styles, which
        sends the elements with no other status to the class of the isolated ones."""
        return "'ISOLATED'" in (classAttribute or "")

    def _translateCategoryLabel(self, value, field=None):
        if isinstance(value, str):
            if value == DEMAND_BUILDER_UNCATEGORIZED:
                return self.tr("Uncategorized")
            if value == "ClosedLinks":
                return self.tr("Closed links")
            if self.isIsolatedStatusAttribute(field) and value in self.isolatedStatusClassNames():
                return self.isolatedStatusClassNames()[value]
            sectorLabel = self._demandSectorClassLabel(value, field)
            if sectorLabel:
                return sectorLabel
            if field == "ElemType" and value in self.isolatedDemandClassNames():
                return self.isolatedDemandClassNames()[value]
            if field == ISSUE_CLASS_FIELD and value in self.issueClassNames():
                return self.issueClassNames()[value]
            if field in ("Type", "ValveType"):
                return getValveTypeName(value)
            if field == "ArcType":
                if value == "Branch":
                    return self.tr("Branches")
                if value == "Chord":
                    return self.tr("Chords")
        return str(value)

    def _demandSectorClassLabel(self, value, field):
        if field == DEMAND_SECTOR_FRONTIER_STATUS_FIELD:
            return {"OPEN": self.tr("Open"), "CLOSED": self.tr("Closed"),
                    "IGNORE": self.tr("Ignored")}.get(value)
        if field and '"SectorID"' in field:
            return {"Undeclared": self.tr("Undeclared"), "FRONTIER": self.tr("Frontier")}.get(value)
        return None

    def translateRendererLabels(self, layer):
        renderer = layer.renderer()
        if renderer is None:
            return

        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            # Only translate the special values; custom labels and per-class
            # visibility must survive (pinned allClasses snapshots rely on it).
            categories = []
            classAttribute = renderer.classAttribute()
            for category in renderer.categories():
                translated = self._translateCategoryLabel(category.value(), classAttribute)
                label = translated if translated != str(category.value()) else category.label()
                value = category.value()
                if value == "" or str(value) in otherValuesTexts():
                    value = ""
                    label = QCoreApplication.translate("QGISRedLegendsDialog", _OTHER_VALUES_SOURCE)
                rebuilt = QgsRendererCategory(value, category.symbol().clone(), label)
                rebuilt.setRenderState(category.renderState())
                categories.append(rebuilt)
            layer.setRenderer(self._rebuildCategorizedRenderer(renderer, categories))

        elif isinstance(renderer, QgsRuleBasedRenderer):
            labelsBefore = [rule.label() for rule in renderer.rootRule().descendants()]
            self._translateRuleLabels(renderer.rootRule())
            if labelsBefore != [rule.label() for rule in renderer.rootRule().descendants()]:
                # Rules are edited in place, which the legend does not hear about
                layer.setRenderer(renderer.clone())

    def translateMapTip(self, layer):
        """Localize the map tip the loaded style shipped with: both the fixed
        element-type word some styles hardcode (Junction, Tank...) and the
        per-feature type code others pull straight off an attribute (Meters'
        MeterType, Valves' ValveType, Sources' SourceType), which QGIS would
        otherwise render as the raw English/abbreviated value stored in the
        shapefile.
        """
        self._updateLegacyMapTip(layer)
        self._translateMapTipLeadingWord(layer)
        self._translateMapTipTypeCode(
            layer, _METER_TYPE_EXPR,
            {code: getMeterTypeName(code) for code in METER_TYPE_LABELS},
        )
        self._translateMapTipTypeCode(
            layer, _VALVE_TYPE_EXPR,
            # The abbreviation, not the long name: same choice as the Element Explorer's
            # narrow, read-only Type column (qgisred_element_explorer_dock.py) -- the map
            # tip has just as little room, and each language has its own official siglas.
            {code: getValveTypeAbbreviation(code) for code in VALVE_TYPE_LONG_NAMES},
        )
        self._translateMapTipTypeCode(
            layer, _SOURCE_TYPE_EXPR,
            {code: getSourceTypeName(code) for code in SOURCE_TYPE_LABELS},
        )

    @staticmethod
    def _updateLegacyMapTip(layer):
        # Styles saved before the map tips were unified: bracketed meter type, Mult_Demand, valve with no name.
        template = layer.mapTipTemplate()
        if not template:
            return
        updated = template
        identifier = layer.customProperty("qgisred_identifier") if hasattr(layer, "customProperty") else None
        if identifier == "qgisred_meters" and '"Type"' in updated:
            updated = updated.replace('"Type"', _METER_TYPE_EXPR)
        if identifier == "qgisred_valves" and '"Type"' in updated:
            updated = updated.replace('"Type"', _VALVE_TYPE_EXPR)
        if _METER_TYPE_EXPR in updated:
            updated = updated.replace("[[%", "[%").replace("%]]", "%]")
        if updated.startswith(_LEGACY_DEMAND_MAPTIP_WORD + " "):
            updated = "Multiple Demand" + updated[len(_LEGACY_DEMAND_MAPTIP_WORD):]
        if updated.endswith(" " + _LEGACY_DEMAND_MAPTIP_VALUE):
            updated = updated[:-len(_LEGACY_DEMAND_MAPTIP_VALUE)] + _DEMAND_MAPTIP_ID
        if updated.startswith("[%") and _VALVE_TYPE_EXPR in updated:
            updated = "Valve " + updated
        if updated != template:
            layer.setMapTipTemplate(updated)

    def _translateMapTipLeadingWord(self, layer):
        template = layer.mapTipTemplate()
        if not template:
            return
        for word in _MAPTIP_ELEMENT_WORDS:
            for spelling in allLanguageTexts("QGISRedStylingUtils", word):
                if template.startswith(spelling + " "):
                    translated = self.tr(word)
                    if translated != spelling:
                        layer.setMapTipTemplate(translated + template[len(spelling):])
                    return

    @staticmethod
    def _translateMapTipTypeCode(layer, codeExpr, labels):
        """Wrap a per-feature type-code expression (e.g. MeterType) in a CASE that
        maps each known code to its translated label, so the map tip shows it
        instead of the raw code. `labels` is already translated -- built once,
        here, from data that does not change per feature -- the CASE itself is
        what QGIS re-evaluates on every hover.
        """
        template = layer.mapTipTemplate()
        if not template or codeExpr not in template:
            return
        layer.setMapTipTemplate(QGISRedStylingUtils._wrapTypeCode(template, codeExpr, labels))

    @staticmethod
    def _wrapTypeCode(text, codeExpr, labels):
        variableStart = "with_variable('qgisred_type', " + codeExpr
        text = re.sub(re.escape(variableStart) + r", CASE .*? ELSE @qgisred_type END\)",
                      lambda _: codeExpr, text, flags=re.DOTALL)
        cases = " ".join(
            "WHEN @qgisred_type = '" + code + "' THEN '" + label.replace("'", "''") + "'"
            for code, label in labels.items()
        )
        return text.replace(codeExpr, variableStart + ", CASE " + cases + " ELSE @qgisred_type END)", 1)

    def translateValveTypeLabel(self, layer):
        labeling = layer.labeling()
        if labeling is None or labeling.type() != "simple":
            return
        settings = labeling.settings()
        if settings.fieldName == _LEGACY_VALVE_LABEL_EXPR:
            settings.fieldName = _VALVE_LABEL_EXPR
        if _VALVE_LABEL_TYPE_EXPR not in settings.fieldName:
            return
        abbreviations = {code: getValveTypeAbbreviation(code) for code in VALVE_TYPE_LONG_NAMES}
        settings.fieldName = self._wrapTypeCode(settings.fieldName, _VALVE_LABEL_TYPE_EXPR, abbreviations)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))

    @staticmethod
    def _rebuildCategorizedRenderer(renderer, categories):
        # The source symbol and ramp are the template for categories added later from data.
        rebuilt = QgsCategorizedSymbolRenderer(renderer.classAttribute(), categories)
        if renderer.sourceSymbol() is not None:
            rebuilt.setSourceSymbol(renderer.sourceSymbol().clone())
        if renderer.sourceColorRamp() is not None:
            rebuilt.setSourceColorRamp(renderer.sourceColorRamp().clone())
        # Symbol levels decide which class is drawn on top where features overlap
        rebuilt.setUsingSymbolLevels(renderer.usingSymbolLevels())
        return rebuilt

    @staticmethod
    def _linkStatusClass(rule):
        """Open, Active or Closed when the rule is that class of the Status legend and still
        carries its stock name; a name the user typed is not a translation of it and stays."""
        parsed = parseCategoricalRuleFilter(rule.filterExpression())
        if not parsed or parsed[0] != "Status" or parsed[1] not in _LINK_STATUS_CLASSES:
            return None
        if rule.label() not in allLanguageTexts(_LINK_STATUS_CONTEXT, parsed[1]):
            return None
        return parsed[1]

    def _translateRuleLabels(self, rule):
        if rule is None:
            return
        # A saved project keeps the label already translated, so the closed-links rule is
        # told apart by the value it filters on, not by its text.
        linkStatusClass = self._linkStatusClass(rule)
        if "\"SubNet\" = 'ClosedLinks'" in (rule.filterExpression() or ""):
            label = self.tr("Closed links")
        elif linkStatusClass:
            label = QCoreApplication.translate(_LINK_STATUS_CONTEXT, linkStatusClass)
        elif rule.filterExpression() == "ELSE" and rule.label() in allLanguageTexts("QGISRedStylingUtils", _UNKNOWN_SOURCE):
            label = self.tr("Unknown")
        else:
            label = self._translateCategoryLabel(rule.label())
        if label != rule.label():
            rule.setLabel(label)
        for child in rule.children():
            self._translateRuleLabels(child)

    def graduatedClassificationMethod(self, classificationMode):
        mapping = {
            "EqualInterval": QgsClassificationEqualInterval,
            "Quantile": QgsClassificationQuantile,
            "Jenks": QgsClassificationJenks,
            "StdDev": QgsClassificationStandardDeviation,
            "Pretty": QgsClassificationPrettyBreaks,
        }
        method = mapping.get(classificationMode)
        return method() if method is not None else None

    def demandBuilderColorsBlock(self, layer):
        """How the style colours its classes, as the strategy saved with it says."""
        rawStrategy = layer.customProperty("qgisred_legend_strategy") if layer is not None else None
        if not rawStrategy:
            return {}
        with suppress(Exception):
            return self.resolveColorsBlock(json.loads(rawStrategy))
        return {}

    def demandBuilderPaletteName(self, layer=None):
        block = self.demandBuilderColorsBlock(layer)
        if block.get("source") == "random":
            return None
        return block.get("rampName") or DEMAND_BUILDER_PALETTE_NAME

    def demandBuilderClassOrder(self, layer=None):
        """How the saved strategy orders the classes; the shipped look sorts them ascending."""
        rawStrategy = layer.customProperty("qgisred_legend_strategy") if layer is not None else None
        if not rawStrategy:
            return "ascending"
        with suppress(Exception):
            return json.loads(rawStrategy).get("classOrder") or "none"
        return "ascending"

    @staticmethod
    def classValueSortKey(value):
        # Numbers compare as numbers, so sector 2 comes before sector 10
        with suppress(ValueError, TypeError):
            return (0, float(value), "")
        return (1, 0.0, str(value).lower())

    def orderDemandBuilderCategories(self, layer, categories):
        """Uncategorized first, then the classes in the order the strategy asks for."""
        classOrder = self.demandBuilderClassOrder(layer)
        if classOrder not in ("ascending", "descending"):
            return categories

        def isUncategorized(category):
            return str(category.value()) == DEMAND_BUILDER_UNCATEGORIZED

        uncategorized = [category for category in categories if isUncategorized(category)]
        ordered = sorted((category for category in categories if not isUncategorized(category)),
                         key=lambda category: self.classValueSortKey(category.value()),
                         reverse=classOrder == "descending")
        return uncategorized + ordered

    def demandBuilderPaletteColors(self, layer=None):
        """The colours new classes take, in order: the palette the style names, else the
        default Sequential palette of the library."""
        ramp = self.findColorRamp(self.demandBuilderPaletteName(layer) or DEMAND_BUILDER_PALETTE_NAME)
        if ramp is None or not hasattr(ramp, "colors") or not ramp.colors():
            return [QColor(name) for name in DEMAND_BUILDER_FALLBACK_COLORS]
        return [QColor(color) for color in ramp.colors()]

    def demandBuilderRampColors(self, values, ramp, invertRamp, kind=None):
        """The colour of each class when a ramp or palette is applied to a theme, as on load:
        Uncategorized orange, the palette handed out over the other classes only. Points and
        links that declare the same categories then give each one the same colour."""
        categorizedCount = sum(1 for value in values if value != DEMAND_BUILDER_UNCATEGORIZED)
        colors = []
        position = 0
        for value in values:
            if value == DEMAND_BUILDER_UNCATEGORIZED:
                colors.append(QColor("orange"))
                continue
            colors.append(self.resolveCategoryColor(value, position, categorizedCount, ramp, invertRamp, kind))
            position += 1
        return colors

    def _siblingDemandBuilderColor(self, layer, value):
        """The colour another open theme gives the same class, when both colour from one palette.

        Consumption points and demand links of one category then read alike.
        """
        paletteName = self.demandBuilderPaletteName(layer)
        if paletteName is None:
            return None
        with suppress(Exception):
            for sibling in QgsProject.instance().mapLayers().values():
                if sibling is layer or sibling.id() == layer.id():
                    continue
                identifier = sibling.customProperty("qgisred_identifier")
                if identifier not in DEMAND_BUILDER_SHARED_COLOR_IDENTIFIERS:
                    continue
                renderer = sibling.renderer()
                if renderer is None or renderer.type() != "categorizedSymbol":
                    continue
                if self.demandBuilderPaletteName(sibling) != paletteName:
                    continue
                for category in renderer.categories():
                    if str(category.value()) == value and category.symbol() is not None:
                        return QColor(category.symbol().color())
        return None

    def _demandBuilderClassColor(self, layer, value, palette, usedColors):
        shared = self._siblingDemandBuilderColor(layer, value)
        if shared is not None:
            usedColors.append(shared.name())
            return shared
        if self.demandBuilderPaletteName(layer) is None:
            return self.resolveCategoryColor(value, 0, 1, None, False)
        return self._nextPaletteColor(palette, usedColors)

    @staticmethod
    def _nextPaletteColor(palette, usedColors):
        # The first colour no class has yet; once all are taken, the palette starts over
        paletteNames = [color.name() for color in palette]
        unused = [color for color in palette if color.name() not in usedColors]
        takenCount = sum(1 for name in usedColors if name in paletteNames)
        chosen = unused[0] if unused else palette[takenCount % len(palette)]
        usedColors.append(chosen.name())
        return chosen

    @staticmethod
    def demandBuilderClassField(layer):
        """The column a theme is classified by: sectors by their id, the other themes by Category."""
        candidates = DEMAND_BUILDER_SECTOR_CLASS_FIELDS if layer.geometryType() == WKB_POLYGON_GEOMETRY else (
            DEMAND_BUILDER_CLASS_FIELD,)
        fields = layer.fields()
        return next((name for name in candidates if fields.indexFromName(name) != -1), None)

    @staticmethod
    def demandBuilderClassExpression(field):
        column = '"%s"' % field
        if field != DEMAND_BUILDER_CLASS_FIELD:
            column = "to_string(%s)" % column
        return (
            f"CASE WHEN \"{field}\" IS NULL OR trim({column}) = '' "
            f"OR lower(trim({column})) IN ('null', 'undefined') THEN 'Uncategorized' ELSE trim({column}) END"
        )

    @staticmethod
    def _classFieldOfExpression(classAttribute):
        match = re.search(r'"([^"]+)"', classAttribute or "")
        return match.group(1) if match else classAttribute

    def setDemandBuilderStyle(self, layer, sourceName="", baseDemandField=""):
        """Style a Demand Builder auxiliary layer from the QML of its type.

        The themes of one type share the style name; the theme's own name, read from the
        file, narrows the project style to that theme. The QML carries the look as it was
        programmed, a legend by Category: its classes depend on the data, so the loaded
        style is completed here on every open.

        `sourceName` is the file's own name: by the time a layer reaches here its display
        name may already be the translated one, and the isolated-demands connections are
        told apart by their file name. Only the Demand Builder writes those, so the layer
        is locked against edits, as the thematic maps are.

        `baseDemandField` is what the DLL just reported, when it reported anything. It is
        only a hint: the column the point labels end up showing is resolved against the
        layer itself.
        """
        name = sourceName or os.path.basename(layer.source())
        if "IsolatedDemandsServiceConnections" in name:
            self.setStyle(layer, ISOLATED_CONNECTIONS_STYLE_NAME)
            layer.setReadOnly(True)
            layer.triggerRepaint()
            return

        layerType, themeName = parseLayerPath(layer.source(), self.NetworkName)
        if layerType is None:
            return
        self.setStyle(layer, layerType.styleName, variant=themeName, keepLabelVisibility=True)
        self.completeDemandBuilderStyle(layer, layerType.key == "Consumptions", baseDemandField)
        self.watchDemandBuilderCategories(layer, layerType.key == "Consumptions")
        applyAutomaticIds(layer, layerType.key, os.path.dirname(layer.source().split("|")[0]), self.NetworkName)
        layer.triggerRepaint()

    def completeDemandBuilderStyle(self, layer, consumptionPoints, baseDemandField="", removeMissing=False):
        # The classes come from the data and the point label from the layer's own columns
        self.fillDemandBuilderCategories(layer, removeMissing)
        if consumptionPoints:
            self.pointLabelToBaseDemand(layer, baseDemandField)
        else:
            self.sectorLabelToClassField(layer)
        self.matchDemandBuilderLabelColors(layer)

    def watchDemandBuilderCategories(self, layer, consumptionPoints):
        """Features added or reclassified while the theme is edited get their class at once;
        closing the edit also drops the classes no feature belongs to any more."""
        layerId = layer.id()
        if layerId in _DEMAND_BUILDER_WATCHED_LAYERS:
            return
        _DEMAND_BUILDER_WATCHED_LAYERS.add(layerId)
        layer.featureAdded.connect(lambda *args: self._scheduleDemandBuilderRefresh(layer, consumptionPoints))
        layer.attributeValueChanged.connect(
            lambda *args: self._scheduleDemandBuilderRefresh(layer, consumptionPoints))
        layer.editingStopped.connect(
            lambda *args: self._scheduleDemandBuilderRefresh(layer, consumptionPoints, removeMissing=True))
        layer.willBeDeleted.connect(lambda: _DEMAND_BUILDER_WATCHED_LAYERS.discard(layerId))

    def _scheduleDemandBuilderRefresh(self, layer, consumptionPoints, removeMissing=False):
        # One refresh per event-loop turn, however many features a paste or an import brings
        layerId = layer.id()
        if removeMissing:
            _DEMAND_BUILDER_PENDING_PRUNE.add(layerId)
        if layerId in _DEMAND_BUILDER_PENDING_REFRESH:
            return
        _DEMAND_BUILDER_PENDING_REFRESH.add(layerId)

        def refresh():
            _DEMAND_BUILDER_PENDING_REFRESH.discard(layerId)
            pruneClasses = layerId in _DEMAND_BUILDER_PENDING_PRUNE
            _DEMAND_BUILDER_PENDING_PRUNE.discard(layerId)
            if layerId in _DEMAND_BUILDER_WATCHED_LAYERS:
                self.completeDemandBuilderStyle(layer, consumptionPoints, removeMissing=pruneClasses)
                layer.triggerRepaint()

        QTimer.singleShot(0, refresh)

    @staticmethod
    def normalizeDemandCategory(rawValue):
        text = "" if rawValue is None else str(rawValue).strip()
        if text == "" or text.lower() in ("null", "undefined"):
            return DEMAND_BUILDER_UNCATEGORIZED
        return text

    def _demandBuilderRendererOn(self, renderer, field):
        """The renderer as a legend by `field`: a single symbol (a style saved by an older
        editor) becomes its template, a legend on another column moves to this one."""
        expression = self.demandBuilderClassExpression(field)
        if renderer.type() == "singleSymbol":
            rebuilt = QgsCategorizedSymbolRenderer(expression, [])
            rebuilt.setSourceSymbol(renderer.symbol().clone())
            return rebuilt
        if renderer.type() != "categorizedSymbol":
            return None
        if not hasattr(renderer, "categories"):
            # sip hands back the Python wrapper of a renderer already deleted when the new one
            # lands on its address, whatever class that was; a clone gets a wrapper of its own.
            renderer = renderer.clone()
        if self._classFieldOfExpression(renderer.classAttribute()) == field:
            return renderer
        rebuilt = self._rebuildCategorizedRenderer(renderer, list(renderer.categories()))
        rebuilt.setClassAttribute(expression)
        return rebuilt

    def fillDemandBuilderCategories(self, layer, removeMissing=False):
        """Add a class for every value of the class column the loaded style does not list yet.

        Uncategorized comes first and orange, the other values sorted and coloured in order
        from the default Sequential palette, skipping the colours the classes already in the
        style (saved by the user) keep. With `removeMissing`, the classes no feature has any
        more go away too.
        """
        if layer.renderer() is None:
            return
        field = self.demandBuilderClassField(layer)
        if field is None:
            return
        renderer = self._demandBuilderRendererOn(layer.renderer(), field)
        if renderer is None:
            return
        fieldIndex = layer.fields().indexFromName(field)
        values = {self.normalizeDemandCategory(feature[fieldIndex]) for feature in layer.getFeatures()}
        knownValues = {str(category.value()) for category in renderer.categories()}
        newValues = sorted(values - knownValues,
                           key=lambda value: (value != DEMAND_BUILDER_UNCATEGORIZED, self.classValueSortKey(value)))
        template = renderer.sourceSymbol() or (
            renderer.categories()[-1].symbol() if renderer.categories() else None)
        categories = list(renderer.categories())
        if removeMissing:
            categories = [category for category in categories if str(category.value()) in values]
        if (not newValues or template is None) and len(categories) == len(renderer.categories()):
            if renderer is not layer.renderer():
                layer.setRenderer(renderer)
            return
        if template is None:
            categories = self.orderDemandBuilderCategories(layer, categories)
            layer.setRenderer(self._rebuildCategorizedRenderer(renderer, categories))
            return
        palette = self.demandBuilderPaletteColors(layer)
        usedColors = [category.symbol().color().name() for category in categories if category.symbol() is not None]
        for value in newValues:
            symbol = template.clone()
            if value == DEMAND_BUILDER_UNCATEGORIZED:
                color = QColor("orange")
            else:
                color = QColor(self._demandBuilderClassColor(layer, value, palette, usedColors))
            # The class keeps the opacity the template fills with: a palette colour is opaque
            color.setAlpha(template.color().alpha())
            symbol.setColor(color)
            categories.append(QgsRendererCategory(value, symbol, self._translateCategoryLabel(value)))
        categories = self.orderDemandBuilderCategories(layer, categories)
        layer.setRenderer(self._rebuildCategorizedRenderer(renderer, categories))

    @staticmethod
    def demandBuilderLabelColorExpression(renderer):
        # Labels take the colour of their class, so they read against their own symbol
        field = QGISRedStylingUtils._classFieldOfExpression(renderer.classAttribute())
        column = '"%s"' % field if field == DEMAND_BUILDER_CLASS_FIELD else 'to_string("%s")' % field
        expression = "CASE "
        for category in renderer.categories():
            symbol = category.symbol()
            if symbol is None:
                continue
            colorName = symbol.color().name()
            value = str(category.value())
            if value == DEMAND_BUILDER_UNCATEGORIZED:
                expression += (
                    f"WHEN \"{field}\" IS NULL OR trim({column}) = '' "
                    f"OR lower(trim({column})) IN ('null', 'undefined') "
                    f"THEN '{colorName}' "
                )
            else:
                safeValue = value.replace("'", "''")
                expression += f"WHEN trim({column}) = '{safeValue}' THEN '{colorName}' "
        return expression + "ELSE 'gray' END"

    def matchDemandBuilderLabelColors(self, layer):
        labeling = layer.labeling()
        renderer = layer.renderer()
        if labeling is None or labeling.type() != "simple":
            return
        if renderer is None or renderer.type() != "categorizedSymbol":
            return
        settings = labeling.settings()
        settings.dataDefinedProperties().setProperty(
            PAL_PROPERTY_COLOR, QgsProperty.fromExpression(self.demandBuilderLabelColorExpression(renderer)))
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))

    def pointLabelToBaseDemand(self, layer, baseDemandField=""):
        # The column is the user's to name, so the label follows the layer rather than the file
        labeling = layer.labeling()
        if labeling is None or labeling.type() != "simple":
            return
        fieldNames = [field.name() for field in layer.fields()]
        labelField = resolveBaseDemandField(fieldNames, baseDemandField)
        if not labelField:
            return
        settings = labeling.settings()
        # The label keeps the bare value; the map tip says its category and its unit
        layer.setMapTipTemplate(self.consumptionPointMapTip(labelField, "Category" in fieldNames))
        settings.fieldName = labelField
        settings.isExpression = False
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))

    @staticmethod
    def consumptionPointMapTip(baseDemandField, hasCategory=True):
        """'Doméstico - 1,3 l/s', or '1,3 l/s' for a point without a category: the value in the
        user's number format and the project's flow unit."""
        value = QGISRedStylingUtils.flowValueExpression('"%s"' % baseDemandField)
        unit = QGISRedProjectUtils.getFlowUnitSymbol().replace("'", "''")
        text = "COALESCE(%s || ' %s', '<NULL>')" % (value, unit)
        if hasCategory:
            category = ("CASE WHEN \"Category\" IS NULL OR trim(\"Category\") = '' OR lower(trim(\"Category\")) "
                        "IN ('null', 'undefined') THEN '' ELSE trim(\"Category\") || ' - ' END")
            text = category + " || " + text
        return "[% " + text + " %]"

    @staticmethod
    def flowValueExpression(valueExpression):
        """A consumption flow in the user's number format, with the small flow decimals of the
        project's flow unit; where QGIS can, without the trailing zeros."""
        decimals = QGISRedFieldUtils().getDecimals("Consumptions", "BaseDem", default=4)
        if _formatNumberTrimsZeros():
            return "format_number(%s, %d, trim_trailing_zeroes:=true)" % (valueExpression, decimals)
        return "format_number(%s, %d)" % (valueExpression, decimals)

    def sectorLabelToClassField(self, layer):
        # A sectors file without SectorID is labelled by what it is classified by instead;
        # the links label is an expression and stays
        labeling = layer.labeling()
        if labeling is None or labeling.type() != "simple":
            return
        settings = labeling.settings()
        field = self.demandBuilderClassField(layer)
        if settings.isExpression or field is None or settings.fieldName == field:
            return
        self._repointMapTip(layer, settings.fieldName, field)
        settings.fieldName = field
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))

    @staticmethod
    def _repointMapTip(layer, oldField, newField):
        # The map tip shows the labelled column too, so it follows the same rename
        mapTip = layer.mapTipTemplate() or ""
        if oldField and newField and oldField != newField and '"%s"' % oldField in mapTip:
            layer.setMapTipTemplate(mapTip.replace('"%s"' % oldField, '"%s"' % newField))

    @staticmethod
    def isZSectorClass(value):
        return isinstance(value, str) and Z_SECTOR_CLASS.match(value) is not None

    @staticmethod
    def sectorPalette(palette):
        zColor = QColor(Z_SECTOR_COLOR)
        return [color for color in palette if deltaE(color, zColor) >= Z_SECTOR_MIN_DELTA_E] or list(palette)

    def setSectorsStyle(self, layer):
        # get unique values
        field = "Class"
        fni = layer.fields().indexFromName(field)

        if fni == -1:  # Hydraulic sectors
            field = "SubNet"
            fni = layer.fields().indexFromName(field)

        uniqueValues = layer.dataProvider().uniqueValues(fni)
        uniqueValues = sorted(uniqueValues)

        # Nodes and links of one sector share the colour: both take the palette in sector order
        palette = self.sectorPalette(self.demandBuilderPaletteColors())
        usedColors = []

        # define categories
        categories = []
        for uniqueValue in uniqueValues:
            symbol = QgsSymbol.defaultSymbol(layer.geometryType())
            symbolLayer = None
            isZSector = field == "Class" and self.isZSectorClass(uniqueValue)
            value_color = QColor(Z_SECTOR_COLOR) if isZSector else self._nextPaletteColor(palette, usedColors)

            if layer.geometryType() == 0:  # Point
                layerStyle = {
                    "color": "%d, %d, %d" % (value_color.red(), value_color.green(), value_color.blue()),
                    "size": str(2.4),
                }
                symbolLayer = QgsSimpleMarkerSymbolLayer.create(layerStyle)
            else:
                symbol = QgsLineSymbol().createSimple({})
                symbol.deleteSymbolLayer(0)
                lineSymbol = QgsSimpleLineSymbolLayer()
                lineSymbol.setWidth(0.8)
                lineSymbol.setColor(value_color)
                if isZSector:
                    from qgis.PyQt.QtCore import Qt
                    lineSymbol.setPenStyle(Qt.PenStyle.DashLine)
                symbol.appendSymbolLayer(lineSymbol)

            if symbolLayer is not None:
                symbol.changeSymbolLayer(0, symbolLayer)

            category = QgsRendererCategory(uniqueValue, symbol, self._translateCategoryLabel(uniqueValue, field))
            categories.append(category)

        renderer = QgsCategorizedSymbolRenderer(field, categories)
        if renderer is not None:
            layer.setRenderer(renderer)
        layer.setLabelsEnabled(False)

    def fillCategoriesFromData(self, layer, field):
        """Add a category for every value of `field` the loaded style does not list yet.

        The style (shipped or saved by the user) carries the look — source symbol, map
        tip — but the values only exist once the data is computed, so they are appended
        here, sorted and coloured in order from the default Sequential palette, skipping
        the colours the categories already in the style keep. Those keep their own colour.
        """
        renderer = layer.renderer()
        fieldIndex = layer.fields().indexFromName(field)
        if not isinstance(renderer, QgsCategorizedSymbolRenderer) or fieldIndex == -1:
            return
        knownValues = {category.value() for category in renderer.categories()}
        uniqueValues = sorted(layer.dataProvider().uniqueValues(fieldIndex))
        newValues = [value for value in uniqueValues if value not in knownValues]
        if not newValues:
            return

        categories = list(renderer.categories())
        template = renderer.sourceSymbol() or (categories[-1].symbol() if categories else None)
        if template is None:
            return
        palette = self.demandBuilderPaletteColors()
        usedColors = [category.symbol().color().name() for category in categories if category.symbol() is not None]
        for value in newValues:
            symbol = template.clone()
            symbol.setColor(self._nextPaletteColor(palette, usedColors))
            categories.append(QgsRendererCategory(value, symbol, self._translateCategoryLabel(value, field)))

        layer.setRenderer(self._rebuildCategorizedRenderer(renderer, categories))

    @staticmethod
    def developmentStyleDatabasePath():
        """The style database tracked in git. Only a checkout has it: the release ZIP
        leaves it out, so a released plugin reads the installer's copy instead."""
        return os.path.join(_plugin_root(), "defaults", STYLE_DATABASE_NAME + ".bak")

    @staticmethod
    def defaultStyleDatabasePath():
        """The default style library QGIS opens.

        In a checkout it is the .db regenerated beside the tracked .bak, never the .bak
        itself: QGIS keeps whatever it opens locked for the whole session, and Windows would
        then refuse the `git pull` that rewrites it. The regenerated file is invisible to git
        (.gitignore carries *.db), so it can be locked with no consequence.
        """
        if os.path.exists(QGISRedStylingUtils.developmentStyleDatabasePath()):
            return os.path.join(_plugin_root(), "defaults", STYLE_DATABASE_NAME)
        from .qgisred_filesystem_utils import QGISRedFileSystemUtils
        return os.path.join(QGISRedFileSystemUtils().getDefaultsFolder(), STYLE_DATABASE_NAME)

    @staticmethod
    def ownerStyleDatabasePath():
        """The user's own style library: a per-user copy of the default one that is never regenerated."""
        from .qgisred_filesystem_utils import QGISRedFileSystemUtils
        return os.path.join(QGISRedFileSystemUtils().getQGISRedFolder(), STYLE_DATABASE_NAME)

    @staticmethod
    def selectedStyleLibrary():
        value = QgsSettings().value(STYLE_LIBRARY_SETTING, STYLE_LIBRARY_OWNER)
        return STYLE_LIBRARY_DEFAULT if value == STYLE_LIBRARY_DEFAULT else STYLE_LIBRARY_OWNER

    @staticmethod
    def setSelectedStyleLibrary(library):
        QgsSettings().setValue(STYLE_LIBRARY_SETTING, library)

    @staticmethod
    def styleDatabasePath():
        """The style library the legends and the wizards read ramps and palettes from."""
        if QGISRedStylingUtils.selectedStyleLibrary() == STYLE_LIBRARY_DEFAULT:
            return QGISRedStylingUtils.defaultStyleDatabasePath()
        return QGISRedStylingUtils.ownerStyleDatabasePath()

    @staticmethod
    def ensureStyleDatabase():
        """Regenerate the working .db from the tracked .bak. Called once per plugin load.

        The .bak is the source of truth and nothing of the user's lives in the copy. Content
        is compared first rather than blindly rewriting: QGIS holds the working copy open for
        the whole session once it is registered (see unregisterStyleDatabaseFromProject), and
        whether that handle is actually released on a same-instance plugin reload is outside
        this plugin's control. Skipping the write when nothing changed keeps the ordinary
        reload — which never touches the .bak — from tripping the locked-file warning below
        for no reason. A released plugin has no .bak and this does nothing: there the
        installer's database is opened where it lies, outside any checkout.

        os.replace is what keeps a second QGIS instance safe when the .bak did change — it
        fails rather than writing under the handle that instance still holds, and the instance
        keeps reading a valid database until the next start.
        """
        QGISRedStylingUtils.ensureOwnerStyleDatabase()
        developmentPath = QGISRedStylingUtils.developmentStyleDatabasePath()
        if not os.path.exists(developmentPath):
            return
        workingPath = QGISRedStylingUtils.defaultStyleDatabasePath()
        if os.path.exists(workingPath) and filecmp.cmp(developmentPath, workingPath, shallow=False):
            return
        stagedPath = "%s.%d.new" % (workingPath, os.getpid())
        try:
            shutil.copy2(developmentPath, stagedPath)
            os.replace(stagedPath, workingPath)
        except OSError:
            with suppress(OSError):
                os.remove(stagedPath)
            # Silence here would read as "my change did not take": say who is holding it.
            QgsMessageLog.logMessage(
                QCoreApplication.translate(
                    "QGISRedStylingUtils",
                    "Another QGIS instance is using the style database: it keeps the previous "
                    "one. Close the other instance and restart QGIS to pick up the changes.",
                ),
                "QGISRed",
                Qgis.MessageLevel.Warning,
            )

    @staticmethod
    def ensureOwnerStyleDatabase():
        """Seed the user's own library from the default one the first time; edits in it are kept."""
        ownerPath = QGISRedStylingUtils.ownerStyleDatabasePath()
        if os.path.exists(ownerPath):
            return
        sourcePath = QGISRedStylingUtils.developmentStyleDatabasePath()
        if not os.path.exists(sourcePath):
            sourcePath = QGISRedStylingUtils.defaultStyleDatabasePath()
        if not os.path.exists(sourcePath):
            return
        with suppress(OSError):
            os.makedirs(os.path.dirname(ownerPath), exist_ok=True)
            shutil.copy2(sourcePath, ownerPath)

    @staticmethod
    def unregisterStyleDatabaseFromProject():
        """Drop the database from the Style Manager so QGIS releases its file handle.

        Without this a plugin reload cannot refresh the working copy in a checkout: this very
        QGIS would still hold the .db open and Windows would refuse the replace.
        """
        currentKey = os.path.normcase(os.path.normpath(QGISRedStylingUtils.ownerStyleDatabasePath()))
        styleSettings = QgsProject.instance().styleSettings()
        registered = list(styleSettings.styleDatabasePaths())
        remaining = [path for path in registered
                     if os.path.normcase(os.path.normpath(path)) != currentKey]
        if remaining != registered:
            styleSettings.setStyleDatabasePaths(remaining)

    def getMaterialColorFromDb(self, materialValue):
        databasePath = QGISRedStylingUtils.styleDatabasePath()
        if not os.path.exists(databasePath):
            return None
        with suppress(sqlite3.Error):
            connection = sqlite3.connect(databasePath)
            try:
                row = connection.execute(
                    "SELECT color FROM materialColors WHERE label = ?", (materialValue,)
                ).fetchone()
                return row[0] if row else None
            finally:
                connection.close()
        return None

    @classmethod
    def findColorRampKind(cls, rampName):
        pluginStyle = QgsStyle()
        databasePath = QGISRedStylingUtils.styleDatabasePath()
        if os.path.exists(databasePath) and pluginStyle.load(databasePath) and pluginStyle.colorRamp(rampName) is not None:
            return cls.colorRampKind(pluginStyle, rampName)
        return cls.colorRampKind(QgsStyle.defaultStyle(), rampName)

    @staticmethod
    def findColorRamp(rampName):
        # Saved legend strategies name a ramp of the QGISRed database; the user
        # default style is only a fallback and is never written to.
        pluginStyle = QgsStyle()
        databasePath = QGISRedStylingUtils.styleDatabasePath()
        if os.path.exists(databasePath) and pluginStyle.load(databasePath):
            ramp = pluginStyle.colorRamp(rampName)
            if ramp is not None:
                return ramp
        return QgsStyle.defaultStyle().colorRamp(rampName)

    @staticmethod
    def registerStyleDatabaseInProject():
        """List this machine's own QGISRed library in the Style Manager, and only this one.

        A project stores the style database paths it was saved with, so it comes back
        carrying whichever path the machine that saved it used — a plugin checkout, another
        install root, another user's home. None of those resolve here, and the list is only
        ever appended to, so without pruning a project would collect one dead entry per
        machine it travels to.
        """
        databasePath = QGISRedStylingUtils.ownerStyleDatabasePath()
        currentKey = os.path.normcase(os.path.normpath(databasePath))
        styleSettings = QgsProject.instance().styleSettings()
        registered = list(styleSettings.styleDatabasePaths())

        ourName = STYLE_DATABASE_NAME.lower()
        kept = [path for path in registered
                if os.path.basename(path).lower() != ourName
                or os.path.normcase(os.path.normpath(path)) == currentKey]
        if os.path.exists(databasePath) and currentKey not in [
                os.path.normcase(os.path.normpath(path)) for path in kept]:
            kept.append(databasePath)
        # Rewriting an unchanged list would mark the project dirty on every open.
        if kept != registered:
            styleSettings.setStyleDatabasePaths(kept)

    def applyCategorizedRenderer(self, layer, field, qmlFile):
        fieldIndex = layer.fields().indexFromName(field)

        if fieldIndex == -1:
            raise ValueError(self.tr("%1 field not found in layer %2").replace("%1", field).replace("%2", layer.name()))

        uniqueValues = layer.uniqueValues(fieldIndex)
        categories = []

        existingCategories = {}
        if qmlFile and os.path.exists(qmlFile):
            tempLayer = QgsVectorLayer(layer.source(), layer.name(), layer.providerType())
            tempLayer.loadNamedStyle(qmlFile)
            renderer = tempLayer.renderer()

            if isinstance(renderer, QgsCategorizedSymbolRenderer):
                for cat in renderer.categories():
                    existingCategories[cat.value()] = cat.symbol().color()

        nonNullValues = [value for value in uniqueValues if value != NULL]
        nullValues = [value for value in uniqueValues if value == NULL]

        # The fixed material palette only backs the shipped default style; a project
        # or global style saved from the Legends dialog must prevail over it.
        isDefaultStyle = bool(qmlFile) and qmlFile.endswith(".qml.bak")

        for value in nonNullValues:
            symbol = QgsSymbol.defaultSymbol(layer.geometryType())
            paletteColor = None
            if isDefaultStyle and field == "Material":
                materialKey = str(value).strip().lower()
                paletteColor = self.getMaterialColorFromDb(materialKey)
            if value in existingCategories:
                symbol.setColor(existingCategories[value])
            elif paletteColor is not None:
                symbol.setColor(QColor(paletteColor))
            else:
                randomColor = QColor.fromRgb(random.randint(0, 255), random.randint(0, 255), random.randint(0, 255))  # nosec B311 — cosmetic category color, not security-sensitive
                symbol.setColor(randomColor)
            symbol.setWidth(0.8)
            category = QgsRendererCategory(value, symbol, self._translateCategoryLabel(value, field))
            categories.append(category)

        if nullValues:
            symbol = QgsSymbol.defaultSymbol(layer.geometryType())
            lightGray = QColor.fromRgb(238, 238, 238)
            symbol.setColor(lightGray)
            symbol.setWidth(0.6)
            category = QgsRendererCategory(nullValues[0], symbol, str("#NA"))
            categories.append(category)

        renderer = QgsCategorizedSymbolRenderer(field, categories)
        layer.setRenderer(renderer)
        # .qml.bak files are the plugin's shipped defaults and must never be rewritten.
        if qmlFile and not qmlFile.endswith(".qml.bak"):
            self.stampStyleVersion(layer)
            layer.saveNamedStyle(qmlFile)

    def hideFields(self, layer, fieldname, idFieldName=None):
        config = layer.attributeTableConfig()
        columns = config.columns()

        # The identity column's name is per-layer (ValveID, PumpID, ...) on a project
        # exported by the current DLL, not the legacy bare "Id" this used to hardcode.
        # getIdFieldName() resolves it from the layer's own qgisred_identifier property;
        # callers whose layer doesn't carry that (e.g. a derived query layer tagged with
        # its own query identifier instead) must resolve it themselves and pass it in.
        if idFieldName is None:
            idFieldName = QGISRedFieldUtils().getIdFieldName(layer)
        fieldnames = [fieldname] if isinstance(fieldname, str) else list(fieldname)
        fieldsToKeep = [idFieldName] + fieldnames

        for column in columns:
            column.hidden = column.name not in fieldsToKeep

        config.setColumns(columns)

        layerCache = QgsVectorLayerCache(layer, layer.featureCount())

        sourceModel = QgsAttributeTableModel(layerCache)
        sourceModel.loadLayer()

        attributeTableView = QgsAttributeTableView()
        attributeTableFilterModel = QgsAttributeTableFilterModel(_iface.mapCanvas(), sourceModel)

        layer.setAttributeTableConfig(config)
        attributeTableFilterModel.setAttributeTableConfig(config)
        attributeTableView.setAttributeTableConfig(config)

    def applyNullStyle(self, layer):
        """Add a gray symbol for NULL values mimicking the original style complexity recursively."""
        renderer = layer.renderer()
        if renderer is None:
            return

        # If already rule-based (NullRule was applied in a previous session), the
        # _NullHiddenLegend wrapper is not serialized to .qgs, so re-attach it.
        if isinstance(renderer, QgsRuleBasedRenderer):
            for rule in renderer.rootRule().children():
                if _NULL_RULE_LABEL in rule.label():
                    layer.setLegend(_NullHiddenLegend(layer))
                    break
            return

        make_gray = _makeSymbolGray

        # Obtain a template symbol from the existing renderer to preserve complexity
        context = QgsRenderContext()
        symbols = renderer.symbols(context)
        if symbols:
            # The last class, not the first: a legend may give its first class its own look
            # (the white, larger negative-pressure class) that no-value features must not inherit.
            null_symbol = symbols[-1].clone()
            make_gray(null_symbol)
        else:
            null_symbol = QgsSymbol.defaultSymbol(layer.geometryType())
            null_symbol.setColor(QColor(192, 192, 192))

        if isinstance(renderer, QgsCategorizedSymbolRenderer):
            # For categorized, we stay consistent
            found = False
            for cat in renderer.categories():
                if cat.value() == NULL or cat.label() == "#NA":
                    found = True
                    break
            if not found:
                category = QgsRendererCategory(NULL, null_symbol.clone(), "#NA", True)
                renderer.addCategory(category)
                layer.setRenderer(renderer.clone())

        elif isinstance(renderer, QgsSingleSymbolRenderer):
            self.applyNoVariableStyle(layer)

        elif isinstance(renderer, QgsGraduatedSymbolRenderer):
            # QgsGraduatedSymbolRenderer skips NULL features entirely, so we need an
            # explicit rule-based renderer with a catch-all NULL rule.
            #
            # Converted with QGIS's own convertFromRenderer() -- the exact code path
            # QGIS's "Convert to... > Rule-based" panel action uses -- rather than
            # rebuilding the rule tree by hand (cloning every range's symbol, building
            # Rule objects and appendChild()ing them one by one, as this used to do):
            # that manual reconstruction was isolated as the source of intermittent
            # native access-violation crashes in QGIS's own legend-preview code,
            # reproduced reliably right after the first simulate on a small network.
            # convertFromRenderer is exercised by every QGIS user who has ever used
            # that panel button, so it is far less likely to carry this kind of bug.
            class_attr = renderer.classAttribute()
            new_renderer = QgsRuleBasedRenderer.convertFromRenderer(renderer)
            if new_renderer is None:
                return  # conversion failed for some reason; leave the graduated renderer as-is

            # convertFromRenderer() quotes classAttribute as if it were a plain field
            # name (the original reason this function avoided it), which breaks when
            # it is actually an expression like abs(Flow): the generated filter ends
            # up comparing against a field literally named "abs(Flow)". Patch the
            # quoted literal back into a parenthesized expression in every rule --
            # string-only, no renderer/symbol object manipulation involved.
            quoted_attr = '"' + class_attr + '"'
            if quoted_attr != class_attr:
                for rule in new_renderer.rootRule().children():
                    expr = rule.filterExpression()
                    if quoted_attr in expr:
                        rule.setFilterExpression(expr.replace(quoted_attr, "(" + class_attr + ")"))

            self.isolateZeroClass(new_renderer.rootRule().children(), renderer.ranges(), "(" + class_attr + ")")

            null_rule = QgsRuleBasedRenderer.Rule(null_symbol.clone())
            null_rule.setIsElse(True)
            null_rule.setLabel(_NULL_RULE_LABEL)
            new_renderer.rootRule().appendChild(null_rule)

            layer.setRenderer(new_renderer)

            # Hide the NULL rule from the legend.
            layer.setLegend(_NullHiddenLegend(layer))

    @classmethod
    def isolateZeroClass(cls, rules, ranges, attribute):
        """Make the rule of the exact zeros match them and nothing else.

        convertFromRenderer reads a range as (lower, upper] and leaves the first one with no
        lower bound, so a [0, 0] range would match nothing, or everything below zero. The
        class that follows keeps what lies below zero but gives up the zeros, which would
        otherwise be drawn over the grey ones.
        """
        zero = next((index for index, classRange in enumerate(ranges) if cls.isZeroClass(classRange)), None)
        if zero is None or zero + 1 >= len(rules):
            return
        rules[zero].setFilterExpression("%s >= 0 AND %s <= 0" % (attribute, attribute))
        following = rules[zero + 1]
        existing = following.filterExpression()
        if zero == 0:
            existing = re.sub(r"^.*?>\s*" + _NUMBER_PATTERN + r"\s+AND\s+", "", existing)
            if existing.lstrip().startswith(attribute + " >"):
                existing = ""
        following.setFilterExpression(
            (existing + " AND " if existing else "") + "%s <> 0" % attribute)

    def applyNoVariableStyle(self, layer):
        """Turn the single symbol of NodeNone / LinkNone into one rule hidden from the legend,
        the rule-based form every result layer carries so Appearance can scale its symbols."""
        renderer = layer.renderer()
        if not isinstance(renderer, QgsSingleSymbolRenderer):
            return

        # Converted with QGIS's own convertFromRenderer rather than building the Rule tree
        # by hand: see applyNullStyle for the legend-preview crashes the manual way caused.
        new_renderer = QgsRuleBasedRenderer.convertFromRenderer(renderer)
        if new_renderer is None:
            return
        for rule in new_renderer.rootRule().children():
            rule.setLabel(_NULL_RULE_LABEL)
        layer.setRenderer(new_renderer)
        layer.setLegend(_NullHiddenLegend(layer))
