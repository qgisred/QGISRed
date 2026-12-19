# -*- coding: utf-8 -*-
import os
import re
import csv as _csv

from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import QgsMessageLog, Qgis  # noqa: F401 (Qgis kept for potential callers)
from ...compat import QGIS_WARNING
from .qgisred_decimal_overrides import decimalKey, decimalOverrides
from .qgisred_filesystem_utils import QGISRedFileSystemUtils
from .qgisred_project_utils import QGISRedProjectUtils
from .qgisred_result_fields import resultTypeField

# Maps QGIS input-layer identifiers to canonical element names used in the CSV.
IDENTIFIER_TO_ELEMENT = {
    'qgisred_pipes':              'Pipes',
    'qgisred_junctions':          'Junctions',
    'qgisred_demands':            'Multiple Demands',
    'qgisred_reservoirs':         'Reservoirs',
    'qgisred_tanks':              'Tanks',
    'qgisred_pumps':              'Pumps',
    'qgisred_valves':             'Valves',
    'qgisred_sources':            'Sources',
    'qgisred_serviceconnections': 'Service Connection',
    'qgisred_isolationvalves':    'Isolation Valves',
    'qgisred_meters':             'Meters',
    'qgisred_links':              'Links',
    'qgisred_nodes':              'Nodes',
}

