# -*- coding: utf-8 -*-
OK = "OK"
UNDATED = "UNDATED"
VARIABLES = ("Pressure", "Head", "Quality")


def _clean(text):
    return str(text).replace("\t", " ").replace("\n", " ")


def measured_elements(signals):
    return {str(signal.get("element") or "").lower() for signal in (signals or {}).values()
            if signal.get("hasData") and signal.get("element")}


def build_requests(series, measured, unit_of):
    lines = []
    for index, entry in enumerate(series or []):
        variable = entry.get("variable")
        if variable not in VARIABLES:
            continue
        units = unit_of(variable) or ""
        if variable == "Quality" and "/L" not in units:
            continue
        for position, node in enumerate(entry.get("node_ids") or []):
            if str(node).lower() in measured:
                lines.append("\t".join(("{}:{}".format(index, position), _clean(node), variable, _clean(units))))
    return "\n".join(lines)


def parse_values(text):
    values = {}
    undated = False
    lines = (text or "").split("\n")
    if not lines or lines[0].strip() != OK:
        return values, undated
    for line in lines[1:]:
        columns = line.rstrip("\r").split("\t")
        if len(columns) < 2:
            continue
        if columns[1] == UNDATED:
            undated = True
            continue
        try:
            index, position = (int(part) for part in columns[0].split(":"))
            values[(index, position)] = float(columns[1])
        except ValueError:
            continue
    return values, undated


def attach(series, values):
    shown = 0
    for (index, position), value in sorted(values.items()):
        if not 0 <= index < len(series):
            continue
        points = series[index].get("points") or []
        if 0 <= position < len(points):
            series[index].setdefault("field_points", []).append((points[position][0], value))
            shown += 1
    return shown
