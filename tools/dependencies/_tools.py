"""Tools toolbar DLL calls (lengths, elevations, roughness, demand builder/sectors, scenarios, tree)."""

from ctypes import c_char_p
from ._base import _load_dll, _encode, _to_string
from ._canvas_guard import freezesCanvases
from ._digital_twin import _decode_text


class QGISRedToolsMixin:
    @staticmethod
    @freezesCanvases
    def CalculateLengths(projectFolder, networkName, linkIds):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        linkIds = _encode(linkIds)

        mydll = _load_dll()
        mydll.CalculateLengths.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.CalculateLengths.restype = c_char_p
        b = mydll.CalculateLengths(projectFolder, networkName, linkIds)
        return _to_string(b)

    @staticmethod
    def CheckDemandSectorTheme(projectFolder, networkName, sectorizationName, themeName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        sectorizationName = _encode(sectorizationName)
        themeName = _encode(themeName)

        mydll = _load_dll()
        mydll.CheckDemandSectorTheme.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.CheckDemandSectorTheme.restype = c_char_p
        b = mydll.CheckDemandSectorTheme(projectFolder, networkName, sectorizationName, themeName)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def ConvertRoughness(projectFolder, networkName, linkIds):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        linkIds = _encode(linkIds)

        mydll = _load_dll()
        mydll.ConvertRoughness.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.ConvertRoughness.restype = c_char_p
        b = mydll.ConvertRoughness(projectFolder, networkName, linkIds)
        return _to_string(b)

    @staticmethod
    def CreateCompleteDemandSectorTheme(projectFolder, networkName, sectorizationName, fromTheme, toTheme):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        sectorizationName = _encode(sectorizationName)
        fromTheme = _encode(fromTheme)
        toTheme = _encode(toTheme)

        mydll = _load_dll()
        mydll.CreateCompleteDemandSectorTheme.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.CreateCompleteDemandSectorTheme.restype = c_char_p
        b = mydll.CreateCompleteDemandSectorTheme(projectFolder, networkName, sectorizationName, fromTheme, toTheme)
        return _to_string(b)

    @staticmethod
    def CreateDemandSectorization(projectFolder, networkName, sectorizationName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        sectorizationName = _encode(sectorizationName)

        mydll = _load_dll()
        mydll.CreateDemandSectorization.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.CreateDemandSectorization.restype = c_char_p
        b = mydll.CreateDemandSectorization(projectFolder, networkName, sectorizationName)
        return _to_string(b)

    @staticmethod
    def CreateRemoveDemandSectorTheme(projectFolder, networkName, sectorizationName, themeName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        sectorizationName = _encode(sectorizationName)
        themeName = _encode(themeName)

        mydll = _load_dll()
        mydll.CreateRemoveDemandSectorTheme.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.CreateRemoveDemandSectorTheme.restype = c_char_p
        b = mydll.CreateRemoveDemandSectorTheme(projectFolder, networkName, sectorizationName, themeName)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def DemandBuilder(
            projectFolder,
            networkName,
            ids,
            auxiliarLayers,
            qgisredPointLayers="",
            qgisredLineLayers="",
            qgisredSectorLayers="",
            selectedAuxiliaryLayerFids=""):

        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        ids = _encode(ids)
        auxiliarLayers = _encode(auxiliarLayers)
        qgisredPointLayers = _encode(qgisredPointLayers)
        qgisredLineLayers = _encode(qgisredLineLayers)
        qgisredSectorLayers = _encode(qgisredSectorLayers)
        selectedAuxiliaryLayerFids = _encode(selectedAuxiliaryLayerFids)

        mydll = _load_dll()
        mydll.DemandBuilder.argtypes = (
            c_char_p, c_char_p, c_char_p,
            c_char_p, c_char_p, c_char_p, c_char_p, c_char_p
        )
        mydll.DemandBuilder.restype = c_char_p
        b = mydll.DemandBuilder(
            projectFolder,
            networkName,
            ids,
            auxiliarLayers,
            qgisredPointLayers,
            qgisredLineLayers,
            qgisredSectorLayers,
            selectedAuxiliaryLayerFids
        )
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def DemandSectorBuilder(projectFolder, networkName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)

        mydll = _load_dll()
        mydll.DemandSectorBuilder.argtypes = (c_char_p, c_char_p)
        mydll.DemandSectorBuilder.restype = c_char_p
        b = mydll.DemandSectorBuilder(projectFolder, networkName)
        return _to_string(b)

    @staticmethod
    def DemandSectorsIdentify(projectFolder, networkName, options):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        options = _encode(options)

        mydll = _load_dll()
        mydll.DemandSectorsIdentify.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.DemandSectorsIdentify.restype = c_char_p
        b = mydll.DemandSectorsIdentify(projectFolder, networkName, options)
        return _decode_text(b)

    @staticmethod
    @freezesCanvases
    def DemandSectors(projectFolder, networkName, options):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        options = _encode(options)

        mydll = _load_dll()
        mydll.DemandSectors.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.DemandSectors.restype = c_char_p
        b = mydll.DemandSectors(projectFolder, networkName, options)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def DemandSectorsRename(projectFolder, networkName, oldId, newId):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        oldId = _encode(oldId)
        newId = _encode(newId)

        mydll = _load_dll()
        mydll.DemandSectorsRename.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.DemandSectorsRename.restype = c_char_p
        b = mydll.DemandSectorsRename(projectFolder, networkName, oldId, newId)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def ElevationInterpolation(projectFolder, networkName, elevationFiles):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        elevationFiles = _encode(elevationFiles)

        mydll = _load_dll()
        mydll.ElevationInterpolation.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.ElevationInterpolation.restype = c_char_p
        b = mydll.ElevationInterpolation(projectFolder, networkName, elevationFiles)
        return _to_string(b)

    @staticmethod
    def GetDemandSectorThemes(projectFolder, networkName, sectorizationName):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        sectorizationName = _encode(sectorizationName)

        mydll = _load_dll()
        mydll.GetDemandSectorThemes.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.GetDemandSectorThemes.restype = c_char_p
        b = mydll.GetDemandSectorThemes(projectFolder, networkName, sectorizationName)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def IsolatedSegments(mydll, projectFolder, networkName, point):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        point = _encode(point)

        mydll.IsolatedSegments.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.IsolatedSegments.restype = c_char_p
        b = mydll.IsolatedSegments(projectFolder, networkName, point)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def ScenarioManager(projectFolder, networkName, ids):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        ids = _encode(ids)

        mydll = _load_dll()
        mydll.ScenarioManager.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.ScenarioManager.restype = c_char_p
        b = mydll.ScenarioManager(projectFolder, networkName, ids)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def SetRoughness(projectFolder, networkName, linkIds):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        linkIds = _encode(linkIds)

        mydll = _load_dll()
        mydll.SetRoughness.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.SetRoughness.restype = c_char_p
        b = mydll.SetRoughness(projectFolder, networkName, linkIds)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def Tree(projectFolder, networkName, point):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        point = _encode(point)

        mydll = _load_dll()
        mydll.Tree.argtypes = (c_char_p, c_char_p, c_char_p)
        mydll.Tree.restype = c_char_p
        b = mydll.Tree(projectFolder, networkName, point)
        return _to_string(b)

    @staticmethod
    @freezesCanvases
    def AutoTree(projectFolder, networkName, treeName, root, functionCostCode, ignoreClosedPipes):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        treeName = _encode(treeName)
        root = _encode(root)
        functionCostCode = _encode(functionCostCode)
        ignoreClosedPipes = _encode(ignoreClosedPipes)

        mydll = _load_dll()
        mydll.AutoTree.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.AutoTree.restype = c_char_p
        b = mydll.AutoTree(projectFolder, networkName, treeName, root, functionCostCode, ignoreClosedPipes)
        return _to_string(b)

    @staticmethod
    def UpdateDemandSectorThemesFromSource(projectFolder, networkName, sectorizationName, sourceTheme):
        projectFolder = _encode(projectFolder)
        networkName = _encode(networkName)
        sectorizationName = _encode(sectorizationName)
        sourceTheme = _encode(sourceTheme)

        mydll = _load_dll()
        mydll.UpdateDemandSectorThemesFromSource.argtypes = (c_char_p, c_char_p, c_char_p, c_char_p)
        mydll.UpdateDemandSectorThemesFromSource.restype = c_char_p
        b = mydll.UpdateDemandSectorThemesFromSource(projectFolder, networkName, sectorizationName, sourceTheme)
        return _to_string(b)
