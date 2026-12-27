# -*- coding: utf-8 -*-
"""Reading and classification of the criticality analysis results written by the DLL."""
import csv
import json
import os
import re

PREFIX = "_Criticality_"
COLOR_COUNT = 8
CLASS_COUNT = 5

# Indicator key -> column of the segments table and of both layers
INDICATORS = ("Demand", "Connects", "Length", "Volume", "Valves", "Unserved", "NoServ", "LowPress")
HYDRAULIC_INDICATORS = ("Unserved", "NoServ", "LowPress")
COUNT_INDICATORS = ("Connects", "Valves", "NoServ", "LowPress")
# As a fraction in the table, shown as a percentage
FRACTION_INDICATORS = ("DemInc", "LenInc")

# What a row of the table can be, as the panel groups them, and the indicators that make sense for each
KIND_OF_UNIT = {"SEGMENT": "SEGMENT", "PIPE": "PIPE", "VALVE": "VALVE", "PUMP": "SOURCE", "TANK": "SOURCE",
                "RESERVOIR": "SOURCE", "FIRE": "FIRE"}
KINDS = ("SEGMENT", "PIPE", "VALVE", "SOURCE", "FIRE")
KIND_INDICATORS = {
    "SEGMENT": INDICATORS,
    "PIPE": INDICATORS,
    "VALVE": INDICATORS + FRACTION_INDICATORS,
    "SOURCE": ("Demand", "Connects") + HYDRAULIC_INDICATORS,
    "FIRE": ("FireLack",) + HYDRAULIC_INDICATORS,
}
SIMULATED_INDICATORS = HYDRAULIC_INDICATORS + ("FireLack",)

# 1000 l/min, the usual flow of a hydrant, in each flow unit of EPANET
FIRE_FLOW = {"LPS": 16.67, "LPM": 1000, "MLD": 1.44, "CMS": 0.0167, "CMH": 60, "CMD": 1440, "CFS": 0.59, "GPM": 264,
             "MGD": 0.38, "IMGD": 0.317, "AFD": 1.17}


def kind_of(row):
    return KIND_OF_UNIT.get(row.get("Unit"), "SEGMENT")


def share(value, total):
    """Percentage of a total; None when there is no total to refer it to."""
    total = float(total or 0)
    return None if total <= 0 else 100.0 * float(value or 0) / total


# The colors of the default styles (scripts/build_criticality_styles.py), for the panel to show the same ones
SEGMENT_COLORS = ("#1f78b4", "#ff7f00", "#33a02c", "#6a3d9a", "#b15928", "#e7298a", "#1b9e9e", "#a6761d")
RANK_COLORS = ("#1a9641", "#a6d96a", "#f4d03f", "#fd8d3c", "#d7191c")


