# -*- coding: utf-8 -*-
"""The sector builder reads the outcome of the DLL from its status, not from the words of the message."""
import pytest


@pytest.fixture
def succeeded():
    # Imported here, not at module level: see the same note in test_auto_tree_info.py.
    from QGISRed.ui.tools.qgisred_sectorbuilder_dialog import QGISRedSectorBuilderDialog

    return lambda result: QGISRedSectorBuilderDialog._operationSucceeded(None, result)


@pytest.mark.parametrize("result", [
    "Error^La sectorización 'Zonas' no existe.",
    "Error^Le thème de secteurs 'Zones_Links' n'a pas pu être créé.",
    "error^Não foi possível carregar a rede.",
])
def test_a_translated_error_is_a_failure(succeeded, result):
    assert not succeeded(result)


@pytest.mark.parametrize("result", [
    "Success^No se han encontrado incoherencias.",
    "Warning^[Avertissement] (P1): État de frontière 'X' non valide",
    "Success^[Information]: Thème de secteurs 'Invalid' non valide.",
    "Success^Create^C:/project/Auxiliary Layers/DemandSectors/Zones/Zones_Links.shp",
])
def test_a_message_that_is_not_an_error_is_not_a_failure(succeeded, result):
    assert succeeded(result)
