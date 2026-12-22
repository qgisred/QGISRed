# -*- coding: utf-8 -*-
import os
import re

from QGISRed.tools.utils import qgisred_styling_utils

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STYLES_FOLDER = os.path.join(PLUGIN_ROOT, "defaults", "layerStyles")
ANGLE_OPTION = re.compile(r'name="average_angle_length"[^>]*value="([^"]*)"|value="([^"]*)"[^>]*name="average_angle_length"')


LAST_VERTEX_FAMILIES = ("ServiceConnections",)


def _stylesWithMarkerLines():
    for fileName in sorted(os.listdir(STYLES_FOLDER)):
        if not fileName.endswith(".qml.bak") or fileName[:-len(".qml.bak")] in LAST_VERTEX_FAMILIES:
            continue
        with open(os.path.join(STYLES_FOLDER, fileName), encoding="utf-8") as handle:
            values = [first or second for first, second in ANGLE_OPTION.findall(handle.read())]
        if values:
            yield fileName[:-len(".qml.bak")], values


def test_no_central_point_marker_line_averages_the_angle():
    """Averaging over 4 mm made QGIS take 15-25 s to draw a zoomed-out network of short pipes.

    The marker line of the service connections sits on the last vertex and is not slow.
    """
    offenders = {name: values for name, values in _stylesWithMarkerLines() if set(values) != {"0"}}
    assert offenders == {}


def test_every_family_with_a_marker_line_forces_the_reset_of_saved_styles():
    families = {name.lower() for name, _ in _stylesWithMarkerLines()}
    assert families - set(qgisred_styling_utils._FORCED_STYLE_RESET) == set()
