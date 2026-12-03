# -*- coding: utf-8 -*-
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def section():
    # Imported here, not at module level: see the same note in test_auto_tree_info.py.
    from QGISRed.sections.tools_section import ToolsSection

    return ToolsSection()


def test_closing_the_demand_sectors_dialog_closes_it_and_forgets_it(section):
    dialog = MagicMock()
    section._demandSectorsDialog = dialog

    section.closeDemandSectorsDialog()

    dialog.close.assert_called_once_with()
    assert section._demandSectorsDialog is None


def test_closing_without_a_dialog_does_nothing(section):
    section.closeDemandSectorsDialog()

    assert getattr(section, "_demandSectorsDialog", None) is None
