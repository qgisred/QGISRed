# -*- coding: utf-8 -*-
"""The import dialog assigns a type and a field assignment to every layer of the folder."""
import pytest

from QGISRed.ui.general import qgisred_import_layer_list as layer_list
from QGISRed.ui.general.qgisred_import_dialog import QGISRedImportDialog
from QGISRed.ui.general.qgisred_import_layer_list import LAYER_TYPES, LAYER_TYPE_BY_KEY


class FakeCombo:
    def __init__(self, name, items):
        self._name = name
        self.items = list(items)
        self.index = 0

    def objectName(self):
        return self._name

    def currentText(self):
        return self.items[self.index]

    def findText(self, text):
        return self.items.index(text) if text in self.items else -1

    def setCurrentIndex(self, index):
        self.index = index


class FakePage:
    def __init__(self, combos):
        self.combos = combos
        self.enabled = True
        self.tooltip = ""

    def setEnabled(self, enabled):
        self.enabled = enabled

    def setToolTip(self, text):
        self.tooltip = text

    def findChildren(self, _type):
        return self.combos


def makeDialog():
    dialog = QGISRedImportDialog.__new__(QGISRedImportDialog)
    fields = ["None", "Code", "Id", "Dia"]
    dialog.cbPipeLayer = FakeCombo("cbPipeLayer", ["None", "layer"])
    dialog.cbPipe_Id = FakeCombo("cbPipe_Id", fields)
    dialog.cbPipe_Diameter = FakeCombo("cbPipe_Diameter", fields)
    dialog.tabPipes = FakePage([dialog.cbPipeLayer, dialog.cbPipe_Id, dialog.cbPipe_Diameter])
    dialog._layerMappings = {}
    dialog._shownByType = {}
    dialog.noneLabel = "None"
    return dialog


class TestEveryTypeHasItsPanel:
    def test_each_type_names_a_distinct_combo_page_and_fields_method(self):
        for attribute in ("key", "tag", "page", "layerCombo", "fieldsMethod"):
            values = [getattr(layerType, attribute) for layerType in LAYER_TYPES]
            assert len(set(values)) == len(values), attribute

    def test_every_fields_method_exists_on_the_dialog(self):
        for layerType in LAYER_TYPES:
            assert callable(getattr(QGISRedImportDialog, layerType.fieldsMethod)), layerType.key

    def test_every_widget_a_type_hides_or_shows_is_declared_in_the_ui(self):
        import os
        import re

        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "ui", "general", "qgisred_import_dialog.ui")
        with open(path, encoding="utf-8") as f:
            declared = set(re.findall(r'name="(\w+)"', f.read()))
        needed = {"tabWidget_2", "tabWidgetGIS", "tabWidgetGIS_2"}
        for layerType in LAYER_TYPES:
            needed.update((layerType.page, layerType.layerCombo, layerType.layerLabel))
        assert not needed - declared


class TestTheFieldAssignmentBelongsToTheLayer:
    def test_the_assignment_comes_back_when_the_layer_is_shown_again(self):
        dialog = makeDialog()
        dialog._shownByType = {"Pipes": "layer"}
        dialog.cbPipe_Id.setCurrentIndex(1)
        dialog.cbPipe_Diameter.setCurrentIndex(3)

        dialog._saveMapping("Pipes")
        dialog.cbPipe_Id.setCurrentIndex(0)
        dialog.cbPipe_Diameter.setCurrentIndex(0)
        dialog._restoreMapping("layer", LAYER_TYPE_BY_KEY["Pipes"])

        assert dialog.cbPipe_Id.currentText() == "Code"
        assert dialog.cbPipe_Diameter.currentText() == "Dia"

    def test_the_layer_combo_is_not_part_of_the_assignment(self):
        dialog = makeDialog()
        dialog._shownByType = {"Pipes": "layer"}

        dialog._saveMapping("Pipes")

        assert "cbPipeLayer" not in dialog._layerMappings["layer"]

    def test_a_layer_never_shown_keeps_the_automatic_assignment(self):
        dialog = makeDialog()
        dialog.cbPipe_Id.setCurrentIndex(2)

        dialog._restoreMapping("other", LAYER_TYPE_BY_KEY["Pipes"])

        assert dialog.cbPipe_Id.currentText() == "Id"

    def test_a_field_missing_in_the_layer_is_left_alone(self):
        dialog = makeDialog()
        dialog._layerMappings["layer"] = {"cbPipe_Id": "Gone"}
        dialog.cbPipe_Id.setCurrentIndex(2)

        dialog._restoreMapping("layer", LAYER_TYPE_BY_KEY["Pipes"])

        assert dialog.cbPipe_Id.currentText() == "Id"


