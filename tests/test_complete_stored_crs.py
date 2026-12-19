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
@pytest.mark.parametrize("stored, sent", [
    (("25830", 1.0, "", ""), True),
    (("", 1.0, "", ""), True),
    (("25830", 1.0, "W", "N"), False),
    (("2229", 1.0, "W", "N"), False),
])
def test_metadata_is_completed_only_when_it_has_no_crs_text(stored, sent):
    section = _section([_pipes()])
    actual = ("25830", 1.0, "W2", "N2")
    with patch(SECTION + ".isinstance", create=True, return_value=True), \
            patch(SECTION + ".QGISRedProjectUtils") as utils, \
            patch(SECTION + ".GISRed") as dll:
        utils.crsMetadata.return_value = actual
        utils.readStoredCrs.return_value = stored

        section.completeStoredCrs()

    assert dll.SetCrs.called is sent
    if sent:
        dll.SetCrs.assert_called_once_with("C:/proj", "Net", *actual)


@pytest.mark.mock_only
def test_nothing_is_sent_without_a_pipes_layer():
    section = _section([_pipes("C:/other/Other_Pipes.shp")])
    with patch(SECTION + ".isinstance", create=True, return_value=True), \
            patch(SECTION + ".QGISRedProjectUtils") as utils, \
            patch(SECTION + ".GISRed") as dll:
        utils.readStoredCrs.return_value = ("", 1.0, "", "")
        section.completeStoredCrs()

    dll.SetCrs.assert_not_called()
