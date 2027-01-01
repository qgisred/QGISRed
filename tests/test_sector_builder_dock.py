# -*- coding: utf-8 -*-
"""Logic of the sector builder dialog, with the widgets and the DLL replaced by fakes."""
import os
from unittest.mock import MagicMock

import pytest


class FakeCombo:
    """The part of a QComboBox that the dialog uses."""

    def __init__(self, items=()):
        self.items = [(item, item) for item in items]
        self.index = 0 if self.items else -1
        self.enabled = None

    def blockSignals(self, block):
        return False

    def clear(self):
        self.items = []
        self.index = -1

    def addItem(self, text, data=None):
        self.items.append((text, data))
        if self.index < 0:
            self.index = 0

    def addItems(self, texts):
        for text in texts:
            self.addItem(text)

    def count(self):
        return len(self.items)

    def itemText(self, index):
        return self.items[index][0]

    def itemData(self, index):
        return self.items[index][1]

    def currentIndex(self):
        return self.index

    def setCurrentIndex(self, index):
        self.index = index

    def currentText(self):
        return self.items[self.index][0] if 0 <= self.index < len(self.items) else ""

    def currentData(self):
        return self.items[self.index][1] if 0 <= self.index < len(self.items) else None

    def setEnabled(self, enabled):
        self.enabled = enabled

    def texts(self):
        return [text for text, _ in self.items]


@pytest.fixture
def module():
    # Imported here, not at module level: see the same note in test_auto_tree_info.py.
    from QGISRed.ui.tools import qgisred_sectorbuilder_dock

    return qgisred_sectorbuilder_dock


@pytest.fixture
def dialog(module, tmp_path):
    dialog = module.QGISRedSectorBuilderDock.__new__(module.QGISRedSectorBuilderDock)
    dialog.tr = lambda text: text
    dialog.ProjectDirectory = str(tmp_path)
    dialog.NetworkName = "Network"
    for combo in ("cbSectorization", "cbFromTheme", "cbToTheme", "cbCheckTheme", "cbSourceTheme"):
        setattr(dialog, combo, FakeCombo())
    for widget in ("twCurrentThemes", "btDeleteSectorization", "btCreateTheme", "btDeleteTheme", "btCreateComplete",
                   "btCheckTheme", "btUpdateThemes"):
        setattr(dialog, widget, MagicMock())
    dialog.twCurrentThemes.selectedItems.return_value = []
    dialog.twCurrentThemes.topLevelItemCount.return_value = 0
    dialog._showWarning = MagicMock()
    dialog._showError = MagicMock()
    dialog._showInfo = MagicMock()
    return dialog


@pytest.fixture
def dll(module, monkeypatch):
    dll = MagicMock()
    monkeypatch.setattr(module, "GISRed", dll)
    return dll


def sectorizationFolder(dialog, name):
    folder = os.path.join(dialog.ProjectDirectory, "Auxiliary Layers", "Sectors", name)
    os.makedirs(folder)
    return folder


# ----------------------------------------------------------
# Sectorizations of the project
# ----------------------------------------------------------
def test_the_sectorizations_are_the_folders_of_the_project_in_alphabetical_order(dialog):
    for name in ("zones", "Alpha", "beta"):
        sectorizationFolder(dialog, name)
    open(os.path.join(dialog.ProjectDirectory, "Auxiliary Layers", "Sectors", "notes.txt"), "w").close()
    dialog._refreshCurrentThemes = MagicMock()

    dialog._loadSectorizations()

    assert dialog.cbSectorization.texts() == ["Alpha", "beta", "zones"]
    assert dialog.cbSectorization.currentText() == "Alpha"


def test_a_project_without_sectorizations_leaves_the_list_empty(dialog):
    dialog._refreshCurrentThemes = MagicMock()

    dialog._loadSectorizations()

    assert dialog.cbSectorization.texts() == []
    assert dialog._currentSectorization() == ""