class TestTheMatchedFieldsOfEachLayerAreCounted:
    def test_only_the_fields_assigned_count(self):
        dialog = makeDialog()
        dialog._layerMappings["layer"] = {"cbPipe_Id": "Code", "cbPipe_Diameter": "None"}

        assert dialog._matchedFields("layer", "Pipes") == (1, 2)

    def test_the_meter_type_selector_is_not_a_field(self):
        dialog = makeDialog()
        dialog.cbMeterType = FakeCombo("cbMeterType", ["Field", "Flow meter"])
        dialog.cbMeter_Id = FakeCombo("cbMeter_Id", ["None", "Id"])
        dialog.cbMeterLayer = FakeCombo("cbMeterLayer", ["None", "layer"])
        dialog.tabMeters = FakePage([dialog.cbMeterLayer, dialog.cbMeterType, dialog.cbMeter_Id])
        dialog._layerMappings["layer"] = {"cbMeterType": "Flow meter", "cbMeter_Id": "Id"}

        assert dialog._matchedFields("layer", "Meters") == (1, 1)

    def test_a_layer_never_configured_has_no_fields_matched(self):
        dialog = makeDialog()

        assert dialog._matchedFields("other", "Pipes") == (0, 2)


class TestLayersOfSeveralFolders:
    def _dialog(self):
        dialog = QGISRedImportDialog.__new__(QGISRedImportDialog)
        dialog._layerFiles = {}
        dialog.tbShpDirectory = type("Box", (), {"text": lambda self: "C:/one"})()
        return dialog

    def test_a_repeated_name_from_another_folder_is_told_apart(self):
        dialog = self._dialog()
        dialog._layerFiles = {"Pipes": "C:/one/Pipes.shp"}

        assert dialog._uniqueName("Pipes", "C:/two/Pipes.shp") == "Pipes (two)"

    def test_a_free_name_is_kept(self):
        assert self._dialog()._uniqueName("Pipes", "C:/one/Pipes.shp") == "Pipes"

    def test_the_file_of_a_layer_is_the_one_it_was_read_from(self):
        dialog = self._dialog()
        dialog._layerFiles = {"Pipes (two)": "C:/two/Pipes.shp"}

        assert dialog.layerFilePath("Pipes (two)") == "C:/two/Pipes.shp"

    def test_without_a_known_file_the_layer_is_looked_up_in_the_folder(self):
        assert self._dialog().layerFilePath("Pipes").replace("\\", "/") == "C:/one/Pipes.shp"

    def test_the_dll_gets_the_file_without_its_extension(self):
        dialog = self._dialog()
        dialog._layerFiles = {"Pipes": "C:/one/C_DIST.S05.shp"}
        dialog._importPaths = {}
        dialog.assignedLayers = lambda: [("Pipes", "Pipes")]

        assert dialog.createShpsNames() == "[PIPES]C:/one/C_DIST.S05,"

    def test_a_reprojected_layer_is_read_from_its_copy(self):
        dialog = self._dialog()
        dialog._layerFiles = {"Pipes": "C:/one/Pipes.shp"}
        dialog._importPaths = {"Pipes": "C:/temp/Pipes"}
        dialog.assignedLayers = lambda: [("Pipes", "Pipes")]

        assert dialog.createShpsNames() == "[PIPES]C:/temp/Pipes,"

    def test_the_folders_default_to_the_text_of_the_box(self):
        dialog = self._dialog()
        dialog._layerFolders = []

        assert dialog.layerFolders() == ["C:/one"]

    def test_the_name_of_a_reprojected_copy_is_a_valid_file_name(self):
        assert QGISRedImportDialog._safeFileName("Pipes (two)/x") == "Pipes__two__x"


