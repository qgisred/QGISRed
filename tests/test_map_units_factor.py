from unittest.mock import MagicMock, patch

import pytest

from QGISRed.tools.utils.qgisred_project_utils import QGISRedProjectUtils

METERS_PER_US_FOOT = 1200.0 / 3937.0
MODULE = "QGISRed.tools.utils.qgisred_project_utils"


def _crs(valid=True, geographic=False):
    crs = MagicMock()
    crs.isValid.return_value = valid
    crs.isGeographic.return_value = geographic
    return crs


@pytest.mark.mock_only
@pytest.mark.parametrize("valid, geographic, metersPerUnit, expected", [
    (True, False, 1.0, 1.0),
    (True, False, METERS_PER_US_FOOT, METERS_PER_US_FOOT),
    (True, True, 111000.0, 1.0),
    (False, False, 5.0, 1.0),
    (True, False, 0.0, 1.0),
])
def test_meters_per_map_unit(valid, geographic, metersPerUnit, expected):
    with patch(MODULE + ".QgsUnitTypes") as unitTypes:
        unitTypes.fromUnitToUnitFactor.return_value = metersPerUnit
        assert QGISRedProjectUtils.metersPerMapUnit(_crs(valid, geographic)) == pytest.approx(expected)


@pytest.mark.mock_only
def test_no_crs_means_one():
    assert QGISRedProjectUtils.metersPerMapUnit(None) == 1.0


@pytest.mark.mock_only
@pytest.mark.parametrize("epsg, authid", [("25830", "EPSG:25830"), ("EPSG:2229", "EPSG:2229")])
def test_epsg_is_turned_into_an_authid(epsg, authid):
    with patch(MODULE + ".QgsCoordinateReferenceSystem") as crsClass, \
            patch.object(QGISRedProjectUtils, "metersPerMapUnit", return_value=2.0) as meters:
        assert QGISRedProjectUtils.metersPerMapUnitForEpsg(epsg) == 2.0
        crsClass.assert_called_once_with(authid)
        meters.assert_called_once_with(crsClass.return_value)


def test_stored_crs_is_read_from_the_metadata(tmp_path):
    (tmp_path / "Net_Metadata.txt").write_text(
        "<GISRed><EPSG>3857</EPSG><MetersPerMapUnit>0.3048006096</MetersPerMapUnit>"
        "<CrsWkt>PROJCS[&quot;X&quot;]</CrsWkt><CrsName>Some CRS</CrsName></GISRed>",
        encoding="utf-8",
    )

    epsg, metersPerMapUnit, wkt, name = QGISRedProjectUtils.readStoredCrs(str(tmp_path), "Net")

    assert (epsg, wkt, name) == ("3857", 'PROJCS["X"]', "Some CRS")
    assert metersPerMapUnit == pytest.approx(0.3048006096)


def test_old_metadata_has_no_crs_beyond_the_epsg(tmp_path):
    (tmp_path / "Net_Metadata.txt").write_text("<GISRed><EPSG>25830</EPSG></GISRed>", encoding="utf-8")

    assert QGISRedProjectUtils.readStoredCrs(str(tmp_path), "Net") == ("25830", 1.0, "", "")


def test_missing_or_broken_metadata_means_nothing_stored(tmp_path):
    assert QGISRedProjectUtils.readStoredCrs(str(tmp_path), "Net") == ("", 1.0, "", "")
    (tmp_path / "Net_Metadata.txt").write_text("not xml", encoding="utf-8")
    assert QGISRedProjectUtils.readStoredCrs(str(tmp_path), "Net") == ("", 1.0, "", "")


@pytest.mark.mock_only
def test_crs_metadata_collects_the_four_values():
    crs = MagicMock()
    crs.authid.return_value = "EPSG:25830"
    crs.description.return_value = "ETRS89 / UTM 30N"
    with patch.object(QGISRedProjectUtils, "metersPerMapUnit", return_value=1.0), \
            patch.object(QGISRedProjectUtils, "crsToWkt", return_value="WKT"):
        assert QGISRedProjectUtils.crsMetadata(crs) == ("25830", 1.0, "WKT", "ETRS89 / UTM 30N")
