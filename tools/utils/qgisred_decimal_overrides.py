# -*- coding: utf-8 -*-
"""Decimals the user chose for the project, kept by C# in the project's default values table.

C# writes one row per changed decimal in `<network>_DefaultValues.dbf` with the group `Decimals`.
The name is the CSV row (element|field|property|condition) plus the unit system, so the value
replaces the one in qgisred_properties_units_decimals.csv for exactly that row.
"""

import os

from qgis.core import QgsProject, QgsVectorLayer

DECIMALS_GROUP = "Decimals"
_PIPES_SUFFIX = "_Pipes.shp"

_cache = {"path": None, "stamp": None, "values": {}}


def decimalKey(element, fieldName, prop, condition, unitSystem):
    return "|".join((element, fieldName, prop, condition, unitSystem))


def projectDefaultValuesPath():
    """The default values table of the project that is open, or '' when there is none."""
    for layer in QgsProject.instance().mapLayers().values():
        source = layer.source().split("|")[0]
        name = os.path.basename(source)
        if name.endswith(_PIPES_SUFFIX):
            return os.path.join(os.path.dirname(source), name[:-len(_PIPES_SUFFIX)] + "_DefaultValues.dbf")
    return ""


def _readTable(path):
    values = {}
    table = QgsVectorLayer(path, "DefaultValues", "ogr")
    for feature in table.getFeatures():
        attributes = feature.attributes()
        if str(attributes[0]) != DECIMALS_GROUP:
            continue
        try:
            values[str(attributes[1])] = int(str(attributes[2]))
        except ValueError:
            continue
    return values


def decimalOverrides(path=None):
    """{key: decimals} of the project; read again only when the table changes on disk."""
    path = projectDefaultValuesPath() if path is None else path
    if not path or not os.path.exists(path):
        return {}
    stamp = os.path.getmtime(path)
    if _cache["path"] != path or _cache["stamp"] != stamp:
        _cache.update(path=path, stamp=stamp, values=_readTable(path))
    return _cache["values"]