def test_reloading_keeps_the_sectorization_that_was_selected(dialog):
    for name in ("Alpha", "Beta"):
        sectorizationFolder(dialog, name)
    dialog._refreshCurrentThemes = MagicMock()
    dialog._loadSectorizations()
    dialog.cbSectorization.setCurrentIndex(1)

    dialog._loadSectorizations()

    assert dialog.cbSectorization.currentText() == "Beta"


# ----------------------------------------------------------
# Themes and their status
# ----------------------------------------------------------
def test_the_status_of_each_theme_is_read_from_the_answer_of_the_dll(dialog):
    statuses = dialog._extractThemeStatuses("Success^Frontiers=filled|Links=empty|Nodes=missing")

    assert statuses == {"frontiers": "filled", "links": "empty", "nodes": "missing"}


@pytest.mark.parametrize("status, expected", [
    ("filled", "filled"), ("FILLED", "filled"), (" empty ", "empty"), ("missing", "missing"), ("", "missing"),
    (None, "missing"), ("other", "other"),
])
def test_the_status_is_normalised(dialog, status, expected):
    assert dialog._normaliseThemeStatus(status) == expected


def test_only_the_filled_themes_are_offered_as_origin_and_only_the_unfilled_ones_as_destination(dialog):
    dialog._refreshCombos({"frontiers": "filled", "links": "empty", "nodes": "filled"})

    assert dialog.cbFromTheme.texts() == ["Frontiers", "Nodes"]
    assert dialog.cbSourceTheme.texts() == ["Frontiers", "Nodes"]
    assert dialog.cbToTheme.texts() == ["Links", "MultiLinks", "MultiNodes", "Polygons"]
    assert dialog.cbCheckTheme.texts() == ["Frontiers", "Links", "Nodes"]


def test_refreshing_the_combos_keeps_the_theme_that_was_selected(dialog):
    dialog._refreshCombos({"frontiers": "filled", "nodes": "filled"})
    dialog.cbFromTheme.setCurrentIndex(1)

    dialog._refreshCombos({"frontiers": "filled", "nodes": "filled", "links": "filled"})

    assert dialog.cbFromTheme.currentText() == "Nodes"


def test_without_a_sectorization_nothing_can_be_done(dialog):
    dialog._updateControls()

    for button in (dialog.btDeleteSectorization, dialog.btCreateTheme, dialog.btDeleteTheme, dialog.btCreateComplete,
                   dialog.btCheckTheme, dialog.btUpdateThemes):
        button.setEnabled.assert_called_once_with(False)


def test_creating_or_completing_needs_an_origin_and_a_destination(dialog):
    dialog.cbSectorization.addItem("Zones")
    dialog._refreshCombos({"links": "empty"})

    dialog._updateControls()

    dialog.btCreateComplete.setEnabled.assert_called_once_with(False)
    dialog.btCheckTheme.setEnabled.assert_called_once_with(True)
    dialog.btUpdateThemes.setEnabled.assert_called_once_with(False)


# ----------------------------------------------------------
# Calls to the DLL
# ----------------------------------------------------------
def test_each_operation_reaches_its_export_with_the_project_and_its_arguments(dialog, dll):
    dialog._callBuilderMethod("CreateDemandSectorization", sectorizationName="Zones")
    dialog._callBuilderMethod("GetDemandSectorThemes", sectorizationName="Zones")
    dialog._callBuilderMethod("CreateRemoveDemandSectorTheme", sectorizationName="Zones", themeType="Links")
    dialog._callBuilderMethod("CheckDemandSectorTheme", sectorizationName="Zones", themeType="Nodes")
    dialog._callBuilderMethod("CreateCompleteDemandSectorTheme", sectorizationName="Zones", sourceThemeType="Frontiers",
                              destinationThemeType="Links")
    dialog._callBuilderMethod("UpdateDemandSectorThemesFromSource", sectorizationName="Zones", sourceThemeType="Links")

    project = (dialog.ProjectDirectory, "Network")
    dll.CreateDemandSectorization.assert_called_once_with(*project, "Zones")
    dll.GetDemandSectorThemes.assert_called_once_with(*project, "Zones")
    dll.CreateRemoveDemandSectorTheme.assert_called_once_with(*project, "Zones", "Links")
    dll.CheckDemandSectorTheme.assert_called_once_with(*project, "Zones", "Nodes")
    dll.CreateCompleteDemandSectorTheme.assert_called_once_with(*project, "Zones", "Frontiers", "Links")
    dll.UpdateDemandSectorThemesFromSource.assert_called_once_with(*project, "Zones", "Links")


