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
