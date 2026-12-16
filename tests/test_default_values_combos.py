from unittest.mock import MagicMock, patch

from QGISRed.tools.utils.qgisred_ui_utils import QGISRedUIUtils


def _fill(userFiles):
    combo, label = MagicMock(), MagicMock()
    with patch(
        "QGISRed.tools.utils.qgisred_filesystem_utils.QGISRedFileSystemUtils.getUserDefaultValuesFiles",
        return_value=userFiles,
    ):
        QGISRedUIUtils.fillDefaultValuesCombos([(combo, label)], "Factory")
    return combo, label


class TestFillDefaultValuesCombos:
    def test_offers_the_factory_entry_first_with_an_empty_path_and_then_the_saved_tables(self):
        combo, _ = _fill([("Mine", "/u/Mine.dbf")])
        assert [c.args for c in combo.addItem.call_args_list] == [("Factory", ""), ("Mine", "/u/Mine.dbf")]

    def test_shows_the_combo_and_its_label_when_there_are_saved_tables(self):
        combo, label = _fill([("Mine", "/u/Mine.dbf")])
        combo.setVisible.assert_called_once_with(True)
        label.setVisible.assert_called_once_with(True)

    def test_hides_the_combo_and_its_label_when_there_are_none(self):
        combo, label = _fill([])
        combo.setVisible.assert_called_once_with(False)
        label.setVisible.assert_called_once_with(False)