def test_an_unknown_operation_is_a_failure_with_its_message(dialog, dll):
    result = dialog._callBuilderMethod("Unknown")

    assert not dialog._operationSucceeded(result)
    assert "Unknown" in dialog._resultMessage(result)


def test_an_exception_of_the_dll_is_a_failure_with_its_message(dialog, dll):
    dll.CheckDemandSectorTheme.side_effect = RuntimeError("the library is not loaded")

    result = dialog._callBuilderMethod("CheckDemandSectorTheme", sectorizationName="Zones", themeType="Links")

    assert not dialog._operationSucceeded(result)
    assert dialog._resultMessage(result) == "the library is not loaded"


@pytest.mark.parametrize("result, message", [
    ("Error^La sectorización 'Zones' no existe.", "La sectorización 'Zones' no existe."),
    ("Success^ No se han encontrado incoherencias. ", "No se han encontrado incoherencias."),
    ("A text without status", "A text without status"),
    (None, ""),
])
def test_the_message_is_what_follows_the_status(dialog, result, message):
    assert dialog._resultMessage(result) == message


# ----------------------------------------------------------
# Create a sectorization
# ----------------------------------------------------------
def askingFor(module, monkeypatch, name, accepted=True):
    inputDialog = MagicMock()
    inputDialog.getText.return_value = (name, accepted)
    monkeypatch.setattr(module, "QInputDialog", inputDialog)


def test_cancelling_the_name_creates_nothing(dialog, dll, module, monkeypatch):
    askingFor(module, monkeypatch, "Zones", accepted=False)

    dialog._onCreateSectorization()

    dll.CreateDemandSectorization.assert_not_called()


def test_an_empty_name_is_refused_without_calling_the_dll(dialog, dll, module, monkeypatch):
    askingFor(module, monkeypatch, "   ")

    dialog._onCreateSectorization()

    dll.CreateDemandSectorization.assert_not_called()
    dialog._showWarning.assert_called_once()


def test_a_name_already_used_is_refused_whatever_its_case(dialog, dll, module, monkeypatch):
    dialog.cbSectorization.addItem("Zones")
    askingFor(module, monkeypatch, "zones")

    dialog._onCreateSectorization()

    dll.CreateDemandSectorization.assert_not_called()
    dialog._showWarning.assert_called_once()


def test_the_error_of_the_dll_is_shown_as_it_comes(dialog, dll, module, monkeypatch):
    askingFor(module, monkeypatch, "Zones")
    dll.CreateDemandSectorization.return_value = "Error^Este nombre de sectorización está reservado."

    dialog._onCreateSectorization()

    dialog._showError.assert_called_once_with("Create sectorization", "Este nombre de sectorización está reservado.")


def test_a_created_sectorization_is_selected_and_opened(dialog, dll, module, monkeypatch):
    askingFor(module, monkeypatch, " Zones ")
    dialog._openSectorizationGroup = MagicMock()
    dialog._refreshCurrentThemes = MagicMock()

    def create(directory, network, name):
        sectorizationFolder(dialog, name)
        return "Success^" + name

    dll.CreateDemandSectorization.side_effect = create

    dialog._onCreateSectorization()

    dll.CreateDemandSectorization.assert_called_once_with(dialog.ProjectDirectory, "Network", "Zones")
    assert dialog.cbSectorization.currentText() == "Zones"
    dialog._openSectorizationGroup.assert_called_once_with("Zones")
    dialog._showError.assert_not_called()