class TestTheFieldsAreFilledWhenAnTypeIsAssigned:
    """Qt selects the first item by itself while the combo is filled with its signals blocked, so the
    handler that reads the fields of the layer would never run unless the signal is emitted by hand."""

    def _dialog(self, names):
        from unittest.mock import MagicMock

        dialog = makeDialog()
        dialog.cbPipeLayer = MagicMock()
        dialog.assignedLayers = lambda: [(name, "Pipes") for name in names]
        dialog._enableTypeTab = lambda layerType, enabled: None
        dialog._restoreMapping = lambda name, layerType: None
        return dialog

    def test_the_handler_of_the_combo_runs_for_the_layer_shown(self):
        dialog = self._dialog(["a", "b"])

        dialog._populateTypeCombo("Pipes", select="b")

        dialog.cbPipeLayer.currentIndexChanged.emit.assert_called_once_with(1)
        assert dialog._shownByType["Pipes"] == "b"

    def test_a_type_without_layers_runs_the_handler_with_the_none_entry(self):
        dialog = self._dialog([])

        dialog._populateTypeCombo("Pipes")

        dialog.cbPipeLayer.currentIndexChanged.emit.assert_called_once_with(0)
        assert "Pipes" not in dialog._shownByType


class FakeCrs:
    def __init__(self, code):
        self.code = code

    def isValid(self):
        return self.code is not None

    def __eq__(self, other):
        return self.code == other.code

    def __hash__(self):
        return hash(self.code)

    def description(self):
        return str(self.code)

    def toWkt(self):
        return str(self.code)


class FakeItem:
    def __init__(self, text=""):
        self.shown = text
        self.background = None
        self.tooltip = ""

    def text(self):
        return self.shown

    def setText(self, text):
        self.shown = text

    def setBackground(self, brush):
        self.background = brush

    def setToolTip(self, tooltip):
        self.tooltip = tooltip


def makeTable(layers, projectCode):
    dialog = QGISRedImportDialog.__new__(QGISRedImportDialog)
    dialog.crs = FakeCrs(projectCode)
    dialog.layerCrs = {name: FakeCrs(code) for name, code in layers}
    names = [FakeItem(name) for name, _ in layers]
    crsItems = [FakeItem() for _ in layers]
    dialog.twLayers = type("Table", (), {
        "rowCount": lambda self: len(names),
        "item": lambda self, row, column: names[row] if column == 0 else crsItems[row],
    })()
    dialog.tr = lambda text: text
    return dialog, crsItems


class TestTheCrsOfEachLayerIsShown:
    def test_a_layer_in_the_project_crs_is_left_plain(self):
        dialog, items = makeTable([("a", 25830)], 25830)

        dialog._refreshCrsMarks()

        assert items[0].shown == "25830"
        assert items[0].tooltip == ""

    def test_a_layer_in_another_crs_is_marked_as_reprojected(self):
        dialog, items = makeTable([("a", 4326)], 25830)

        dialog._refreshCrsMarks()

        assert items[0].shown == "4326"
        assert items[0].tooltip != ""

    def test_a_layer_without_crs_is_marked_as_not_defined(self):
        dialog, items = makeTable([("a", None)], 25830)

        dialog._refreshCrsMarks()

        assert items[0].shown != "None"
        assert items[0].background is not None


