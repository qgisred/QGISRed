# -*- coding: utf-8 -*-
import os
import shutil
import tempfile

from qgis.core import QgsCoordinateTransform, QgsProject, QgsVectorFileWriter, QgsVectorLayer


NO_ERROR = 0


class QGISRedReprojectionUtils:
    @staticmethod
    def reprojectShapefile(sourcePath, targetCrs, folder, baseName, fallbackCrs=None):
        """Write a copy of the shapefile in targetCrs under folder/baseName.shp.

        Returns (path without extension, "") or (None, error message). The copy keeps the encoding of
        the source so the DBF text reaches the DLL byte for byte. A source without CRS is read as
        fallbackCrs.
        """
        source = QgsVectorLayer(sourcePath, baseName, "ogr")
        if not source.isValid():
            return None, sourcePath
        if not source.crs().isValid() and fallbackCrs is not None:
            source.setCrs(fallbackCrs)

        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "ESRI Shapefile"
        options.fileEncoding = source.dataProvider().encoding() or "UTF-8"
        options.ct = QgsCoordinateTransform(source.crs(), targetCrs, QgsProject.instance())

        target = os.path.join(folder, baseName)
        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            source, target + ".shp", QgsProject.instance().transformContext(), options)
        if result[0] != NO_ERROR:
            return None, result[1]
        return target, ""

    @staticmethod
    def projectShapefiles(projectDir, networkName):
        """Every shapefile of the project, the staging folders of the DLL excluded."""
        paths = []
        for root, folders, files in os.walk(projectDir):
            folders[:] = [folder for folder in folders if not folder.startswith("_aux_")]
            for name in files:
                if name.lower().endswith(".shp") and name.startswith(networkName + "_"):
                    paths.append(os.path.join(root, name))
        return paths

    @staticmethod
    def reprojectInPlace(paths, targetCrs, fallbackCrs):
        """Overwrite the geometry of each shapefile with its reprojection into targetCrs.

        Nothing is touched unless every file could be reprojected. The files are overwritten, never
        deleted, so the layers QGIS has open keep pointing at them.
        Returns (paths that changed, [(path, error)]).
        """
        copies, errors = {}, []
        folder = tempfile.mkdtemp(prefix="qgisred_reproject_")
        try:
            for index, path in enumerate(paths):
                current = QgsVectorLayer(path, "layer", "ogr").crs()
                if not current.isValid():
                    current = fallbackCrs
                if current is None or not current.isValid():
                    errors.append((path, "no CRS"))
                    continue
                if current == targetCrs:
                    continue
                copy, error = QGISRedReprojectionUtils.reprojectShapefile(path, targetCrs, folder, str(index), current)
                if copy is None:
                    errors.append((path, error))
                else:
                    copies[path] = copy
            if errors:
                return [], errors
            for path, copy in copies.items():
                stem = os.path.splitext(path)[0]
                for extension in (".shp", ".shx", ".prj"):
                    if os.path.exists(copy + extension):
                        shutil.copy2(copy + extension, stem + extension)
            return list(copies), []
        finally:
            shutil.rmtree(folder, ignore_errors=True)
