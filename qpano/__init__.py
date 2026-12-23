# -*- coding: utf-8 -*-
"""qPano plugin package entry point."""


def classFactory(iface):
    """Instantiate the qPano plugin for QGIS.

    :param iface: QgisInterface instance provided by QGIS.
    """
    from .plugin import QPanoPlugin
    return QPanoPlugin(iface)
