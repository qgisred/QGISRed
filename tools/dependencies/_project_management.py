"""General and Project toolbars DLL calls (create/import project, settings, defaults, materials)."""

from ctypes import c_char_p
from ._base import _load_dll, _encode, _to_string
from ._canvas_guard import freezesCanvases


class QGISRedProjectManagementMixin:
    @staticmethod
    def ChangeCrs(projectFolder, networkName, epsg, metersPerMapUnit=1.0, crsWkt="", crsName=""):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        crsWkt = _encode(crsWkt)
        crsName = _encode(crsName)

        mydll = _load_dll()
        mydll.ChangeCrs.argtypes = (c_char_p,) * 6
        mydll.ChangeCrs.restype = c_char_p
        b = mydll.ChangeCrs(projectFolder, networkName, epsg, metersPerMapUnit, crsWkt, crsName)
        return _to_string(b)

    @staticmethod
    def SetCrs(projectFolder, networkName, epsg, metersPerMapUnit, crsWkt, crsName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        crsWkt = _encode(crsWkt)
        crsName = _encode(crsName)

        mydll = _load_dll()
        mydll.SetCrs.argtypes = (c_char_p,) * 6
        mydll.SetCrs.restype = c_char_p
        b = mydll.SetCrs(projectFolder, networkName, epsg, metersPerMapUnit, crsWkt, crsName)
        return _to_string(b)

    @staticmethod
    def CreateProject(
        projectFolder, networkName, epsg, metersPerMapUnit, crsWkt, crsName, units, headloss, materialPath,
        defaultValuesPath=""
    ):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        crsWkt = _encode(crsWkt)
        crsName = _encode(crsName)
        units = _encode(units)
        headloss = _encode(headloss)
        materialPath = _encode(materialPath)
        defaultValuesPath = _encode(defaultValuesPath)

        mydll = _load_dll()
        mydll.CreateProject.argtypes = (c_char_p,) * 10
        mydll.CreateProject.restype = c_char_p
        b = mydll.CreateProject(
            projectFolder, networkName, epsg, metersPerMapUnit, crsWkt, crsName, units, headloss, materialPath,
            defaultValuesPath
        )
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
    def ImportFromInp(projectFolder, networkName, inpFile, epsg, metersPerMapUnit, crsWkt, crsName, defaultValuesPath=""):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        inpFile = _encode(inpFile)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        crsWkt = _encode(crsWkt)
        crsName = _encode(crsName)
        defaultValuesPath = _encode(defaultValuesPath)

        mydll = _load_dll()
        mydll.ImportFromInp.argtypes = (c_char_p,) * 8
        mydll.ImportFromInp.restype = c_char_p
        b = mydll.ImportFromInp(
            projectFolder, networkName, inpFile, epsg, metersPerMapUnit, crsWkt, crsName, defaultValuesPath
        )
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def ImportFromShps(
        projectFolder, networkName, shapes, fields, epsg, metersPerMapUnit, crsWkt, crsName, tolerance, scLength,
        scMaxDiameter="", scPipeIds=""
    ):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        shapes = _encode(shapes)
        fields = _encode(fields)
        epsg = _encode(epsg)
        metersPerMapUnit = _encode(repr(float(metersPerMapUnit)))
        crsWkt = _encode(crsWkt)
        crsName = _encode(crsName)
        tolerance = _encode(tolerance)
        scLength = _encode(scLength)
        scMaxDiameter = _encode(scMaxDiameter)
        scPipeIds = _encode(scPipeIds)

        mydll = _load_dll()
        mydll.ImportFromShps.argtypes = (c_char_p,) * 12
        mydll.ImportFromShps.restype = c_char_p
        b = mydll.ImportFromShps(
            projectFolder, networkName, shapes, fields, epsg, metersPerMapUnit, crsWkt, crsName, tolerance,
            scLength, scMaxDiameter, scPipeIds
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
