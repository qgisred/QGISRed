# -*- coding: utf-8 -*-
"""Writes the default styles of the criticality layers (defaults/layerStyles/Criticality*.qml.bak).

Run it with the Python of QGIS:  python-qgis scripts/build_criticality_styles.py

The color of a segment is not in the files: the plugin stores in the layer variable
qgisred_criticality_classes a JSON map "segment -> class", and these styles read it.
"""
import os
import sys

from qgis.core import (
    QgsApplication, QgsCategorizedSymbolRenderer, QgsLineSymbol, QgsMapLayer, QgsMarkerSymbol,
    QgsProperty, QgsRendererCategory, QgsVectorLayer
)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from compat import SL_PROP_STROKE_WIDTH  # noqa: E402

FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "defaults", "layerStyles")

# Qualitative palette for neighbouring segments, and the green to red ramp of the ranking
SEGMENT_COLORS = ("#1f78b4", "#ff7f00", "#33a02c", "#6a3d9a", "#b15928", "#e7298a", "#1b9e9e", "#a6761d")
RANK_COLORS = ("#1a9641", "#a6d96a", "#f4d03f", "#fd8d3c", "#d7191c")
RANK_LABELS = ("Very low", "Low", "Medium", "High", "Very high")
GREY = "#9a9a9a"

CLASS = "map_get(json_to_map(@qgisred_criticality_classes), to_string(\"Segment\"))"
# Without the variable (a layer opened outside the plugin) the segment number still tells segments apart
SEGMENT_CLASS = "coalesce(to_string({}), to_string(\"Segment\" % {}))".format(CLASS, len(SEGMENT_COLORS))
RANK_CLASS = "coalesce(to_string({}), 'none')".format(CLASS)


def line(color, width, dashed=False):
    symbol = QgsLineSymbol.createSimple({
        "line_color": color, "line_width": str(width), "capstyle": "round", "joinstyle": "round",
        "line_style": "dash" if dashed else "solid",
    })
    # Service connections are drawn thinner than the pipes of their segment
    symbol.symbolLayer(0).setDataDefinedProperty(
        SL_PROP_STROKE_WIDTH,
        QgsProperty.fromExpression("if(\"LinkType\" = 'ServiceConnection', {}, {})".format(width * 0.4, width)))
    return symbol


def marker(color, size, shape="circle", outline="#ffffff", outlineWidth=0.2):
    return QgsMarkerSymbol.createSimple({
        "name": shape, "color": color, "size": str(size), "outline_color": outline,
        "outline_width": str(outlineWidth),
    })


def links(colors, labels, classExpression):
    expression = (
        "CASE WHEN \"LinkType\" IN ('Pump', 'Valve') THEN 'control' "
        "WHEN \"Segment\" = 0 THEN 'none' ELSE {} END".format(classExpression))
    categories = [QgsRendererCategory(str(i), line(color, 0.9), labels[i]) for i, color in enumerate(colors)]
    categories.append(QgsRendererCategory("control", line("#222222", 1.1), "Pumps and valves"))
    categories.append(QgsRendererCategory("none", line(GREY, 0.4, dashed=True), "Out of the analysis"))
    return QgsCategorizedSymbolRenderer(expression, categories)


def nodes(colors, labels, classExpression):
    expression = (
        "CASE WHEN \"NodeType\" = 'IsolationValve' THEN 'valve' "
        "WHEN \"NodeType\" IN ('Tank', 'Reservoir') THEN 'source' "
        "WHEN \"Segment\" = 0 THEN 'none' ELSE {} END".format(classExpression))
    categories = [QgsRendererCategory(str(i), marker(color, 1.8), labels[i]) for i, color in enumerate(colors)]
    # The isolation valves are the boundaries of the segments
    categories.append(QgsRendererCategory(
        "valve", marker("#ffffff", 3.2, "diamond", "#000000", 0.6), "Isolation valves"))
    categories.append(QgsRendererCategory("source", marker("#222222", 3.4, "square"), "Tanks and reservoirs"))
    categories.append(QgsRendererCategory("none", marker(GREY, 1.2), "Out of the analysis"))
    return QgsCategorizedSymbolRenderer(expression, categories)


def save(name, geometry, renderer):
    layer = QgsVectorLayer(
        "{}?crs=EPSG:25830&field=Id:string&field=LinkType:string&field=NodeType:string&field=Segment:integer"
        .format(geometry), name, "memory")
    layer.setRenderer(renderer)
    path = os.path.join(FOLDER, name + ".qml")
    message, ok = layer.saveNamedStyle(path, QgsMapLayer.StyleCategory.Symbology)
    if not ok:
        sys.exit(message)
    target = path + ".bak"
    if os.path.exists(target):
        os.remove(target)
    os.rename(path, target)
    print(target)


def main():
    application = QgsApplication([], False)
    application.initQgis()
    segmentLabels = ["Segments"] + [" "] * (len(SEGMENT_COLORS) - 1)
    save("CriticalityLinks", "LineString", links(SEGMENT_COLORS, segmentLabels, SEGMENT_CLASS))
    save("CriticalityNodes", "Point", nodes(SEGMENT_COLORS, segmentLabels, SEGMENT_CLASS))
    save("CriticalityRankLinks", "LineString", links(RANK_COLORS, RANK_LABELS, RANK_CLASS))
    save("CriticalityRankNodes", "Point", nodes(RANK_COLORS, RANK_LABELS, RANK_CLASS))
    application.exitQgis()


if __name__ == "__main__":
    main()
