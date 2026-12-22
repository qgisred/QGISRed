from unittest.mock import MagicMock, patch

from QGISRed.ui.general import qgisred_projectmanager_dialog as pm_module
from QGISRed.ui.general.qgisred_projectmanager_dialog import QGISRedProjectManagerDialog


def test_opening_a_project_from_the_manager_completes_the_crs_of_that_project(tmp_path):
    dialog = QGISRedProjectManagerDialog.__new__(QGISRedProjectManagerDialog)
    dialog._getSelectedRowInfo = lambda: (True, "Net", str(tmp_path), None)
    dialog.gplFile = str(tmp_path / "projects.gpl")
    dialog.iface = MagicMock()
    dialog.parent = MagicMock()
    dialog.close = lambda: None

    with patch.object(pm_module, "QGISRedProjectIO"), patch.object(pm_module, "QGISRedIdentifierUtils"):
        dialog.openProjectProcess()

    dialog.parent.completeStoredCrs.assert_called_once_with(str(tmp_path), "Net")
