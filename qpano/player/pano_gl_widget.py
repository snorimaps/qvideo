# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Interactive 360-degree equirectangular & regular flat video viewer.

Uses Qt's built-in ``QOpenGLWidget`` + GLSL fragment shader (no PyOpenGL,
OpenCV, or WebEngine required) with an automatic ``numpy``/``QPainter``
fallback if OpenGL shaders cannot initialize on a given GPU/driver.
"""

import math
from typing import Optional

from qgis.PyQt.QtCore import QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QFont
from qgis.PyQt.QtWidgets import QWidget, QVBoxLayout

from ..compat import (
    AlignCenter,
    Antialiasing,
    ArrowCursor,
    ClosedHandCursor,
    HAS_QT_OPENGL,
    IS_QT6,
    ImageFormat_ARGB32,
    ImageFormat_ARGB32_Premul,
    ImageFormat_RGB32,
    ImageFormat_RGB888,
    ImageFormat_RGBA8888,
    LeftButton,
    OpenHandCursor,
    QOpenGLBuffer,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLTexture,
    QOpenGLWidget,
    SP_Expanding,
    SmoothPixmapTransform,
    event_pos_f,
    get_gl_functions,
    wheel_delta_y,
)

try:
    import numpy as np
    _HAS_NUMPY = True
except Exception:
    np = None
    _HAS_NUMPY = False


_VERTEX_SHADER = """
attribute vec2 a_pos;
varying vec2 v_uv;
void main() {
    v_uv = a_pos * 0.5 + 0.5;
    gl_Position = vec4(a_pos, 0.0, 1.0);
}
"""

_FRAG_SHADER_360 = """
uniform sampler2D u_tex;
uniform float u_yaw;
uniform float u_pitch;
uniform float u_fov;
uniform float u_aspect;
varying vec2 v_uv;

const float PI = 3.14159265359;

void main() {
    vec2 ndc = v_uv * 2.0 - 1.0;
    float half_h = tan(radians(u_fov) * 0.5);
    float half_w = half_h * u_aspect;

    // Camera ray (forward is +Z, right is +X, up is +Y)
    vec3 dir = normalize(vec3(ndc.x * half_w, ndc.y * half_h, 1.0));

    // Apply pitch around X axis
    float cp = cos(radians(u_pitch));
    float sp = sin(radians(u_pitch));
    vec3 dp = vec3(
        dir.x,
        dir.y * cp - dir.z * sp,
        dir.y * sp + dir.z * cp
    );

    // Apply yaw around Y axis
    float cy = cos(radians(u_yaw));
    float sy = sin(radians(u_yaw));
    vec3 d = vec3(
        dp.x * cy + dp.z * sy,
        dp.y,
        -dp.x * sy + dp.z * cy
    );

    float lon = atan(d.x, d.z);
    float lat = asin(clamp(d.y, -1.0, 1.0));

    vec2 eq = vec2(
        lon / (2.0 * PI) + 0.5,
        0.5 - lat / PI
    );
    gl_FragColor = texture2D(u_tex, eq);
}
"""

_FRAG_SHADER_FLAT = """
uniform sampler2D u_tex;
uniform float u_view_aspect;
uniform float u_img_aspect;
varying vec2 v_uv;

