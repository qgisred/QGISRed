# -*- coding: utf-8 -*-
"""The issues the DLL finds in a sector theme, as it sends them: "Status^Issues^" and a line per issue."""

SEVERITIES = ("Error", "Warning", "Information")
ELEMENTS = ("Link", "Node", "Frontier", "Sector", "Record")
_MARK = "Issues^"


def parseIssues(result):
    """The issues in a result of the DLL, or None when the result carries a plain message.

    Each issue is a line of four fields separated by tabs: severity, kind of element, ids and description.
    """
    if not isinstance(result, str):
        return None
    _, separator, payload = result.strip().partition("^")
    if not separator or not payload.startswith(_MARK):
        return None
    issues = []
    for line in payload[len(_MARK):].split("\n"):
        fields = [field.strip() for field in line.split("\t")]
        if len(fields) != 4:
            continue
        severity, element, ids, description = fields
        issues.append({
            "severity": severity if severity in SEVERITIES else "Information",
            "element": element if element in ELEMENTS else "",
            "ids": [elementId.strip() for elementId in ids.split(",") if elementId.strip()],
            "description": description,
        })
    return issues


def countBySeverity(issues):
    counts = dict.fromkeys(SEVERITIES, 0)
    for issue in issues:
        counts[issue["severity"]] += 1
    return counts


def onlyInformation(issues):
    """True when nothing was found wrong: the DLL then sends a single note saying so."""
    return all(issue["severity"] == "Information" for issue in issues)


def idsFilter(fields, ids):
    """Expression that picks the features with one of the ids in one of the fields."""
    values = ", ".join("'" + elementId.replace("'", "''") + "'" for elementId in ids)
    return " OR ".join('"%s" IN (%s)' % (field, values) for field in fields)