# Maps QGIS query/result layer identifiers to (element, fieldName) for use
# with the 4 main QGISRedFieldUtils methods.
LAYER_ID_TO_FIELD = {
    # Pipes
    'qgisred_query_pipes_length':                    ('Pipes', 'Length'),
    'qgisred_query_pipes_diameter':                  ('Pipes', 'Diameter'),
    'qgisred_query_pipes_roughness':                 ('Pipes', 'RoughCoeff'),
    'qgisred_query_pipes_losscoeff':                 ('Pipes', 'LossCoeff'),
    'qgisred_query_pipes_material':                  ('Pipes', 'Material'),
    'qgisred_query_pipes_installyear':               ('Pipes', 'InstalDate'),
    'qgisred_query_pipes_age':                       ('Pipes', 'Age'),
    'qgisred_query_pipes_initstatus':                ('Pipes', 'IniStatus'),
    'qgisred_query_pipes_bulkcoeff':                 ('Pipes', 'BulkCoeff'),
    'qgisred_query_pipes_wallcoeff':                 ('Pipes', 'WallCoeff'),
    'qgisred_query_pipes_tag':                       ('Pipes', 'Tag'),
    # Tanks
    'qgisred_query_tanks_elevation':                 ('Tanks', 'Elevation'),
    'qgisred_query_tanks_level':                     ('Tanks', 'IniLevel'),
    'qgisred_query_tanks_diameter':                  ('Tanks', 'Diameter'),
    'qgisred_query_tanks_volume':                    ('Tanks', 'MinVolume'),
    'qgisred_query_tanks_volumecurve':               ('Tanks', 'IdVolCurve'),
    'qgisred_query_tanks_overflow':                  ('Tanks', 'Overflow'),
    'qgisred_query_tanks_mixmodel':                  ('Tanks', 'MixingMod'),
    'qgisred_query_tanks_mixingfraction':            ('Tanks', 'MixingFrac'),
    'qgisred_query_tanks_bulkcoeff':                 ('Tanks', 'ReactCoef'),
    'qgisred_query_tanks_initquality':               ('Tanks', 'IniQuality'),
    'qgisred_query_tanks_tag':                       ('Tanks', 'Tag'),
    # Reservoirs
    'qgisred_query_reservoirs_totalhead':            ('Reservoirs', 'TotalHead'),
    'qgisred_query_reservoirs_headpattern':          ('Reservoirs', 'IdHeadPatt'),
    'qgisred_query_reservoirs_initquality':          ('Reservoirs', 'IniQuality'),
    'qgisred_query_reservoirs_tag':                  ('Reservoirs', 'Tag'),
    # Junctions
    'qgisred_query_junctions_elevation':             ('Junctions', 'Elevation'),
    'qgisred_query_junctions_totalbasedemand':       ('Junctions', 'BaseDem'),
    'qgisred_query_junctions_patterndemand':         ('Junctions', 'IdPattDem'),
    'qgisred_query_junctions_emittercoeff':          ('Junctions', 'EmittCoef'),
    'qgisred_query_junctions_initquality':           ('Junctions', 'IniQuality'),
    'qgisred_query_junctions_tag':                   ('Junctions', 'Tag'),
    # Valves
    'qgisred_query_valves_type':                     ('Valves', 'Type'),
    'qgisred_query_valves_diameter':                 ('Valves', 'Diameter'),
    'qgisred_query_valves_setting':                  ('Valves', 'Setting'),
    'qgisred_query_valves_headlosscurve':            ('Valves', 'IdHeadLoss'),
    'qgisred_query_valves_losscoeff':                ('Valves', 'LossCoeff'),
    'qgisred_query_valves_initstatus':               ('Valves', 'IniStatus'),
    'qgisred_query_valves_tag':                      ('Valves', 'Tag'),
    # Pumps
    'qgisred_query_pumps_headcurve':                 ('Pumps', 'IdHFCurve'),
    'qgisred_query_pumps_pumpcurve':                 ('Pumps', 'IdHFCurve'),
    'qgisred_query_pumps_power':                     ('Pumps', 'Power'),
    'qgisred_query_pumps_speed':                     ('Pumps', 'Speed'),
    'qgisred_query_pumps_speedpattern':              ('Pumps', 'IdSpeedPat'),
    'qgisred_query_pumps_initstatus':                ('Pumps', 'IniStatus'),
    'qgisred_query_pumps_efficiency':                ('Pumps', 'IdEffiCur'),
    'qgisred_query_pumps_effcurve':                  ('Pumps', 'IdEffiCur'),
    'qgisred_query_pumps_energyprice':               ('Pumps', 'EnergyPric'),
    'qgisred_query_pumps_pricepattern':              ('Pumps', 'IdPricePat'),
    'qgisred_query_pumps_tag':                       ('Pumps', 'Tag'),
    'qgisred_query_pumps_type':                      ('Pumps', 'Type'),
    # Sources
    'qgisred_query_sources_massinjection':           ('Sources', 'BaseValue'),
    # Service Connection
    'qgisred_query_serviceconnection_length':        ('Service Connection', 'Length'),
    'qgisred_query_serviceconnection_diameter':      ('Service Connection', 'Diameter'),
    'qgisred_query_serviceconnection_material':      ('Service Connection', 'Material'),
    'qgisred_query_serviceconnection_installdate':   ('Service Connection', 'InstDate'),
    'qgisred_query_serviceconnection_age':           ('Service Connection', 'Age'),
    'qgisred_query_serviceconnection_basedemand':    ('Service Connection', 'BaseDemand'),
    'qgisred_query_serviceconnection_patterndemand': ('Service Connection', 'Pattern'),
    'qgisred_query_serviceconnection_reliability':   ('Service Connection', 'Reliabilit'),
    'qgisred_query_serviceconnection_isactive':      ('Service Connection', 'IsActive'),
    'qgisred_query_serviceconnection_tag':           ('Service Connection', 'Tag'),
    # Isolation Valves
    'qgisred_query_isolationvalves_diameter':        ('Isolation Valves', 'Diameter'),
    'qgisred_query_isolationvalves_losscoeff':       ('Isolation Valves', 'LossCoeff'),
    'qgisred_query_isolationvalves_status':          ('Isolation Valves', 'Status'),
    'qgisred_query_isolationvalves_available':       ('Isolation Valves', 'Available'),
    'qgisred_query_isolationvalves_installdate':     ('Isolation Valves', 'InstDate'),
    'qgisred_query_isolationvalves_age':             ('Isolation Valves', 'Age'),
    'qgisred_query_isolationvalves_tag':             ('Isolation Valves', 'Tag'),
    # Meters
    'qgisred_query_meters_type':                     ('Meters', 'Type'),
    'qgisred_query_meters_isactive':                 ('Meters', 'IsActive'),
    'qgisred_query_meters_installdate':              ('Meters', 'InstDate'),
    'qgisred_query_meters_age':                      ('Meters', 'Age'),
    'qgisred_query_meters_tag':                      ('Meters', 'Tag'),
    # Result Nodes
    'qgisred_results_node_pressure':                 ('Nodes', 'Pressure'),
    'qgisred_results_node_head':                     ('Nodes', 'Head'),
    'qgisred_results_node_demand':                   ('Nodes', 'Demand'),
    'qgisred_results_node_quality':                  ('Nodes', 'Quality'),
    'qgisred_results_node_waterage':                 ('Nodes', 'Quality'),
    'qgisred_results_node_trace':                    ('Nodes', 'Quality'),
    # Result Links
    'qgisred_results_link_flow':                     ('Links', 'Flow'),
    'qgisred_results_link_velocity':                 ('Links', 'Velocity'),
    'qgisred_results_link_headloss':                 ('Links', 'HeadLoss'),
    'qgisred_results_link_unitheadloss':             ('Links', 'UnitHdLoss'),
    'qgisred_results_link_frictionfactor':           ('Links', 'FricFactor'),
    'qgisred_results_link_energy':                   ('Links', 'Energy'),
    'qgisred_results_link_status':                   ('Links', 'Status'),
    'qgisred_results_link_quality':                  ('Links', 'Quality'),
    'qgisred_results_link_waterage':                 ('Links', 'Quality'),
    'qgisred_results_link_trace':                    ('Links', 'Quality'),
    'qgisred_results_link_reactrate':                ('Links', 'ReactRate'),
}

