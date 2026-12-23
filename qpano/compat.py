# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Qt5 (QGIS 3 / PyQt5) and Qt6 (QGIS 4 / PyQt6) compatibility helpers."""

import importlib
from qgis.PyQt.QtCore import Qt, QT_VERSION_STR

IS_QT6 = int(QT_VERSION_STR.split(".", 1)[0]) >= 6
_QT_PKG = "PyQt6" if IS_QT6 else "PyQt5"


def import_qt_module(submodule: str):
    """Import a Qt submodule not always re-exported by ``qgis.PyQt`` (e.g. QtMultimedia)."""
    try:
        return importlib.import_module(f"qgis.PyQt.{submodule}")
    except ModuleNotFoundError:
        return importlib.import_module(f"{_QT_PKG}.{submodule}")

# --- Scoped enums ---
if IS_QT6:
    RightDockWidgetArea = Qt.DockWidgetArea.RightDockWidgetArea
    LeftDockWidgetArea = Qt.DockWidgetArea.LeftDockWidgetArea
    BottomDockWidgetArea = Qt.DockWidgetArea.BottomDockWidgetArea
    AllDockWidgetAreas = Qt.DockWidgetArea.AllDockWidgetAreas
    Horizontal = Qt.Orientation.Horizontal
    Vertical = Qt.Orientation.Vertical
    LeftButton = Qt.MouseButton.LeftButton
    RightButton = Qt.MouseButton.RightButton
    NoButton = Qt.MouseButton.NoButton
    AlignCenter = Qt.AlignmentFlag.AlignCenter
    AlignLeft = Qt.AlignmentFlag.AlignLeft
    AlignRight = Qt.AlignmentFlag.AlignRight
    AlignVCenter = Qt.AlignmentFlag.AlignVCenter
    KeepAspectRatio = Qt.AspectRatioMode.KeepAspectRatio
    SmoothTransformation = Qt.TransformationMode.SmoothTransformation
    CrossCursor = Qt.CursorShape.CrossCursor
    OpenHandCursor = Qt.CursorShape.OpenHandCursor
    ClosedHandCursor = Qt.CursorShape.ClosedHandCursor
    PointingHandCursor = Qt.CursorShape.PointingHandCursor
    ArrowCursor = Qt.CursorShape.ArrowCursor
    UserRole = Qt.ItemDataRole.UserRole
    NoPen = Qt.PenStyle.NoPen
    DashLine = Qt.PenStyle.DashLine
    SolidLine = Qt.PenStyle.SolidLine
    CustomContextMenu = Qt.ContextMenuPolicy.CustomContextMenu
    PolicyExpanding = None  # resolved below via QSizePolicy
else:
    RightDockWidgetArea = Qt.RightDockWidgetArea
    LeftDockWidgetArea = Qt.LeftDockWidgetArea
    BottomDockWidgetArea = Qt.BottomDockWidgetArea
    AllDockWidgetAreas = Qt.AllDockWidgetAreas
    Horizontal = Qt.Horizontal
    Vertical = Qt.Vertical
    LeftButton = Qt.LeftButton
    RightButton = Qt.RightButton
    NoButton = Qt.NoButton
    AlignCenter = Qt.AlignCenter
    AlignLeft = Qt.AlignLeft
    AlignRight = Qt.AlignRight
    AlignVCenter = Qt.AlignVCenter
    KeepAspectRatio = Qt.KeepAspectRatio
    SmoothTransformation = Qt.SmoothTransformation
    CrossCursor = Qt.CrossCursor
    OpenHandCursor = Qt.OpenHandCursor
    ClosedHandCursor = Qt.ClosedHandCursor
    PointingHandCursor = Qt.PointingHandCursor
    ArrowCursor = Qt.ArrowCursor
    UserRole = Qt.UserRole
    NoPen = Qt.NoPen
    DashLine = Qt.DashLine
    SolidLine = Qt.SolidLine
    CustomContextMenu = Qt.CustomContextMenu

# --- QSizePolicy / QPainter / QFrame ---
from qgis.PyQt.QtWidgets import QSizePolicy, QFrame
from qgis.PyQt.QtGui import QPainter, QImage

if IS_QT6:
    SP_Expanding = QSizePolicy.Policy.Expanding
    SP_Preferred = QSizePolicy.Policy.Preferred
    SP_Minimum = QSizePolicy.Policy.Minimum
    SP_Fixed = QSizePolicy.Policy.Fixed
    Antialiasing = QPainter.RenderHint.Antialiasing
    SmoothPixmapTransform = QPainter.RenderHint.SmoothPixmapTransform
    FrameStyledPanel = QFrame.Shape.StyledPanel
    ImageFormat_RGB888 = QImage.Format.Format_RGB888
    ImageFormat_RGBA8888 = QImage.Format.Format_RGBA8888
    ImageFormat_ARGB32 = QImage.Format.Format_ARGB32
    ImageFormat_RGB32 = QImage.Format.Format_RGB32
    ImageFormat_ARGB32_Premul = QImage.Format.Format_ARGB32_Premultiplied
else:
    SP_Expanding = QSizePolicy.Expanding
    SP_Preferred = QSizePolicy.Preferred
    SP_Minimum = QSizePolicy.Minimum
    SP_Fixed = QSizePolicy.Fixed
    Antialiasing = QPainter.Antialiasing
    SmoothPixmapTransform = QPainter.SmoothPixmapTransform
    FrameStyledPanel = QFrame.StyledPanel
    ImageFormat_RGB888 = QImage.Format_RGB888
    ImageFormat_RGBA8888 = QImage.Format_RGBA8888
    ImageFormat_ARGB32 = QImage.Format_ARGB32
    ImageFormat_RGB32 = QImage.Format_RGB32
    ImageFormat_ARGB32_Premul = QImage.Format_ARGB32_Premultiplied

