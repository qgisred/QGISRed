# -*- coding: utf-8 -*-
import json
from unittest.mock import MagicMock, patch

import pytest

_SECTION_MOD = "QGISRed.sections.lifecycle_section"


@pytest.fixture
def section(tmp_path):
    from QGISRed.sections.lifecycle_section import LifecycleSection

    instance = object.__new__(LifecycleSection)
    instance.tr = lambda text: text
    with patch(f"{_SECTION_MOD}.QgsApplication") as app, patch(f"{_SECTION_MOD}.QGISRedFileSystemUtils") as fs:
        app.locale.return_value = "es_ES"
        fs.return_value.getQGISRedFolder.return_value = str(tmp_path / "appdata")
        yield instance


def _writeLocalNews(folder, newsId="local-id"):
    folder.mkdir(parents=True)
    (folder / "news.json").write_text(json.dumps({"id": newsId, "title": "Local", "html_url": "page.html"}), encoding="utf-8")
    (folder / "page.html").write_text("<p>local ñ</p>", encoding="utf-8")


def test_local_news_json_wins_over_the_server(section, tmp_path):
    localFolder = tmp_path / "news" / "es"
    _writeLocalNews(localFolder)
    with patch.object(type(section), "_localNewsFolder", return_value=str(localFolder)), patch(f"{_SECTION_MOD}.urllib.request.urlopen") as urlopen:
        assert section._fetchNews(force=False) == ("local-id", "Local", "<p>local ñ</p>")
    urlopen.assert_not_called()


def test_local_news_already_seen_is_skipped(section, tmp_path):
    localFolder = tmp_path / "news" / "es"
    _writeLocalNews(localFolder)
    seenFile = tmp_path / "appdata" / "seenNews.dat"
    seenFile.parent.mkdir()
    seenFile.write_text("local-id\n", encoding="utf-8")
    with patch.object(type(section), "_localNewsFolder", return_value=str(localFolder)):
        assert section._fetchNews(force=False) is None
        assert section._fetchNews(force=True) is not None


def test_without_local_news_the_server_news_json_is_requested(section, tmp_path):
    response = MagicMock()
    response.__enter__.return_value.read.side_effect = [b'{"id": "remote-id", "title": "Remote", "html_url": "p.html"}', b"<p>remote</p>"]
    with patch.object(type(section), "_localNewsFolder", return_value=str(tmp_path / "missing")), patch(f"{_SECTION_MOD}.urllib.request.urlopen", return_value=response) as urlopen:
        assert section._fetchNews(force=True) == ("remote-id", "Remote", "<p>remote</p>")
    assert urlopen.call_args_list[0].args[0] == "https://qgisred.upv.es/files/news/es/news.json"
    assert urlopen.call_args_list[1].args[0] == "https://qgisred.upv.es/files/news/es/p.html"