class TestTheProjectCrsComesFromTheLayers:
    def _dialog(self, newProject, layers, chosen=False, current=3857):
        dialog, _ = makeTable(layers, current)
        dialog.NewProject = newProject
        dialog._crsChosenByUser = chosen
        dialog.tbCRS = type("Box", (), {"text": "", "setText": lambda self, text: setattr(self, "text", text)})()
        dialog.messages = []
        dialog.pushMessage = lambda *a, **k: dialog.messages.append(a)
        return dialog

    def test_the_crs_most_layers_use_becomes_the_project_crs(self):
        dialog = self._dialog(True, [("a", 25830), ("b", 25830), ("c", 4326), ("d", None)])

        dialog._suggestProjectCrs()

        assert dialog.crs.code == 25830
        assert dialog.tbCRS.text == "25830"
        assert dialog.messages

    def test_a_crs_chosen_by_the_user_is_respected(self):
        dialog = self._dialog(True, [("a", 25830)], chosen=True)

        dialog._suggestProjectCrs()

        assert dialog.crs.code == 3857

    def test_adding_data_never_changes_the_project_crs(self):
        dialog = self._dialog(False, [("a", 25830)])

        dialog._suggestProjectCrs()

        assert dialog.crs.code == 3857

    def test_without_any_crs_in_the_layers_nothing_changes(self):
        dialog = self._dialog(True, [("a", None)])

        dialog._suggestProjectCrs()

        assert dialog.crs.code == 3857
        assert not dialog.messages


class TestReprojectingBeforeTheImport:
    def _dialog(self, layers, assigned, projectCode=25830):
        dialog, _ = makeTable(layers, projectCode)
        dialog.assignedLayers = lambda: assigned
        dialog.tbShpDirectory = type("Box", (), {"text": lambda self: "C:/shps"})()
        dialog._importPaths = {}
        dialog._importTempFolder = None
        dialog.messages = []
        dialog.pushMessage = lambda *a, **k: dialog.messages.append(a)
        return dialog

    def test_layers_in_the_project_crs_are_used_where_they_are(self, monkeypatch):
        import QGISRed.ui.general.qgisred_import_layer_list as module

        calls = []
        monkeypatch.setattr(module.QGISRedReprojectionUtils, "reprojectShapefile", lambda *a: calls.append(a))
        dialog = self._dialog([("a", 25830)], [("a", "Pipes")])

        assert dialog.prepareLayersCrs() is True
        assert not calls
        assert dialog._importPaths == {}

    def test_a_layer_in_another_crs_is_read_from_its_reprojected_copy(self, monkeypatch):
        import QGISRed.ui.general.qgisred_import_layer_list as module

        monkeypatch.setattr(module.QGISRedReprojectionUtils, "reprojectShapefile",
                            lambda source, crs, folder, name: (folder + "/" + name, ""))
        dialog = self._dialog([("a", 4326), ("b", 25830)], [("a", "Pipes"), ("b", "Junctions")])

        try:
            assert dialog.prepareLayersCrs() is True
            assert list(dialog._importPaths) == ["a"]
            assert dialog._importPaths["a"].endswith("/a")
        finally:
            dialog.cleanLayersCrs()
        assert dialog._importPaths == {}
        assert dialog._importTempFolder is None

    def test_a_failed_reprojection_stops_the_import_and_leaves_no_folder(self, monkeypatch):
        import QGISRed.ui.general.qgisred_import_layer_list as module

        monkeypatch.setattr(module.QGISRedReprojectionUtils, "reprojectShapefile", lambda *a: (None, "boom"))
        dialog = self._dialog([("a", 4326)], [("a", "Pipes")])

        assert dialog.prepareLayersCrs() is False
        assert dialog._importTempFolder is None
        assert dialog.messages

    def test_layers_without_crs_need_the_confirmation_of_the_user(self, monkeypatch):
        import QGISRed.ui.general.qgisred_import_layer_list as module

        asked = []
        monkeypatch.setattr(module.QMessageBox, "question", lambda *a: asked.append(a) or "no")
        dialog = self._dialog([("a", None)], [("a", "Pipes")])

        assert dialog.prepareLayersCrs() is False
        assert asked


