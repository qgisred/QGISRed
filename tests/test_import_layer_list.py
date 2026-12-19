# -*- coding: utf-8 -*-
"""The import dialog assigns a type and a field assignment to every layer of the folder."""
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
    dialog._shownLayer = None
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
        needed = {"tab", "tabWidgetGIS"}
        for layerType in LAYER_TYPES:
            needed.update((layerType.page, layerType.layerCombo, layerType.layerLabel))
        assert not needed - declared


class TestTheFieldAssignmentBelongsToTheLayer:
    def test_the_assignment_comes_back_when_the_layer_is_shown_again(self):
        dialog = makeDialog()
        dialog._shownLayer = ("layer", "Pipes")
        dialog.cbPipe_Id.setCurrentIndex(1)
        dialog.cbPipe_Diameter.setCurrentIndex(3)

        dialog._saveShownMapping()
        dialog.cbPipe_Id.setCurrentIndex(0)
        dialog.cbPipe_Diameter.setCurrentIndex(0)
        dialog._restoreMapping("layer", LAYER_TYPE_BY_KEY["Pipes"])

        assert dialog.cbPipe_Id.currentText() == "Code"
        assert dialog.cbPipe_Diameter.currentText() == "Dia"

    def test_the_layer_combo_is_not_part_of_the_assignment(self):
        dialog = makeDialog()
        dialog._shownLayer = ("layer", "Pipes")

        dialog._saveShownMapping()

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
