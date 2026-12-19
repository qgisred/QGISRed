"""General and Project toolbars DLL calls (create/import project, settings, defaults, materials)."""

from ctypes import c_char_p
from ._base import _load_dll, _encode, _to_string
from ._canvas_guard import freezesCanvases


class QGISRedProjectManagementMixin:
    @staticmethod
    def ChangeCrs(projectFolder, networkName, epsg, metersPerMapUnit=1.0):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))

        mydll = _load_dll()
        mydll.ChangeCrs.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.ChangeCrs.restype = c_char_p
        b = mydll.ChangeCrs(projectFolder, networkName, epsg, metersPerMapUnit)
        return _to_string(b)

    @staticmethod
    def SetMetersPerMapUnit(projectFolder, networkName, metersPerMapUnit):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))

        mydll = _load_dll()
        mydll.SetMetersPerMapUnit.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.SetMetersPerMapUnit.restype = c_char_p
        b = mydll.SetMetersPerMapUnit(projectFolder, networkName, metersPerMapUnit)
        return _to_string(b)

    @staticmethod
    def CreateProject(projectFolder, networkName, epsg, metersPerMapUnit, units, headloss, materialPath, defaultValuesPath=""):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        units = _encode(units)
        headloss = _encode(headloss)
        materialPath = _encode(materialPath)
        defaultValuesPath = _encode(defaultValuesPath)

        mydll = _load_dll()
        mydll.CreateProject.argtypes = (c_char_p,) * 8
        mydll.CreateProject.restype = c_char_p
        b = mydll.CreateProject(projectFolder, networkName, epsg, metersPerMapUnit, units, headloss, materialPath, defaultValuesPath)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def DefaultValues(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.DefaultValues.argtypes = (c_char_p, c_char_p)
        mydll.DefaultValues.restype = c_char_p
        b = mydll.DefaultValues(projectFolder, networkName)
        return _to_string(b)

    @staticmethod
    def EditSettings(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.EditSettings.argtypes = (c_char_p, c_char_p)
        mydll.EditSettings.restype = c_char_p
        b = mydll.EditSettings(projectFolder, networkName)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def ImportFromInp(projectFolder, networkName, inpFile, epsg, metersPerMapUnit, defaultValuesPath=""):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        inpFile = _encode(inpFile)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        defaultValuesPath = _encode(defaultValuesPath)

        mydll = _load_dll()
        mydll.ImportFromInp.argtypes = (c_char_p,) * 6
        mydll.ImportFromInp.restype = c_char_p
        b = mydll.ImportFromInp(projectFolder, networkName, inpFile, epsg, metersPerMapUnit, defaultValuesPath)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def ImportFromShps(
        projectFolder, networkName, shapes, fields, epsg, metersPerMapUnit, tolerance, scLength,
        scMaxDiameter="", scPipeIds=""
    ):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        shapes = _encode(shapes)
        fields = _encode(fields)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        tolerance = _encode(tolerance)
        scLength = _encode(scLength)
        scMaxDiameter = _encode(scMaxDiameter)
        scPipeIds = _encode(scPipeIds)

        mydll = _load_dll()
        mydll.ImportFromShps.argtypes = (c_char_p,) * 10
        mydll.ImportFromShps.restype = c_char_p
        b = mydll.ImportFromShps(
            projectFolder, networkName, shapes, fields, epsg, metersPerMapUnit, tolerance, scLength,
            scMaxDiameter, scPipeIds
        )
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def Materials(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.Materials.argtypes = (c_char_p, c_char_p)
        mydll.Materials.restype = c_char_p
        b = mydll.Materials(projectFolder, networkName)
        return _to_string(b)

    @staticmethod
    def Summary(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.AbstractReport.argtypes = (c_char_p, c_char_p)
        mydll.AbstractReport.restype = c_char_p
        b = mydll.AbstractReport(projectFolder, networkName)
        return _to_string(b)
