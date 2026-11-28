# -*- coding: utf-8 -*-
import os
import re


def _lifecycleSource():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "sections", "lifecycle_section.py"), encoding="utf-8") as handle:
        return handle.read()


def _unloadBody():
    source = _lifecycleSource()
    start = source.index("    def unload(self):")
    following = re.search(r"\n    def \w+\(", source[start + 10:])
    return source[start:start + 10 + following.start()] if following else source[start:]


def test_unloadReleasesTheCachedScenarioAndTheTemporalFolder():
    body = _unloadBody()

    assert "GISRed.ScenarioCacheInvalidate()" in body
    assert "GISRed.TemporalFolderRelease()" in body


def test_unloadRemovesTheCanvasGuardAndEndsAPendingPick():
    source = _lifecycleSource()

    assert "installCanvasGuard(None)" in _unloadBody()
    assert "self.endPendingSelect()" in source
