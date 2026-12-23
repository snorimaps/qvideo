# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Playlist model holding multiple video/GPX pairs."""

from dataclasses import dataclass, field
import json
import os
from typing import List, Optional

from .gpx_track import GpxTrack
from .mp4_meta import Mp4Metadata, parse_mp4_metadata
from .sync_engine import SyncEngine, SyncMode


def sidecar_path(video_path: str) -> str:
    """Return the sidecar JSON path for saving sync settings next to ``video_path``."""
    base, _ = os.path.splitext(video_path)
    return base + ".qpano.json"


def save_sidecar(item: "PlaylistItem") -> bool:
    """Persist sync mode, manual offset, and view mode next to the video."""
    if not item or not item.video_path:
        return False
    data = {
        "version": 1,
        "mode": item.sync.mode.value,
        "manual_offset_sec": round(float(item.sync.manual_offset_sec), 3),
        "view_mode": item.view_mode,
        "gpx_file": os.path.basename(item.gpx_path) if item.gpx_path else None,
    }
    try:
        with open(sidecar_path(item.video_path), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except OSError:
        return False


def load_sidecar(video_path: str) -> Optional[dict]:
    """Load saved sync settings from ``<video>.qpano.json`` if present."""
    path = sidecar_path(video_path)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return None


@dataclass
class PlaylistItem:
    """One georeferenced video + optional GPX track pair."""

    video_path: str
    gpx_path: Optional[str] = None
    meta: Mp4Metadata = field(default_factory=lambda: Mp4Metadata(path=""))
    track: Optional[GpxTrack] = None
    sync: SyncEngine = field(default_factory=SyncEngine)
    view_mode: str = "auto"  # "auto", "360", "regular"
    mismatch_acknowledged: bool = False

    @property
    def display_name(self) -> str:
        return os.path.basename(self.video_path)

    @property
    def effective_is_360(self) -> bool:
        if self.view_mode == "360":
            return True
        if self.view_mode == "regular":
            return False
        return bool(self.meta and self.meta.is_likely_360)


def find_matching_gpx(video_path: str) -> Optional[str]:
    """Look for a GPX file sharing the same basename in the video's folder."""
    base, _ = os.path.splitext(video_path)
    for ext in (".gpx", ".GPX"):
        candidate = base + ext
        if os.path.isfile(candidate):
            return candidate
    return None


def create_playlist_item(
    video_path: str,
    gpx_path: Optional[str] = None,
    mode: SyncMode = SyncMode.MATCH_START,
) -> PlaylistItem:
    """Load metadata, GPX (auto-paired if omitted), and sidecar settings if saved."""
    meta = parse_mp4_metadata(video_path)
    saved = load_sidecar(video_path)
    if gpx_path is None:
        if saved and saved.get("gpx_file"):
            cand = os.path.join(os.path.dirname(video_path), saved["gpx_file"])
            if os.path.isfile(cand):
                gpx_path = cand
        if gpx_path is None:
            gpx_path = find_matching_gpx(video_path)
    track = None
    if gpx_path and os.path.isfile(gpx_path):
        track = GpxTrack.from_file(gpx_path)

    applied_mode = mode
    manual_offset = 0.0
    view_mode = "auto"
    acknowledged = False
    if saved:
        try:
            applied_mode = SyncMode(saved.get("mode", mode.value))
        except ValueError:
            applied_mode = mode
        try:
            manual_offset = float(saved.get("manual_offset_sec", 0.0))
        except (TypeError, ValueError):
            manual_offset = 0.0
        vm = saved.get("view_mode", "auto")
        if vm in ("auto", "360", "regular"):
            view_mode = vm
        acknowledged = True

    sync = SyncEngine(meta=meta, track=track, mode=applied_mode)
    sync.manual_offset_sec = manual_offset
    return PlaylistItem(
        video_path=video_path,
        gpx_path=gpx_path,
        meta=meta,
        track=track,
        sync=sync,
        view_mode=view_mode,
        mismatch_acknowledged=acknowledged,
    )


class Playlist:
    """Ordered collection of georeferenced video items."""

    def __init__(self):
        self.items: List[PlaylistItem] = []
        self.active_index: int = -1

    def __len__(self) -> int:
        return len(self.items)

    @property
    def active_item(self) -> Optional[PlaylistItem]:
        if 0 <= self.active_index < len(self.items):
            return self.items[self.active_index]
        return None

    def add_item(self, item: PlaylistItem) -> int:
        self.items.append(item)
        if self.active_index < 0:
            self.active_index = 0
        return len(self.items) - 1

    def remove_index(self, index: int) -> None:
        if not (0 <= index < len(self.items)):
            return
        self.items.pop(index)
        if not self.items:
            self.active_index = -1
        elif self.active_index >= len(self.items):
            self.active_index = len(self.items) - 1

    def clear(self) -> None:
        self.items.clear()
        self.active_index = -1
