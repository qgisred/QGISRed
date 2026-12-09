# -*- coding: utf-8 -*-
import pytest

from QGISRed.tools.dependencies import _canvas_guard
from QGISRed.tools.dependencies._canvas_guard import freezesCanvases, installCanvasGuard


class FakeCanvas:
    def __init__(self, frozen=False):
        self.frozen = frozen
        self.log = []

    def isFrozen(self):
        return self.frozen

    def freeze(self, value):
        self.frozen = value
        self.log.append("freeze" if value else "unfreeze")

    def stopRendering(self):
        self.log.append("stop")

    def refresh(self):
        self.log.append("refresh")


@pytest.fixture(autouse=True)
def removeGuard():
    yield
    installCanvasGuard(None)


def test_withoutGuard_theCallRunsUntouched():
    @freezesCanvases
    def call(value):
        return value * 2

    assert call(21) == 42


def test_theGuardKeepsTheNameOfTheWrapper():
    @freezesCanvases
    def AddPipe():
        pass

    assert AddPipe.__name__ == "AddPipe"


def test_canvasesAreFrozenDuringTheCallAndReleasedAfterwards():
    canvas = FakeCanvas()
    installCanvasGuard(lambda: [canvas])
    seen = []

    @freezesCanvases
    def call():
        seen.append(canvas.frozen)
        return "commit"

    assert call() == "commit"
    assert seen == [True]
    assert canvas.frozen is False
    assert canvas.log == ["freeze", "stop", "unfreeze", "refresh"]


def test_aCanvasFrozenBySomeoneElse_isStoppedButLeftFrozen():
    canvas = FakeCanvas(frozen=True)
    installCanvasGuard(lambda: [canvas])

    @freezesCanvases
    def call():
        pass

    call()

    assert canvas.frozen is True
    assert canvas.log == ["stop"]


def test_everyCanvasIsFrozen():
    canvases = [FakeCanvas(), FakeCanvas()]
    installCanvasGuard(lambda: canvases)

    @freezesCanvases
    def call():
        return [canvas.frozen for canvas in canvases]

    assert call() == [True, True]
    assert [canvas.frozen for canvas in canvases] == [False, False]


def test_nestedCalls_freezeAndReleaseOnlyOnce():
    canvas = FakeCanvas()
    installCanvasGuard(lambda: [canvas])

    @freezesCanvases
    def inner():
        pass

    @freezesCanvases
    def outer():
        inner()
        assert canvas.frozen is True

    outer()

    assert canvas.log == ["freeze", "stop", "unfreeze", "refresh"]


def test_anExceptionInTheCall_stillReleasesTheCanvases():
    canvas = FakeCanvas()
    installCanvasGuard(lambda: [canvas])

    @freezesCanvases
    def call():
        raise ValueError("boom")

    with pytest.raises(ValueError):
        call()

    assert canvas.frozen is False
    assert _canvas_guard._depth == 0


def test_aDeletedCanvas_doesNotStopTheRelease():
    class Deleted(FakeCanvas):
        def freeze(self, value):
            if not value:
                raise RuntimeError("wrapped C/C++ object has been deleted")
            super().freeze(value)

    gone = Deleted()
    other = FakeCanvas()
    installCanvasGuard(lambda: [gone, other])

    @freezesCanvases
    def call():
        pass

    call()

    assert other.frozen is False


def test_mapCanvasesOf_listsTheAdditionalViewsAndTheMainOneOnce():
    from unittest.mock import MagicMock
    from QGISRed.tools.dependencies._canvas_guard import mapCanvasesOf

    main, extra = object(), object()
    iface = MagicMock()
    iface.mapCanvases.return_value = [extra, main]
    iface.mapCanvas.return_value = main

    assert mapCanvasesOf(iface) == [extra, main]


def test_mapCanvasesOf_withoutAdditionalViewsUsesTheMainCanvas():
    from QGISRed.tools.dependencies._canvas_guard import mapCanvasesOf

    class Iface:
        def mapCanvas(self):
            return "main"

    assert mapCanvasesOf(Iface()) == ["main"]


WRITING_CALLS = {
    "_analysis": ["AnalysisOptions"],
    "_digital_twin": ["AddConnection", "AddConnections", "AddIsolationValve", "AddMeter", "LoadReadings",
                      "LoadScada", "ManageFieldData", "SetInitialStatusPipes"],
    "_network_editing": ["AddPipe", "AddReservoir", "AddTank", "ChangeStatus", "CreateReverseCrossings",
                         "CreateReverseTConnection", "EditControls", "EditElements", "EditPatternsCurves",
                         "InsertPump", "InsertValve", "MoveValvePump", "RemoveElements", "ReverseLink",
                         "SplitMergeJunction", "SplitPipe"],
    "_project_management": ["DefaultValues", "ImportFromInp", "ImportFromShps", "Materials"],
    "_tools": ["CalculateLengths", "ConvertRoughness", "DemandBuilder", "DemandSectorBuilder", "DemandSectors",
               "ElevationInterpolation", "IsolatedSegments", "ScenarioManager", "SetRoughness", "Tree", "AutoTree"],
    "_validation": ["CheckAlignedVertices", "CheckConnectivity", "CheckJoinPipes", "CheckLengths",
                    "CheckOverlappingElements", "CheckTConnections", "Commit", "HydraulicSectors"],
}

READING_CALLS = {
    "_analysis": ["Compute", "ExportToInp"],
    "_digital_twin": ["GetFieldDataElementValues", "GetFieldDataSignals", "GetFieldDataValues"],
    "_tools": ["CheckDemandSectorTheme", "DemandSectorsIdentify", "GetDemandSectorThemes"],
    "_validation": ["CheckDiameters", "CheckInstallationDates", "CheckMaterials"],
}


def _mixin(moduleName):
    import importlib
    module = importlib.import_module("QGISRed.tools.dependencies." + moduleName)
    return next(value for name, value in vars(module).items()
                if name.startswith("QGISRed") and name.endswith("Mixin") and isinstance(value, type))


@pytest.mark.parametrize("moduleName, names", sorted(WRITING_CALLS.items()))
def test_everyCallThatWritesTheProjectFreezesTheCanvases(moduleName, names):
    mixin = _mixin(moduleName)

    unguarded = [name for name in names if not hasattr(getattr(mixin, name), "__wrapped__")]

    assert unguarded == []


@pytest.mark.parametrize("moduleName, names", sorted(READING_CALLS.items()))
def test_callsThatDoNotOverwriteProjectFilesAreNotGuarded(moduleName, names):
    mixin = _mixin(moduleName)

    guarded = [name for name in names if hasattr(getattr(mixin, name), "__wrapped__")]

    assert guarded == []
