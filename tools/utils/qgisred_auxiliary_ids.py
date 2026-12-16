# -*- coding: utf-8 -*-
"""Default ids for the features a user draws in the Demand Builder themes.

The network elements get their id from C# when the tools create them, but these themes are
edited with QGIS's own tools, so nothing assigns one. A default-value expression on the id
column does it: the prefix and initial number come from the project's default values, and the
next number is the highest one already used with that prefix plus the shared increment.
"""

import os

from qgis.core import QgsDefaultValue, QgsVectorLayer

# theme type key -> (id column, default value of the prefix, default value of the initial number)
AUXILIARY_ID_SETTINGS = {
    "Consumptions": ("DemID", "ConsumptionPointsPrefix", "InitialConsumptionPointId"),
    "Sectors": ("SectorID", "DemandSectorsPrefix", "InitialDemandSectorId"),
}

INCREMENT_KEY = "IncrementId"
FALLBACK_VALUES = {
    "ConsumptionPointsPrefix": "CP",
    "InitialConsumptionPointId": 1,
    "DemandSectorsPrefix": "DS",
    "InitialDemandSectorId": 1,
    INCREMENT_KEY: 1,
}


def readDefaultValues(projectDirectory, networkName, keys):
    """The text of the given keys in the project's default values table; absent ones are left out."""
    path = os.path.join(projectDirectory, networkName + "_DefaultValues.dbf")
    if not os.path.exists(path):
        return {}
    table = QgsVectorLayer(path, "DefaultValues", "ogr")
    values = {}
    for feature in table.getFeatures():
        attributes = feature.attributes()
        name = str(attributes[1])
        if name in keys:
            values[name] = str(attributes[2])
    return values


def _asInt(text, fallback):
    try:
        number = int(float(str(text).replace(",", ".")))
    except (TypeError, ValueError):
        return fallback
    return number


def buildIdExpression(field, prefix, initialNumber, increment):
    """`prefix || next number`, where the next one follows the highest number in use."""
    quoted = "'" + prefix.replace("'", "''") + "'"
    column = '"%s"' % field
    number = "substr(%s, length(%s) + 1)" % (column, quoted)
    ownIds = "left(%s, length(%s)) = %s AND regexp_match(%s, '^[0-9]+$') > 0" % (column, quoted, quoted, number)
    highest = "maximum(to_int(%s), filter:=%s)" % (number, ownIds)
    return "%s || to_string(coalesce(%s + %d, %d))" % (quoted, highest, increment, initialNumber)


def idSettings(projectDirectory, networkName, themeKey):
    """(field, prefix, initial number, increment) of a theme type, or None when it has no id column."""
    settings = AUXILIARY_ID_SETTINGS.get(themeKey)
    if settings is None:
        return None
    field, prefixKey, initialKey = settings
    values = readDefaultValues(projectDirectory, networkName, (prefixKey, initialKey, INCREMENT_KEY))
    prefix = values.get(prefixKey, "").strip() or FALLBACK_VALUES[prefixKey]
    initialNumber = _asInt(values.get(initialKey), FALLBACK_VALUES[initialKey])
    increment = max(_asInt(values.get(INCREMENT_KEY), FALLBACK_VALUES[INCREMENT_KEY]), 1)
    return field, prefix, initialNumber, increment


def applyAutomaticIds(layer, themeKey, projectDirectory, networkName):
    """Make the layer propose the next id of its theme for every feature added to it."""
    settings = idSettings(projectDirectory, networkName, themeKey)
    if settings is None:
        return False
    field, prefix, initialNumber, increment = settings
    index = layer.fields().indexFromName(field)
    if index == -1:
        return False
    layer.setDefaultValueDefinition(index, QgsDefaultValue(buildIdExpression(field, prefix, initialNumber, increment), False))
    return True
