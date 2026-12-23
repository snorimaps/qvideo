# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Interactive QGIS map tool: click near any playlist GPX track to seek."""

from typing import Callable, List, Optional

from qgis.PyQt.QtCore import pyqtSignal
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsProject,
)
from qgis.gui import QgsMapTool

from ..compat import CrossCursor, LeftButton
from ..core.playlist import PlaylistItem


_WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


class TrackPickMapTool(QgsMapTool):
    """Emits ``track_clicked(playlist_index, gpx_elapsed_sec)`` on click."""

    track_clicked = pyqtSignal(int, float)

    def __init__(self, canvas, items_provider: Callable[[], List[PlaylistItem]]):
        super().__init__(canvas)
        self._items_provider = items_provider
        self.setCursor(CrossCursor)

    def canvasReleaseEvent(self, event) -> None:
        if event.button() != LeftButton:
            return
        items = self._items_provider()
        if not items:
            return

        map_pt = self.toMapCoordinates(event.pos())
        xform = QgsCoordinateTransform(
            self.canvas().mapSettings().destinationCrs(),
            _WGS84,
            QgsProject.instance(),
        )
        try:
            ll = xform.transform(map_pt)
        except Exception:
            return

        best_idx: Optional[int] = None
        best_elapsed = 0.0
        best_dist = float("inf")

        for idx, item in enumerate(items):
            if not item.track or item.track.is_empty:
                continue
            elapsed, dist = item.track.nearest_elapsed_for_latlon(ll.y(), ll.x())
            if dist < best_dist:
                best_dist = dist
                best_elapsed = elapsed
                best_idx = idx

        # Generous tolerance so users can easily click along a route
        if best_idx is not None and best_dist <= 200.0:
            self.track_clicked.emit(best_idx, best_elapsed)
