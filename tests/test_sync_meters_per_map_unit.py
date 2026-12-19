import os
from unittest.mock import MagicMock, patch

import pytest

SECTION = "QGISRed.sections.project_management_section"


def _section(layers):
    from QGISRed.sections.project_management_section import ProjectManagementSection

    section = object.__new__(ProjectManagementSection)
    section.ProjectDirectory = "C:/proj"
    section.NetworkName = "Net"
    section.generatePath = lambda folder, name: folder + "/" + name
    section.getLayers = lambda: layers
    section.getLayerPath = lambda layer: layer.path
    return section


def _pipes(path="C:/proj/Net_Pipes.shp"):
    layer = MagicMock()
    layer.path = path
    return layer


@pytest.mark.mock_only
@pytest.mark.parametrize("actual, stored, sent", [
    (("25830", 1.0, "W", "N"), ("25830", 1.0, "", ""), True),
    (("2229", 0.3048, "W", "N"), ("2229", 1.0, "W", "N"), True),
    (("25830", 1.0, "W", "N"), ("25830", 1.0, "W", "N"), False),
])
def test_metadata_is_updated_only_when_the_pipes_crs_disagrees(actual, stored, sent):
    section = _section([_pipes()])
    with patch(SECTION + ".isinstance", create=True, return_value=True), \
            patch(SECTION + ".QGISRedProjectUtils") as utils, \
            patch(SECTION + ".GISRed") as dll:
        utils.crsMetadata.return_value = actual
        utils.readStoredCrs.return_value = stored

        section.syncMetersPerMapUnit()

    assert dll.SetCrs.called is sent
    if sent:
        dll.SetCrs.assert_called_once_with("C:/proj", "Net", *actual)


@pytest.mark.mock_only
def test_nothing_is_sent_without_a_pipes_layer():
    section = _section([_pipes("C:/other/Other_Pipes.shp")])
    with patch(SECTION + ".isinstance", create=True, return_value=True), \
            patch(SECTION + ".GISRed") as dll:
        section.syncMetersPerMapUnit()

    dll.SetCrs.assert_not_called()