# ----------------------------------------------------------
# Check a theme
# ----------------------------------------------------------
def test_checking_without_a_sectorization_only_warns(dialog, dll):
    dialog._onCheck()

    dll.CheckDemandSectorTheme.assert_not_called()
    dialog._showWarning.assert_called_once()


def test_checking_asks_the_dll_about_the_selected_theme_and_shows_its_answer(dialog, dll):
    dialog.cbSectorization.addItem("Zones")
    dialog.cbCheckTheme.addItem("Links", "Links")
    dialog._refreshCurrentThemes = MagicMock()
    dialog._selectTreeTheme = MagicMock()
    dialog._showOperationResult = MagicMock()
    dll.CheckDemandSectorTheme.return_value = "Error^Issues^Error\tLink\tP1\tLa línea 'P1' no tiene geometría."

    dialog._onCheck()

    dll.CheckDemandSectorTheme.assert_called_once_with(dialog.ProjectDirectory, "Network", "Zones", "Links")
    title, result = dialog._showOperationResult.call_args.args
    assert result == dll.CheckDemandSectorTheme.return_value
    assert dialog._showOperationResult.call_args.kwargs["errorByDefault"] is True
    assert dialog._showOperationResult.call_args.kwargs["theme"] == "Links"


ISSUES = "Error^Issues^Error\tLink\tP1\tSin sector.\nWarning\tRecord\t3\tSin geometría."


@pytest.fixture
def panel(dialog):
    dialog._showIssues = MagicMock()
    dialog._clearIssues = MagicMock()
    return dialog


def test_the_issues_of_a_check_go_to_the_list_without_any_other_message(panel):
    panel._showOperationResult("Check sector theme", ISSUES, errorByDefault=True, theme="Links")

    theme, issues = panel._showIssues.call_args.args
    assert theme == "Links"
    assert [issue["ids"] for issue in issues] == [["P1"], ["3"]]
    panel._showError.assert_not_called()
    panel._showInfo.assert_not_called()


def test_an_action_stopped_by_the_issues_of_its_source_theme_lists_them_and_says_where(panel):
    panel._showOperationResult("Update sector themes", ISSUES, errorByDefault=True, theme="Links")

    assert panel._showIssues.call_args.args[0] == "Links"
    title, message = panel._showError.call_args.args
    assert title == "Update sector themes"
    assert "Links" in message


def test_a_theme_with_nothing_wrong_says_so_and_empties_the_list(panel):
    panel._showOperationResult("Check sector theme", "Success^Issues^Information\tNone\t\tSin incoherencias.",
                               theme="Links")

    panel._showIssues.assert_not_called()
    panel._clearIssues.assert_called_once()
    panel._showInfo.assert_called_once_with("Check sector theme", "Sin incoherencias.")


def test_a_plain_error_of_a_check_empties_the_list_of_the_previous_one(panel):
    panel._showOperationResult("Check sector theme", "Error^La sectorización 'Zonas' no existe.",
                               errorByDefault=True, theme="Links")

    panel._clearIssues.assert_called_once()
    panel._showError.assert_called_once_with("Check sector theme", "La sectorización 'Zonas' no existe.")


def test_the_summary_counts_each_severity_with_its_singular(dialog):
    summary = dialog._issuesSummary({"Error": 1, "Warning": 3, "Information": 0})

    assert "1 error" in summary and "3 warnings" in summary and "note" not in summary


@pytest.mark.parametrize("issue,text", [
    ({"element": "Link", "ids": ["P1", "P2"], "description": "Se tocan."}, "P1, P2: Se tocan."),
    ({"element": "Record", "ids": ["3"], "description": "Sin geometría."}, "Record 3: Sin geometría."),
    ({"element": "", "ids": [], "description": "El tema no tiene registros."}, "El tema no tiene registros."),
])
def test_an_issue_is_written_with_the_element_it_is_about(dialog, issue, text):
    assert dialog._issueText(issue) == text


def test_an_issue_without_element_draws_nothing(dialog):
    dialog.canvas = MagicMock()

    assert dialog._issueGeometries({"element": "", "ids": [], "description": ""}) == []
    assert dialog._issueGeometries({"element": "Link", "ids": [], "description": ""}) == []


