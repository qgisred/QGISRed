"""Freezes the map canvases around the DLL calls that overwrite project files."""

from contextlib import suppress
import functools

_getCanvases = None
_depth = 0
_frozen = []


def mapCanvasesOf(iface):
    """Every open 2D map canvas: the main one plus any additional map view."""
    canvases = []
    with suppress(AttributeError, TypeError):
        canvases = list(iface.mapCanvases())
    main = iface.mapCanvas()
    if main is not None and main not in canvases:
        canvases.append(main)
    return [canvas for canvas in canvases if canvas is not None]


def installCanvasGuard(getCanvases):
    """Set the function that returns every open map canvas; None removes the guard."""
    global _getCanvases, _depth, _frozen
    _getCanvases = getCanvases
    _depth = 0
    _frozen = []


def _freeze():
    global _frozen
    _frozen = []
    for canvas in _getCanvases():
        alreadyFrozen = canvas.isFrozen()
        if not alreadyFrozen:
            canvas.freeze(True)
        # freeze() only blocks new render jobs: one already running would still read the
        # files the DLL is about to overwrite, which crashes QGIS natively.
        canvas.stopRendering()
        if not alreadyFrozen:
            _frozen.append(canvas)


def _unfreeze():
    global _frozen
    for canvas in _frozen:
        with suppress(RuntimeError):
            canvas.freeze(False)
            canvas.refresh()
    _frozen = []


def freezesCanvases(function):
    @functools.wraps(function)
    def guarded(*args, **kwargs):
        global _depth
        if _getCanvases is None:
            return function(*args, **kwargs)
        _depth += 1
        try:
            if _depth == 1:
                _freeze()
            return function(*args, **kwargs)
        finally:
            _depth -= 1
            if _depth == 0:
                _unfreeze()

    return guarded
