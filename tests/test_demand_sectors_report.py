# -*- coding: utf-8 -*-
from unittest.mock import MagicMock, patch

from QGISRed.tools.utils import qgisred_maptip
from QGISRed.ui.digitaltwin import demand_sectors_data as ds_data
from QGISRed.ui.digitaltwin import qgisred_demandsectors_dialog as dialog_module
from QGISRed.ui.digitaltwin.qgisred_demandsectors_dialog import QGISRedDemandSectorsDialog

ANSWER = "\n".join([
    "OK",
    "sector\tSD1\tValid\t2\t1\t1\t0.4\t0.35\t3\tM1\t\tR1",
    "sector\tSD2\tValid\t4\t3\t2\t1.5\t1.25\t0\tM1,M2\tL1\t",
    "meter\tM5\tNotOverElement",
])


def _dialog(answer=ANSWER):
    dialog = QGISRedDemandSectorsDialog.__new__(QGISRedDemandSectorsDialog)
    dialog.tr = lambda text: text
    dialog._identification = ds_data.parse_identification(answer)
    dialog.lbSummary = MagicMock()
    return dialog


def _rows(dialog, index):
    with patch.object(dialog_module, "QLocale") as locale:
        locale.return_value.toString.side_effect = lambda value, fmt, decimals: "{:.3f}".format(value)
        return dict(dialog._reportRows(dialog._identification["sectors"][index]))


def test_the_report_of_a_sector_lists_its_properties():
    dialog = _dialog()
    dialog.kindText = lambda kind: kind

    rows = _rows(dialog, 0)

    assert rows["Nodes"] == "2" and rows["Links"] == "1" and rows["Connections"] == "3"
    assert rows["Base demand (l/s)"] == "0.400" and rows["Average demand (l/s)"] == "0.350"
    assert rows["Frontier meters"] == "M1"
    assert rows["Level meters"] == "-"
    assert rows["Reservoirs and tanks"] == "R1"


def test_the_table_by_sectors_has_a_row_per_sector_and_a_column_per_property():
    dialog = _dialog()
    dialog.kindText = lambda kind: kind

    with patch.object(dialog_module, "QLocale") as locale:
        locale.return_value.toString.side_effect = lambda value, fmt, decimals: "{:.3f}".format(value)
        html = dialog._reportTableHtml(dialog._identification["sectors"])

    assert html.count("<tr>") == 3
    assert "<td>SD2</td>" in html and "M1, M2" in html


def test_the_identifiers_in_the_report_are_escaped():
    dialog = _dialog("OK\nsector\tA<b>\tValid\t1\t1\t1\t1\t1\t0\tM<1\t\t")
    dialog.kindText = lambda kind: kind

    with patch.object(dialog_module, "QLocale") as locale:
        locale.return_value.toString.side_effect = lambda value, fmt, decimals: "{:.3f}".format(value)
        html = dialog._reportHtml(dialog._identification["sectors"][0])

    assert "M&lt;1" in html


def test_every_cause_of_discarding_has_its_own_text():
    dialog = _dialog()
    causes = ["Inactive", "LowFrequency", "NotOverElement", "ClosedLink", "Internal"]

    assert len({dialog.meterIssueText(cause) for cause in causes}) == len(causes)


def test_the_discarded_meters_are_handed_to_the_map_tip_with_their_cause():
    dialog = _dialog()

    with patch.object(dialog_module, "setDiscardedMeterNotes") as setNotes:
        dialog._updateDiscardedMeters()

    setNotes.assert_called_once_with({"M5": dialog.meterIssueText("NotOverElement")})
    dialog.lbSummary.setToolTip.assert_called_once()


def test_an_identification_that_failed_leaves_no_notes():
    dialog = _dialog()
    dialog._identification = None

    with patch.object(dialog_module, "setDiscardedMeterNotes") as setNotes:
        dialog._updateDiscardedMeters()

    setNotes.assert_called_once_with({})


class _Feature(dict):
    pass


def _meterLayer(identifier="qgisred_meters", template=""):
    layer = MagicMock()
    layer.customProperty.return_value = identifier
    layer.mapTipTemplate.return_value = template
    return layer


def test_a_discarded_meter_shows_its_cause_over_the_meters_layer():
    qgisred_maptip.setDiscardedMeterNotes({"M5": "Not <over> a pipe"})
    try:
        note = qgisred_maptip._discardedMeterNote(_meterLayer(), _Feature(MeterID="M5"))
    finally:
        qgisred_maptip.setDiscardedMeterNotes({})

    assert note == "Not &lt;over&gt; a pipe"


def test_other_meters_and_other_layers_show_no_note():
    qgisred_maptip.setDiscardedMeterNotes({"M5": "cause"})
    try:
        assert qgisred_maptip._discardedMeterNote(_meterLayer(), _Feature(MeterID="M1")) == ""
        assert qgisred_maptip._discardedMeterNote(_meterLayer("qgisred_pipes"), _Feature(MeterID="M5")) == ""
        assert qgisred_maptip._discardedMeterNote(_meterLayer(), _Feature()) == ""
    finally:
        qgisred_maptip.setDiscardedMeterNotes({})


def test_without_notes_the_map_tip_adds_nothing():
    assert qgisred_maptip._discardedMeterNote(_meterLayer(), _Feature(MeterID="M5")) == ""


def test_closing_the_dialog_clears_the_notes():
    dialog = QGISRedDemandSectorsDialog.__new__(QGISRedDemandSectorsDialog)

    with patch.object(dialog_module, "setDiscardedMeterNotes") as setNotes, \
            patch.object(dialog_module.QDialog, "closeEvent"):
        dialog.closeEvent(MagicMock())

    setNotes.assert_called_once_with({})