class FakeTabs:
    def __init__(self, pages):
        self.pages = list(pages)
        self.enabled = {id(page): True for page in pages}
        self.tooltips = {}

    def indexOf(self, page):
        return next((i for i, p in enumerate(self.pages) if p is page), -1)

    def setTabEnabled(self, index, enabled):
        self.enabled[id(self.pages[index])] = enabled

    def setTabToolTip(self, index, text):
        self.tooltips[id(self.pages[index])] = text

    def setCurrentIndex(self, index):
        self.current = index


class FakeWidget:
    def __init__(self):
        self.shown = True
        self.content = ""

    def setVisible(self, visible):
        self.shown = visible

    def setText(self, text):
        self.content = text


@pytest.fixture(autouse=True)
def untranslated(monkeypatch):
    monkeypatch.setattr(layer_list, "QCoreApplication", type("App", (), {"translate": staticmethod(lambda _c, text: text)}))


class TestTheTabsOfTypesWithoutLayersExplainWhyTheyAreDisabled:
    def _dialog(self):
        dialog = makeDialog()
        dialog.tabWidgetGIS = FakeTabs([dialog.tabPipes])
        return dialog

    def test_a_type_without_layers_is_disabled_with_a_tooltip(self):
        dialog = self._dialog()

        dialog._enableTypeTab(LAYER_TYPE_BY_KEY["Pipes"], False)

        assert not dialog.tabWidgetGIS.enabled[id(dialog.tabPipes)]
        assert "link a layer" in dialog.tabWidgetGIS.tooltips[id(dialog.tabPipes)]

    def test_the_whole_content_of_a_type_without_layers_is_disabled_with_the_tooltip(self):
        dialog = self._dialog()

        dialog._enableTypeTab(LAYER_TYPE_BY_KEY["Pipes"], False)

        assert not dialog.tabPipes.enabled
        assert "link a layer" in dialog.tabPipes.tooltip

    def test_a_type_with_layers_is_enabled_without_tooltip(self):
        dialog = self._dialog()
        dialog._enableTypeTab(LAYER_TYPE_BY_KEY["Pipes"], False)

        dialog._enableTypeTab(LAYER_TYPE_BY_KEY["Pipes"], True)

        assert dialog.tabWidgetGIS.enabled[id(dialog.tabPipes)]
        assert dialog.tabWidgetGIS.tooltips[id(dialog.tabPipes)] == ""
        assert dialog.tabPipes.enabled and dialog.tabPipes.tooltip == ""

    def test_the_first_tab_of_each_group_is_the_one_selected(self):
        dialog = self._dialog()
        dialog.tabWidgetGIS_2 = FakeTabs([])
        dialog.tabWidgetGIS.current = dialog.tabWidgetGIS_2.current = 2

        dialog._selectFirstTypeTabs()

        assert dialog.tabWidgetGIS.current == 0 and dialog.tabWidgetGIS_2.current == 0


class TestTheLayersTabSaysWhyItIsEmpty:
    def _dialog(self, rows, folders):
        dialog = makeDialog()
        dialog.twLayers = FakeWidget()
        dialog.twLayers.rowCount = lambda: rows
        dialog.lbLayersMessage = FakeWidget()
        dialog._layerFolders = folders
        return dialog

    def test_without_a_folder_it_asks_to_select_one(self):
        dialog = self._dialog(0, [])

        dialog._refreshLayersMessage()

        assert dialog.lbLayersMessage.shown and not dialog.twLayers.shown
        assert "Select a folder" in dialog.lbLayersMessage.content

    def test_a_folder_without_layers_says_so(self):
        dialog = self._dialog(0, ["C:/one"])

        dialog._refreshLayersMessage()

        assert dialog.lbLayersMessage.shown and not dialog.twLayers.shown
        assert "no layers" in dialog.lbLayersMessage.content

    def test_with_layers_the_table_replaces_the_message(self):
        dialog = self._dialog(2, ["C:/one"])

        dialog._refreshLayersMessage()

        assert dialog.twLayers.shown and not dialog.lbLayersMessage.shown
