# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Side-by-side QDockWidget UI for qPano.

Includes:
- Multi-video/GPX playlist with add/remove/switch controls
- On-screen timestamp mismatch prompt with Match UTC / Start / End & live offset
- Interactive 360° & regular video viewer
- Playback timeline, speed, audio controls
- Telemetry readout, snapshot export, and 'Add GPX as Layer'
"""

import os
from typing import Optional

from qgis.PyQt.QtCore import QSize, QTimer, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsVectorLayer,
)

from ..compat import (
    AllDockWidgetAreas,
    FieldDouble,
    FieldInt,
    FieldString,
    FrameStyledPanel,
    Horizontal,
    InstantPopup,
    QAction,
    SP_Expanding,
    SP_Preferred,
    TextBesideIcon,
    UserRole,
    Vertical,
)
from ..core.playlist import Playlist, PlaylistItem, create_playlist_item, save_sidecar
from ..core.sync_engine import SyncMode
from ..map.map_overlay import MapOverlay
from ..map.track_map_tool import TrackPickMapTool
from ..player.pano_gl_widget import PanoViewerWidget
from ..player.video_backend import VideoBackend
from .icons import make_icon
from .sync_timeline import DualTimelineWidget


def _fmt_time(ms: int) -> str:
    sec = max(0, int(ms // 1000))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


class QPanoDockWidget(QDockWidget):
    """Main dockable side-by-side georeferenced video panel."""

    closed = pyqtSignal()

    def __init__(self, iface, parent=None):
        super().__init__("qPano — Georeferenced Video", parent)
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.setObjectName("QPanoDockWidget")
        self.setAllowedAreas(AllDockWidgetAreas)

        self.playlist = Playlist()
        self.backend = VideoBackend(self)
        self.overlay = MapOverlay(self.canvas)
        self.map_tool = TrackPickMapTool(self.canvas, lambda: self.playlist.items)
        self._prev_map_tool = None
        self._anchor_mode = False
        self._seeking_slider = False
        self._pending_seek_ms: Optional[int] = None
        self._last_pos_ms: int = 0
        self._last_dir: str = ""

        # Debounced sidecar save so live dragging stays smooth
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._flush_sidecar_save)

        self._build_ui()
        self._connect_signals()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QWidget(self)
        main = QVBoxLayout(root)
        main.setContentsMargins(6, 6, 6, 6)
        main.setSpacing(6)

        # --- Top action bar ---
        top_bar = QHBoxLayout()
        top_bar.setSpacing(4)

        self.btn_add = QPushButton("Add Video(s)")
        self.btn_add.setToolTip("Open one or more MP4 videos (auto-pairs matching .gpx)")
        self.btn_pair_gpx = QPushButton("Pair GPX")
        self.btn_pair_gpx.setToolTip("Attach or replace GPX file for the selected video")
        self.btn_pair_gpx.setEnabled(False)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Auto", "auto")
        self.cmb_mode.addItem("360°", "360")
        self.cmb_mode.addItem("Regular", "regular")
        self.cmb_mode.setToolTip("Switch between automatic detection, 360° equirectangular, and regular flat video")

        self.btn_reset_view = QToolButton()
        self.btn_reset_view.setText("Reset View")
        self.btn_reset_view.setToolTip("Reset 360° camera yaw/pitch/FOV")

        self.btn_pick_map = QToolButton()
        self.btn_pick_map.setText("Pick on Map")
        self.btn_pick_map.setCheckable(True)
        self.btn_pick_map.setToolTip("Click near any GPX track on the map to switch & seek video")

        self.btn_osd = QToolButton()
        self.btn_osd.setText("OSD")
        self.btn_osd.setPopupMode(InstantPopup)
        self.btn_osd.setToolTip("Toggle on-screen video overlays (non-overlapping)")
        osd_menu = QMenu(self.btn_osd)
        self.act_osd_timestamp = QAction("Timestamp (UTC)", osd_menu, checkable=True)
        self.act_osd_elapsed = QAction("Elapsed Time", osd_menu, checkable=True)
        self.act_osd_coords = QAction("Coordinates (Lat/Lon)", osd_menu, checkable=True)
        self.act_osd_frame = QAction("Frame #", osd_menu, checkable=True)
        self.act_osd_renderer = QAction("Renderer (GL/CPU)", osd_menu, checkable=True)
        for act in (
            self.act_osd_timestamp,
            self.act_osd_elapsed,
            self.act_osd_coords,
            self.act_osd_frame,
            self.act_osd_renderer,
        ):
            osd_menu.addAction(act)
            act.toggled.connect(lambda _c: self._update_sync(self._last_pos_ms))
        self.btn_osd.setMenu(osd_menu)

        self.chk_follow = QCheckBox("Follow")
        self.chk_follow.setChecked(True)
        self.chk_follow.setToolTip("Auto-pan map canvas to keep the video marker in view")

        top_bar.addWidget(self.btn_add)
        top_bar.addWidget(self.btn_pair_gpx)
        top_bar.addWidget(self.cmb_mode)
        top_bar.addWidget(self.btn_reset_view)
        top_bar.addWidget(self.btn_pick_map)
        top_bar.addWidget(self.btn_osd)
        top_bar.addWidget(self.chk_follow)
        top_bar.addStretch()
        main.addLayout(top_bar)

        # --- On-screen timestamp mismatch prompt banner (hidden by default) ---
        self.mismatch_banner = QFrame()
        self.mismatch_banner.setFrameShape(FrameStyledPanel)
        self.mismatch_banner.setStyleSheet(
            "QFrame { background-color: #3a2e16; border: 1px solid #c99a30; border-radius: 4px; }"
            "QLabel { color: #ffe8a3; border: none; }"
        )
        mb_layout = QVBoxLayout(self.mismatch_banner)
        mb_layout.setContentsMargins(8, 6, 8, 6)
        mb_layout.setSpacing(4)
        self.lbl_mismatch = QLabel("")
        self.lbl_mismatch.setWordWrap(True)
        mb_btns = QHBoxLayout()
        mb_btns.setSpacing(4)
        self.btn_mm_utc = QPushButton("Match UTC Time")
        self.btn_mm_start = QPushButton("Match Start")
        self.btn_mm_end = QPushButton("Match End")
        self.btn_mm_manual = QPushButton("Manual Offset")
        self.btn_mm_dismiss = QToolButton()
        self.btn_mm_dismiss.setText("✕")
        self.btn_mm_dismiss.setToolTip("Dismiss")
        mb_btns.addWidget(self.btn_mm_utc)
        mb_btns.addWidget(self.btn_mm_start)
        mb_btns.addWidget(self.btn_mm_end)
        mb_btns.addWidget(self.btn_mm_manual)
        mb_btns.addStretch()
        mb_btns.addWidget(self.btn_mm_dismiss)
        mb_layout.addWidget(self.lbl_mismatch)
        mb_layout.addLayout(mb_btns)
        self.mismatch_banner.hide()
        main.addWidget(self.mismatch_banner)

        # --- Vertical splitter: Video viewport above, Playlist + controls below ---
        splitter = QSplitter(Vertical)
        self.viewer = PanoViewerWidget(self)
        self.viewer.setSizePolicy(SP_Expanding, SP_Expanding)
        splitter.addWidget(self.viewer)

        bottom_panel = QWidget()
        bp = QVBoxLayout(bottom_panel)
        bp.setContentsMargins(0, 0, 0, 0)
        bp.setSpacing(5)

        # --- Timeline slider ---
        tl_row = QHBoxLayout()
        self.lbl_time_cur = QLabel("00:00")
        self.slider = QSlider(Horizontal)
        self.slider.setRange(0, 0)
        self.lbl_time_tot = QLabel("00:00")
        tl_row.addWidget(self.lbl_time_cur)
        tl_row.addWidget(self.slider, 1)
        tl_row.addWidget(self.lbl_time_tot)
        bp.addLayout(tl_row)

        # --- Playback controls row (uniform black vector icons + hover tooltips) ---
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(3)

        def _icon_btn(icon_name: str, tooltip: str, checkable: bool = False) -> QToolButton:
            btn = QToolButton()
            btn.setIcon(make_icon(icon_name, size=18))
            btn.setIconSize(QSize(18, 18))
            btn.setFixedSize(28, 28)
            btn.setAutoRaise(False)
            btn.setToolTip(tooltip)
            btn.setCheckable(checkable)
            return btn

        self.btn_prev = _icon_btn("skip_prev", "Previous video in playlist")
        self.btn_prev_frame = _icon_btn("prev_frame", "Previous frame")
        self.btn_play = _icon_btn("play", "Play")
        self.btn_next_frame = _icon_btn("next_frame", "Next frame")
        self.btn_stop = _icon_btn("stop", "Stop")
        self.btn_next = _icon_btn("skip_next", "Next video in playlist")

        self.cmb_speed = QComboBox()
        for label, rate in [("0.25x", 0.25), ("0.5x", 0.5), ("1x", 1.0), ("1.5x", 1.5), ("2x", 2.0), ("4x", 4.0)]:
            self.cmb_speed.addItem(label, rate)
        self.cmb_speed.setCurrentIndex(2)
        self.cmb_speed.setToolTip("Playback speed")
        self.cmb_speed.setFixedHeight(28)

        self.btn_mute = _icon_btn("volume_on", "Mute audio", checkable=True)
        self.sld_vol = QSlider(Horizontal)
        self.sld_vol.setRange(0, 100)
        self.sld_vol.setValue(75)
        self.sld_vol.setFixedWidth(72)
        self.sld_vol.setToolTip("Volume")

        self.btn_snapshot = _icon_btn("snapshot", "Save current view frame as JPEG/PNG")
        self.btn_add_layer = _icon_btn("add_layer", "Add active GPX track as a QGIS vector layer")

        ctrl_row.addWidget(self.btn_prev)
        ctrl_row.addWidget(self.btn_prev_frame)
        ctrl_row.addWidget(self.btn_play)
        ctrl_row.addWidget(self.btn_next_frame)
        ctrl_row.addWidget(self.btn_stop)
        ctrl_row.addWidget(self.btn_next)
        ctrl_row.addWidget(self.cmb_speed)
        ctrl_row.addWidget(self.btn_mute)
        ctrl_row.addWidget(self.sld_vol)
        ctrl_row.addStretch()
        ctrl_row.addWidget(self.btn_snapshot)
        ctrl_row.addWidget(self.btn_add_layer)
        bp.addLayout(ctrl_row)

        # --- Sync controls + visual dual-timeline ---
        sync_row = QHBoxLayout()
        sync_row.setSpacing(4)
        self.btn_anchor = QToolButton()
        self.btn_anchor.setIcon(make_icon("anchor", size=16))
        self.btn_anchor.setIconSize(QSize(16, 16))
        self.btn_anchor.setText("Anchor Here")
        self.btn_anchor.setToolButtonStyle(TextBesideIcon)
        self.btn_anchor.setCheckable(True)
        self.btn_anchor.setToolTip(
            "Pause video at a clear landmark, click Anchor Here, then click that exact spot on the map to sync"
        )
        sync_row.addWidget(self.btn_anchor)

        self.btn_motion = QToolButton()
        self.btn_motion.setIcon(make_icon("motion", size=16))
        self.btn_motion.setIconSize(QSize(16, 16))
        self.btn_motion.setText("Motion Start")
        self.btn_motion.setToolButtonStyle(TextBesideIcon)
        self.btn_motion.setToolTip(
            "Align this video frame to the point where GPS speed first picks up (> 3.6 km/h)"
        )
        sync_row.addWidget(self.btn_motion)

        self.cmb_sync = QComboBox()
        self.cmb_sync.addItem("Align Starts", SyncMode.MATCH_START)
        self.cmb_sync.addItem("Align UTC", SyncMode.MATCH_UTC)
        self.cmb_sync.addItem("Align Ends", SyncMode.MATCH_END)
        self.cmb_sync.setToolTip("Quick alignment preset between Video and GPX")
        sync_row.addWidget(self.cmb_sync)

        self.spn_offset = QDoubleSpinBox()
        self.spn_offset.setRange(-86400.0, 86400.0)
        self.spn_offset.setDecimals(2)
        self.spn_offset.setSingleStep(0.1)
        self.spn_offset.setFixedWidth(78)
        self.spn_offset.setSuffix(" s")
        self.spn_offset.setToolTip("Manual offset added to video timestamp (seconds)")
        sync_row.addWidget(self.spn_offset)

        for lbl, delta in [("-1s", -1.0), ("-0.1s", -0.1), ("+0.1s", 0.1), ("+1s", 1.0)]:
            b = QToolButton()
            b.setText(lbl)
            b.setToolTip(f"Shift GPX sync by {lbl}")
            b.clicked.connect(lambda _checked=False, d=delta: self.spn_offset.setValue(self.spn_offset.value() + d))
            sync_row.addWidget(b)
        sync_row.addStretch()
        bp.addLayout(sync_row)

        self.dual_timeline = DualTimelineWidget(self)
        bp.addWidget(self.dual_timeline)

        # --- Live telemetry readout ---
        self.lbl_telemetry = QLabel("Lat/Lon: —  |  Ele: —  |  Speed: —  |  Course: —  |  UTC: —")
        self.lbl_telemetry.setWordWrap(True)
        bp.addWidget(self.lbl_telemetry)

        # --- Playlist panel ---
        pl_hdr = QHBoxLayout()
        pl_hdr.addWidget(QLabel("Playlist"))
        pl_hdr.addStretch()
        self.btn_pl_remove = QToolButton()
        self.btn_pl_remove.setText("Remove")
        self.btn_pl_clear = QToolButton()
        self.btn_pl_clear.setText("Clear")
        pl_hdr.addWidget(self.btn_pl_remove)
        pl_hdr.addWidget(self.btn_pl_clear)
        bp.addLayout(pl_hdr)

        self.lst_playlist = QListWidget()
        self.lst_playlist.setMaximumHeight(120)
        self.lst_playlist.setSizePolicy(SP_Preferred, SP_Preferred)
        bp.addWidget(self.lst_playlist)

        splitter.addWidget(bottom_panel)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        main.addWidget(splitter, 1)

        self.setWidget(root)

    # ------------------------------------------------------------- Signals
    def _connect_signals(self) -> None:
        self.btn_add.clicked.connect(self._on_add_videos)
        self.btn_pair_gpx.clicked.connect(self._on_pair_gpx)
        self.cmb_mode.currentIndexChanged.connect(self._on_view_mode_changed)
        self.btn_reset_view.clicked.connect(self.viewer.reset_view)
        self.btn_pick_map.toggled.connect(self._on_pick_map_toggled)

        # Mismatch banner actions
        self.btn_mm_utc.clicked.connect(lambda: self._apply_mismatch_choice(SyncMode.MATCH_UTC))
        self.btn_mm_start.clicked.connect(lambda: self._apply_mismatch_choice(SyncMode.MATCH_START))
        self.btn_mm_end.clicked.connect(lambda: self._apply_mismatch_choice(SyncMode.MATCH_END))
        self.btn_mm_manual.clicked.connect(self._on_mismatch_manual)
        self.btn_mm_dismiss.clicked.connect(self.mismatch_banner.hide)

        # Playback controls
        self.btn_prev.clicked.connect(lambda: self._step_playlist(-1))
        self.btn_prev_frame.clicked.connect(lambda: self._step_frame(-1))
        self.btn_next_frame.clicked.connect(lambda: self._step_frame(1))
        self.btn_next.clicked.connect(lambda: self._step_playlist(1))
        self.btn_play.clicked.connect(self.backend.toggle_play_pause)
        self.btn_stop.clicked.connect(self.backend.stop)
        self.cmb_speed.currentIndexChanged.connect(self._on_speed_changed)
        self.btn_mute.toggled.connect(self._on_mute_toggled)
        self.sld_vol.valueChanged.connect(self.backend.set_volume)
        self.btn_snapshot.clicked.connect(self._on_snapshot)
        self.btn_add_layer.clicked.connect(self._on_add_gpx_layer)

        # Slider scrubbing
        self.slider.sliderPressed.connect(self._on_slider_pressed)
        self.slider.sliderReleased.connect(self._on_slider_released)
        self.slider.valueChanged.connect(self._on_slider_moved)

        # Sync controls
        self.btn_anchor.toggled.connect(self._on_anchor_toggled)
        self.btn_motion.clicked.connect(self._on_motion_start_clicked)
        self.cmb_sync.currentIndexChanged.connect(self._on_sync_mode_changed)
        self.spn_offset.valueChanged.connect(self._on_offset_changed)
        self.dual_timeline.offset_changed.connect(self._on_dual_timeline_dragged)
        self.dual_timeline.drag_finished.connect(self._schedule_sidecar_save)

        # Playlist list
        self.lst_playlist.itemDoubleClicked.connect(self._on_playlist_double_clicked)
        self.btn_pl_remove.clicked.connect(self._on_remove_selected)
        self.btn_pl_clear.clicked.connect(self._on_clear_playlist)

        # Backend events
        self.backend.frame_ready.connect(self.viewer.set_frame)
        self.backend.position_changed.connect(self._on_position_changed)
        self.backend.duration_changed.connect(self._on_duration_changed)
        self.backend.state_changed.connect(self._on_state_changed)
        self.backend.error_occurred.connect(self._on_media_error)

        # Viewer pan/zoom updates map FOV cone live
        self.viewer.view_changed.connect(self._on_viewer_view_changed)

        # Map click-to-seek
        self.map_tool.track_clicked.connect(self._on_map_track_clicked)

    # ------------------------------------------------------------ Playlist
    def _on_add_videos(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Georeferenced Video(s)",
            self._last_dir,
            "Video Files (*.mp4 *.mov *.m4v *.avi *.mkv);;All Files (*)",
        )
        if not files:
            return
        self._last_dir = os.path.dirname(files[0])
        first_new_idx = None
        for path in files:
            item = create_playlist_item(path, mode=SyncMode.MATCH_START)
            idx = self.playlist.add_item(item)
            if item.track and not item.track.is_empty:
                self._ensure_track_layer(item)
            if first_new_idx is None:
                first_new_idx = idx
        self._refresh_playlist_ui()
        if first_new_idx is not None and (self.playlist.active_index < 0 or self.playlist.active_index == first_new_idx or len(self.playlist) == len(files)):
            self._activate_index(first_new_idx)
        else:
            self.overlay.set_tracks(self.playlist.items, self.playlist.active_index)

    def _on_pair_gpx(self) -> None:
        item = self.playlist.active_item
        if item is None:
            return
        start_dir = os.path.dirname(item.video_path)
        gpx_path, _ = QFileDialog.getOpenFileName(
            self,
            f"Pair GPX for {item.display_name}",
            start_dir,
            "GPX Tracks (*.gpx *.GPX);;All Files (*)",
        )
        if not gpx_path:
            return
        updated = create_playlist_item(item.video_path, gpx_path=gpx_path, mode=item.sync.mode)
        updated.view_mode = item.view_mode
        self.playlist.items[self.playlist.active_index] = updated
        if updated.track and not updated.track.is_empty:
            self._ensure_track_layer(updated)
        self._refresh_playlist_ui()
        self._activate_index(self.playlist.active_index)

    def _refresh_playlist_ui(self) -> None:
        self.lst_playlist.clear()
        for idx, item in enumerate(self.playlist.items):
            tag_360 = "360°" if item.effective_is_360 else "2D"
            tag_gpx = "GPX" if (item.track and not item.track.is_empty) else "No GPX"
            prefix = "▶ " if idx == self.playlist.active_index else "   "
            li = QListWidgetItem(f"{prefix}{item.display_name}  [{tag_360} | {tag_gpx}]")
            li.setData(UserRole, idx)
            li.setToolTip(f"Video: {item.video_path}\nGPX: {item.gpx_path or 'None'}")
            self.lst_playlist.addItem(li)
        if 0 <= self.playlist.active_index < self.lst_playlist.count():
            self.lst_playlist.setCurrentRow(self.playlist.active_index)

    def _activate_index(self, idx: int, seek_ms: Optional[int] = None) -> None:
        if not (0 <= idx < len(self.playlist)):
            return
        self.playlist.active_index = idx
        item = self.playlist.active_item
        self.btn_pair_gpx.setEnabled(item is not None)

        # Sync UI dropdowns to item state
        self.cmb_mode.blockSignals(True)
        for i in range(self.cmb_mode.count()):
            if self.cmb_mode.itemData(i) == item.view_mode:
                self.cmb_mode.setCurrentIndex(i)
                break
        self.cmb_mode.blockSignals(False)

        self.cmb_sync.blockSignals(True)
        for i in range(self.cmb_sync.count()):
            if self.cmb_sync.itemData(i) == item.sync.mode:
                self.cmb_sync.setCurrentIndex(i)
                break
        self.cmb_sync.blockSignals(False)

        self.spn_offset.blockSignals(True)
        self.spn_offset.setValue(item.sync.manual_offset_sec)
        self.spn_offset.blockSignals(False)

        self.viewer.set_is_360(item.effective_is_360)
        self._refresh_playlist_ui()
        self.overlay.set_tracks(self.playlist.items, idx)
        if item.track and not item.track.is_empty:
            start_pt = item.track.points[0]
            self.overlay.zoom_to_point(start_pt.lat, start_pt.lon, radius_m=120.0)

        # Show mismatch banner if UTC start/duration differ significantly
        if item.track and not item.track.is_empty and item.sync.has_significant_mismatch() and not item.mismatch_acknowledged:
            self.lbl_mismatch.setText(
                f"Timestamp mismatch detected for {item.display_name}: "
                f"{item.sync.mismatch_summary()}. Choose how to align:"
            )
            self.btn_mm_utc.setEnabled(item.sync.can_match_utc)
            self.mismatch_banner.show()
        else:
            self.mismatch_banner.hide()

        self._pending_seek_ms = seek_ms
        self._last_pos_ms = seek_ms or 0
        self.backend.load(item.video_path)
        self.backend.pause()
        self._update_sync(self._last_pos_ms)

    def _step_playlist(self, step: int) -> None:
        if len(self.playlist) <= 1:
            return
        nxt = (self.playlist.active_index + step) % len(self.playlist)
        self._activate_index(nxt)

    def _on_playlist_double_clicked(self, list_item: QListWidgetItem) -> None:
        idx = list_item.data(UserRole)
        if idx is not None:
            self._activate_index(int(idx))

    def _on_remove_selected(self) -> None:
        row = self.lst_playlist.currentRow()
        if row < 0:
            return
        was_active = row == self.playlist.active_index
        self.playlist.remove_index(row)
        self._refresh_playlist_ui()
        if not self.playlist.items:
            self.backend.clear()
            self.viewer.clear_frame()
            self.viewer.set_badge("")
            self.overlay.set_tracks([], -1)
            self.overlay.update_cursor(None, True)
            self.mismatch_banner.hide()
            self.btn_pair_gpx.setEnabled(False)
            self.lbl_telemetry.setText("Lat/Lon: —  |  Ele: —  |  Speed: —  |  Course: —  |  UTC: —")
        elif was_active:
            self._activate_index(self.playlist.active_index)
        else:
            self.overlay.set_tracks(self.playlist.items, self.playlist.active_index)

    def _on_clear_playlist(self) -> None:
        self.playlist.clear()
        self._refresh_playlist_ui()
        self.backend.clear()
        self.viewer.clear_frame()
        self.viewer.set_badge("")
        self.overlay.set_tracks([], -1)
        self.overlay.update_cursor(None, True)
        self.mismatch_banner.hide()
        self.btn_pair_gpx.setEnabled(False)

    # ------------------------------------------------------------ Mismatch
    def _schedule_sidecar_save(self) -> None:
        if self.playlist.active_item is not None:
            self._save_timer.start()

    def _flush_sidecar_save(self) -> None:
        item = self.playlist.active_item
        if item is not None:
            save_sidecar(item)

    def _apply_mismatch_choice(self, mode: SyncMode) -> None:
        item = self.playlist.active_item
        if item is None:
            return
        item.sync.mode = mode
        item.mismatch_acknowledged = True
        self.cmb_sync.blockSignals(True)
        for i in range(self.cmb_sync.count()):
            if self.cmb_sync.itemData(i) == mode:
                self.cmb_sync.setCurrentIndex(i)
                break
        self.cmb_sync.blockSignals(False)
        self.mismatch_banner.hide()
        self._schedule_sidecar_save()
        self._update_sync(self._last_pos_ms)

    def _on_mismatch_manual(self) -> None:
        item = self.playlist.active_item
        if item is not None:
            item.mismatch_acknowledged = True
        self.mismatch_banner.hide()
        self.btn_anchor.setChecked(True)

    # ------------------------------------------------------- Sync & Playback
    def _on_anchor_toggled(self, checked: bool) -> None:
        self._anchor_mode = bool(checked)
        if checked:
            item = self.playlist.active_item
            if item is None or not item.track or item.track.is_empty:
                self.btn_anchor.setChecked(False)
                return
            if self.backend.is_playing:
                self.backend.pause()
            if not self.btn_pick_map.isChecked():
                self._prev_map_tool = self.canvas.mapTool()
                self.canvas.setMapTool(self.map_tool)
            self.viewer.set_badge("Anchor: click the matching landmark on the map")
        else:
            if not self.btn_pick_map.isChecked():
                if self._prev_map_tool is not None and self.canvas.mapTool() is self.map_tool:
                    self.canvas.setMapTool(self._prev_map_tool)
            self._update_sync(self._last_pos_ms)

    def _on_motion_start_clicked(self) -> None:
        item = self.playlist.active_item
        if item is None or not item.track or item.track.is_empty:
            return
        motion_sec = item.track.first_motion_elapsed(1.0)
        if motion_sec is None:
            return
        video_sec = self._last_pos_ms / 1000.0
        new_manual = (motion_sec - video_sec) - item.sync.base_offset_sec
        item.sync.manual_offset_sec = new_manual
        item.mismatch_acknowledged = True
        self.mismatch_banner.hide()
        self.spn_offset.blockSignals(True)
        self.spn_offset.setValue(new_manual)
        self.spn_offset.blockSignals(False)
        self._schedule_sidecar_save()
        self._update_sync(self._last_pos_ms)

    def _on_dual_timeline_dragged(self, new_total_offset: float) -> None:
        item = self.playlist.active_item
        if item is None:
            return
        new_manual = new_total_offset - item.sync.base_offset_sec
        item.sync.manual_offset_sec = new_manual
        item.mismatch_acknowledged = True
        self.mismatch_banner.hide()
        self.spn_offset.blockSignals(True)
        self.spn_offset.setValue(new_manual)
        self.spn_offset.blockSignals(False)
        self._update_sync(self._last_pos_ms)

    def _on_view_mode_changed(self) -> None:
        item = self.playlist.active_item
        mode = self.cmb_mode.currentData()
        if item is not None:
            item.view_mode = mode
            self.viewer.set_is_360(item.effective_is_360)
            self._refresh_playlist_ui()
            self._schedule_sidecar_save()
        else:
            self.viewer.set_is_360(mode != "regular")

    def _on_speed_changed(self) -> None:
        rate = self.cmb_speed.currentData()
        if rate is not None:
            self.backend.set_playback_rate(float(rate))

    def _on_sync_mode_changed(self) -> None:
        item = self.playlist.active_item
        if item is None:
            return
        item.sync.mode = self.cmb_sync.currentData()
        self._schedule_sidecar_save()
        self._update_sync(self._last_pos_ms)

    def _on_offset_changed(self, value: float) -> None:
        item = self.playlist.active_item
        if item is None:
            return
        item.sync.manual_offset_sec = float(value)
        self._schedule_sidecar_save()
        self._update_sync(self._last_pos_ms)

    def _on_slider_pressed(self) -> None:
        self._seeking_slider = True

    def _on_slider_released(self) -> None:
        self._seeking_slider = False
        self.backend.seek(self.slider.value())

    def _on_slider_moved(self, value: int) -> None:
        if self._seeking_slider:
            self.lbl_time_cur.setText(_fmt_time(value))
            self._last_pos_ms = value
            self._update_sync(value)

    def _on_position_changed(self, pos_ms: int) -> None:
        self._last_pos_ms = pos_ms
        if not self._seeking_slider:
            self.slider.blockSignals(True)
            self.slider.setValue(pos_ms)
            self.slider.blockSignals(False)
            self.lbl_time_cur.setText(_fmt_time(pos_ms))
        self._update_sync(pos_ms)

    def _on_duration_changed(self, dur_ms: int) -> None:
        self.slider.setRange(0, max(0, dur_ms))
        self.lbl_time_tot.setText(_fmt_time(dur_ms))
        item = self.playlist.active_item
        if item is not None and item.meta.duration_sec is None and dur_ms > 0:
            item.meta.duration_sec = dur_ms / 1000.0
        if self._pending_seek_ms is not None and dur_ms > 0:
            target = self._pending_seek_ms
            self._pending_seek_ms = None
            self.backend.seek(target)

    def _on_mute_toggled(self, muted: bool) -> None:
        self.backend.set_muted(muted)
        self.btn_mute.setIcon(make_icon("volume_off" if muted else "volume_on", size=18))
        self.btn_mute.setToolTip("Unmute audio" if muted else "Mute audio")

    def _on_state_changed(self, state: str) -> None:
        is_playing = state == "playing"
        self.btn_play.setIcon(make_icon("pause" if is_playing else "play", size=18))
        self.btn_play.setToolTip("Pause" if is_playing else "Play")

    def _on_media_error(self, message: str) -> None:
        self.viewer.set_badge(f"Video error: {message}")

    def _on_viewer_view_changed(self, yaw: float, _pitch: float, fov: float) -> None:
        item = self.playlist.active_item
        if item is None or not item.track or item.track.is_empty:
            return
        pt, in_range = item.sync.video_ms_to_track_point(self._last_pos_ms)
        self.overlay.update_cursor(
            pt, in_range, yaw_deg=yaw if item.effective_is_360 else 0.0, fov_deg=fov, follow_map=False
        )

    def _step_frame(self, direction: int) -> None:
        item = self.playlist.active_item
        if item is None:
            return
        if self.backend.is_playing:
            self.backend.pause()
        fps = item.meta.fps if (item.meta and item.meta.fps) else 30.0
        step_ms = max(1, int(round(1000.0 / fps)))
        target = self._last_pos_ms + direction * step_ms
        dur = self.backend.duration_ms()
        if dur > 0:
            target = min(dur, target)
        target = max(0, target)
        self.backend.seek(target)
        self._last_pos_ms = target
        self.slider.blockSignals(True)
        self.slider.setValue(target)
        self.slider.blockSignals(False)
        self.lbl_time_cur.setText(_fmt_time(target))
        self._update_sync(target)

    def _build_osd_lines(self, item: Optional[PlaylistItem], pos_ms: int, pt) -> list:
        lines = []
        if self.act_osd_timestamp.isChecked():
            if pt is not None and pt.time is not None:
                lines.append(f"UTC: {pt.time.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]} Z")
            else:
                lines.append("UTC: —")
        if self.act_osd_elapsed.isChecked():
            sec = max(0.0, pos_ms / 1000.0)
            m = int(sec // 60)
            s = sec - m * 60
            lines.append(f"Elapsed: {m:02d}:{s:05.2f}")
        if self.act_osd_coords.isChecked():
            if pt is not None:
                lines.append(f"Coords: {pt.lat:.6f}, {pt.lon:.6f}")
            else:
                lines.append("Coords: —")
        if self.act_osd_frame.isChecked():
            fps = item.meta.fps if (item and item.meta and item.meta.fps) else 30.0
            frame_num = int(round((pos_ms / 1000.0) * fps))
            lines.append(f"Frame: {frame_num} ({fps:.2f} fps)")
        if self.act_osd_renderer.isChecked():
            mode = "OpenGL GPU" if self.viewer.is_gpu_accelerated else "CPU Fallback"
            lines.append(f"Render: {mode}")
        return lines

    def _update_sync(self, pos_ms: int) -> None:
        item = self.playlist.active_item
        video_dur = (
            item.meta.duration_sec
            if (item and item.meta and item.meta.duration_sec)
            else (self.backend.duration_ms() / 1000.0)
        )
        if item is None or not item.track or item.track.is_empty:
            self.overlay.update_cursor(None, True)
            self.dual_timeline.set_state(video_dur, 0.0, 0.0, pos_ms / 1000.0, False)
            if not self._anchor_mode:
                self.viewer.set_badge("No GPX paired" if item else "")
            self.viewer.set_osd_lines(self._build_osd_lines(item, pos_ms, None))
            self.lbl_telemetry.setText("Lat/Lon: —  |  Ele: —  |  Speed: —  |  Course: —  |  UTC: —")
            return

        self.dual_timeline.set_state(
            video_dur,
            item.track.duration_sec,
            item.sync.total_offset_sec,
            pos_ms / 1000.0,
            True,
        )

        pt, in_range = item.sync.video_ms_to_track_point(pos_ms)
        yaw, _pitch, fov = self.viewer.view_state()
        self.overlay.update_cursor(
            pt,
            in_range,
            yaw_deg=yaw if item.effective_is_360 else 0.0,
            fov_deg=fov,
            follow_map=self.chk_follow.isChecked(),
        )
        if not self._anchor_mode:
            self.viewer.set_badge("" if in_range else "Outside GPX timestamp range")
        self.viewer.set_osd_lines(self._build_osd_lines(item, pos_ms, pt))

        if pt is None:
            return
        ele_s = f"{pt.ele:.1f} m" if pt.ele is not None else "—"
        spd_s = f"{pt.speed_mps * 3.6:.1f} km/h" if pt.speed_mps is not None else "—"
        crs_s = f"{pt.course_deg:.0f}°" if pt.course_deg is not None else "—"
        utc_s = pt.time.strftime("%Y-%m-%d %H:%M:%S Z") if pt.time is not None else "—"
        self.lbl_telemetry.setText(
            f"Lat/Lon: {pt.lat:.6f}, {pt.lon:.6f}  |  Ele: {ele_s}  |  "
            f"Speed: {spd_s}  |  Course: {crs_s}  |  UTC: {utc_s}"
        )

    # ------------------------------------------------------------ Map Tool
    def _on_pick_map_toggled(self, checked: bool) -> None:
        if checked:
            self._prev_map_tool = self.canvas.mapTool()
            self.canvas.setMapTool(self.map_tool)
        else:
            if self._prev_map_tool is not None and self.canvas.mapTool() is self.map_tool:
                self.canvas.setMapTool(self._prev_map_tool)

    def _on_map_track_clicked(self, idx: int, gpx_elapsed_sec: float) -> None:
        if not (0 <= idx < len(self.playlist)):
            return
        # Anchor Here mode: pin the current video frame to the clicked GPX spot
        if self._anchor_mode:
            item = self.playlist.active_item
            if item is not None and idx == self.playlist.active_index:
                video_sec = self._last_pos_ms / 1000.0
                new_manual = (gpx_elapsed_sec - video_sec) - item.sync.base_offset_sec
                item.sync.manual_offset_sec = new_manual
                item.mismatch_acknowledged = True
                self.mismatch_banner.hide()
                self.spn_offset.blockSignals(True)
                self.spn_offset.setValue(new_manual)
                self.spn_offset.blockSignals(False)
                self._schedule_sidecar_save()
            self.btn_anchor.setChecked(False)
            self._update_sync(self._last_pos_ms)
            return

        target_item = self.playlist.items[idx]
        target_ms = target_item.sync.track_elapsed_to_video_ms(gpx_elapsed_sec)
        if idx != self.playlist.active_index:
            self._activate_index(idx, seek_ms=target_ms)
        else:
            self.backend.seek(target_ms)
            self._last_pos_ms = target_ms
            self._update_sync(target_ms)

    # ------------------------------------------------------------- Helpers
    def _on_snapshot(self) -> None:
        img = self.viewer.render_snapshot()
        if img is None or img.isNull():
            QMessageBox.information(self, "qPano", "No video frame is available to save.")
            return
        default_name = "qpano_snapshot.jpg"
        item = self.playlist.active_item
        if item is not None:
            stem = os.path.splitext(item.display_name)[0]
            default_name = os.path.join(os.path.dirname(item.video_path), f"{stem}_{self._last_pos_ms // 1000}s.jpg")
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Snapshot",
            default_name,
            "JPEG Image (*.jpg *.jpeg);;PNG Image (*.png)",
        )
        if path:
            img.save(path)

    def _ensure_track_layer(self, item: PlaylistItem) -> Optional[QgsVectorLayer]:
        """Add ``item``'s GPX track as a memory vector layer if not already in project."""
        if item is None or not item.track or item.track.is_empty:
            return None
        name = os.path.splitext(os.path.basename(item.gpx_path or item.video_path))[0]
        # Avoid duplicate layers with the same name & gpx_path
        for existing in QgsProject.instance().mapLayers().values():
            if existing.name() == name and existing.customProperty("qpano_gpx_path") == (item.gpx_path or ""):
                return existing
        try:
            layer = QgsVectorLayer("LineString?crs=EPSG:4326", name, "memory")
            if not layer.isValid():
                return None
            layer.setCustomProperty("qpano_gpx_path", item.gpx_path or "")
            pr = layer.dataProvider()
            pr.addAttributes([
                QgsField("video", FieldString),
                QgsField("gpx_path", FieldString),
                QgsField("points", FieldInt),
                QgsField("duration_s", FieldDouble),
            ])
            layer.updateFields()

            pts = [QgsPointXY(p.lon, p.lat) for p in item.track.points]
            feat = QgsFeature(layer.fields())
            feat.setGeometry(QgsGeometry.fromPolylineXY(pts))
            feat.setAttributes([
                item.display_name,
                item.gpx_path or "",
                len(pts),
                round(item.track.duration_sec, 2),
            ])
            pr.addFeature(feat)
            layer.updateExtents()
            QgsProject.instance().addMapLayer(layer)
            return layer
        except Exception:
            return None

    def _on_add_gpx_layer(self) -> None:
        item = self.playlist.active_item
        if item is None or not item.track or item.track.is_empty:
            QMessageBox.information(self, "qPano", "No GPX track is paired with the active video.")
            return
        layer = self._ensure_track_layer(item)
        if layer is None:
            QMessageBox.warning(self, "qPano", "Could not create memory layer for GPX track.")

    def closeEvent(self, event) -> None:
        if self.btn_pick_map.isChecked():
            self.btn_pick_map.setChecked(False)
        self.closed.emit()
        super().closeEvent(event)

    def cleanup(self) -> None:
        """Stop playback and remove all map overlays when unloading plugin."""
        if self.btn_pick_map.isChecked():
            self.btn_pick_map.setChecked(False)
        self.backend.clear()
        self.overlay.clear_all()
