# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Synchronization engine mapping video time (ms) ↔ GPX track position."""

from enum import Enum
from typing import Optional, Tuple

from .gpx_track import GpxTrack, TrackPoint
from .mp4_meta import Mp4Metadata


class SyncMode(Enum):
    """How video time t=0 is anchored to the GPX track timeline."""

    MATCH_START = "match_start"
    MATCH_UTC = "match_utc"
    MATCH_END = "match_end"


class SyncEngine:
    """Computes GPX elapsed time from video playback time and vice versa.

    Formula:
        ``gpx_elapsed_sec = video_sec + base_offset_sec + manual_offset_sec``
    """

    def __init__(
        self,
        meta: Optional[Mp4Metadata] = None,
        track: Optional[GpxTrack] = None,
        mode: SyncMode = SyncMode.MATCH_START,
    ):
        self.meta = meta
        self.track = track
        self.mode = mode
        self.manual_offset_sec: float = 0.0

    @property
    def can_match_utc(self) -> bool:
        return bool(
            self.meta
            and self.meta.creation_time is not None
            and self.track
            and self.track.has_timestamps
        )

    @property
    def start_mismatch_sec(self) -> Optional[float]:
        """Difference ``(gpx_start - video_creation_time)`` in seconds.

        Positive means the GPX track starts AFTER the video's UTC creation_time.
        """
        if not self.can_match_utc:
            return None
        return (self.track.start_time - self.meta.creation_time).total_seconds()

    @property
    def duration_mismatch_sec(self) -> Optional[float]:
        """Difference ``(gpx_duration - video_duration)`` in seconds."""
        if not self.meta or self.meta.duration_sec is None or not self.track:
            return None
        return self.track.duration_sec - self.meta.duration_sec

    def has_significant_mismatch(self, threshold_sec: float = 2.0) -> bool:
        """True when UTC start times or durations differ beyond ``threshold_sec``."""
        start_diff = self.start_mismatch_sec
        if start_diff is not None and abs(start_diff) > threshold_sec:
            return True
        dur_diff = self.duration_mismatch_sec
        if dur_diff is not None and abs(dur_diff) > threshold_sec:
            return True
        return False

    def mismatch_summary(self) -> str:
        """Human-readable description of the detected timestamp/duration mismatch."""
        parts = []
        start_diff = self.start_mismatch_sec
        if start_diff is not None and abs(start_diff) > 2.0:
            direction = "after" if start_diff > 0 else "before"
            parts.append(
                f"GPX starts {abs(start_diff):.1f}s {direction} video UTC creation time"
            )
        dur_diff = self.duration_mismatch_sec
        if dur_diff is not None and abs(dur_diff) > 2.0:
            parts.append(
                f"duration differs by {abs(dur_diff):.1f}s "
                f"(video {self.meta.duration_sec:.1f}s vs GPX {self.track.duration_sec:.1f}s)"
            )
        return "; ".join(parts) if parts else "Timestamps appear aligned."

    @property
    def base_offset_sec(self) -> float:
        """Base offset added to ``video_sec`` according to the selected SyncMode."""
        if not self.track or self.track.is_empty:
            return 0.0
        if self.mode == SyncMode.MATCH_UTC and self.can_match_utc:
            # gpx_elapsed = (video_start + video_sec) - gpx_start
            return (self.meta.creation_time - self.track.start_time).total_seconds()
        if self.mode == SyncMode.MATCH_END and self.meta and self.meta.duration_sec is not None:
            return self.track.duration_sec - self.meta.duration_sec
        return 0.0

    @property
    def total_offset_sec(self) -> float:
        return self.base_offset_sec + self.manual_offset_sec

    def video_ms_to_track_point(self, video_ms: int) -> Tuple[Optional[TrackPoint], bool]:
        """Return ``(track_point, in_range)`` for the given video position in ms."""
        if not self.track or self.track.is_empty:
            return None, False
        gpx_elapsed = (video_ms / 1000.0) + self.total_offset_sec
        return self.track.interpolate_at_elapsed(gpx_elapsed)

    def track_elapsed_to_video_ms(self, gpx_elapsed_sec: float) -> int:
        """Convert a GPX elapsed timestamp to a clamped video position in ms."""
        video_sec = gpx_elapsed_sec - self.total_offset_sec
        if self.meta and self.meta.duration_sec is not None:
            video_sec = max(0.0, min(self.meta.duration_sec, video_sec))
        else:
            video_sec = max(0.0, video_sec)
        return int(round(video_sec * 1000.0))