void main() {
    vec2 uv = vec2(v_uv.x, 1.0 - v_uv.y);
    if (u_view_aspect > u_img_aspect) {
        float scale = u_view_aspect / u_img_aspect;
        uv.x = (uv.x - 0.5) * scale + 0.5;
    } else {
        float scale = u_img_aspect / u_view_aspect;
        uv.y = (uv.y - 0.5) * scale + 0.5;
    }
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) {
        gl_FragColor = vec4(0.05, 0.06, 0.08, 1.0);
    } else {
        gl_FragColor = texture2D(u_tex, uv);
    }
}
"""


def _render_equirect_numpy(
    img: QImage, out_w: int, out_h: int, yaw_deg: float, pitch_deg: float, fov_deg: float
) -> QImage:
    """CPU fallback using numpy for equirectangular -> rectilinear projection."""
    if not _HAS_NUMPY or img.isNull() or out_w <= 2 or out_h <= 2:
        return img

    rgb = img.convertToFormat(ImageFormat_RGB888)
    sw, sh = rgb.width(), rgb.height()
    bpl = rgb.bytesPerLine()
    ptr = rgb.constBits()
    ptr.setsize(sh * bpl)
    src = np.frombuffer(ptr, dtype=np.uint8).reshape((sh, bpl))[:, : sw * 3].reshape((sh, sw, 3))

    # Keep sharper resolution if CPU fallback is ever used
    rw = min(out_w, 1280)
    rh = max(1, int(round(rw * out_h / float(out_w))))

    aspect = rw / float(rh)
    half_h = math.tan(math.radians(fov_deg) * 0.5)
    half_w = half_h * aspect

    xs = np.linspace(-half_w, half_w, rw, dtype=np.float32)
    ys = np.linspace(half_h, -half_h, rh, dtype=np.float32)
    gx, gy = np.meshgrid(xs, ys)
    gz = np.ones_like(gx)
    inv_len = 1.0 / np.sqrt(gx * gx + gy * gy + gz * gz)
    dx, dy, dz = gx * inv_len, gy * inv_len, gz * inv_len

    cp, sp = math.cos(math.radians(pitch_deg)), math.sin(math.radians(pitch_deg))
    dp_y = dy * cp - dz * sp
    dp_z = dy * sp + dz * cp

    cy, sy = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    wx = dx * cy + dp_z * sy
    wy = dp_y
    wz = -dx * sy + dp_z * cy

    lon = np.arctan2(wx, wz)
    lat = np.arcsin(np.clip(wy, -1.0, 1.0))

    u = ((lon / (2.0 * math.pi) + 0.5) * (sw - 1)).astype(np.int32) % sw
    v = np.clip(((0.5 - lat / math.pi) * (sh - 1)).astype(np.int32), 0, sh - 1)

    out = np.ascontiguousarray(src[v, u])
    qimg = QImage(out.data, rw, rh, rw * 3, ImageFormat_RGB888).copy()
    return qimg


def _draw_overlays(
    painter: QPainter, width: int, height: int, badge_text: str, osd_lines
) -> None:
    """Draw non-overlapping OSD lines (top-left) and status pill (top-right)."""
    if not badge_text and not osd_lines:
        return
    painter.save()
    painter.setRenderHint(Antialiasing, True)
    font = QFont()
    font.setPointSize(9)
    font.setBold(True)
    painter.setFont(font)
    fm = painter.fontMetrics()

    def _text_w(s: str) -> int:
        return fm.horizontalAdvance(s) if hasattr(fm, "horizontalAdvance") else fm.width(s)

    pad_x, pad_y = 9, 5
    line_h = fm.height() + 2

    # 1. Stacked OSD lines in top-left (guaranteed non-overlapping)
    if osd_lines:
        max_w = max(_text_w(s) for s in osd_lines)
        box_h = len(osd_lines) * line_h + pad_y * 2
        box_rect = QRectF(10, 10, max_w + pad_x * 2, box_h)
        painter.setPen(QColor(255, 255, 255, 55))
        painter.setBrush(QColor(15, 20, 28, 195))
        painter.drawRoundedRect(box_rect, 6, 6)
        painter.setPen(QColor(238, 244, 250))
        y = 10 + pad_y + fm.ascent()
        for line in osd_lines:
            painter.drawText(int(10 + pad_x), int(y), line)
            y += line_h

    # 2. Warning/status badge in top-right (never overlaps top-left OSD)
    if badge_text:
        tw = _text_w(badge_text)
        th = fm.height()
        bw = tw + pad_x * 2
        bh = th + pad_y * 2
        bx = max(10, width - bw - 10)
        by = 10
        rect = QRectF(bx, by, bw, bh)
        painter.setPen(QColor(255, 255, 255, 45))
        painter.setBrush(QColor(20, 24, 30, 195))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor(245, 200, 90))
        painter.drawText(rect, AlignCenter, badge_text)
    painter.restore()


class _SoftwarePanoCanvas(QWidget):
    """Pure QPainter + numpy fallback canvas for 360° and flat frames."""

    view_changed = pyqtSignal(float, float, float)  # yaw, pitch, fov

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(SP_Expanding, SP_Expanding)
        self.setMinimumSize(280, 180)
        self.setCursor(OpenHandCursor)
        self._frame: Optional[QImage] = None
        self._is_360 = True
        self._yaw = 0.0
        self._pitch = 0.0
        self._fov = 90.0
        self._badge = ""
        self._osd_lines = []
        self._dragging = False
        self._last_pos = None

    def set_frame(self, img: QImage) -> None:
        self._frame = img
        self.update()

    def clear_frame(self) -> None:
        self._frame = None
        self.update()

    def set_is_360(self, is_360: bool) -> None:
        self._is_360 = bool(is_360)
        self.setCursor(OpenHandCursor if self._is_360 else ArrowCursor)
        self.update()

    def set_badge(self, text: str) -> None:
        if text != self._badge:
            self._badge = text
            self.update()

    def set_osd_lines(self, lines) -> None:
        lines = list(lines) if lines else []
        if lines != self._osd_lines:
            self._osd_lines = lines
            self.update()

    def reset_view(self) -> None:
        self._yaw = 0.0
        self._pitch = 0.0
        self._fov = 90.0
        self.view_changed.emit(self._yaw, self._pitch, self._fov)
        self.update()

    def view_state(self):
        return self._yaw, self._pitch, self._fov

    def render_snapshot(self, width: int = 1280, height: int = 720) -> Optional[QImage]:
        if self._frame is None or self._frame.isNull():
            return None
        if self._is_360 and _HAS_NUMPY:
            return _render_equirect_numpy(self._frame, width, height, self._yaw, self._pitch, self._fov)
        return self._frame.copy()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(14, 16, 20))
        painter.setRenderHint(SmoothPixmapTransform, True)

        if self._frame is None or self._frame.isNull():
            painter.setPen(QColor(150, 160, 175))
            painter.drawText(self.rect(), AlignCenter, "Open an MP4 video (+ GPX) to start")
        else:
            if self._is_360 and _HAS_NUMPY:
                proj = _render_equirect_numpy(
                    self._frame, self.width(), self.height(), self._yaw, self._pitch, self._fov
                )
                painter.drawImage(self.rect(), proj)
            else:
                sw, sh = self._frame.width(), self._frame.height()
                if sw > 0 and sh > 0:
                    scale = min(self.width() / float(sw), self.height() / float(sh))
                    dw, dh = sw * scale, sh * scale
                    dx = (self.width() - dw) * 0.5
                    dy = (self.height() - dh) * 0.5
                    painter.drawImage(QRectF(dx, dy, dw, dh), self._frame)

        _draw_overlays(painter, self.width(), self.height(), self._badge, self._osd_lines)
        painter.end()

    def mousePressEvent(self, event) -> None:
        if self._is_360 and event.button() == LeftButton:
            self._dragging = True
            self._last_pos = event_pos_f(event)
            self.setCursor(ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self._is_360 and self._last_pos is not None:
            pos = event_pos_f(event)
            dx = pos.x() - self._last_pos.x()
            dy = pos.y() - self._last_pos.y()
            self._last_pos = pos
            sens = self._fov / max(200.0, float(self.height()))
            self._yaw = (self._yaw - dx * sens) % 360.0
            self._pitch = max(-85.0, min(85.0, self._pitch + dy * sens))
            self.view_changed.emit(self._yaw, self._pitch, self._fov)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self._dragging = False
            self._last_pos = None
            self.setCursor(OpenHandCursor if self._is_360 else ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self._is_360:
            self.reset_view()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        if self._is_360:
            delta = wheel_delta_y(event)
            self._fov = max(30.0, min(120.0, self._fov - delta * 0.05))
            self.view_changed.emit(self._yaw, self._pitch, self._fov)
            self.update()
            event.accept()
            return
        super().wheelEvent(event)


if HAS_QT_OPENGL and QOpenGLWidget is not None:

    class _OpenGLPanoCanvas(QOpenGLWidget):
        """Hardware-accelerated OpenGL 360° & flat video widget."""

        view_changed = pyqtSignal(float, float, float)
        gl_failed = pyqtSignal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setSizePolicy(SP_Expanding, SP_Expanding)
            self.setMinimumSize(280, 180)
            self.setCursor(OpenHandCursor)

            self._frame: Optional[QImage] = None
            self._frame_dirty = False
            self._is_360 = True
            self._yaw = 0.0
            self._pitch = 0.0
            self._fov = 90.0
            self._badge = ""
            self._osd_lines = []
            self._dragging = False
            self._last_pos = None

            self._gl_ready = False
            self._gl_funcs = None
            self._prog_360 = None
            self._prog_flat = None
            self._texture = None
            self._vbo = None

        def initializeGL(self) -> None:
            try:
                import struct
                self._gl_funcs = get_gl_functions(self.context())
                if self._gl_funcs is None:
                    self._gl_ready = False
                    self.gl_failed.emit()
                    return
                self._prog_360 = self._compile_program(_VERTEX_SHADER, _FRAG_SHADER_360)
                self._prog_flat = self._compile_program(_VERTEX_SHADER, _FRAG_SHADER_FLAT)
                if self._prog_360 is None or self._prog_flat is None:
                    self._gl_ready = False
                    self.gl_failed.emit()
                    return
                # Static fullscreen quad VBO (works cleanly on PyQt5 & PyQt6 without PyOpenGL)
                quad = struct.pack("8f", -1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0)
                buf_type = QOpenGLBuffer.Type.VertexBuffer if IS_QT6 else QOpenGLBuffer.VertexBuffer
                self._vbo = QOpenGLBuffer(buf_type)
                self._vbo.create()
                self._vbo.bind()
                self._vbo.allocate(quad, len(quad))
                self._vbo.release()
                self._gl_ready = True
            except Exception:
                self._gl_ready = False
                self.gl_failed.emit()

        def _compile_program(self, vert_src: str, frag_src: str) -> Optional[QOpenGLShaderProgram]:
            prog = QOpenGLShaderProgram(self)
            vtype = QOpenGLShader.ShaderTypeBit.Vertex if IS_QT6 else QOpenGLShader.Vertex
            ftype = QOpenGLShader.ShaderTypeBit.Fragment if IS_QT6 else QOpenGLShader.Fragment
            if not prog.addShaderFromSourceCode(vtype, vert_src):
                return None
            if not prog.addShaderFromSourceCode(ftype, frag_src):
                return None
            if not prog.link():
                return None
            return prog

        def _upload_texture(self) -> None:
            if self._frame is None or self._frame.isNull():
                return
            img = self._frame
            fmt = img.format()

            pf = QOpenGLTexture.PixelFormat if IS_QT6 else QOpenGLTexture
            tf = QOpenGLTexture.TextureFormat if IS_QT6 else QOpenGLTexture
            pt = QOpenGLTexture.PixelType if IS_QT6 else QOpenGLTexture
            tgt = QOpenGLTexture.Target if IS_QT6 else QOpenGLTexture
            flt = QOpenGLTexture.Filter if IS_QT6 else QOpenGLTexture
            crd = QOpenGLTexture.CoordinateDirection if IS_QT6 else QOpenGLTexture
            wrp = QOpenGLTexture.WrapMode if IS_QT6 else QOpenGLTexture

            # Zero-CPU-copy upload for native Windows RGB32/ARGB32 (BGRA byte order)
            if fmt in (ImageFormat_ARGB32, ImageFormat_RGB32, ImageFormat_ARGB32_Premul):
                gl_src_fmt = pf.BGRA
                gl_internal_fmt = tf.RGBA8_UNorm
            elif fmt == ImageFormat_RGBA8888:
                gl_src_fmt = pf.RGBA
                gl_internal_fmt = tf.RGBA8_UNorm
            else:
                img = img.convertToFormat(ImageFormat_RGB32)
                gl_src_fmt = pf.BGRA
                gl_internal_fmt = tf.RGBA8_UNorm

            w, h = img.width(), img.height()
            if (
                self._texture is not None
                and self._texture.width() == w
                and self._texture.height() == h
            ):
                try:
                    self._texture.setData(gl_src_fmt, pt.UInt8, img.constBits())
                    self._frame_dirty = False
                    return
                except Exception:
                    pass

            if self._texture is not None:
                self._texture.destroy()
                self._texture = None

            tex = QOpenGLTexture(tgt.Target2D)
            tex.setFormat(gl_internal_fmt)
            tex.setSize(w, h)
            tex.setMipLevels(1)
            tex.allocateStorage(gl_src_fmt, pt.UInt8)
            tex.setMinificationFilter(flt.Linear)
            tex.setMagnificationFilter(flt.Linear)
            tex.setWrapMode(crd.DirectionS, wrp.Repeat)
            tex.setWrapMode(crd.DirectionT, wrp.ClampToEdge)
            tex.setData(gl_src_fmt, pt.UInt8, img.constBits())
            self._texture = tex
            self._frame_dirty = False

        def paintGL(self) -> None:
            if not self._gl_ready or self._frame is None or self._frame.isNull():
                painter = QPainter(self)
                painter.fillRect(self.rect(), QColor(14, 16, 20))
                if self._frame is None or self._frame.isNull():
                    painter.setPen(QColor(150, 160, 175))
                    painter.drawText(self.rect(), AlignCenter, "Open an MP4 video (+ GPX) to start")
                _draw_overlays(painter, self.width(), self.height(), self._badge, self._osd_lines)
                painter.end()
                return

            if self._frame_dirty:
                self._upload_texture()

            if self._texture is None:
                return

            w = max(1, self.width())
            h = max(1, self.height())
            view_aspect = w / float(h)

            prog = self._prog_360 if self._is_360 else self._prog_flat
            prog.bind()
            self._texture.bind(0)
            prog.setUniformValue("u_tex", 0)
            if self._is_360:
                prog.setUniformValue("u_yaw", float(self._yaw))
                prog.setUniformValue("u_pitch", float(self._pitch))
                prog.setUniformValue("u_fov", float(self._fov))
                prog.setUniformValue("u_aspect", float(view_aspect))
            else:
                img_aspect = self._frame.width() / max(1.0, float(self._frame.height()))
                prog.setUniformValue("u_view_aspect", float(view_aspect))
                prog.setUniformValue("u_img_aspect", float(img_aspect))

            # Draw fullscreen quad via QOpenGLBuffer + versioned GL functions (no PyOpenGL needed)
            try:
                funcs = self._gl_funcs or get_gl_functions(self.context())
                if funcs is not None and self._vbo is not None:
                    self._gl_funcs = funcs
                    self._vbo.bind()
                    loc = prog.attributeLocation("a_pos")
                    prog.enableAttributeArray(loc)
                    prog.setAttributeBuffer(loc, 0x1406, 0, 2)  # GL_FLOAT
                    funcs.glDrawArrays(0x0005, 0, 4)  # GL_TRIANGLE_STRIP
                    prog.disableAttributeArray(loc)
                    self._vbo.release()
                else:
                    self._texture.release()
                    prog.release()
                    self._gl_ready = False
                    self.gl_failed.emit()
                    return
            except Exception:
                try:
                    self._texture.release()
                    prog.release()
                except Exception:
                    pass
                self._gl_ready = False
                self.gl_failed.emit()
                return

            self._texture.release()
            prog.release()

            if self._badge or self._osd_lines:
                painter = QPainter(self)
                _draw_overlays(painter, w, h, self._badge, self._osd_lines)
                painter.end()

        def set_frame(self, img: QImage) -> None:
            self._frame = img
            self._frame_dirty = True
            self.update()

        def clear_frame(self) -> None:
            self._frame = None
            self._frame_dirty = False
            self.update()

        def set_is_360(self, is_360: bool) -> None:
            self._is_360 = bool(is_360)
            self.setCursor(OpenHandCursor if self._is_360 else ArrowCursor)
            self.update()

        def set_badge(self, text: str) -> None:
            if text != self._badge:
                self._badge = text
                self.update()

        def set_osd_lines(self, lines) -> None:
            lines = list(lines) if lines else []
            if lines != self._osd_lines:
                self._osd_lines = lines
                self.update()

        def reset_view(self) -> None:
            self._yaw = 0.0
            self._pitch = 0.0
            self._fov = 90.0
            self.view_changed.emit(self._yaw, self._pitch, self._fov)
            self.update()

        def view_state(self):
            return self._yaw, self._pitch, self._fov

        def render_snapshot(self, width: int = 1280, height: int = 720) -> Optional[QImage]:
            if self._frame is None or self._frame.isNull():
                return None
            if self._is_360 and _HAS_NUMPY:
                return _render_equirect_numpy(self._frame, width, height, self._yaw, self._pitch, self._fov)
            return self.grabFramebuffer()

        def mousePressEvent(self, event) -> None:
            if self._is_360 and event.button() == LeftButton:
                self._dragging = True
                self._last_pos = event_pos_f(event)
                self.setCursor(ClosedHandCursor)
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event) -> None:
            if self._dragging and self._is_360 and self._last_pos is not None:
                pos = event_pos_f(event)
                dx = pos.x() - self._last_pos.x()
                dy = pos.y() - self._last_pos.y()
                self._last_pos = pos
                sens = self._fov / max(200.0, float(self.height()))
                self._yaw = (self._yaw - dx * sens) % 360.0
                self._pitch = max(-85.0, min(85.0, self._pitch + dy * sens))
                self.view_changed.emit(self._yaw, self._pitch, self._fov)
                self.update()
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event) -> None:
            if self._dragging:
                self._dragging = False
                self._last_pos = None
                self.setCursor(OpenHandCursor if self._is_360 else ArrowCursor)
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def mouseDoubleClickEvent(self, event) -> None:
            if self._is_360:
                self.reset_view()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

        def wheelEvent(self, event) -> None:
            if self._is_360:
                delta = wheel_delta_y(event)
                self._fov = max(30.0, min(120.0, self._fov - delta * 0.05))
                self.view_changed.emit(self._yaw, self._pitch, self._fov)
                self.update()
                event.accept()
                return
            super().wheelEvent(event)


class PanoViewerWidget(QWidget):
    """Public viewer widget that uses OpenGL when available and falls back cleanly."""

    view_changed = pyqtSignal(float, float, float)  # yaw, pitch, fov

    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._canvas = None
        self._last_frame: Optional[QImage] = None
        self._is_360 = True
        self._badge = ""
        self._osd_lines = []
        self._using_gl = False
        self._init_canvas(prefer_gl=True)

    @property
    def is_gpu_accelerated(self) -> bool:
        return self._using_gl

    def _init_canvas(self, prefer_gl: bool) -> None:
        if self._canvas is not None:
            self._layout.removeWidget(self._canvas)
            self._canvas.deleteLater()
            self._canvas = None

        if prefer_gl and HAS_QT_OPENGL and QOpenGLWidget is not None:
            gl_canvas = _OpenGLPanoCanvas(self)
            gl_canvas.gl_failed.connect(self._on_gl_failed)
            self._canvas = gl_canvas
            self._using_gl = True
        else:
            self._canvas = _SoftwarePanoCanvas(self)
            self._using_gl = False

        self._canvas.view_changed.connect(self.view_changed.emit)
        self._canvas.set_is_360(self._is_360)
        self._canvas.set_badge(self._badge)
        self._canvas.set_osd_lines(self._osd_lines)
        if self._last_frame is not None:
            self._canvas.set_frame(self._last_frame)
        self._layout.addWidget(self._canvas)

    def _on_gl_failed(self) -> None:
        self._init_canvas(prefer_gl=False)

    def set_frame(self, img: QImage) -> None:
        self._last_frame = img
        self._canvas.set_frame(img)

    def clear_frame(self) -> None:
        self._last_frame = None
        self._canvas.clear_frame()

    def set_is_360(self, is_360: bool) -> None:
        self._is_360 = bool(is_360)
        self._canvas.set_is_360(self._is_360)

    def set_badge(self, text: str) -> None:
        self._badge = text
        self._canvas.set_badge(text)

    def set_osd_lines(self, lines) -> None:
        self._osd_lines = list(lines) if lines else []
        self._canvas.set_osd_lines(self._osd_lines)

    def reset_view(self) -> None:
        self._canvas.reset_view()

    def view_state(self):
        return self._canvas.view_state()

    def render_snapshot(self) -> Optional[QImage]:
        return self._canvas.render_snapshot()