_COMMON_PRETTY_NAMES = {
    "Id":      "Identifier",
    "Tag":     "Tag",
    "Descrip": "Description",
}
_NON_CHEMICAL_MODELS = frozenset({"none", "trace", "age"})
_CHEMICAL_ONLY_FIELDS = frozenset({"IniQuality", "ReactRate"})
# Tank mixing is only simulated with a quality model; the fraction only matters
# for the two-compartment model (EPANET keyword 2COMP).
_TANK_MIXING_FIELDS = frozenset({"MixingMod", "MixingFrac"})
_TWO_COMPONENTS_MIXING = "2COMP"
# Abbreviations a CSV row can use instead of a literal unit, to say "whatever the
# project is configured with". Expanded in _resolveAbbr; the volume one also swaps
# the whole row so its decimals come from Global/VolumeUnits (see _redirectVolumeRow).
_UNIT_MARKER_PREFIX = "See "
_FLOW_UNITS_MARKER = _UNIT_MARKER_PREFIX + "FlowUnits"
_DEMAND_UNITS_MARKER = _UNIT_MARKER_PREFIX + "DemandUnits"
_SMALL_DEMAND_UNITS_MARKER = _UNIT_MARKER_PREFIX + "SmallDemandUnits"
_PRESSURE_UNITS_MARKER = _UNIT_MARKER_PREFIX + "PressUnits"
_VOLUME_UNITS_MARKER = _UNIT_MARKER_PREFIX + "VolumeUnits"
_MASS_UNITS_MARKER = _UNIT_MARKER_PREFIX + "MassUnits"
_CURRENCY_MARKER = _UNIT_MARKER_PREFIX + "Currency"
# Words inside the unit abbreviations, translated one by one under the 'UnitAbbreviations'
# context so that composites (1/day, mg/L/day, l/inhab/day) need no entry of their own
# (mirrored in tools/qgisred_translatable_strings.py)
AGE_UNIT_ABBREVIATION = "yrs"
TRANSLATED_UNIT_WORDS = (AGE_UNIT_ABBREVIATION, "inhab", "day")
# Exponent characters, plain and superscript. Both tables are built from the same two
# strings so the rendering done by _formatExponents and the plain spelling recovered by
# plain_unit_abbr() cannot drift apart.
_PLAIN_EXPONENT_CHARS = "0123456789/"
_SUPERSCRIPT_EXPONENT_CHARS = "⁰¹²³⁴⁵⁶⁷⁸⁹ᐟ"
_SUPERSCRIPT_TRANSLATION = str.maketrans(_PLAIN_EXPONENT_CHARS, _SUPERSCRIPT_EXPONENT_CHARS)
_PLAIN_TRANSLATION = str.maketrans(_SUPERSCRIPT_EXPONENT_CHARS, _PLAIN_EXPONENT_CHARS)

# Plural display names (English) keyed by the singular pretty name from the CSV.
# Names without a natural plural (e.g. quality chemicals, Energy) are left out
# and fall back to the singular form.
# Pretty names renamed in the CSV keep their previous spelling here too, so a
# project shipping an older CSV still gets a plural form.
PLURAL_PROPERTY_NAMES = {
    "Age": "Ages",
    "Base demand": "Base demands",
    "Bulk coefficient": "Bulk coefficients",
    "Curve type": "Curve types",
    "Demand": "Demands",
    "Demand charge": "Demand charges",
    "Demand deficit": "Demand deficits",
    "Demand multiplier": "Demand multipliers",
    "Demand pattern": "Demand patterns",
    "Description": "Descriptions",
    "Diameter": "Diameters",
    "Efficiency curve": "Efficiency curves",
    "Element type": "Element types",
    "Elevation": "Elevations",
    "Emitter coefficient": "Emitter coefficients",
    "Emitter exponent": "Emitter exponents",
    "Emitter flow": "Emitter flows",
    "Energy price": "Energy prices",
    "Flow": "Flows",
    "Friction factor": "Friction factors",
    "Full demand": "Full demands",
    "Head": "Heads",
    "Head curve": "Head curves",
    "Head pattern": "Head patterns",
    "Headloss": "Headlosses",
    "Headloss curve": "Headloss curves",
    "Initial level": "Initial levels",
    "Initial status": "Initial statuses",
    "Installation date": "Installation dates",
    "Leak area": "Leak areas",
    "Leak expansion rate": "Leak expansion rates",
    "Leakage flow": "Leakage flows",
    "Length": "Lengths",
    "Link type": "Link types",
    "Loss coefficient": "Loss coefficients",
    "Material": "Materials",
    "Maximum level": "Maximum levels",
    "Meter type": "Meter types",
    "Minimum pressure": "Minimum pressures",
    "Minimum volume": "Minimum volumes",
    "Mixing fraction": "Mixing fractions",
    "Mixing model": "Mixing models",
    "Node type": "Node types",
    "Overflow condition": "Overflow conditions",
    "Pattern demand": "Pattern demands",
    "Pattern type": "Pattern types",
    "Pressure": "Pressures",
    "Pressure exponent": "Pressure exponents",
    "Price pattern": "Price patterns",
    "Pump curve": "Pump curves",
    "Quality pattern": "Quality patterns",
    "Reaction rate": "Reaction rates",
    "Required pressure": "Required pressures",
    "Roughness coeff": "Roughness coeffs",
    "Setting": "Settings",
    "Source pattern": "Source patterns",
    "Source type": "Source types",
    "Speed": "Speeds",
    "Speed pattern": "Speed patterns",
    "Status": "Statuses",
    "Tag": "Tags",
    "Tank volume": "Tank volumes",
    "Total head": "Total heads",
    "Type": "Types",
    "Unit headloss": "Unit headlosses",
    "Valve type": "Valve types",
    "Velocity": "Velocities",
    "Volume": "Volumes",
    "Volume curve": "Volume curves",
    "Wall coefficient": "Wall coefficients",
}


def _sentenceCasePrettyName(name):
    """'Pump Curve' -> 'Pump curve', 'Unit HeadLoss' -> 'Unit headloss'; acronyms and
    one-word identifiers ('IsActive', 'FlowUnits') are left alone.

    The CSV the plugin reads in a real install comes from the dependencies installer,
    which is updated apart from the plugin and can still spell the names in title case.
    Normalizing here keeps them matching the translation keys whichever CSV is there.
    """
    if name == "HeadLoss":
        return "Headloss"
    if " " not in name:
        return name
    first, *rest = name.split(" ")
    if first == "HeadLoss":
        first = "Headloss"
    return " ".join([first] + [word if word.isupper() else word.lower() for word in rest])


