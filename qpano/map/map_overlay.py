# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""QGIS map canvas overlays: GPX tracks, position marker, and 360° FOV cone."""

import math
from typing import List, Optional

from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
)
from qgis.gui import QgsRubberBand, QgsVertexMarker

from ..compat import LineGeometry, PolygonGeometry
from ..core.gpx_track import GpxTrack, TrackPoint
from ..core.playlist import PlaylistItem


_WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


class MapOverlay:
    """Manages track lines, live cursor marker, and directional FOV cone."""

    def __init__(self, canvas):
        self.canvas = canvas
        self._inactive_bands: List[QgsRubberBand] = []
        self._active_band: Optional[QgsRubberBand] = None
        self._fov_band: Optional[QgsRubberBand] = None
        self._marker: Optional[QgsVertexMarker] = None
        self._last_point: Optional[TrackPoint] = None
        self._last_in_range: bool = True

        self.canvas.destinationCrsChanged.connect(self._on_crs_changed)
        self._current_items: List[PlaylistItem] = []
        self._active_index: int = -1

    def _transform_to_map(self) -> QgsCoordinateTransform:
        return QgsCoordinateTransform(
            _WGS84,
            self.canvas.mapSettings().destinationCrs(),
            QgsProject.instance(),
        )

    def _on_crs_changed(self) -> None:
        if self._current_items:
            self.set_tracks(self._current_items, self._active_index)
            if self._last_point is not None:
                self.update_cursor(self._last_point, self._last_in_range, 0.0, 90.0, False)

    def set_tracks(self, items: List[PlaylistItem], active_index: int) -> None:
        """Render all playlist GPX tracks, highlighting the active one."""
        self._current_items = list(items)
        self._active_index = active_index
        self._clear_bands()

        if not items:
            return

        xform = self._transform_to_map()
        for idx, item in enumerate(items):
            if not item.track or item.track.is_empty:
                continue
            pts = []
            for p in item.track.points:
                try:
                    pts.append(xform.transform(QgsPointXY(p.lon, p.lat)))
                except Exception:
                    continue
            if len(pts) < 2:
                continue

            band = QgsRubberBand(self.canvas, LineGeometry)
            if idx == active_index:
                band.setColor(QColor(0, 145, 255, 220))
                band.setWidth(4)
                self._active_band = band
            else:
                band.setColor(QColor(130, 145, 165, 150))
                band.setWidth(2)
                self._inactive_bands.append(band)
            band.setToGeometry(QgsGeometry.fromPolylineXY(pts), None)

    def zoom_to_track(self, track: Optional[GpxTrack]) -> None:
        """Zoom the QGIS map canvas to fit ``track`` with a small margin."""
        if not track or track.is_empty or track.bounds is None:
            return
        min_lon, min_lat, max_lon, max_lat = track.bounds
        xform = self._transform_to_map()
        try:
            rect = xform.transformBoundingBox(QgsRectangle(min_lon, min_lat, max_lon, max_lat))
            rect.scale(1.15)
            self.canvas.setExtent(rect)
            self.canvas.refresh()
        except Exception:
            pass

    def zoom_to_point(self, lat: float, lon: float, radius_m: float = 120.0) -> None:
        """Zoom the QGIS map canvas tightly around a specific WGS84 coordinate."""
        d_lat = radius_m / 110540.0
        cos_lat = max(0.05, math.cos(math.radians(lat)))
        d_lon = radius_m / (111320.0 * cos_lat)
        xform = self._transform_to_map()
        try:
            rect = xform.transformBoundingBox(
                QgsRectangle(lon - d_lon, lat - d_lat, lon + d_lon, lat + d_lat)
            )
            self.canvas.setExtent(rect)
            self.canvas.refresh()
        except Exception:
            pass

    def update_cursor(
        self,
        point: Optional[TrackPoint],
        in_range: bool,
        yaw_deg: float = 0.0,
        fov_deg: float = 90.0,
        follow_map: bool = False,
    ) -> None:
        """Move the active position marker and rotate the FOV view cone."""
        if point is None:
            self._clear_cursor()
            return

        self._last_point = point
        self._last_in_range = in_range
        xform = self._transform_to_map()
        try:
            map_pt = xform.transform(QgsPointXY(point.lon, point.lat))
        except Exception:
            return

        # Position marker
        if self._marker is None:
            self._marker = QgsVertexMarker(self.canvas)
            self._marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
            self._marker.setIconSize(13)
            self._marker.setPenWidth(3)
        if in_range:
            self._marker.setColor(QColor(255, 255, 255))
            self._marker.setFillColor(QColor(0, 145, 255))
        else:
            self._marker.setColor(QColor(255, 210, 80))
            self._marker.setFillColor(QColor(200, 120, 0))
        self._marker.setCenter(map_pt)
        self._marker.show()

        # FOV cone polygon in map units
        bearing = ((point.course_deg or 0.0) + yaw_deg) % 360.0
        half_fov = max(12.0, min(70.0, fov_deg * 0.5))
        cone_len = max(self.canvas.mapUnitsPerPixel() * 48.0, 1e-6)

        if self._fov_band is None:
            self._fov_band = QgsRubberBand(self.canvas, PolygonGeometry)
            self._fov_band.setColor(QColor(0, 145, 255, 190))
            self._fov_band.setFillColor(QColor(0, 145, 255, 65))
            self._fov_band.setWidth(2)

        cone_pts = [map_pt]
        steps = 12
        for i in range(steps + 1):
            ang_deg = bearing - half_fov + (2.0 * half_fov * i / steps)
            ang_rad = math.radians(ang_deg)
            cone_pts.append(
                QgsPointXY(
                    map_pt.x() + math.sin(ang_rad) * cone_len,
                    map_pt.y() + math.cos(ang_rad) * cone_len,
                )
            )
        cone_pts.append(map_pt)
        self._fov_band.setToGeometry(QgsGeometry.fromPolygonXY([cone_pts]), None)
        self._fov_band.show()

        if follow_map and in_range:
            extent = self.canvas.extent()
            margin_x = extent.width() * 0.15
            margin_y = extent.height() * 0.15
            inner = QgsRectangle(
                extent.xMinimum() + margin_x,
                extent.yMinimum() + margin_y,
                extent.xMaximum() - margin_x,
                extent.yMaximum() - margin_y,
            )
            if not inner.contains(map_pt):
                self.canvas.setCenter(map_pt)
                self.canvas.refresh()

    def _clear_bands(self) -> None:
        scene = self.canvas.scene()
        for b in self._inactive_bands:
            scene.removeItem(b)
        self._inactive_bands.clear()
        if self._active_band is not None:
            scene.removeItem(self._active_band)
            self._active_band = None

    def _clear_cursor(self) -> None:
        scene = self.canvas.scene()
        if self._marker is not None:
            scene.removeItem(self._marker)
            self._marker = None
        if self._fov_band is not None:
            scene.removeItem(self._fov_band)
            self._fov_band = None
        self._last_point = None

    def clear_all(self) -> None:
        """Remove all graphics items cleanly from the map canvas."""
        self._current_items.clear()
        self._active_index = -1
        self._clear_bands()
        self._clear_cursor()
        try:
            self.canvas.destinationCrsChanged.disconnect(self._on_crs_changed)
        except Exception:
            pass
