# -*- coding: utf-8 -*-
import os
from xml.etree import ElementTree

from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsUnitTypes

_AMERICAN_UNITS = frozenset(["CFS", "GPM", "MGD", "IMGD", "AFD"])
# How each EPANET flow unit is written after a value
_FLOW_UNIT_SYMBOLS = {
    "LPS": "l/s",
    "LPM": "l/min",
    "MLD": "ML/d",
    "CMS": "m³/s",
    "CMH": "m³/h",
    "CMD": "m³/d",
    "CFS": "cfs",
    "GPM": "gpm",
    "MGD": "mgd",
    "IMGD": "Imgd",
    "AFD": "ac-ft/d",
}


class QGISRedProjectUtils:
    """Read-only access to QGISRed project settings stored in QgsProject."""

    @staticmethod
    def getQualityModel() -> str:
        """Return the quality model type: 'Chemical', 'Age', 'Trace', or 'None'."""
        model, _ = QgsProject.instance().readEntry("QGISRed", "project_qualitymodel", "Chemical")
        return model

    @staticmethod
    def getChemicalLabel() -> str:
        """Return the chemical substance label defined in Analysis Options, or ''."""
        label, _ = QgsProject.instance().readEntry("QGISRed", "project_chemicallabel", "")
        return label.strip()

    @staticmethod
    def isChlorineQuality() -> bool:
        """True when the simulated chemical is chlorine, going by the label the user typed."""
        if QGISRedProjectUtils.getQualityModel().upper() != "CHEMICAL":
            return False
        label = QGISRedProjectUtils.getChemicalLabel().lower()
        return label in ("cl", "cl2") or "chlor" in label or "clor" in label

    @staticmethod
    def getTraceNode() -> str:
        """Return the Trace source node ID defined in Analysis Options, or ''."""
        node, _ = QgsProject.instance().readEntry("QGISRed", "project_tracenode", "")
        return node.strip()

    @staticmethod
    def getQualityDisplayName() -> str:
        """Return the display name for the Quality result field based on the quality model."""
        model = QGISRedProjectUtils.getQualityModel().upper()
        if model == "AGE":
            return QCoreApplication.translate("QGISRedProjectUtils", "Age")
        if model == "TRACE":
            node = QGISRedProjectUtils.getTraceNode()
            label = QCoreApplication.translate("QGISRedProjectUtils", "Trace %1").replace("%1", str(node)).strip()
            return label if node else QCoreApplication.translate("QGISRedProjectUtils", "Trace")
        label = QGISRedProjectUtils.getChemicalLabel()
        return label if label else QCoreApplication.translate("QGISRedProjectUtils", "Chemical")

    @staticmethod
    def showReactRate() -> bool:
        """Return True if ReactRate should be shown (Chemical quality simulation only)."""
        return QGISRedProjectUtils.getQualityModel().upper() not in ("NONE", "AGE", "TRACE")

    @staticmethod
    def getUnits() -> str:
        """Return 'SI' or 'US' based on the project flow unit setting."""
        units, _ = QgsProject.instance().readEntry("QGISRed", "project_units", "LPS")
        return "US" if units in _AMERICAN_UNITS else "SI"

    @staticmethod
    def unitSystemOfFlowUnit(flowUnit) -> str:
        return "US" if flowUnit in _AMERICAN_UNITS else "SI"

    @staticmethod
    def metersPerMapUnit(crs) -> float:
        if crs is None or not crs.isValid() or crs.isGeographic():
            return 1.0
        factor = QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), QgsUnitTypes.DistanceMeters)
        return factor if factor > 0 else 1.0

    @staticmethod
    def metersPerMapUnitForEpsg(epsg) -> float:
        code = str(epsg)
        crs = QgsCoordinateReferenceSystem(code if ":" in code else "EPSG:" + code)
        return QGISRedProjectUtils.metersPerMapUnit(crs)

    @staticmethod
    def crsToWkt(crs) -> str:
        variant = getattr(QgsCoordinateReferenceSystem, "WKT1_ESRI", None)
        if variant is None:
            variant = QgsCoordinateReferenceSystem.WktVariant.WKT1_ESRI
        return crs.toWkt(variant)

    @staticmethod
    def crsMetadata(crs):
        """The four values the DLL stores for a CRS: code, metres per map unit, WKT and name."""
        return (
            crs.authid().replace("EPSG:", ""),
            QGISRedProjectUtils.metersPerMapUnit(crs),
            QGISRedProjectUtils.crsToWkt(crs),
            crs.description(),
        )

    @staticmethod
    def readStoredCrs(projectDirectory, networkName):
        path = os.path.join(projectDirectory, networkName + "_Metadata.txt")
        try:
            root = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError):
            return "", 1.0, "", ""

        def text(tag):
            node = root.find(tag)
            return (node.text or "").strip() if node is not None else ""

        try:
            metersPerMapUnit = float(text("MetersPerMapUnit"))
        except ValueError:
            metersPerMapUnit = 1.0
        return text("EPSG"), metersPerMapUnit, text("CrsWkt"), text("CrsName")

    @staticmethod
    def getFlowUnit() -> str:
        """Return the raw flow unit code stored in the project (e.g. 'LPS', 'GPM')."""
        units, _ = QgsProject.instance().readEntry("QGISRed", "project_units", "LPS")
        return units

    @staticmethod
    def getFlowUnitSymbol() -> str:
        """The project's flow unit as it is written after a value, e.g. 'l/s' or 'gpm'."""
        flowUnit = QGISRedProjectUtils.getFlowUnit()
        return _FLOW_UNIT_SYMBOLS.get(flowUnit.upper(), flowUnit.lower())

    @staticmethod
    def getConcentrationUnits() -> str:
        """Return concentration units string, e.g. 'mg/L' or 'µg/L'."""
        units, _ = QgsProject.instance().readEntry("QGISRed", "project_concentrationunits", "mg/L")
        return units

    @staticmethod
    def getHeadlossFormula() -> str:
        """Return the headloss formula code stored in the project (e.g. 'D-W', 'H-W')."""
        formula, _ = QgsProject.instance().readEntry("QGISRed", "project_headloss", "D-W")
        return formula
