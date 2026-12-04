# -*- coding: utf-8 -*-
from unittest.mock import MagicMock

from QGISRed.ui.digitaltwin import demand_sectors_data as ds_data
from QGISRed.ui.digitaltwin.qgisred_demandsectors_dialog import QGISRedDemandSectorsDialog


def _dialog(state, sectors):
    dialog = QGISRedDemandSectorsDialog.__new__(QGISRedDemandSectorsDialog)
    dialog.outdatedBanner = MagicMock()
    dialog.tr = lambda text: text
    summary = {ds_data.VALID: 0, ds_data.Z: 0, ds_data.UNCONTROLLED: 0, "ignoredMeters": 0, "state": state}
    dialog._identification = {"summary": summary, "sectors": sectors}
    return dialog


def _sector(kind):
    return {"id": "S", "kind": kind, "nodes": 1, "links": 1, "meters": 1, "demand": 1.0}


def test_a_current_sectorization_shows_no_banner():
    dialog = _dialog(ds_data.CURRENT, [_sector(ds_data.VALID)])

    dialog._updateOutdatedBanner()

    dialog.outdatedBanner.hide.assert_called_once_with()
    dialog.outdatedBanner.pushMessage.assert_not_called()


def test_an_outdated_sectorization_shows_a_persistent_warning():
    dialog = _dialog(ds_data.OUTDATED, [_sector(ds_data.VALID)])

    dialog._updateOutdatedBanner()

    _args, kwargs = dialog.outdatedBanner.pushMessage.call_args
    assert kwargs == {"level": 1, "duration": 0}


def test_outdated_sectors_that_cannot_be_updated_are_explained():
    dialog = _dialog(ds_data.OUTDATED, [_sector(ds_data.UNCONTROLLED)])

    dialog._updateOutdatedBanner()

    args, _kwargs = dialog.outdatedBanner.pushMessage.call_args
    assert "cannot be updated" in args[1]
