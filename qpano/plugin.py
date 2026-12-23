# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Main QGIS plugin controller for qPano."""

import os

from qgis.PyQt.QtGui import QIcon

from .compat import QAction, RightDockWidgetArea
from .ui.dock_widget import QPanoDockWidget


class QPanoPlugin:
    """Lifecycle wrapper connecting qPano to QGIS menus, toolbar, and dock."""

    MENU_NAME = "&qPano"

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.action = None
        self.dock = None

    def initGui(self) -> None:
        icon_path = os.path.join(self.plugin_dir, "resources", "icon.svg")
        self.action = QAction(QIcon(icon_path), "qPano — Georeferenced Video", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip("Open synchronized regular and 360° georeferenced video player")
        self.action.triggered.connect(self._toggle_dock)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(self.MENU_NAME, self.action)

    def _toggle_dock(self, checked: bool) -> None:
        if checked:
            if self.dock is None:
                self.dock = QPanoDockWidget(self.iface, self.iface.mainWindow())
                self.dock.closed.connect(self._on_dock_closed)
                self.iface.addDockWidget(RightDockWidgetArea, self.dock)
            self.dock.show()
            self.dock.raise_()
        else:
            if self.dock is not None:
                self.dock.hide()

    def _on_dock_closed(self) -> None:
        if self.action is not None:
            self.action.setChecked(False)

    def unload(self) -> None:
        if self.dock is not None:
            self.dock.cleanup()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        if self.action is not None:
            self.iface.removePluginMenu(self.MENU_NAME, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None
