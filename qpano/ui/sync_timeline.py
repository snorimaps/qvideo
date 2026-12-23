# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Interactive visual dual-timeline widget for aligning Video and GPX."""

from qgis.PyQt.QtCore import QRectF, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QPainter, QPen

from qgis.PyQt.QtWidgets import QWidget

from ..compat import (
    AlignCenter,
    AlignLeft,
    AlignVCenter,
    Antialiasing,
    ClosedHandCursor,
    LeftButton,
    OpenHandCursor,
    SP_Expanding,
    SP_Fixed,
    event_pos_f,
)


def _fmt_dur(sec: float) -> str:
    s = max(0, int(round(sec)))
    m = s // 60
    rem = s % 60
    return f"{m:02d}:{rem:02d}"


class DualTimelineWidget(QWidget):
    """Shows Video and GPX bars stacked; drag the GPX bar to adjust sync live.

    Convention (matching ``SyncEngine``):
        ``gpx_elapsed_sec = video_sec + total_offset_sec``
    So:
        - ``total_offset_sec == 0``: Video start and GPX start line up vertically.
        - ``total_offset_sec < 0``: GPX starts AFTER video start (bar shifted right).
        - ``total_offset_sec > 0``: GPX starts BEFORE video start (bar shifted left).
    """

    offset_changed = pyqtSignal(float)  # new total_offset_sec while dragging
    drag_finished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(SP_Expanding, SP_Fixed)
        self.setFixedHeight(44)
        self.setCursor(OpenHandCursor)
        self.setToolTip("Drag the amber GPX bar left or right to align it with the blue Video bar")

        self._video_dur = 0.0
        self._gpx_dur = 0.0
        self._total_offset = 0.0  # gpx_elapsed = video_sec + total_offset
        self._video_pos = 0.0
        self._has_gpx = False

        self._dragging = False
        self._drag_start_x = 0.0
        self._drag_start_offset = 0.0

        # Cached mapping for mouse dragging
        self._span_min = 0.0
        self._span_max = 1.0
        self._label_w = 42.0

    def set_state(
        self,
        video_dur_sec: float,
        gpx_dur_sec: float,
        total_offset_sec: float,
        video_pos_sec: float,
        has_gpx: bool,
    ) -> None:
        self._video_dur = max(0.0, float(video_dur_sec or 0.0))
        self._gpx_dur = max(0.0, float(gpx_dur_sec or 0.0))
        if not self._dragging:
            self._total_offset = float(total_offset_sec or 0.0)
        self._video_pos = max(0.0, float(video_pos_sec or 0.0))
        self._has_gpx = bool(has_gpx)
        self.update()

    def _compute_span(self):
        # In video-time coordinates:
        # Video spans [0, video_dur]
        # GPX spans [-total_offset, gpx_dur - total_offset]
        v0, v1 = 0.0, max(1.0, self._video_dur)
        if self._has_gpx:
            g0 = -self._total_offset
            g1 = self._gpx_dur - self._total_offset
            lo = min(v0, g0)
            hi = max(v1, g1)
        else:
            lo, hi = v0, v1
        pad = max(2.0, (hi - lo) * 0.05)
        return lo - pad, hi + pad

    def _time_to_x(self, t: float, track_left: float, track_w: float) -> float:
        span = max(0.001, self._span_max - self._span_min)
        return track_left + ((t - self._span_min) / span) * track_w

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        p.setPen(QColor(200, 208, 218))
        p.setBrush(QColor(242, 245, 249))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 4, 4)

        track_left = self._label_w + 4.0
        track_right = w - 8.0
        track_w = max(20.0, track_right - track_left)

        if not self._dragging:
            self._span_min, self._span_max = self._compute_span()

        font = QFont()
        font.setPointSize(8)
        font.setBold(True)
        p.setFont(font)

        # Row labels
        vid_rect = QRectF(6, 5, self._label_w - 6, 15)
        gpx_rect = QRectF(6, 24, self._label_w - 6, 15)
        p.setPen(QColor(37, 99, 235))
        p.drawText(vid_rect, AlignLeft | AlignVCenter, "Video")
        p.setPen(QColor(180, 100, 15))
        p.drawText(gpx_rect, AlignLeft | AlignVCenter, "GPX")

        # Video bar [0, video_dur]
        if self._video_dur > 0:
            vx0 = self._time_to_x(0.0, track_left, track_w)
            vx1 = self._time_to_x(self._video_dur, track_left, track_w)
            vbar = QRectF(vx0, 6, max(4.0, vx1 - vx0), 13)
            p.setPen(QColor(29, 78, 216))
            p.setBrush(QColor(59, 130, 246, 205))
            p.drawRoundedRect(vbar, 3, 3)
            if vbar.width() > 42:
                p.setPen(QColor(255, 255, 255))
                p.drawText(vbar, AlignCenter, _fmt_dur(self._video_dur))

        # GPX bar [-total_offset, gpx_dur - total_offset]
        if self._has_gpx and self._gpx_dur > 0:
            gx0 = self._time_to_x(-self._total_offset, track_left, track_w)
            gx1 = self._time_to_x(self._gpx_dur - self._total_offset, track_left, track_w)
            gbar = QRectF(gx0, 25, max(4.0, gx1 - gx0), 13)
            p.setPen(QColor(180, 83, 9))
            p.setBrush(QColor(245, 158, 11, 215))
            p.drawRoundedRect(gbar, 3, 3)
            if gbar.width() > 42:
                p.setPen(QColor(25, 25, 25))
                p.drawText(gbar, AlignCenter, _fmt_dur(self._gpx_dur))
        else:
            p.setPen(QColor(130, 140, 155))
            p.drawText(QRectF(track_left, 24, track_w, 15), AlignLeft | AlignVCenter, "No GPX paired")

        # Vertical playhead line
        if self._video_dur > 0:
            px = self._time_to_x(self._video_pos, track_left, track_w)
            p.setPen(QPen(QColor(220, 38, 38, 220), 1.6))
            p.drawLine(int(round(px)), 2, int(round(px)), int(h - 2))

        p.end()

    def mousePressEvent(self, event) -> None:
        if self._has_gpx and event.button() == LeftButton:
            self._dragging = True
            self._drag_start_x = event_pos_f(event).x()
            self._drag_start_offset = self._total_offset
            # Freeze span during drag so bar slides smoothly under the cursor
            self._span_min, self._span_max = self._compute_span()
            self.setCursor(ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self._has_gpx:
            dx = event_pos_f(event).x() - self._drag_start_x
            track_w = max(20.0, float(self.width()) - self._label_w - 12.0)
            span = max(0.001, self._span_max - self._span_min)
            dt_video = (dx / track_w) * span
            # Shifting GPX bar right (+dt_video) decreases total_offset
            self._total_offset = self._drag_start_offset - dt_video
            self.offset_changed.emit(self._total_offset)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self._dragging = False
            self.setCursor(OpenHandCursor)
            self.update()
            self.drag_finished.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)
