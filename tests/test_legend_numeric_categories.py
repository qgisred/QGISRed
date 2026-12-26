# -*- coding: utf-8 -*-
"""A category of a numeric field keeps a numeric value: QGIS does not draw a text one."""
from unittest.mock import MagicMock

import pytest

from QGISRed.ui.project.qgisred_legends_dialog import QGISRedLegendsDialog


def _dialog(isNumeric):
    dialog = QGISRedLegendsDialog.__new__(QGISRedLegendsDialog)
    dialog.tr = lambda text: text
    dialog.currentFieldName = "Diameter"
    dialog.currentLayer = MagicMock()
    dialog.currentLayer.fields.return_value.indexOf.return_value = 0
    dialog.currentLayer.fields.return_value.field.return_value.isNumeric.return_value = isNumeric
    return dialog


@pytest.mark.parametrize("text, expected", [("150.0", 150.0), ("150", 150), ("-2", -2)])
def test_a_numeric_field_gets_a_number(text, expected):
    value = _dialog(True).determineRealCategoricalValue(text, "label")

    assert value == expected and type(value) is type(expected)


def test_a_text_field_keeps_the_text():
    assert _dialog(False).determineRealCategoricalValue("150.0", "label") == "150.0"


def test_the_special_classes_are_left_as_they_were():
    dialog = _dialog(True)

    assert dialog.determineRealCategoricalValue("NULL", "NULL") is None
    assert dialog.determineRealCategoricalValue("Other Values", "Other Values") == ""
