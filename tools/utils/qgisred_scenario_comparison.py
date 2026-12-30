# -*- coding: utf-8 -*-
"""The comparison of two scenarios that the scenario manager leaves for the map.

The DLL writes the layers of a new comparison in a folder of its own, since QGIS may have the previous
ones open; the plugin moves them to their place once it has let go of the old layers.
"""
import os
import shutil

PENDING = "_new"
LAYERS = ("Links", "Nodes")

ADD, REMOVE, CHANGE = "Add", "Remove", "Change"
COLORS = {ADD: "#1a9641", REMOVE: "#d7191c", CHANGE: "#ff8c00"}

LINK_TYPES = ("Pipe", "Valve", "Pump", "ServiceConnection")
NODE_TYPES = ("Junction", "Tank", "Reservoir", "IsolationValve", "Meter", "Hydrant", "WashoutValve", "AirReleaseValve")

# The marker of each type of node, and how thick each type of line is drawn
MARKERS = {"Tank": "square", "Reservoir": "triangle", "IsolationValve": "diamond", "Meter": "pentagon",
           "Hydrant": "star", "WashoutValve": "star", "AirReleaseValve": "star"}
WIDTHS = {"ServiceConnection": 0.5, "Valve": 1.8, "Pump": 1.8}


def layerName(name):
    return "ScenarioComparison_" + name


def layerPath(folder, network, name):
    return os.path.join(folder, "{}_{}.shp".format(network, layerName(name)))


def hasPending(folder):
    return os.path.isdir(os.path.join(folder, PENDING))


def takePending(folder):
    """Replaces the comparison of the folder with the one that waits in it. False if none was waiting."""
    pending = os.path.join(folder, PENDING)
    if not os.path.isdir(pending):
        return False
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            os.remove(path)
    for name in os.listdir(pending):
        shutil.move(os.path.join(pending, name), os.path.join(folder, name))
    shutil.rmtree(pending, ignore_errors=True)
    return True


def scenarioNames(folder, network):
    """The reference scenario and the one compared with it, or two empty names if they are not told."""
    path = os.path.join(folder, network + "_ScenarioComparison.txt")
    try:
        with open(path, encoding="utf-8-sig") as names:
            lines = [line.strip() for line in names.read().splitlines()]
    except OSError:
        return "", ""
    lines += ["", ""]
    return lines[0], lines[1]


def caseExpression(field, values, default):
    """A QGIS expression that gives the value of the map for what the field holds, and the default otherwise."""
    if not values:
        return default
    whens = " ".join("WHEN \"{}\" = '{}' THEN {}".format(field, key, value) for key, value in values.items())
    return "CASE {} ELSE {} END".format(whens, default)


def quoted(text):
    return "'" + text.replace("'", "''") + "'"


def mapTip(typeNames, changeNames, layoutText):
    """The tip of an element that changes: what it is, what happens to it and, if it is modified, what changes."""
    elementType = caseExpression("ElemType", {key: quoted(name) for key, name in typeNames.items()}, "\"ElemType\"")
    change = caseExpression("ChangeType", {key: quoted(name) for key, name in changeNames.items()}, "\"ChangeType\"")
    changes = ("if(coalesce(\"Changes\", '') = '', '', '<br>' || "
               "replace(replace(\"Changes\", 'Layout', {}), '; ', '<br>'))").format(quoted(layoutText))
    return "<b>[% {} %] [% \"ElemID\" %]</b><br><i>[% {} %]</i>[% {} %]".format(elementType, change, changes)
