# -*- coding: utf-8 -*-
OK = "OK"
VALID = "Valid"
Z = "Z"
UNCONTROLLED = "Uncontrolled"
SECTORIZATION = "DemandSectors"
NO_SECTORS = -1
CURRENT = 0
OUTDATED = 1
THEMES = ("Links", "Nodes", "Frontiers", "Polygons", "MultiLinks", "MultiNodes")
LEGEND_ORDER = ("Frontiers", "MultiNodes", "Nodes", "MultiLinks", "Links", "Polygons")
MAX_ID_LENGTH = 31
FORBIDDEN_ID_CHARACTERS = "*,;^|\t\n"
SECTOR_METER_TYPES = ("flowmeter", "countermeter", "levelsensor")


Z_ADJUST_OUTPUTS = "AdjustOutputs"
Z_DISCARD_LEAST_RELEVANT = "DiscardLeastRelevant"
Z_IGNORE_DOWNSTREAM = "IgnoreDownstream"
Z_IGNORE_UPSTREAM = "IgnoreUpstream"
Z_STRATEGIES = (Z_ADJUST_OUTPUTS, Z_DISCARD_LEAST_RELEVANT, Z_IGNORE_DOWNSTREAM, Z_IGNORE_UPSTREAM)
FLOW_DIRECTION_STRATEGIES = (Z_IGNORE_DOWNSTREAM, Z_IGNORE_UPSTREAM)


def build_options(z_limit, z_strategy=Z_ADJUST_OUTPUTS):
    options = "zLimit={}".format(repr(float(z_limit)))
    if z_strategy in Z_STRATEGIES and z_strategy != Z_ADJUST_OUTPUTS:
        options += ";zStrategy={}".format(z_strategy)
    return options


def needs_flow_directions(options):
    return any("zStrategy={}".format(strategy) in (options or "") for strategy in FLOW_DIRECTION_STRATEGIES)


def strategy_availability(capabilities, results_available):
    """Why each strategy cannot be chosen: a reason key, or None when it can."""
    return {
        Z_ADJUST_OUTPUTS: None,
        Z_DISCARD_LEAST_RELEVANT: None if capabilities.get("leastRelevant", True) else "noSignal",
        Z_IGNORE_DOWNSTREAM: None if results_available else "noResults",
        Z_IGNORE_UPSTREAM: None if results_available else "noResults",
    }


def _integer(text):
    try:
        return int(text)
    except ValueError:
        return None


def _number(text):
    try:
        return float(text)
    except ValueError:
        return None


def parse_identification(text):
    lines = [line.rstrip("\r").split("\t") for line in (text or "").split("\n")]
    if not lines or lines[0][0].strip() != OK:
        return None

    summary = {VALID: 0, Z: 0, UNCONTROLLED: 0, "ignoredMeters": 0, "state": NO_SECTORS}
    sectors = []
    discarded_meters = []
    capabilities = {}
    for columns in lines[1:]:
        if columns[0] == "summary" and len(columns) >= 5:
            counts = [_integer(value) for value in columns[1:5]]
            if None not in counts:
                summary = dict(zip((VALID, Z, UNCONTROLLED, "ignoredMeters"), counts))
                state = _integer(columns[5]) if len(columns) > 5 else None
                summary["state"] = state if state in (NO_SECTORS, CURRENT, OUTDATED) else NO_SECTORS
        elif columns[0] == "sector" and len(columns) >= 7:
            nodes, links, meters = _integer(columns[3]), _integer(columns[4]), _integer(columns[5])
            demand = _number(columns[6])
            if columns[1] and None not in (nodes, links, meters, demand):
                sectors.append({"id": columns[1], "kind": columns[2], "nodes": nodes, "links": links,
                                "meters": meters, "demand": demand, **_sector_details(columns[7:], demand)})
        elif columns[0] == "meter" and len(columns) >= 3 and columns[1]:
            discarded_meters.append({"id": columns[1], "reason": columns[2]})
        elif columns[0] == "capability" and len(columns) >= 3:
            capabilities[columns[1]] = columns[2] == "1"
    return {"summary": summary, "sectors": sectors, "discardedMeters": discarded_meters,
            "capabilities": capabilities}


def _id_list(text):
    return [value for value in text.split(",") if value]


def _sector_details(columns, demand):
    columns = columns + [""] * (5 - len(columns))
    average = _number(columns[0])
    connections = _integer(columns[1])
    return {"averageDemand": demand if average is None else average,
            "connections": 0 if connections is None else connections,
            "frontierMeters": _id_list(columns[2]), "levelMeters": _id_list(columns[3]),
            "supplies": _id_list(columns[4])}


def error_message(text):
    return (text or "").replace("Error:", "", 1).strip()


def is_outdated(identification):
    return identification is not None and identification["summary"]["state"] == OUTDATED


def has_written_sectors(identification):
    return identification is not None and identification["summary"]["state"] != NO_SECTORS


def can_create(identification):
    return identification is not None and any(sector["kind"] != UNCONTROLLED for sector in identification["sectors"])


def has_sector_meters(meter_types):
    return any(str(meter_type or "").strip().lower() in SECTOR_METER_TYPES for meter_type in meter_types)


def pending_renames(original_ids, edited_ids):
    renames = {}
    for key, original in original_ids.items():
        edited = (edited_ids.get(key) or "").strip() if key in edited_ids else original
        if edited != original:
            renames[original] = edited
    return renames


def renames_text(renames):
    return "\n".join("{}\t{}".format(old, new) for old, new in renames.items())


def rename_problem(renames, existing_ids):
    """Returns why the renames are not possible, or None. The DLL repeats the checks that decide."""
    final_ids = set()
    for old_id in existing_ids:
        new_id = renames.get(old_id, old_id).strip()
        if not new_id:
            return "empty"
        if len(new_id) > MAX_ID_LENGTH:
            return "tooLong"
        if any(character in new_id for character in FORBIDDEN_ID_CHARACTERS):
            return "characters"
        if new_id.lower() in final_ids:
            return "exists"
        final_ids.add(new_id.lower())
    return None