def normalize_element(element: str) -> str:
    """Return the canonical element name used in the CSV for any identifier form.

    Handles three cases:
      - QGIS layer identifier  ('qgisred_pipes'  -> 'Pipes')
      - Singular result name   ('Node' -> 'Nodes', 'Link' -> 'Links')
      - Already-canonical name ('Pipes', 'Nodes', …) returned unchanged

    Call this before passing an element to the four main QGISRedFieldUtils methods
    whenever the identifier may come from a QGIS layer or a result category string.

    Example::

        el = normalize_element(layerIdentifier)
        abbr = utils.getUnitAbbreviation(el, fieldName)
    """
    mapped = IDENTIFIER_TO_ELEMENT.get(element)
    if mapped:
        return mapped
    if element == "Node":
        return "Nodes"
    if element == "Link":
        return "Links"
    return element


def resolve_layer_id(layer_identifier: str):
    """Return (element, fieldName) for a QGIS layer identifier, or None if not mapped.

    Use the returned tuple to call the QGISRedFieldUtils main methods:

        field = resolve_layer_id(layerIdentifier)
        if field:
            abbr = utils.getUnitAbbreviation(*field)
    """
    return LAYER_ID_TO_FIELD.get(layer_identifier)


def plain_unit_abbr(abbr: str) -> str:
    """Return a unit abbreviation in plain spelling, for use as a key or comparison.

    ``m3``, ``m^3`` and ``m³`` all collapse to ``m3``, and ``s/m^(1/3)`` and ``s/m¹ᐟ³``
    both to ``s/m1/3``. Code that identifies a unit — a conversion table, a lookup —
    should key on this so it depends neither on how the CSV writes the exponent nor on
    whether the abbreviation has already been through ``_formatExponents``.
    """
    text = (abbr or "").translate(_PLAIN_TRANSLATION)
    text = re.sub(r'\^\(([^)]*)\)', r'\1', text)
    return text.replace("^", "")


