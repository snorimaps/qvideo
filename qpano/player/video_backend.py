# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Cross-version QtMultimedia video decoder backend (Qt5 & Qt6).

Emits decoded video frames as ``QImage`` objects so both regular flat and
360-degree equirectangular viewers can render them with zero external
dependencies.
"""

import threading

from qgis.PyQt.QtCore import QObject, QTimer, Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QImage

from ..compat import (
    IS_QT6,
    ImageFormat_RGB888,
    QAbstractVideoBuffer,
    QAbstractVideoSurface,
    QAudioOutput,
    QMediaContent,
    QMediaPlayer,
    QVideoFrame,
    QVideoSink,
    QVideoSurfaceFormat,
)


def _qvideoframe_to_qimage(frame: QVideoFrame) -> QImage:
    """Convert a QVideoFrame to a detached RGB888/ARGB32 QImage safely."""
    if frame is None or not frame.isValid():
        return QImage()

    if IS_QT6:
        img = frame.toImage()
        if not img.isNull():
            return img.copy()
        return QImage()

    # Qt5 path: QVideoFrame.image() exists in Qt 5.15+
    if hasattr(frame, "image"):
        img = frame.image()
        if not img.isNull():
            return img.copy()

    # Manual map fallback for older Qt5 builds
    if frame.map(QAbstractVideoBuffer.ReadOnly):
        try:
            fmt = QVideoFrame.imageFormatFromPixelFormat(frame.pixelFormat())
            if fmt != QImage.Format_Invalid:
                img = QImage(
                    frame.bits(),
                    frame.width(),
                    frame.height(),
                    frame.bytesPerLine(),
                    fmt,
                ).copy()
                return img
        finally:
            frame.unmap()
    return QImage()


if not IS_QT6:

    class _Qt5FrameSurface(QAbstractVideoSurface):
        """Custom QAbstractVideoSurface with latest-frame coalescing (no queue lag)."""

        frame_ready = pyqtSignal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self._lock = threading.Lock()
            self._latest_frame = None
            self._pending = False

        def take_latest_frame(self):
            with self._lock:
                img = self._latest_frame
                self._latest_frame = None
                self._pending = False
                return img

        def supportedPixelFormats(self, handle_type=QAbstractVideoBuffer.NoHandle):
            if handle_type == QAbstractVideoBuffer.NoHandle:
                return [
                    QVideoFrame.Format_RGB32,
                    QVideoFrame.Format_ARGB32,
                    QVideoFrame.Format_ARGB32_Premultiplied,
                    QVideoFrame.Format_RGB24,
                    QVideoFrame.Format_BGR32,
                    QVideoFrame.Format_BGRA32,
                    QVideoFrame.Format_Jpeg,
                    QVideoFrame.Format_NV12,
                    QVideoFrame.Format_YUV420P,
                    QVideoFrame.Format_YV12,
                    QVideoFrame.Format_YUYV,
                    QVideoFrame.Format_UYVY,
                ]
            return []

        def start(self, fmt: QVideoSurfaceFormat) -> bool:
            return super().start(fmt)

        def present(self, frame: QVideoFrame) -> bool:
            if not frame.isValid():
                return False
            img = _qvideoframe_to_qimage(frame)
            if not img.isNull():
                # Keep native RGB32/ARGB32 so zero CPU conversion is needed later
                with self._lock:
                    self._latest_frame = img
                    should_emit = not self._pending
                    self._pending = True
                if should_emit:
                    self.frame_ready.emit()
            return True


class VideoBackend(QObject):
    """Unified wrapper over QMediaPlayer for QGIS 3 (Qt5) and QGIS 4 (Qt6)."""

    frame_ready = pyqtSignal(QImage)
    position_changed = pyqtSignal(int)   # milliseconds
    duration_changed = pyqtSignal(int)   # milliseconds
    state_changed = pyqtSignal(str)      # "playing", "paused", "stopped"
    error_occurred = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._player.setNotifyInterval(33) if hasattr(self._player, "setNotifyInterval") else None
        self._last_error = ""

        if IS_QT6:
            self._audio = QAudioOutput(self)
            self._audio.setVolume(0.75)
            self._player.setAudioOutput(self._audio)
            self._sink = QVideoSink(self)
            self._player.setVideoSink(self._sink)
            self._sink.videoFrameChanged.connect(self._on_qt6_frame)
            self._player.playbackStateChanged.connect(self._on_state_changed)
            self._player.errorOccurred.connect(self._on_qt6_error)
        else:
            self._audio = None
            self._surface = _Qt5FrameSurface(self)
            self._surface.frame_ready.connect(self._on_qt5_frame_ready, Qt.QueuedConnection)
            self._player.setVideoOutput(self._surface)
            self._player.setVolume(75)
            self._player.stateChanged.connect(self._on_state_changed)
            self._player.error.connect(self._on_qt5_error)

        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)

    def _on_qt5_frame_ready(self) -> None:
        img = self._surface.take_latest_frame()
        if img is not None and not img.isNull():
            self.frame_ready.emit(img)

    def _on_qt6_frame(self, frame: QVideoFrame) -> None:
        img = _qvideoframe_to_qimage(frame)
        if not img.isNull():
            self.frame_ready.emit(img)

    def _on_position_changed(self, pos_ms: int) -> None:
        self.position_changed.emit(int(pos_ms))

    def _on_duration_changed(self, dur_ms: int) -> None:
        self.duration_changed.emit(int(dur_ms))

    def _on_state_changed(self, state) -> None:
        if IS_QT6:
            ps = QMediaPlayer.PlaybackState
            if state == ps.PlayingState:
                self.state_changed.emit("playing")
            elif state == ps.PausedState:
                self.state_changed.emit("paused")
            else:
                self.state_changed.emit("stopped")
        else:
            if state == QMediaPlayer.PlayingState:
                self.state_changed.emit("playing")
            elif state == QMediaPlayer.PausedState:
                self.state_changed.emit("paused")
            else:
                self.state_changed.emit("stopped")

    def _on_qt6_error(self, _err, msg: str) -> None:
        self._last_error = msg or "Unknown media playback error."
        self.error_occurred.emit(self._last_error)

    def _on_qt5_error(self, _err) -> None:
        msg = self._player.errorString()
        self._last_error = msg or "Unknown media playback error."
        self.error_occurred.emit(self._last_error)

    # --- Public control API ---

    def load(self, path: str) -> None:
        """Load a local video file and pause on the first frame if supported."""
        url = QUrl.fromLocalFile(path)
        if IS_QT6:
            self._player.setSource(url)
        else:
            self._player.setMedia(QMediaContent(url))

    def clear(self) -> None:
        self._player.stop()
        if IS_QT6:
            self._player.setSource(QUrl())
        else:
            self._player.setMedia(QMediaContent())

    def play(self) -> None:
        self._player.play()

    def pause(self) -> None:
        self._player.pause()

    def stop(self) -> None:
        self._player.stop()

    def toggle_play_pause(self) -> None:
        if self.is_playing:
            self.pause()
        else:
            self.play()

    @property
    def is_playing(self) -> bool:
        if IS_QT6:
            return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        return self._player.state() == QMediaPlayer.PlayingState

    def position_ms(self) -> int:
        return int(self._player.position())

    def duration_ms(self) -> int:
        return int(self._player.duration())

    def seek(self, pos_ms: int) -> None:
        dur = self.duration_ms()
        clamped = max(0, int(pos_ms))
        if dur > 0:
            clamped = min(dur, clamped)
        self._player.setPosition(clamped)

    def set_playback_rate(self, rate: float) -> None:
        self._player.setPlaybackRate(float(rate))

    def set_volume(self, volume_0_100: int) -> None:
        v = max(0, min(100, int(volume_0_100)))
        if IS_QT6:
            self._audio.setVolume(v / 100.0)
        else:
            self._player.setVolume(v)

    def set_muted(self, muted: bool) -> None:
        if IS_QT6:
            self._audio.setMuted(bool(muted))
        else:
            self._player.setMuted(bool(muted))
