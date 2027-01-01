# -*- coding: utf-8 -*-
"""An opened .qgz restyles every Inputs layer if it predates the selective restyle, else only the forced families."""
from unittest.mock import MagicMock, patch

import pytest

from QGISRed.tools.utils import qgisred_styling_utils
from QGISRed.tools.utils.qgisred_styling_utils import QGISRedStylingUtils

_SECTION_MOD = "QGISRed.sections.project_management_section"


@pytest.fixture(autouse=True)
def _forcedTable(monkeypatch):
    monkeypatch.setattr(qgisred_styling_utils, "_FORCED_STYLE_RESET", {"pipes": "0.19.4", "valves": "0.20.0"})
    monkeypatch.setattr(qgisred_styling_utils, "SELECTIVE_RESTYLE_FROM_VERSION", "0.19.0")


class TestFamiliesToRestyle:
    @pytest.mark.parametrize("saved", ["", "0.18.1", "0.18.9"])
    def test_a_project_older_than_the_selective_restyle_restyles_everything(self, saved):
        assert QGISRedStylingUtils.familiesToRestyle(saved) is None

    def test_only_the_families_forced_after_the_saved_version(self):
        assert QGISRedStylingUtils.familiesToRestyle("0.19.3") == {"pipes", "valves"}
        assert QGISRedStylingUtils.familiesToRestyle("0.19.4") == {"valves"}

    def test_nothing_when_the_project_is_already_up_to_date(self):
        assert QGISRedStylingUtils.familiesToRestyle("0.20.0") == set()

    def test_the_first_selective_release_already_counts(self):
        assert QGISRedStylingUtils.familiesToRestyle("0.19.0") == {"pipes", "valves"}


def _layer(layerId, fileName):
    layer = MagicMock()
    layer.id.return_value = layerId
    layer.dataProvider.return_value.dataSourceUri.return_value = "C:/proj/" + fileName
    return layer


def _snapshot(savedVersion, currentVersion="0.20.0"):
    from QGISRed.sections.project_management_section import ProjectManagementSection

    section = object.__new__(ProjectManagementSection)
    section.NetworkName = "Net"
    section.ProjectDirectory = "C:/no/such/project"
    section._getPluginVersion = lambda: currentVersion
    inputs = MagicMock()
    inputs.findLayers.return_value = [
        MagicMock(layer=MagicMock(return_value=layer)) for layer in (
            _layer("p", "Net_Pipes.shp"), _layer("v", "Net_Valves.shp"), _layer("j", "Net_Junctions.shp"))
    ]
    with patch(_SECTION_MOD + ".QgsProject") as project, \
            patch(_SECTION_MOD + ".QGISRedLayerUtils.findGroupByIdentifier",
                  side_effect=lambda identifier: inputs if identifier == "qgisred_inputs" else None):
        project.instance.return_value.readEntry.return_value = (savedVersion, True)
        return section._collectOpenSnapshot()["inputs_to_restyle"]


class TestCollectOpenSnapshot:
    def test_an_old_project_restyles_every_input(self):
        assert _snapshot("0.18.1") == [("p", "pipes"), ("v", "valves"), ("j", "junctions")]

    def test_a_project_without_version_restyles_every_input(self):
        assert _snapshot("") == [("p", "pipes"), ("v", "valves"), ("j", "junctions")]

    def test_a_recent_project_restyles_only_the_forced_families(self):
        assert _snapshot("0.19.3") == [("p", "pipes"), ("v", "valves")]
        assert _snapshot("0.19.4") == [("v", "valves")]

    def test_a_project_saved_by_the_running_version_restyles_nothing(self):
        assert _snapshot("0.20.0") == []
