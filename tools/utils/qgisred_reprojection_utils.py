# -*- coding: utf-8 -*-
import os

from qgis.core import QgsCoordinateTransform, QgsProject, QgsVectorFileWriter, QgsVectorLayer


NO_ERROR = 0


class QGISRedReprojectionUtils:
    @staticmethod
    def reprojectShapefile(sourcePath, targetCrs, folder, baseName):
        """Write a copy of the shapefile in targetCrs under folder/baseName.shp.

        Returns (path without extension, "") or (None, error message). The copy keeps the encoding of
        the source so the DBF text reaches the DLL byte for byte.
        """
        source = QgsVectorLayer(sourcePath, baseName, "ogr")
        if not source.isValid():
            return None, sourcePath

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