def natural_key(text):
    """Sorts P2 before P10."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(text))]


def ranking(rows, indicator):
    """The rows that affect something, the most critical first, and the ones that affect nothing."""
    def value(row):
        return float(row.get(indicator) or 0)

    def order(row):
        return natural_key(row.get("ElemId") or "") + [int(row["Segment"])]

    ranked = sorted((row for row in rows if value(row) > 0), key=lambda row: (-value(row), order(row)))
    return ranked, sorted((row for row in rows if value(row) <= 0), key=order)


def operations(affected, case):
    """What has to be operated to close a case: the isolation valves to close, the pumps and valves to close, the
    tanks and reservoirs to isolate and what to open to feed what can be recovered."""
    result = {"close": [], "controls": [], "sources": [], "open": []}
    for row in affected:
        if int(row["Segment"]) != case:
            continue
        key = {"TO CLOSE": "close", "TO OPEN": "open"}.get(row["Status"])
        if key == "close":
            key = {"Tank": "sources", "Reservoir": "sources", "Pump": "controls", "Valve": "controls"}.get(
                row.get("ElemType"), "close")
        if key and str(row["Id"]) not in result[key]:
            result[key].append(str(row["Id"]))
    return {key: sorted(ids, key=natural_key) for key, ids in result.items()}


def options_text(options):
    """The "key=value" lines the DLL reads."""
    return "\n".join("{}={}".format(key, value) for key, value in options.items() if value not in (None, ""))


def table_path(folder, network, name):
    return os.path.join(folder, network + PREFIX + name + ".dbf")


def read_table(path):
    """Rows of a DBF file as dictionaries; empty when it does not exist."""
    from qgis.core import QgsVectorLayer

    if not os.path.exists(path):
        return []
    layer = QgsVectorLayer(path, "criticality", "ogr")
    if not layer.isValid():
        return []
    names = [field.name() for field in layer.fields()]
    rows = [{name: _plain(feature[name]) for name in names} for feature in layer.getFeatures()]
    del layer
    return rows


def _plain(value):
    # NULL comes as a null QVariant, which is not None
    if value is None or (hasattr(value, "isNull") and value.isNull()):
        return ""
    return value


def read_options(folder, network):
    return {row["Key"]: str(row["Value"]) for row in read_table(table_path(folder, network, "Options"))}


def neighbour_segments(lines, valves=()):
    """Which segments touch which.

    lines: (segment, start point, end point) of the pipe stretches. valves: (segment, segment) on each side of
    every isolation valve. Segment 0 means "none".
    """
    at_point = {}
    for segment, start, end in lines:
        if not segment:
            continue
        for point in (start, end):
            at_point.setdefault((round(point[0], 3), round(point[1], 3)), set()).add(segment)

    neighbours = {segment: set() for segment, _, _ in lines if segment}
    groups = list(at_point.values()) + [set(pair) for pair in valves if all(pair)]
    for group in groups:
        for segment in group:
            neighbours.setdefault(segment, set()).update(group - {segment})
    return neighbours


def segment_colors(neighbours, count=COLOR_COUNT):
    """A color index for each segment, different from its neighbours' whenever `count` colors allow it."""
    colors = {}
    for segment in sorted(neighbours, key=lambda s: (-len(neighbours[s]), s)):
        used = [colors[other] for other in neighbours[segment] if other in colors]
        free = [color for color in range(count) if color not in used]
        if free:
            # Spread over the palette instead of always reusing the first colors
            colors[segment] = free[segment % len(free)]
        else:
            colors[segment] = min(range(count), key=used.count)
    return colors


def criticality_classes(values, count=CLASS_COUNT):
    """Class 0..count-1 of each segment by the rank of its value; what affects nothing is always 0.

    Ranks, not equal intervals: one big segment would otherwise leave all the rest in the lowest class.
    """
    levels = sorted({value for value in values.values() if value > 0})
    classes = {}
    for segment, value in values.items():
        if value <= 0:
            classes[segment] = 0
        elif len(levels) == 1:
            classes[segment] = count - 1
        else:
            classes[segment] = round(levels.index(value) * (count - 1) / (len(levels) - 1))
    return classes


def class_ranges(values, classes):
    """Class -> (lowest, highest) value in it."""
    ranges = {}
    for segment, number in classes.items():
        low, high = ranges.get(number, (values[segment], values[segment]))
        ranges[number] = (min(low, values[segment]), max(high, values[segment]))
    return ranges


def encode_classes(classes):
    """The layer variable the styles read: a JSON map from segment to class."""
    return json.dumps({str(segment): classes[segment] for segment in sorted(classes)}, separators=(",", ":"))


def write_csv(path, headers, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(headers)
        writer.writerows(rows)


def is_outdated(project_folder, network, results_folder):
    """True when a network file changed after the analysis was written."""
    reference = table_path(results_folder, network, "Segments")
    if not os.path.exists(reference):
        return False
    written = os.path.getmtime(reference)
    prefix = network + "_"
    with os.scandir(project_folder) as entries:
        for entry in entries:
            if not entry.is_file() or not entry.name.startswith(prefix):
                continue
            if entry.name.lower().endswith((".shp", ".dbf")) and entry.stat().st_mtime > written:
                return True
    return False
