# -*- coding: utf-8 -*-
import json
import os
import zipfile

from QGISRed.tools.utils.qgisred_scenario_repository import activeScenarioName, repositoryPath


def writeRepository(folder, network, index):
    os.makedirs(os.path.join(folder, "Scenarios"))
    with zipfile.ZipFile(repositoryPath(folder, network), "w") as repository:
        repository.writestr("index.json", json.dumps(index))
        repository.writestr("root.bin", b"\x01")


def test_the_active_scenario_is_the_one_the_index_marks(tmp_path):
    writeRepository(str(tmp_path), "net", {"version": 1, "active": 2, "nextId": 3, "scenarios": [
        {"id": 1, "name": "Root", "parent": 0}, {"id": 2, "name": "Summer", "parent": 1}]})

    assert activeScenarioName(str(tmp_path), "net") == "Summer"


def test_a_project_with_no_repository_has_no_active_scenario(tmp_path):
    assert activeScenarioName(str(tmp_path), "net") == ""


def test_a_repository_that_cannot_be_read_gives_no_active_scenario(tmp_path):
    os.makedirs(os.path.join(str(tmp_path), "Scenarios"))
    with open(repositoryPath(str(tmp_path), "net"), "wb") as broken:
        broken.write(b"not a zip")

    assert activeScenarioName(str(tmp_path), "net") == ""


def test_an_index_whose_active_scenario_is_gone_gives_no_name(tmp_path):
    writeRepository(str(tmp_path), "net", {"version": 1, "active": 9, "scenarios": [{"id": 1, "name": "Root", "parent": 0}]})

    assert activeScenarioName(str(tmp_path), "net") == ""