def _plugin_root():
    """Returns the plugin root directory (two levels up from tools/utils/)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(__file__)))


class QGISRedFieldUtils:
    """Utilities for field metadata (pretty names, units, decimals).

    Main public API — all require a canonical element name and a fieldName:
        getProperty(element, fieldName, translate=True) -> str
        getUnitAbbreviation(element, fieldName)         -> str
        getUnitFullName(element, fieldName)             -> str
        getDecimals(element, fieldName, default=2)      -> int

    Module-level helpers to resolve identifiers before calling the main methods:
        normalize_element(element)       -> canonical name  ('qgisred_pipes' -> 'Pipes')
        resolve_layer_id(layerIdentifier)-> (element, fieldName) tuple or None
    """

    _unit_definitions = None

    def __init__(self, directory="", networkName="", iface=None):
        self.iface = iface
        self.ProjectDirectory = directory
        self.NetworkName = networkName

    # ------------------------------------------------------------------ #
    # Main public API                                                      #
    # ------------------------------------------------------------------ #

    def getProperty(self, element: str, fieldName: str, translate: bool = True) -> str:
        """Return the human-readable display name for a field.

        ``element`` must be a canonical element name (e.g. 'Pipes', 'Nodes').
        Use ``normalize_element()`` first if you have a QGIS layer identifier.

        For the Quality field on Nodes/Links layers the name is determined
        by the project's quality model (Chemical / Age / Trace) and resolved
        automatically; pass translate=False to get the raw English string.

        getProperty('Pipes',      'Length')   -> 'Length'  (or translated)
        getProperty('Junctions',  'EmittCoef')-> 'Emitter coefficient'
        getProperty('Nodes',      'Quality')  -> 'Chlorine'  (if chemical label set)
        """
        if not fieldName:
            return fieldName

        if translate and fieldName == "Quality" and element in ("Nodes", "Links"):
            if QGISRedProjectUtils.getQualityModel().upper() != "NONE":
                return QGISRedProjectUtils.getQualityDisplayName()

        prettyNames = self.loadUnitDefinitions().get("prettyNames", {})
        normEl = element.replace(" ", "")

        if normEl in prettyNames and fieldName in prettyNames[normEl]:
            prop = prettyNames[normEl][fieldName]
            return QCoreApplication.translate("FieldPrettyNames", prop) if translate else prop

        prop = prettyNames.get("Common", {}).get(fieldName, fieldName)
        return QCoreApplication.translate("FieldPrettyNames", prop) if translate else prop

    def getPluralProperty(self, element: str, fieldName: str) -> str:
        """Return the plural display name for a field, used in chart titles.

        Falls back to the singular display name when no plural form is known
        (e.g. uncountable names like the quality chemical).

        getPluralProperty('Pipes', 'Length')  -> 'Lengths'  (or translated)
        getPluralProperty('Nodes', 'Quality') -> 'Chlorine' (unchanged)
        """
        singular = self.getProperty(element, fieldName, translate=False)
        plural = PLURAL_PROPERTY_NAMES.get(singular)
        if plural is None:
            return self.getProperty(element, fieldName)
        return QCoreApplication.translate("FieldPrettyNames", plural)

    def getUnitAbbreviation(self, element: str, fieldName: str, conditionFeature: str = "") -> str:
        """Return the unit abbreviation for a field, respecting SI/US project setting.

        ``element`` must be a canonical element name (e.g. 'Pipes', 'Nodes').
        Use ``normalize_element()`` first if you have a QGIS layer identifier.

        ``conditionFeature`` is an optional per-feature attribute value that selects
        the correct CSV row for fields whose unit depends on feature-level data
        (e.g. pass the valve type for Valves.Setting).

        getUnitAbbreviation('Pipes',  'Length')            -> 'm'  (SI) / 'ft'  (US)
        getUnitAbbreviation('Links',  'Flow')              -> 'lps'  (if project unit = LPS)
        getUnitAbbreviation('Nodes',  'Pressure')          -> 'm'  (SI) / 'psi'  (US)
        getUnitAbbreviation('Nodes',  'Quality')           -> 'mg/L'  (Chemical, SI, mg/L conc.)
        getUnitAbbreviation('Valves', 'Setting', 'PRV')    -> 'm'  (SI pressure)
        """
        return self.getUnitAbbreviationForSystem(element, fieldName, QGISRedProjectUtils.getUnits(), conditionFeature)

    def getUnitAbbreviationForSystem(self, element: str, fieldName: str, unitSystem: str, conditionFeature: str = "") -> str:
        """Same as getUnitAbbreviation for an explicit 'SI' or 'US' system, e.g. before the project exists."""
        row = self._resolveRow(element, fieldName, conditionFeature)
        if not row:
            return ""
        abbr = row["si_abbr"] if unitSystem == "SI" else row["us_abbr"]
        return self.translateUnitAbbreviation(self._resolveAbbr(abbr))

    @staticmethod
    def translateUnitAbbreviation(abbr):
        """Words inside an abbreviation in each language (yrs: años, ans, anos; day: día, j, dia); symbols stay as they are."""
        return re.sub(
            r"[A-Za-z]+",
            lambda word: QCoreApplication.translate("UnitAbbreviations", word.group(0))
            if word.group(0) in TRANSLATED_UNIT_WORDS else word.group(0),
            abbr,
        )

    @staticmethod
    def ageUnit():
        """The unit ages are measured in, in the user's language."""
        return QGISRedFieldUtils.translateUnitAbbreviation(AGE_UNIT_ABBREVIATION)

    def getUnitFullName(self, element: str, fieldName: str, conditionFeature: str = "") -> str:
        """Return the full unit name for a field (intended for tooltips).

        ``element`` must be a canonical element name (e.g. 'Pipes', 'Nodes').
        Use ``normalize_element()`` first if you have a QGIS layer identifier.

        ``conditionFeature`` is an optional per-feature attribute value (see
        ``getUnitAbbreviation`` for details).

        Returns '' for text/date fields and fields without a defined unit.

        getUnitFullName('Pipes', 'Length')   -> 'Meters'  (SI) / 'Feet'  (US)
        getUnitFullName('Pipes', 'Material') -> ''
        """
        if not fieldName:
            return ""
        row = self._resolveRow(element, fieldName, conditionFeature)
        if not row:
            return ""
        unitSystem = QGISRedProjectUtils.getUnits()
        name = row["si_name"] if unitSystem == "SI" else row["us_name"]
        if not name or name in ("Text", "-"):
            return ""
        return QCoreApplication.translate("UnitFullNames", name)

    def getDecimals(self, element: str, fieldName: str, default: int = 2, conditionFeature: str = "") -> int:
        """Return the display decimal precision for a field.

        ``element`` must be a canonical element name (e.g. 'Pipes', 'Nodes').
        Use ``normalize_element()`` first if you have a QGIS layer identifier.

        ``conditionFeature`` is an optional per-feature attribute value (see
        ``getUnitAbbreviation`` for details).

        Returns ``default`` when the CSV has no entry for the field or when the
        field is inapplicable for the current project configuration.

        getDecimals('Pipes', 'Diameter')            -> 1  (SI)
        getDecimals('Links', 'Flow')                -> 2  (LPS) / 1  (GPM)
        getDecimals('Nodes', 'Pressure')            -> 2
        getDecimals('Nodes', 'Quality', default=3)  -> 2  (Chemical) / 1  (Age/Trace)
        """
        return self._rowDecimals(self._resolveRow(element, fieldName, conditionFeature), default)

    def getFieldRawName(self, element: str, prettyName: str) -> str:
        """Return the raw field name for a given pretty display name (inverse of getProperty).

        ``element`` must be a canonical element name. Use ``normalize_element()`` first
        if you have a QGIS layer identifier.
        """
        if not prettyName:
            return prettyName

        normEl = element.replace(" ", "")
        prettyNames = self.loadUnitDefinitions().get("prettyNames", {})
        wanted = prettyName.lower()

        if normEl in prettyNames:
            for rawName, displayName in prettyNames[normEl].items():
                if displayName.lower() == wanted:
                    return rawName

        for rawName, displayName in prettyNames.get("Common", {}).items():
            if displayName.lower() == wanted:
                return rawName

        return prettyName

    # ------------------------------------------------------------------ #
    # Additional public methods                                            #
    # ------------------------------------------------------------------ #

    def isTextField(self, element: str, fieldName: str) -> bool:
        """Return True if the field holds text (no numeric formatting should be applied).

        ``element`` must be a canonical element name. Use ``normalize_element()`` first
        if you have a QGIS layer identifier.
        """
        if not fieldName:
            return False
        row = self._getFirstRow(element, fieldName) or self._getFirstRowByProperty(element, fieldName)
        if not row:
            return False
        name = (row["si_name"] or row["us_name"] or "").strip().lower()
        return name in ("text", "year as text", "-")

    def isDateField(self, element: str, fieldName: str) -> bool:
        """Return True if the field holds a year-as-text date value.

        ``element`` must be a canonical element name. Use ``normalize_element()`` first
        if you have a QGIS layer identifier.
        """
        if not fieldName:
            return False
        row = self._getFirstRow(element, fieldName) or self._getFirstRowByProperty(element, fieldName)
        if not row:
            return False
        name = (row["si_name"] or row["us_name"] or "").strip().lower()
        return name == "year as text"

    @staticmethod
    def getHiddenTankMixingFields(mixingModelValues):
        """Tank mixing fields to hide: both without a quality model, the fraction unless a tank uses two components."""
        if QGISRedProjectUtils.getQualityModel().upper() == "NONE":
            return set(_TANK_MIXING_FIELDS)
        for value in mixingModelValues:
            if str(value or "").strip().upper() == _TWO_COMPONENTS_MIXING:
                return set()
        return {"MixingFrac"}

    def getIdFieldName(self, layer):
        """Return the element ID field name of a QGIS layer, for both naming schemes.

        Result layers (Node/Link) are checked first: their identifier column is NodeID or
        LinkID in projects simulated with a recent DLL and plain ``Id`` in older ones, and
        the qgisred_identifier of those layers is variable-dependent (qgisred_node_pressure,
        ...) so the CSV lookup below cannot resolve them.
        Otherwise prefers the per-layer identifier field (PipeID, TankID, ...) detected via
        the CSV ``Identifier`` property, and falls back to the legacy ``Id`` field. Callers
        must still check that the returned field exists before reading it.
        """
        fields = layer.fields()
        for candidate in ("NodeID", "LinkID"):
            if fields.indexFromName(candidate) != -1:
                return candidate
        element = normalize_element(layer.customProperty("qgisred_identifier", "") or "")
        for field in fields:
            fieldName = field.name()
            if fieldName.lower() == "id":
                continue
            if self.getProperty(element, fieldName, translate=False) == "Identifier":
                return fieldName
        for candidate in ("Id", "ID", "id"):
            if fields.indexFromName(candidate) != -1:
                return candidate
        return "Id"

    def getVolumeUnitsCondition(self) -> str:
        """Return the Global/VolumeUnits ConditionValue matching the current project.

        ``'SI'`` for cubic meters, ``'US'`` for mega gallons and ``'IMGD'`` for
        imperial mega gallons — the same split EPANET's own UI applies. Callers that
        need the volume unit itself should use ``getUnitAbbreviation('Nodes', 'Volume')``;
        this exposes the CSV key so numeric conversions can be selected by it.
        """
        if QGISRedProjectUtils.getUnits() == "SI":
            return "SI"
        return "IMGD" if (QGISRedProjectUtils.getFlowUnit() or "").strip().upper() == "IMGD" else "US"

    def getTypeFieldName(self, layer, default=None):
        """Return the element type field of a result layer (NodeType / LinkType / Type).

        Returns ``default`` when the layer has no type column, so callers can skip
        type-dependent filtering rather than build an expression on a missing field.
        """
        return resultTypeField(layer, default=default)

    # ------------------------------------------------------------------ #
    # CSV loading and row lookup                                           #
    # ------------------------------------------------------------------ #

    def loadUnitDefinitions(self):
        cached = QGISRedFieldUtils._unit_definitions
        if cached is not None and isinstance(cached.get("rows"), list):
            return cached

        _CSV_FILENAME = "qgisred_properties_units_decimals.csv"
        csvPath = os.path.join(_plugin_root(), "defaults", _CSV_FILENAME)
        if not os.path.exists(csvPath):
            csvPath = os.path.join(QGISRedFileSystemUtils().getDefaultsFolder(), _CSV_FILENAME)
        rows, prettyNames = [], {}

        if os.path.exists(csvPath):
            try:
                with open(csvPath, 'r', encoding='utf-8-sig', errors='replace') as f:
                    reader = _csv.reader(f, delimiter=',')
                    next(reader)  # skip header
                    for line in reader:
                        if len(line) < 9 or not line[0].strip():
                            continue
                        element   = line[0].strip()
                        fieldName = line[1].strip()
                        prop      = _sentenceCasePrettyName(line[2].strip())
                        si_dec_s  = line[5].strip()
                        us_dec_s  = line[8].strip()
                        row = {
                            "element":         element,
                            "fieldName":       fieldName,
                            "property":        prop,
                            "raw_property":    line[2].strip(),
                            "si_name":         line[3].strip(),
                            "si_abbr":         line[4].strip(),
                            "si_dec":          int(si_dec_s) if si_dec_s.isdigit() else None,
                            "us_name":         line[6].strip(),
                            "us_abbr":         line[7].strip(),
                            "us_dec":          int(us_dec_s) if us_dec_s.isdigit() else None,
                            "condition_value": line[9].strip() if len(line) > 9 else "",
                            "notes":           line[10].strip() if len(line) > 10 else "",
                        }
                        rows.append(row)
                        normEl = element.replace(" ", "")
                        if normEl not in prettyNames:
                            prettyNames[normEl] = {}
                        if fieldName and fieldName not in prettyNames[normEl]:
                            prettyNames[normEl][fieldName] = prop
            except Exception as e:
                QgsMessageLog.logMessage(
                    f"Error loading unit definitions: {e}", "QGISRed", QGIS_WARNING)

        prettyNames["Common"] = dict(_COMMON_PRETTY_NAMES)
        if "ServiceConnection" in prettyNames:
            prettyNames.setdefault("ServiceConnections", prettyNames["ServiceConnection"])

        QGISRedFieldUtils._unit_definitions = {"rows": rows, "prettyNames": prettyNames}
        return QGISRedFieldUtils._unit_definitions

    def _resolveRow(self, element: str, fieldName: str, conditionFeature: str = "") -> dict:
        """Return the CSV row for (element, fieldName) given current project settings.

        Returns {} if the field is inapplicable for the current project configuration
        (e.g. IniQuality / ReactRate when quality model is not Chemical, or Quality
        when quality model is None).
        All condition-dependent lookups (flow unit, pressure unit, quality model,
        headloss formula) are resolved here so callers only need to extract the column.

        ``conditionFeature`` is an optional per-feature attribute value used when the
        CSV row selection depends on a feature-level property (e.g. valve type for
        Setting, curve type for XValue/Yvalue). When omitted, the first matching row
        is returned.
        """
        if fieldName in _CHEMICAL_ONLY_FIELDS:
            if QGISRedProjectUtils.getQualityModel().lower() in _NON_CHEMICAL_MODELS:
                return {}

        if fieldName == "Flow":
            return self._getRowByCondition("Global", "FlowUnits", QGISRedProjectUtils.getFlowUnit())

        if fieldName == "Demand":
            return self._getRowByCondition("Global", "DemandUnits", QGISRedProjectUtils.getFlowUnit())

        if fieldName == "Pressure":
            condVal = "METERS" if QGISRedProjectUtils.getUnits() == "SI" else "PSI"
            return self._getRowByCondition("Global", "PressUnits", condVal)

        if fieldName == "Quality":
            modelLow = QGISRedProjectUtils.getQualityModel().lower()
            if modelLow == "none":
                return {}
            condVal = modelLow.capitalize() if modelLow in ("trace", "age") else "Chemical"
            return self._getRowByCondition(element, "Quality", condVal)

        if conditionFeature:
            row = self._getRowByCondition(element, fieldName, conditionFeature)
        else:
            row = self._getFirstRow(element, fieldName) or self._getFirstRowByProperty(element, fieldName)
        return self._redirectSmallDemandRow(self._redirectVolumeRow(row))

    def _redirectSmallDemandRow(self, row):
        """Resolve rows of single consumption flows (service connections, consumptions...).

        A row whose whole abbreviation is ``See SmallDemandUnits`` takes its unit and its
        decimals from the Global/SmallDemandUnits row of the project flow unit: the same unit
        as any other flow, with more decimals because a dwelling can use less than 0.01 l/s.
        """
        if not row or row["element"] == "Global":
            return row
        abbr = row["si_abbr"] if QGISRedProjectUtils.getUnits() == "SI" else row["us_abbr"]
        if abbr.strip() != _SMALL_DEMAND_UNITS_MARKER:
            return row
        return self._getRowByCondition("Global", "SmallDemandUnits", QGISRedProjectUtils.getFlowUnit()) or row

    def _redirectVolumeRow(self, row):
        """Resolve rows that delegate their unit to the project volume units.

        A row whose whole abbreviation is ``See VolumeUnits`` (e.g. Nodes/Volume, the
        tank volume reported by the simulation) takes its unit name, abbreviation and
        decimals from the Global/VolumeUnits row matching the project, the same way
        Flow and Pressure resolve theirs. Rows with a unit of their own — notably
        Tanks/MinVolume, an input always given in m³/ft³ — are returned untouched.
        """
        if not row or row["element"] == "Global":
            return row
        unitSystem = QGISRedProjectUtils.getUnits()
        abbr = row["si_abbr"] if unitSystem == "SI" else row["us_abbr"]
        if abbr.strip() != _VOLUME_UNITS_MARKER:
            return row
        return self._getRowByCondition("Global", "VolumeUnits", self.getVolumeUnitsCondition()) or row

    def _getFirstRow(self, element, fieldName):
        """Return the CSV row matching (element, fieldName).

        When multiple rows exist for the same (element, fieldName) and all are
        discriminated by the headloss formula (notes == 'HeadLoss formulae'),
        the row matching the project setting is returned.
        """
        normEl = element.replace(" ", "").lower()
        matches = [row for row in self.loadUnitDefinitions().get("rows", [])
                   if row["element"].replace(" ", "").lower() == normEl
                   and row["fieldName"] == fieldName]
        if not matches:
            return {}
        if len(matches) > 1 and all(row["notes"] == "HeadLoss formulae" for row in matches):
            active = QGISRedProjectUtils.getHeadlossFormula()
            for row in matches:
                if row["condition_value"].lower() == active.lower():
                    return row
        return matches[0]

    def _getRowByCondition(self, element, fieldName, conditionValue):
        """Return the CSV row matching (element, fieldName, conditionValue).

        Falls back to the first unconditional row, then to _getFirstRow().
        fieldName comparison is case-insensitive.
        """
        normEl = element.replace(" ", "").lower()
        cvLow  = conditionValue.lower()
        for row in self.loadUnitDefinitions().get("rows", []):
            if row["element"].replace(" ", "").lower() != normEl:
                continue
            if row["fieldName"].lower() != fieldName.lower():
                continue
            if row["condition_value"].lower() == cvLow:
                return row
        for row in self.loadUnitDefinitions().get("rows", []):
            if (row["element"].replace(" ", "").lower() == normEl
                    and row["fieldName"].lower() == fieldName.lower()
                    and not row["condition_value"]):
                return row
        return self._getFirstRow(element, fieldName)

    def _getFirstRowByProperty(self, element, propertyName):
        """Return first CSV row matching (element, property display name), case-insensitive."""
        normEl = element.replace(" ", "").lower()
        propLow = propertyName.lower()
        for row in self.loadUnitDefinitions().get("rows", []):
            if (row["element"].replace(" ", "").lower() == normEl
                    and row["property"].lower() == propLow):
                return row
        return {}

    # ------------------------------------------------------------------ #
    # Private resolution helpers                                           #
    # ------------------------------------------------------------------ #

    def _rowDecimals(self, row, default=2):
        if not row:
            return default
        unitSystem = QGISRedProjectUtils.getUnits()
        chosen = decimalOverrides().get(decimalKey(
            row["element"], row["fieldName"], row.get("raw_property", row["property"]), row["condition_value"], unitSystem))
        if chosen is not None:
            return chosen
        dec = row["si_dec"] if unitSystem == "SI" else row["us_dec"]
        return dec if dec is not None else default

    def _resolveAbbr(self, abbr):
        """Expand 'See X' tokens in an abbreviation string using project settings."""
        if not abbr:
            return abbr
        if _UNIT_MARKER_PREFIX in abbr:
            abbr = abbr.replace(_FLOW_UNITS_MARKER, self._getFlowFieldAbbr())
            abbr = abbr.replace(_SMALL_DEMAND_UNITS_MARKER, self._getFlowFieldAbbr())
            abbr = abbr.replace(_DEMAND_UNITS_MARKER, self._getFlowFieldAbbr())
            abbr = abbr.replace(_PRESSURE_UNITS_MARKER, self._getPressureFieldAbbr())
            abbr = abbr.replace(_VOLUME_UNITS_MARKER, self._getVolumeAbbr())
            abbr = abbr.replace(_MASS_UNITS_MARKER, self._getMassAbbr())
            abbr = abbr.replace(_CURRENCY_MARKER, self._getCurrencyAbbr())
        abbr = re.sub(r'sqr\(([^)]+)\)', r'√\1', abbr)
        abbr = self._formatExponents(abbr)
        return abbr

    def _formatExponents(self, text):
        """Convert ASCII exponent notation to Unicode superscripts (e.g. 'm^2' -> 'm²')."""
        text = re.sub(r'\^\(([0-9/]+)\)', lambda m: m.group(1).translate(_SUPERSCRIPT_TRANSLATION), text)
        text = re.sub(r'\^(\d+)', lambda m: m.group(1).translate(_SUPERSCRIPT_TRANSLATION), text)
        return text

    def _getFlowFieldAbbr(self):
        """Return the flow unit abbreviation for the current project (e.g. 'lps', 'gpm')."""
        flowUnit = QGISRedProjectUtils.getFlowUnit()
        row = self._getRowByCondition("Global", "FlowUnits", flowUnit)
        if row:
            return row["si_abbr"] or row["us_abbr"]
        unitSystem = QGISRedProjectUtils.getUnits()
        row = self._getFirstRow("Global", "FlowUnits")
        if not row:
            return ""
        return row["si_abbr"] if unitSystem == "SI" else row["us_abbr"]

    def _getPressureFieldAbbr(self):
        """Return the pressure unit abbreviation for the current project ('m' or 'psi')."""
        unitSystem = QGISRedProjectUtils.getUnits()
        condVal = "METERS" if unitSystem == "SI" else "PSI"
        row = self._getRowByCondition("Global", "PressUnits", condVal)
        if row:
            return row["si_abbr"] or row["us_abbr"]
        row = self._getFirstRow("Global", "PressUnits")
        if not row:
            return ""
        return row["si_abbr"] if unitSystem == "SI" else row["us_abbr"]

    def _getVolumeAbbr(self):
        """Return the volume unit abbreviation for the current project ('m3', 'MG', 'IMG')."""
        row = self._getRowByCondition("Global", "VolumeUnits", self.getVolumeUnitsCondition())
        if row:
            return row["si_abbr"] or row["us_abbr"]
        row = self._getFirstRow("Global", "VolumeUnits")
        if not row:
            return ""
        unitSystem = QGISRedProjectUtils.getUnits()
        return row["si_abbr"] if unitSystem == "SI" else row["us_abbr"]

    def _getMassAbbr(self):
        """Return the mass unit abbreviation for the current project ('mg' or 'µg')."""
        concUnits = QGISRedProjectUtils.getConcentrationUnits()
        row = self._getRowByCondition("Global", "MassUnits", concUnits)
        if row and row["condition_value"].lower() == concUnits.lower():
            unitSystem = QGISRedProjectUtils.getUnits()
            return row["si_abbr"] if unitSystem == "SI" else row["us_abbr"]
        return ""

    def _getCurrencyAbbr(self):
        """Return the currency abbreviation (first Global/Currency row in the CSV)."""
        row = self._getFirstRow("Global", "Currency")
        if not row:
            return ""
        unitSystem = QGISRedProjectUtils.getUnits()
        return row["si_abbr"] if unitSystem == "SI" else row["us_abbr"]
