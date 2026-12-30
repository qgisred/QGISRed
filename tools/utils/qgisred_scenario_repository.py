# -*- coding: utf-8 -*-
"""What the plugin reads from the scenario repository that the scenario manager keeps in the project."""
import json
import os
import zipfile


def repositoryPath(projectDirectory, networkName):
    return os.path.join(projectDirectory, "Scenarios", networkName + "_Scenarios.qrs")


def activeScenarioName(projectDirectory, networkName):
    """The name of the scenario that the files of the project hold, or "" when the project has no repository."""
    path = repositoryPath(projectDirectory, networkName)
    if not os.path.isfile(path):
        return ""
    try:
        with zipfile.ZipFile(path) as repository:
            index = json.loads(repository.read("index.json").decode("utf-8-sig"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return ""
    active = index.get("active", 0)
    for scenario in index.get("scenarios", []):
        if scenario.get("id") == active:
            return scenario.get("name", "")
    return ""
