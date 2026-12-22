from unittest.mock import MagicMock, patch

import pytest

SECTION = "QGISRed.sections.project_management_section"


def _section():
    from QGISRed.sections.project_management_section import ProjectManagementSection

    section = object.__new__(ProjectManagementSection)
    section.ProjectDirectory = "C:/proj"
    section.NetworkName = "Net"
    return section


@pytest.mark.parametrize("stored, sent", [
    (("25830", 1.0, "", ""), True),
    (("", 1.0, "", ""), True),
    (("25830", 1.0, "W", "N"), False),
    (("2229", 1.0, "W", "N"), False),
])
def test_metadata_is_completed_only_when_it_has_no_crs_text(stored, sent):
    with patch(SECTION + ".QGISRedProjectUtils") as utils, patch(SECTION + ".GISRed") as dll:
        utils.readStoredCrs.return_value = stored
        utils.crsOfProjectFiles.return_value = MagicMock()
        utils.crsMetadata.return_value = ("25830", 1.0, "W2", "N2")

        _section().completeStoredCrs()

    assert dll.SetCrs.called is sent
    if sent:
        dll.SetCrs.assert_called_once_with("C:/proj", "Net", "25830", 1.0, "W2", "N2")


def test_nothing_is_sent_when_the_project_files_have_no_crs():
    with patch(SECTION + ".QGISRedProjectUtils") as utils, patch(SECTION + ".GISRed") as dll:
        utils.readStoredCrs.return_value = ("", 1.0, "", "")
        utils.crsOfProjectFiles.return_value = None

        _section().completeStoredCrs()

    dll.SetCrs.assert_not_called()


def test_the_stored_code_is_kept_when_the_crs_of_the_files_has_none():
    with patch(SECTION + ".QGISRedProjectUtils") as utils, patch(SECTION + ".GISRed") as dll:
        utils.readStoredCrs.return_value = ("4326", 1.0, "", "")
        utils.crsOfProjectFiles.return_value = MagicMock()
        utils.crsMetadata.return_value = ("", 1.0, "W", "N")

        _section().completeStoredCrs()

    dll.SetCrs.assert_called_once_with("C:/proj", "Net", "4326", 1.0, "W", "N")


class TestPrjTextOfTheProject:
    def _utils(self):
        from QGISRed.tools.utils.qgisred_project_utils import QGISRedProjectUtils

        return QGISRedProjectUtils

    def test_the_pipes_prj_comes_first(self, tmp_path):
        (tmp_path / "Net_Junctions.prj").write_text("JUNCTIONS")
        (tmp_path / "Net_Pipes.prj").write_text("PIPES\n")

        assert self._utils().projectPrjText(str(tmp_path), "Net") == "PIPES"

    def test_any_other_layer_of_the_project_is_used_without_pipes(self, tmp_path):
        (tmp_path / "Net_Junctions.prj").write_text("JUNCTIONS")

        assert self._utils().projectPrjText(str(tmp_path), "Net") == "JUNCTIONS"

    def test_the_files_of_other_projects_do_not_count(self, tmp_path):
        (tmp_path / "Other_Pipes.prj").write_text("OTHER")

        assert self._utils().projectPrjText(str(tmp_path), "Net") == ""

    def test_an_empty_prj_is_skipped(self, tmp_path):
        (tmp_path / "Net_Pipes.prj").write_text("")
        (tmp_path / "Net_Tanks.prj").write_text("TANKS")

        assert self._utils().projectPrjText(str(tmp_path), "Net") == "TANKS"

    def test_a_missing_folder_gives_nothing(self, tmp_path):
        assert self._utils().projectPrjText(str(tmp_path / "gone"), "Net") == ""


def test_the_project_to_complete_can_be_given_when_the_section_does_not_know_it_yet():
    section = _section()
    section.ProjectDirectory = "Temporal folder"
    with patch(SECTION + ".QGISRedProjectUtils") as utils, patch(SECTION + ".GISRed") as dll:
        utils.readStoredCrs.return_value = ("", 1.0, "", "")
        utils.crsOfProjectFiles.return_value = MagicMock()
        utils.crsMetadata.return_value = ("25830", 1.0, "W", "N")

        section.completeStoredCrs("C:/other", "Other")

    utils.readStoredCrs.assert_called_once_with("C:/other", "Other")
    dll.SetCrs.assert_called_once_with("C:/other", "Other", "25830", 1.0, "W", "N")