# ----------------------------------------------------------
# Regressions
# ----------------------------------------------------------
def test_an_error_reading_the_themes_leaves_them_all_as_missing(dialog, dll):
    dialog.cbSectorization.addItem("Zones")
    dll.GetDemandSectorThemes.return_value = "Error^No se ha podido cargar la red."

    assert dialog._extractThemeStatuses(dll.GetDemandSectorThemes.return_value) == {}
    dialog._refreshCurrentThemes()

    assert dialog.cbToTheme.texts() == ["Frontiers", "Links", "Nodes", "MultiLinks", "MultiNodes", "Polygons"]
    assert dialog.cbFromTheme.texts() == []


def selectedTheme(module, dialog, theme, status, translatedStatus):
    item = MagicMock()
    item.text.side_effect = lambda column: theme if column == 0 else translatedStatus
    item.data.side_effect = lambda column, role: status if (column, role) == (1, module.Qt.ItemDataRole.UserRole) else None
    dialog.twCurrentThemes.selectedItems.return_value = [item]
    dialog.cbSectorization.addItem("Zones")


def test_a_missing_theme_can_be_created_whatever_the_language_of_its_status(module, dialog):
    selectedTheme(module, dialog, "Links", "missing", "Ausente")

    dialog._updateControls()

    dialog.btCreateTheme.setEnabled.assert_called_once_with(True)
    dialog.btDeleteTheme.setEnabled.assert_called_once_with(False)


def test_an_existing_theme_can_be_deleted_whatever_the_language_of_its_status(module, dialog):
    selectedTheme(module, dialog, "Links", "empty", "Vacío")

    dialog._updateControls()

    dialog.btCreateTheme.setEnabled.assert_called_once_with(False)
    dialog.btDeleteTheme.setEnabled.assert_called_once_with(True)


# ----------------------------------------------------------
# Short results, in the banner of the dock
# ----------------------------------------------------------
@pytest.fixture
def banner(module, tmp_path):
    dock = module.QGISRedSectorBuilderDock.__new__(module.QGISRedSectorBuilderDock)
    dock.tr = lambda text: text
    dock.banner = MagicMock()
    return dock


@pytest.mark.parametrize("show,level,stays", [("_showInfo", 0, False), ("_showWarning", 1, False), ("_showError", 2, True)])
def test_a_short_result_goes_to_the_banner_and_only_an_error_stays(banner, show, level, stays):
    getattr(banner, show)("Delete sector theme", "Done.")

    title, message = banner.banner.pushMessage.call_args.args
    options = banner.banner.pushMessage.call_args.kwargs
    assert (title, message, options["level"]) == ("Delete sector theme", "Done.", level)
    assert (options["duration"] == 0) is stays


def test_an_action_hides_the_message_of_the_previous_one(banner):
    handler = MagicMock()
    banner.isLayerOnEdition = lambda: False

    banner._unlessEditing(handler)()

    banner.banner.hide.assert_called_once()
    handler.assert_called_once()


def test_no_action_runs_while_a_layer_is_being_edited(banner):
    handler = MagicMock()
    banner.isLayerOnEdition = lambda: True

    banner._unlessEditing(handler)()

    handler.assert_not_called()


@pytest.mark.parametrize("result,message", [
    ("Success^Links|Nodes", "Updated themes: Links, Nodes."),
    ("Success^No hay otros temas que actualizar desde 'Links'.", "No hay otros temas que actualizar desde 'Links'."),
    ("Success^", "The operation was completed successfully."),
])
def test_the_updated_themes_are_told_in_a_sentence(banner, result, message):
    assert banner._updatedThemesMessage(result) == message


def test_the_demand_sectors_of_the_meters_are_not_a_sectorization_of_the_user(dialog):
    for name in ("Zones", "DemandSectors"):
        sectorizationFolder(dialog, name)
    dialog._refreshCurrentThemes = MagicMock()

    dialog._loadSectorizations()

    assert dialog.cbSectorization.texts() == ["Zones"]