# --- QMetaType / QVariant field type compatibility ---
if IS_QT6:
    from qgis.PyQt.QtCore import QMetaType
    FieldString = QMetaType.Type.QString
    FieldInt = QMetaType.Type.Int
    FieldDouble = QMetaType.Type.Double
else:
    from qgis.PyQt.QtCore import QVariant
    FieldString = QVariant.String
    FieldInt = QVariant.Int
    FieldDouble = QVariant.Double

# --- QAction moved from QtWidgets (Qt5) to QtGui (Qt6) ---
if IS_QT6:
    from qgis.PyQt.QtGui import QAction
else:
    from qgis.PyQt.QtWidgets import QAction

# --- QToolButton popup mode ---
from qgis.PyQt.QtWidgets import QToolButton
if IS_QT6:
    InstantPopup = QToolButton.ToolButtonPopupMode.InstantPopup
    TextBesideIcon = Qt.ToolButtonStyle.ToolButtonTextBesideIcon
else:
    InstantPopup = QToolButton.InstantPopup
    TextBesideIcon = Qt.ToolButtonTextBesideIcon

# --- QgsWkbTypes compatibility ---
from qgis.core import QgsWkbTypes
if hasattr(QgsWkbTypes, "LineGeometry"):
    LineGeometry = QgsWkbTypes.LineGeometry
    PolygonGeometry = QgsWkbTypes.PolygonGeometry
    PointGeometry = QgsWkbTypes.PointGeometry
else:
    from qgis.core import Qgis
    LineGeometry = Qgis.GeometryType.Line
    PolygonGeometry = Qgis.GeometryType.Polygon
    PointGeometry = Qgis.GeometryType.Point

# --- OpenGL widget / shader classes ---
try:
    if IS_QT6:
        _gl_widgets = import_qt_module("QtOpenGLWidgets")
        _gl = import_qt_module("QtOpenGL")
        QOpenGLWidget = _gl_widgets.QOpenGLWidget
        QOpenGLShader = _gl.QOpenGLShader
        QOpenGLShaderProgram = _gl.QOpenGLShaderProgram
        QOpenGLTexture = _gl.QOpenGLTexture
        QOpenGLBuffer = _gl.QOpenGLBuffer
        QOpenGLVersionProfile = _gl.QOpenGLVersionProfile
        QOpenGLVersionFunctionsFactory = getattr(_gl, "QOpenGLVersionFunctionsFactory", None)
    else:
        from qgis.PyQt.QtWidgets import QOpenGLWidget
        from qgis.PyQt.QtGui import (
            QOpenGLShader,
            QOpenGLShaderProgram,
            QOpenGLTexture,
            QOpenGLBuffer,
            QOpenGLVersionProfile,
        )
        QOpenGLVersionFunctionsFactory = None
    HAS_QT_OPENGL = True
except Exception:
    QOpenGLWidget = None
    QOpenGLShader = None
    QOpenGLShaderProgram = None
    QOpenGLTexture = None
    QOpenGLBuffer = None
    QOpenGLVersionProfile = None
    QOpenGLVersionFunctionsFactory = None
    HAS_QT_OPENGL = False


def get_gl_functions(ctx):
    """Return an OpenGL 2.0/2.1 functions object for ``ctx`` on PyQt5 & PyQt6."""
    if ctx is None or QOpenGLVersionProfile is None:
        return None
    profile = QOpenGLVersionProfile()
    profile.setVersion(2, 0)
    if IS_QT6 and QOpenGLVersionFunctionsFactory is not None:
        funcs = QOpenGLVersionFunctionsFactory.get(profile, ctx)
    elif hasattr(ctx, "versionFunctions"):
        funcs = ctx.versionFunctions(profile)
    else:
        return None
    if funcs is not None and hasattr(funcs, "initializeOpenGLFunctions"):
        funcs.initializeOpenGLFunctions()
    return funcs

# --- QtMultimedia classes (not re-exported by qgis.PyQt) ---
QtMultimedia = import_qt_module("QtMultimedia")
QMediaPlayer = QtMultimedia.QMediaPlayer
QVideoFrame = QtMultimedia.QVideoFrame
if IS_QT6:
    QAudioOutput = QtMultimedia.QAudioOutput
    QVideoSink = QtMultimedia.QVideoSink
    QAbstractVideoBuffer = None
    QAbstractVideoSurface = None
    QMediaContent = None
    QVideoSurfaceFormat = None
else:
    QAudioOutput = None
    QVideoSink = None
    QAbstractVideoBuffer = QtMultimedia.QAbstractVideoBuffer
    QAbstractVideoSurface = QtMultimedia.QAbstractVideoSurface
    QMediaContent = QtMultimedia.QMediaContent
    QVideoSurfaceFormat = QtMultimedia.QVideoSurfaceFormat


def event_pos_f(event):
    """Return a QPointF for mouse events in both Qt5 and Qt6."""
    if hasattr(event, "position"):
        return event.position()
    return event.localPos()


def wheel_delta_y(event) -> float:
    """Return vertical scroll delta in degrees/units for both Qt5 and Qt6."""
    return float(event.angleDelta().y())


def exec_dialog(dialog):
    """Execute a QDialog modally in both Qt5 and Qt6."""
    if hasattr(dialog, "exec"):
        return dialog.exec()
    return dialog.exec_()


def exec_menu(menu, global_pos):
    """Execute a QMenu in both Qt5 and Qt6."""
    if hasattr(menu, "exec"):
        return menu.exec(global_pos)
    return menu.exec_(global_pos)
