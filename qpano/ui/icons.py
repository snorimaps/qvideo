# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Crisp monochrome vector SVG icons for qPano video controls.

Rendered via Qt's built-in QSvgRenderer (bundled with QGIS 3 & 4) so icons
stay razor-sharp at any DPI with zero external icon dependencies.
"""

from qgis.PyQt.QtCore import QByteArray, QSize, Qt
from qgis.PyQt.QtGui import QIcon, QPainter, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer

from ..compat import IS_QT6

_TRANSPARENT = Qt.GlobalColor.transparent if IS_QT6 else Qt.transparent


_ICON_COLOR = "#1a1a1a"

_SVGS = {
    "skip_prev": (
        '<path d="M5 5h2.5v14H5z" fill="{c}"/>'
        '<path d="M13.5 12L21 6.5v11z" fill="{c}"/>'
        '<path d="M8.5 12L15 6.5v11z" fill="{c}"/>'
    ),
    "prev_frame": (
        '<path d="M7 6h2.2v12H7z" fill="{c}"/>'
        '<path d="M11 12l8-6v12z" fill="{c}"/>'
    ),
    "play": (
        '<path d="M7 5l12 7-12 7z" fill="{c}"/>'
    ),
    "pause": (
        '<rect x="6" y="5" width="4.2" height="14" rx="0.8" fill="{c}"/>'
        '<rect x="13.8" y="5" width="4.2" height="14" rx="0.8" fill="{c}"/>'
    ),
    "stop": (
        '<rect x="6" y="6" width="12" height="12" rx="1" fill="{c}"/>'
    ),
    "next_frame": (
        '<path d="M5 6l8 6-8 6z" fill="{c}"/>'
        '<path d="M14.8 6H17v12h-2.2z" fill="{c}"/>'
    ),
    "skip_next": (
        '<path d="M3 6.5L10.5 12 3 17.5z" fill="{c}"/>'
        '<path d="M9 6.5L16.5 12 9 17.5z" fill="{c}"/>'
        '<path d="M16.5 5H19v14h-2.5z" fill="{c}"/>'
    ),
    "volume_on": (
        '<path d="M4 9.5h4l4.5-4v13L8 14.5H4z" fill="{c}"/>'
        '<path d="M15.5 9a4.5 4.5 0 010 6" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
        '<path d="M18.2 6.8a8 8 0 010 10.4" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "volume_off": (
        '<path d="M4 9.5h4l4.5-4v13L8 14.5H4z" fill="{c}"/>'
        '<path d="M15.5 9.5l5 5M20.5 9.5l-5 5" fill="none" stroke="{c}" stroke-width="1.9" stroke-linecap="round"/>'
    ),
    "snapshot": (
        '<path d="M4 8h3l1.5-2h7L17 8h3a1.5 1.5 0 011.5 1.5v8.5A1.5 1.5 0 0120 19.5H4A1.5 1.5 0 012.5 18V9.5A1.5 1.5 0 014 8z" '
        'fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="12" cy="13.5" r="3.4" fill="none" stroke="{c}" stroke-width="1.8"/>'
    ),
    "add_layer": (
        '<path d="M12 4L3 8.5l9 4.5 9-4.5z" fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M3 13l9 4.5 9-4.5" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M3 17l9 4.5 9-4.5" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "anchor": (
        '<circle cx="12" cy="10" r="3" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M12 2.5C7.8 2.5 4.5 5.8 4.5 10c0 5.4 7.5 11.5 7.5 11.5S19.5 15.4 19.5 10c0-4.2-3.3-7.5-7.5-7.5z" '
        'fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "motion": (
        '<path d="M4 16l4-6 4 3 5-7" fill="none" stroke="{c}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M14 6h3.5v3.5" fill="none" stroke="{c}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
}


def make_icon(name: str, size: int = 20, color: str = _ICON_COLOR) -> QIcon:
    """Return a crisp monochrome ``QIcon`` rendered from an embedded SVG."""
    body = _SVGS.get(name, "").format(c=color)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    # Render at 2x for crisp HiDPI edges
    hi = size * 2
    hi_pm = QPixmap(QSize(hi, hi))
    hi_pm.fill(_TRANSPARENT)
    painter = QPainter(hi_pm)
    renderer.render(painter)
    painter.end()
    hi_pm.setDevicePixelRatio(2.0)
    return QIcon(hi_pm)
