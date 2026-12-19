from unittest.mock import MagicMock, patch

import pytest

SECTION = "QGISRed.sections.utils_section"


def _section(canvasCrs, _pipesCrs=None):
    from QGISRed.sections.utils_section import UtilsSection

    section = object.__new__(UtilsSection)
    section.ProjectDirectory = "C:/proj"
    section.NetworkName = "Net"
    canvas = MagicMock()
    canvas.mapSettings.return_value.destinationCrs.return_value = canvasCrs
    section.iface = MagicMock()
    section.iface.mapCanvas.return_value = canvas
    return section, canvas


@pytest.mark.mock_only
def test_same_crs_keeps_the_canvas_length():
    crs = object()
    section, _ = _section(crs, crs)
    with patch(SECTION + ".QGISRedLayerUtils") as utils:
        utils.return_value.getProjectCrs.return_value = crs

        assert section._toPipesUnits(12.5) == 12.5


@pytest.mark.mock_only
def test_other_crs_measures_the_length_in_the_pipes_crs():
    section, canvas = _section(object(), object())
    canvas.center.return_value = MagicMock(x=MagicMock(return_value=10.0), y=MagicMock(return_value=20.0))
    transformed = [MagicMock(), MagicMock()]
    transformed[0].distance.return_value = 3.0
    with patch(SECTION + ".QGISRedLayerUtils") as utils, \
            patch(SECTION + ".QgsCoordinateTransform") as transform, \
            patch(SECTION + ".QgsPointXY") as pointXY:
        utils.return_value.getProjectCrs.return_value = object()
        transform.return_value.transform.side_effect = transformed

        assert section._toPipesUnits(1.0) == 3.0

        pointXY.assert_called_once_with(11.0, 20.0)
