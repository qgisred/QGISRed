"""Digital Twin toolbar DLL calls (service connections, isolation valves, meters, readings/SCADA)."""

from ctypes import c_char_p
from ._base import _load_dll, _encode, _to_string
from ._canvas_guard import freezesCanvases


def _decode_text(binary):
    try:
        return binary.decode("utf-8")
    except UnicodeDecodeError:
        return binary.decode("cp1252", "replace")


class QGISRedDigitalTwinMixin:
    @staticmethod
    @freezesCanvases
    def AddConnection(projectFolder, networkName, pipePoints):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        pipePoints = _encode(pipePoints)

        mydll = _load_dll()
        mydll.AddConnection.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.AddConnection.restype = c_char_p
        b = mydll.AddConnection(projectFolder, networkName, pipePoints)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def AddConnections(projectFolder, networkName, asNode):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        asNode = _encode(asNode)

        mydll = _load_dll()
        mydll.AddConnections.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.AddConnections.restype = c_char_p
        b = mydll.AddConnections(projectFolder, networkName, asNode)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def AddIsolationValve(projectFolder, networkName, point):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        point = _encode(point)

        mydll = _load_dll()
        mydll.AddIsolationValve.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.AddIsolationValve.restype = c_char_p
        b = mydll.AddIsolationValve(projectFolder, networkName, point)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def AddMeter(projectFolder, networkName, point, metertype):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        point = _encode(point)
        metertype = _encode(metertype)

        mydll = _load_dll()
        mydll.AddMeter.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.AddMeter.restype = c_char_p
        b = mydll.AddMeter(projectFolder, networkName, point, metertype)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def LoadReadings(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.LoadReadings.argtypes = (c_char_p, c_char_p)
        mydll.LoadReadings.restype = c_char_p
        b = mydll.LoadReadings(projectFolder, networkName)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def LoadScada(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.LoadScada.argtypes = (c_char_p, c_char_p)
        mydll.LoadScada.restype = c_char_p
        b = mydll.LoadScada(projectFolder, networkName)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def ManageFieldData(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.ManageFieldData.argtypes = (c_char_p, c_char_p)
        mydll.ManageFieldData.restype = c_char_p
        b = mydll.ManageFieldData(projectFolder, networkName)
        return _to_string(b)

    @staticmethod
    def GetFieldDataSignals(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.GetFieldDataSignals.argtypes = (c_char_p, c_char_p)
        mydll.GetFieldDataSignals.restype = c_char_p
        b = mydll.GetFieldDataSignals(projectFolder, networkName)
        return _decode_text(b)

    @staticmethod
    def GetFieldDataValues(projectFolder, networkName, signalIds, elapsedSeconds, stepSeconds):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        signalIds = _encode(signalIds)
        elapsedSeconds = _encode(elapsedSeconds)
        stepSeconds = _encode(stepSeconds)

        mydll = _load_dll()
        mydll.GetFieldDataValues.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.GetFieldDataValues.restype = c_char_p
        b = mydll.GetFieldDataValues(projectFolder, networkName, signalIds, elapsedSeconds, stepSeconds)
        return _decode_text(b)

    @staticmethod
    def GetFieldDataElementValues(projectFolder, networkName, requests, elapsedSeconds, stepSeconds):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        requests = _encode(requests)
        elapsedSeconds = _encode(elapsedSeconds)
        stepSeconds = _encode(stepSeconds)

        mydll = _load_dll()
        mydll.GetFieldDataElementValues.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.GetFieldDataElementValues.restype = c_char_p
        b = mydll.GetFieldDataElementValues(projectFolder, networkName, requests, elapsedSeconds, stepSeconds)
        return _decode_text(b)

    @staticmethod
    def GetFieldDataSeries(projectFolder, networkName, requests, startSeconds, endSeconds, stepSeconds):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        requests = _encode(requests)
        startSeconds = _encode(startSeconds)
        endSeconds = _encode(endSeconds)
        stepSeconds = _encode(stepSeconds)

        mydll = _load_dll()
        mydll.GetFieldDataSeries.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.GetFieldDataSeries.restype = c_char_p
        b = mydll.GetFieldDataSeries(projectFolder, networkName, requests, startSeconds, endSeconds, stepSeconds)
        return _decode_text(b)

    @staticmethod
    @freezesCanvases
    def SetInitialStatusPipes(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.SetInitialStatusPipes.argtypes = (c_char_p, c_char_p)
        mydll.SetInitialStatusPipes.restype = c_char_p
        b = mydll.SetInitialStatusPipes(projectFolder, networkName)
        return _to_string(b)
